import { Component, signal, inject, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { MarketDataStore } from '../../services/market-data.store';
import { InstrumentAnalysis, StrategyMode } from '../../services/market-analyzer.service';
import { InstrumentCardComponent } from '../../components/instrument-card/instrument-card.component';
import { WatchlistHeatmapComponent } from '../../components/watchlist-heatmap/watchlist-heatmap.component';
import { OrbDashboardComponent } from '../../components/orb-dashboard/orb-dashboard.component';
import { OpportunitiesOverviewComponent } from '../../components/opportunities-overview/opportunities-overview.component';
import { AiCopilotComponent } from '../../components/ai-copilot/ai-copilot.component';

/**
 * Dashboard page — the main market intelligence view.
 * All analysis state lives in MarketDataStore (shared across routes);
 * this component owns only view-local UI state.
 */
@Component({
  selector: 'app-dashboard-page',
  standalone: true,
  imports: [CommonModule, InstrumentCardComponent, WatchlistHeatmapComponent, OrbDashboardComponent, OpportunitiesOverviewComponent, AiCopilotComponent],
  templateUrl: './dashboard.html',
  styleUrl: './dashboard.scss'
})
export class DashboardPageComponent implements OnInit {
  store = inject(MarketDataStore);

  // ── Shared analysis state (delegated to store) ───────────────────────
  readonly instruments = this.store.instruments;
  readonly loading = this.store.loading;
  readonly error = this.store.error;
  readonly lastUpdated = this.store.lastUpdated;
  readonly lastUpdatedTime = this.store.lastUpdatedTime;
  readonly weeklyPerformance = this.store.weeklyPerformance;
  readonly psychologicalGuardrail = this.store.psychologicalGuardrail;
  readonly selectedInstrument = this.store.selectedInstrument;
  readonly strategyMode = this.store.strategyMode;
  readonly signals = this.store.signals;
  readonly scanning = this.store.scanning;
  readonly scanDiagnostics = this.store.scanDiagnostics;
  readonly nextRefreshCountdown = this.store.nextRefreshCountdown;
  readonly isDataStale = this.store.isDataStale;
  readonly servedFromCache = this.store.servedFromCache;
  readonly dataAgeLabel = this.store.dataAgeLabel;
  readonly dataFreshnessClass = this.store.dataFreshnessClass;
  readonly schedulerHealthStatus = this.store.schedulerHealthStatus;
  readonly schedulerHealthMessage = this.store.schedulerHealthMessage;
  readonly showDiagnostics = this.store.showDiagnostics;
  readonly lastErrorInfo = this.store.lastErrorInfo;

  // ── View-local state ─────────────────────────────────────────────────
  mobileTab = signal<'watchlist' | 'analysis' | 'context'>('watchlist');
  viewMode = signal<'overview' | 'detail'>('overview');
  contextPanelTab = signal<'context' | 'chat'>('context');
  sidebarTab = signal<'heatmap' | 'orb'>('heatmap');
  leftPanelOpen = signal(true);
  rightPanelOpen = signal(true);

  ngOnInit() {
    this.store.init();
  }

  // ── Delegates ────────────────────────────────────────────────────────

  runAnalysis(silent = false, refresh = false) { this.store.runAnalysis(silent, refresh); }
  refreshAnalysis() { this.store.refreshAnalysis(); }
  toggleStrategyMode() { this.store.toggleStrategyMode(); }
  switchStrategyMode(mode: StrategyMode) { this.store.switchStrategyMode(mode); }
  runSignalScan() { this.store.runSignalScan(); }
  refreshInstrument(symbol: string) { this.store.refreshInstrument(symbol); }
  formatNewsAge(published_at?: string) { return this.store.formatNewsAge(published_at); }
  isStaleNews(published_at?: string) { return this.store.isStaleNews(published_at); }

  get tradeWorthyCount(): number { return this.store.tradeWorthyCount; }
  get bullishCount(): number { return this.store.bullishCount; }
  get bearishCount(): number { return this.store.bearishCount; }

  // ── View navigation (internal overview ↔ detail) ─────────────────────

  openInstrumentDetail(instrument: InstrumentAnalysis) {
    this.store.selectedInstrument.set(instrument);
    this.viewMode.set('detail');
    this.mobileTab.set('analysis');
  }

  backToOverview() {
    this.viewMode.set('overview');
    this.mobileTab.set('watchlist');
    this.store.selectedInstrument.set(null);
  }

  toggleLeftPanel() {
    this.leftPanelOpen.update(open => !open);
  }

  toggleRightPanel() {
    this.rightPanelOpen.update(open => !open);
  }
}
