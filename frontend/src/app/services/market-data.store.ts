import { Injectable, signal, inject, OnDestroy } from '@angular/core';
import { interval, Subscription } from 'rxjs';
import { OptionalFeaturesService } from './optional-features.service';
import {
  MarketAnalyzerService,
  InstrumentAnalysis,
  AnalysisResponse,
  WeeklyPerformance,
  CorrelationData,
  StrategyMode,
  PsychologicalGuardrail,
  UserPreferences,
  IntradaySignal,
  ScanDiagnostic,
} from './market-analyzer.service';

/**
 * MarketDataStore — single source of truth for market analysis state.
 *
 * Owns the analysis fetch lifecycle (auto-refresh, freshness tracking,
 * scheduler health) so any routed page can consume the same data without
 * duplicating requests. UI-only view state (selected tab, panel toggles)
 * stays in the page components.
 */
@Injectable({ providedIn: 'root' })
export class MarketDataStore implements OnDestroy {
  private analyzerService = inject(MarketAnalyzerService);
  private features = inject(OptionalFeaturesService);
  private analysisSub?: Subscription;
  private signalPollSub?: Subscription;

  // ── Core analysis state ──────────────────────────────────────────────
  instruments = signal<InstrumentAnalysis[]>([]);
  loading = signal(false);
  error = signal<string | null>(null);
  lastUpdated = signal<string | null>(null);
  lastUpdatedTime = signal<string>('');
  weeklyPerformance = signal<WeeklyPerformance | null>(null);
  correlationData = signal<CorrelationData | null>(null);
  psychologicalGuardrail = signal<PsychologicalGuardrail | null>(null);
  selectedInstrument = signal<InstrumentAnalysis | null>(null);
  strategyMode = signal<StrategyMode>('long_term');
  userPreferences = signal<UserPreferences | null>(null);
  prefsLoaded = signal(false);

  // ── Signal scanner feed ──────────────────────────────────────────────
  signals = signal<IntradaySignal[]>([]);
  scanning = signal<boolean>(false);
  scanDiagnostics = signal<ScanDiagnostic[]>([]);

  // ── Auto-refresh / freshness ─────────────────────────────────────────
  nextRefreshCountdown = signal<string>('05:00');
  private refreshSubscription?: Subscription;
  private countdownSubscription?: Subscription;
  private readonly REFRESH_INTERVAL_SEC = 300; // 5 minutes
  private secondsRemaining = 300;

  isDataStale = signal<boolean>(false);
  servedFromCache = signal<boolean>(false);
  dataAgeMinutes = signal<number>(0);
  dataAgeLabel = signal<string>('');
  dataFreshnessClass = signal<'fresh' | 'recent' | 'stale' | 'outdated'>('fresh');
  private analysisTimestamp: Date | null = null;
  private ageTickerSub?: Subscription;

  // ── Scheduler health ─────────────────────────────────────────────────
  private consecutiveFailures = 0;
  private readonly MAX_CONSECUTIVE_FAILURES = 2;
  private lastSuccessfulRefresh?: Date;
  private isInitialStartup = true;
  private startupTimeout?: any;
  schedulerHealthStatus = signal<'healthy' | 'warning' | 'critical' | 'initializing'>('initializing');
  schedulerHealthMessage = signal<string>('Initializing scheduler...');
  showDiagnostics = signal<boolean>(false);
  lastErrorInfo = signal<any>(null);

  private initialized = false;

  /** Kick off preferences load + auto-refresh + signal polling. Idempotent. */
  init(): void {
    if (this.initialized) return;
    this.initialized = true;
    this.loadLastError();
    this.loadPreferences(); // runAnalysis fires inside, after mode is set
    this.startAutoRefresh();
    this.features.load().subscribe(flags => { if (flags.scanner) this.loadSignals(); });
  }

  ngOnDestroy() {
    this.refreshSubscription?.unsubscribe();
    this.countdownSubscription?.unsubscribe();
    this.analysisSub?.unsubscribe();
    this.ageTickerSub?.unsubscribe();
    this.signalPollSub?.unsubscribe();
  }

  // ── Lifecycle ────────────────────────────────────────────────────────

  private startAutoRefresh() {
    this.refreshSubscription = interval(this.REFRESH_INTERVAL_SEC * 1000).subscribe(() => {
      this.runAnalysis(true, true);
      this.secondsRemaining = this.REFRESH_INTERVAL_SEC;
    });

    this.countdownSubscription = interval(1000).subscribe(() => {
      if (this.secondsRemaining > 0) {
        this.secondsRemaining--;
      }
      const mins = Math.floor(this.secondsRemaining / 60);
      const secs = this.secondsRemaining % 60;
      this.nextRefreshCountdown.set(`${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`);
    });
  }

  private startAgeTicker() {
    this.ageTickerSub?.unsubscribe();
    this.ageTickerSub = interval(60000).subscribe(() => this.updateDataAge());
  }

  private updateDataAge() {
    if (!this.analysisTimestamp) return;
    const now = new Date();
    const diffMs = now.getTime() - this.analysisTimestamp.getTime();
    const diffMin = Math.floor(diffMs / 60000);
    this.dataAgeMinutes.set(diffMin);

    if (diffMin < 1) {
      this.dataAgeLabel.set('just now');
      this.dataFreshnessClass.set('fresh');
    } else if (diffMin < 6) {
      this.dataAgeLabel.set(`${diffMin} min ago`);
      this.dataFreshnessClass.set('fresh');
    } else if (diffMin < 15) {
      this.dataAgeLabel.set(`${diffMin} min ago`);
      this.dataFreshnessClass.set('recent');
    } else if (diffMin < 60) {
      this.dataAgeLabel.set(`${diffMin} min ago`);
      this.dataFreshnessClass.set('stale');
      this.isDataStale.set(true);
    } else {
      const hrs = Math.floor(diffMin / 60);
      this.dataAgeLabel.set(`${hrs}h ago`);
      this.dataFreshnessClass.set('outdated');
      this.isDataStale.set(true);
    }
  }

  // ── Preferences & mode ───────────────────────────────────────────────

  loadPreferences() {
    this.analyzerService.getPreferences().subscribe({
      next: (prefs) => {
        this.userPreferences.set(prefs);
        this.strategyMode.set(prefs.strategy_mode || 'long_term');
        this.prefsLoaded.set(true);
        this.runAnalysis(false);
      },
      error: () => {
        this.prefsLoaded.set(true);
        this.runAnalysis(false);
      }
    });
  }

  savePreference(key: string, value: any) {
    this.analyzerService.updatePreferences({ [key]: value }).subscribe();
  }

  toggleStrategyMode() {
    const modes: StrategyMode[] = ['long_term', 'short_term', 'intraday'];
    const currentIndex = modes.indexOf(this.strategyMode());
    const newMode = modes[(currentIndex + 1) % modes.length];
    this.switchStrategyMode(newMode);
  }

  switchStrategyMode(mode: StrategyMode) {
    if (this.strategyMode() === mode) return;
    this.strategyMode.set(mode);
    this.savePreference('strategy_mode', mode);
    this.runAnalysis(false, true);
    this.secondsRemaining = this.REFRESH_INTERVAL_SEC;
  }

  refreshAnalysis() {
    this.runAnalysis(false, true);
    this.secondsRemaining = this.REFRESH_INTERVAL_SEC;
  }

  // ── Analysis fetch ───────────────────────────────────────────────────

  runAnalysis(silent: boolean = false, refresh: boolean = false) {
    if (this.analysisSub) {
      this.analysisSub.unsubscribe();
    }

    if (!silent) {
      this.loading.set(true);
    }
    this.error.set(null);

    this.analysisSub = this.analyzerService.analyzeAll(this.strategyMode(), refresh).subscribe({
      next: (response: AnalysisResponse) => {
        let newInstruments = [...response.instruments];

        if (this.strategyMode() === 'intraday') {
          const withActive = newInstruments.filter(inst =>
            (inst.intraday_signals || []).some(s => s.status === 'ACTIVE')
          );
          if (withActive.length > 0) {
            newInstruments = withActive;
          }
        }

        const sortedInstruments = newInstruments.sort((a, b) => {
          return Math.abs(b.trade_signal.score) - Math.abs(a.trade_signal.score);
        });

        this.instruments.set(sortedInstruments);

        const currentSelection = this.selectedInstrument();
        if (currentSelection) {
          const updated = sortedInstruments.find(i => i.symbol === currentSelection.symbol);
          if (updated) {
            this.selectedInstrument.set(updated);
          }
        }

        this.weeklyPerformance.set(response.weekly_performance);
        this.correlationData.set(response.correlation_data);
        this.psychologicalGuardrail.set(response.psychological_guardrail);
        this.lastUpdated.set(new Date(response.analysis_timestamp).toLocaleString());
        this.lastUpdatedTime.set(new Date(response.analysis_timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: true }));
        this.loading.set(false);

        this.analysisTimestamp = new Date(response.analysis_timestamp);
        this.isDataStale.set(response.is_stale ?? false);
        this.servedFromCache.set(response.served_from_cache ?? false);
        this.updateDataAge();
        this.startAgeTicker();

        this.handleSchedulerSuccess();
      },
      error: (err) => {
        console.error('Analysis failed:', err);
        if (!silent) {
          this.error.set('Failed to fetch analysis. Make sure the backend is running.');
        }
        this.loading.set(false);
        this.handleSchedulerFailure(err);
      }
    });
  }

  // ── Scheduler health ─────────────────────────────────────────────────

  private handleSchedulerSuccess(): void {
    this.consecutiveFailures = 0;
    this.lastSuccessfulRefresh = new Date();

    if (this.isInitialStartup) {
      this.isInitialStartup = false;
      this.schedulerHealthStatus.set('healthy');
      this.schedulerHealthMessage.set('Scheduler running normally');
      console.log('Store: Initial startup completed - scheduler healthy');
    } else {
      this.schedulerHealthStatus.set('healthy');
      this.schedulerHealthMessage.set('Scheduler running normally');
    }

    if (this.startupTimeout) {
      clearTimeout(this.startupTimeout);
      this.startupTimeout = undefined;
    }
  }

  private handleSchedulerFailure(error: any): void {
    this.consecutiveFailures++;

    console.error(`Scheduler failure #${this.consecutiveFailures}:`, error);

    const errorMessage = this.extractErrorMessage(error);
    const cloudWatchAnalysis = this.isCloudWatchError(error) ? this.analyzeCloudWatchError(error) : null;
    const isTimeoutError = this.isTimeoutError(error);
    const isNetworkError = this.isNetworkError(error);

    if (this.isInitialStartup) {
      this.schedulerHealthStatus.set('critical');

      if (cloudWatchAnalysis) {
        this.schedulerHealthMessage.set(`${cloudWatchAnalysis.service}: ${cloudWatchAnalysis.issue}`);
      } else if (isTimeoutError) {
        this.schedulerHealthMessage.set('Analysis timeout - Backend may be overloaded');
      } else if (isNetworkError) {
        this.schedulerHealthMessage.set('Network connectivity issues - Check connection');
      } else {
        this.schedulerHealthMessage.set('Initial analysis failed - Data may be stale');
      }

      if (!this.startupTimeout) {
        this.startupTimeout = setTimeout(() => {
          if (this.isInitialStartup) {
            this.schedulerHealthStatus.set('critical');
            this.schedulerHealthMessage.set('Startup failed - Check backend and AWS services');
          }
        }, 10000);
      }
    } else if (this.consecutiveFailures >= this.MAX_CONSECUTIVE_FAILURES) {
      this.schedulerHealthStatus.set('critical');

      if (cloudWatchAnalysis) {
        this.schedulerHealthMessage.set(`${cloudWatchAnalysis.service} errors (${this.consecutiveFailures}x): ${cloudWatchAnalysis.issue}`);
      } else if (isTimeoutError) {
        this.schedulerHealthMessage.set(`Analysis timeouts (${this.consecutiveFailures}x) - Backend overloaded`);
      } else if (isNetworkError) {
        this.schedulerHealthMessage.set(`Network failures (${this.consecutiveFailures}x) - Connection unstable`);
      } else {
        this.schedulerHealthMessage.set(`Scheduler failed ${this.consecutiveFailures} times - Data may be stale`);
      }
    } else if (this.consecutiveFailures === 1) {
      this.schedulerHealthStatus.set('warning');

      if (cloudWatchAnalysis) {
        this.schedulerHealthMessage.set(`${cloudWatchAnalysis.service} issue: ${cloudWatchAnalysis.issue}`);
      } else if (isTimeoutError) {
        this.schedulerHealthMessage.set('Analysis timeout - Retrying...');
      } else if (isNetworkError) {
        this.schedulerHealthMessage.set('Network connectivity issues');
      } else {
        this.schedulerHealthMessage.set('Scheduler experiencing issues');
      }
    }

    this.logDetailedError(error, this.consecutiveFailures, cloudWatchAnalysis);
  }

  private extractErrorMessage(error: any): string {
    if (typeof error === 'string') return error;
    if (error?.message) return error.message;
    if (error?.error?.message) return error.error.message;
    if (error?.statusText) return error.statusText;
    return 'Unknown error occurred';
  }

  private isCloudWatchError(error: any): boolean {
    const message = this.extractErrorMessage(error).toLowerCase();
    const cloudWatchIndicators = [
      'cloudwatch', 'aws', 'lambda', 'api gateway', 'execution timeout',
      'function timeout', 'resource not found', 'access denied', 'credentials',
      'task timed out', 'lambda timeout', 'cold start', 'memory limit',
      'concurrency limit', 'throttling', 'rate limit', 'service unavailable',
      'internal server error', 'bad gateway', 'gateway timeout'
    ];
    return cloudWatchIndicators.some(indicator => message.includes(indicator));
  }

  private analyzeCloudWatchError(error: any): { service: string; issue: string; severity: 'high' | 'medium' | 'low' } {
    const message = this.extractErrorMessage(error).toLowerCase();

    if (message.includes('lambda') || message.includes('function timeout') || message.includes('task timed out')) {
      if (message.includes('timeout')) {
        return { service: 'AWS Lambda', issue: 'Function timeout - Analysis taking too long', severity: 'high' };
      } else if (message.includes('memory')) {
        return { service: 'AWS Lambda', issue: 'Memory limit exceeded', severity: 'high' };
      } else if (message.includes('cold start')) {
        return { service: 'AWS Lambda', issue: 'Cold start delay', severity: 'medium' };
      }
    }

    if (message.includes('api gateway') || message.includes('gateway')) {
      if (message.includes('timeout')) {
        return { service: 'API Gateway', issue: 'Gateway timeout - Backend overloaded', severity: 'high' };
      } else if (message.includes('bad gateway')) {
        return { service: 'API Gateway', issue: 'Bad gateway - Lambda not responding', severity: 'high' };
      }
    }

    if (message.includes('service unavailable') || message.includes('internal server error')) {
      return { service: 'AWS Services', issue: 'Service temporarily unavailable', severity: 'medium' };
    }

    if (message.includes('throttling') || message.includes('rate limit') || message.includes('concurrency')) {
      return { service: 'AWS Lambda', issue: 'Throttling - Too many concurrent requests', severity: 'medium' };
    }

    if (message.includes('access denied') || message.includes('credentials')) {
      return { service: 'AWS IAM', issue: 'Access permissions or credentials issue', severity: 'high' };
    }

    return { service: 'AWS', issue: 'Unknown AWS service error', severity: 'medium' };
  }

  private isTimeoutError(error: any): boolean {
    const message = this.extractErrorMessage(error).toLowerCase();
    const timeoutIndicators = [
      'timeout', 'timed out', 'deadline', 'timeout exceeded',
      'connection timeout', 'read timeout'
    ];
    return timeoutIndicators.some(indicator => message.includes(indicator));
  }

  private isNetworkError(error: any): boolean {
    const message = this.extractErrorMessage(error).toLowerCase();
    const networkIndicators = [
      'network', 'connection', 'fetch', 'cors', 'offline',
      'unreachable', 'dns', 'socket'
    ];
    return networkIndicators.some(indicator => message.includes(indicator));
  }

  private logDetailedError(error: any, failureCount: number, cloudWatchAnalysis?: any): void {
    const errorInfo = {
      timestamp: new Date().toISOString(),
      failureCount: failureCount,
      errorMessage: this.extractErrorMessage(error),
      errorType: this.classifyError(error),
      isCloudWatch: this.isCloudWatchError(error),
      isTimeout: this.isTimeoutError(error),
      isNetwork: this.isNetworkError(error),
      cloudWatchAnalysis: cloudWatchAnalysis,
      userAgent: navigator.userAgent,
      url: window.location.href
    };

    console.group('🚨 Scheduler Error Analysis');
    console.error('Error Details:', errorInfo);
    console.error('Original Error:', error);
    console.groupEnd();

    this.storeLastError(errorInfo);
  }

  private classifyError(error: any): string {
    if (this.isCloudWatchError(error)) return 'CloudWatch/AWS';
    if (this.isTimeoutError(error)) return 'Timeout';
    if (this.isNetworkError(error)) return 'Network';
    if (error?.status >= 500) return 'Server Error';
    if (error?.status >= 400) return 'Client Error';
    return 'Unknown';
  }

  private storeLastError(errorInfo: any): void {
    try {
      localStorage.setItem('lastSchedulerError', JSON.stringify(errorInfo));
      this.lastErrorInfo.set(errorInfo);
    } catch (e) {
      console.warn('Could not store error info:', e);
    }
  }

  private loadLastError(): void {
    try {
      const stored = localStorage.getItem('lastSchedulerError');
      if (stored) {
        this.lastErrorInfo.set(JSON.parse(stored));
      }
    } catch (e) {
      console.warn('Could not load error info:', e);
    }
  }

  // ── Instrument actions ───────────────────────────────────────────────

  refreshInstrument(symbol: string) {
    this.loading.set(true);
    this.analyzerService.analyzeSingle(symbol, this.strategyMode()).subscribe({
      next: (updatedAnalysis) => {
        const sortedInstruments = this.instruments().map(i => i.symbol === symbol ? updatedAnalysis : i).sort((a, b) => {
          return Math.abs(b.trade_signal.score) - Math.abs(a.trade_signal.score);
        });
        this.instruments.set(sortedInstruments);

        if (this.selectedInstrument()?.symbol === symbol) {
          this.selectedInstrument.set(updatedAnalysis);
        }
        this.loading.set(false);
      },
      error: (err) => {
        this.error.set(`Failed to refresh ${symbol}.`);
        this.loading.set(false);
        console.error('Refresh error:', err);
      }
    });
  }

  // ── Computed getters ─────────────────────────────────────────────────

  get tradeWorthyCount(): number {
    return this.instruments().filter(i => i.trade_signal.trade_worthy).length;
  }

  get bullishCount(): number {
    return this.instruments().filter(i => i.trade_signal.recommendation === 'bullish').length;
  }

  get bearishCount(): number {
    return this.instruments().filter(i => i.trade_signal.recommendation === 'bearish').length;
  }

  get regimeCounts(): { bull: number; bear: number; ranging: number; elevated: number; abnormal: number; unknown: number } {
    const counts = { bull: 0, bear: 0, ranging: 0, elevated: 0, abnormal: 0, unknown: 0 };
    for (const inst of this.instruments()) {
      switch (inst.market_regime?.regime) {
        case 'TRENDING_BULL': counts.bull++; break;
        case 'TRENDING_BEAR': counts.bear++; break;
        case 'RANGING': counts.ranging++; break;
        case 'ELEVATED_VOL': counts.elevated++; break;
        case 'ABNORMAL': counts.abnormal++; break;
        default: counts.unknown++;
      }
    }
    return counts;
  }

  // ── News helpers ─────────────────────────────────────────────────────

  formatNewsAge(published_at?: string): string {
    if (!published_at) return '';
    try {
      const pub = new Date(published_at);
      if (isNaN(pub.getTime())) return '';
      const diffMs = Date.now() - pub.getTime();
      const diffMins = Math.floor(diffMs / 60000);
      if (diffMins < 1)   return 'just now';
      if (diffMins < 60)  return `${diffMins}m ago`;
      const diffHours = Math.floor(diffMins / 60);
      if (diffHours < 24) return `${diffHours}h ago`;
      const diffDays = Math.floor(diffHours / 24);
      if (diffDays < 7)   return `${diffDays}d ago`;
      return pub.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
    } catch {
      return '';
    }
  }

  isStaleNews(published_at?: string): boolean {
    if (!published_at) return false;
    try {
      const pub = new Date(published_at);
      if (isNaN(pub.getTime())) return false;
      return (Date.now() - pub.getTime()) > 48 * 60 * 60 * 1000;
    } catch {
      return false;
    }
  }

  // ── Signals feed ─────────────────────────────────────────────────────

  loadSignals() {
    if (!this.features.flags().scanner) return;
    this.signalPollSub?.unsubscribe();
    this.analyzerService.getSignals(undefined, 50).subscribe({
      next: (resp) => this.signals.set(resp.signals || []),
      error: () => {}
    });
    this.signalPollSub = interval(15 * 60 * 1000).subscribe(() => {
      this.analyzerService.getSignals(undefined, 50).subscribe({
        next: (resp) => this.signals.set(resp.signals || []),
        error: () => {}
      });
    });
  }

  runSignalScan() {
    if (!this.features.flags().scanner || this.scanning()) return;
    this.scanning.set(true);
    this.analyzerService.triggerSignalScan().subscribe({
      next: (resp) => {
        this.scanDiagnostics.set(resp.diagnostics || []);
        this.analyzerService.getSignals(undefined, 50).subscribe({
          next: (r) => this.signals.set(r.signals || []),
          error: () => {}
        });
        this.scanning.set(false);
      },
      error: () => this.scanning.set(false)
    });
  }
}
