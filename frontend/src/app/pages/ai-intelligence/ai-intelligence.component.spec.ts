import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { provideZonelessChangeDetection, signal, SimpleChange } from '@angular/core';
import { InstrumentCardComponent } from '../../components/instrument-card/instrument-card.component';
import { OpportunitiesOverviewComponent } from '../../components/opportunities-overview/opportunities-overview.component';
import { of } from 'rxjs';
import { AiIntelligencePageComponent } from './ai-intelligence.component';
import { MarketDataStore } from '../../services/market-data.store';
import { OptionalFeaturesService } from '../../services/optional-features.service';
import { InstrumentAnalysis, MarketAnalyzerService } from '../../services/market-analyzer.service';

function instrument(): InstrumentAnalysis {
  return {
    symbol: 'TEST', name: 'Test instrument', current_price: 100,
    analysis_date: '2026-12-25', last_updated: '2026-12-25T12:00:00Z', strategy_mode: 'long_term',
    monthly_trend: { direction: 'bullish', fast_ma: 100, slow_ma: 90, price_above_fast_ma: true, price_above_slow_ma: true, description: '' },
    weekly_pullback: { detected: false, pullback_percent: 0, near_support: false, support_level: null, description: '' },
    daily_strength: { adx: 25, rsi: 50, signal: 'neutral', volume_ratio: 1, price_change_percent: 0, description: '' },
    market_phase: { phase: 'consolidation', score: 0, description: '' },
    volatility_risk: { atr_regime: 'NORMAL', atr: 1, stop_loss: 99, take_profit: 102, risk_reward_ratio: 2, description: '', atr_percentile_rank: 50, historical_volatility_14: 10, hv_percentile: 50, volatility_regime_label: 'Normal' },
    fundamentals: { has_high_impact_events: false, events: [], description: '', event_timestamps: [], risk_reduction_active: false, recommended_position_multiplier: 1, pre_event_caution: false },
    backtest_results: { win_rate: 0, total_trades: 0, profit_factor: 0, avg_win: 0, avg_loss: 0, description: '', sharpe_ratio: 0, max_drawdown_pct: 0, max_consecutive_losses: 0, max_adverse_excursion_pct: 0, sample_size: 0, expectancy: 0 },
    candle_patterns: { pattern: 'none', description: '', is_bullish: null }, benchmark_direction: 'neutral',
    market_regime: { regime: 'TRENDING_BULL', label: 'Trending bull', confidence: 0.76, reasons: [], model_version: 'test' },
    trade_signal: {
      recommendation: 'neutral', execution_state: 'conditional', trade_worthy: false,
      score: 0, reasons: [], opportunity_grade: 'D', suggested_size_text: '', action_plan: '',
      psychological_guard: '', pyramiding_plan: '', scaling_plan: '', executive_summary: '',
      action_plan_details: 'Wait for the backend confirmation trigger.',
      trade_verdict: { verdict: 'WAIT', headline: 'WAIT FOR CONFIRMATION', detail: 'No confirmed entry.', color: 'amber' },
      trade_quality: { quality_score: 60, confidence: 'MEDIUM', win_probability: 0.6, expected_r: 0.387, factors: [], model_version: 'test' },
    },
    strategy_selection: { recommended_mode: 'long_term', action: 'TRADE', confidence: 0.76, reasons: [], model_version: 'test' },
    instrument_profile: { symbol: 'TEST', sample_count: 3, trade_worthy_rate: 0, preferred_regime: 'TRENDING_BULL', regime_counts: {}, trade_worthy_count: 0, directional_count: 0, model_version: 'test' },
  };
}

describe('AiIntelligencePageComponent trading insights', () => {
  let store: {
    instruments: ReturnType<typeof signal<InstrumentAnalysis[]>>;
    loading: ReturnType<typeof signal<boolean>>;
    error: ReturnType<typeof signal<string | null>>;
    lastUpdated: ReturnType<typeof signal<string | null>>;
    dataFreshnessClass: ReturnType<typeof signal<string>>;
    dataAgeLabel: ReturnType<typeof signal<string>>;
    strategyMode: ReturnType<typeof signal<string>>;
    init: jasmine.Spy;
    refreshAnalysis: jasmine.Spy;
  };

  beforeEach(async () => {
    store = {
      instruments: signal([instrument()]), loading: signal(false), error: signal<string | null>(null),
      lastUpdated: signal<string | null>(null), dataFreshnessClass: signal('fresh'),
      dataAgeLabel: signal('20 min ago'), strategyMode: signal('long_term'),
      init: jasmine.createSpy('init'), refreshAnalysis: jasmine.createSpy('refreshAnalysis'),
    };
    await TestBed.configureTestingModule({
      imports: [AiIntelligencePageComponent],
      providers: [
        provideZonelessChangeDetection(),
        provideRouter([]),
        { provide: MarketDataStore, useValue: store },
        { provide: OptionalFeaturesService, useValue: { flags: signal({ scanner: false, policies: false, alerts: false, journal: false }) } },
        { provide: MarketAnalyzerService, useValue: {
          getChallengers: () => of({ challengers: [] }), getOptimizerRuns: () => of({ runs: [] }),
        } },
      ],
    }).compileComponents();
  });

  function render() {
    const fixture = TestBed.createComponent(AiIntelligencePageComponent);
    fixture.detectChanges();
    return { fixture, text: (fixture.nativeElement as HTMLElement).textContent ?? '' };
  }

  it('renders the selected horizon without leaking template expressions into opportunities', () => {
    const fixture = TestBed.createComponent(OpportunitiesOverviewComponent);
    fixture.componentInstance.instruments = [instrument()];
    fixture.componentInstance.strategyMode = 'intraday';
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.ovw-horizon').textContent).toBe('Intraday');
    expect(fixture.nativeElement.textContent).not.toContain('strategyMode ===');
  });

  it('shows snapshot provenance and does not repeat the verdict as an entry trigger', () => {
    const inst = instrument();
    inst.trade_signal.action_plan_details = inst.trade_signal.trade_verdict!.detail;
    store.instruments.set([inst]);
    const { text } = render();
    expect(text).toContain('long term snapshot');
    expect(text).toContain('No distinct entry trigger supplied');
    expect(text.split('No confirmed entry.').length - 1).toBe(1);
  });

  it('keeps a neutral signal neutral despite a bullish regime and suitable strategy', () => {
    const { text } = render();
    expect(text).toContain('WAIT FOR CONFIRMATION');
    expect(text).toContain('No directional entry signal');
    expect(text).toContain('Strategy suitable — not an entry');
    expect(text).toContain('long term horizon');
    expect(text).not.toContain('Win prob:');
    expect(text).not.toContain('+0.387R');
    expect(store.init).toHaveBeenCalled();
  });

  it('renders insufficient quality as withheld rather than a zero-rated trade', () => {
    const inst = instrument();
    inst.trade_signal.trade_quality = { quality_score: 0, confidence: 'INSUFFICIENT', factors: ['Abnormal regime'], model_version: 'test' };
    store.instruments.set([inst]);
    const { text } = render();
    expect(text).toContain('Not assessed');
    expect(text).toContain('Assessment withheld');
    expect(text).toContain('Abnormal regime');
    expect(text).not.toContain('0/100');
  });

  it('does not hide instruments with missing regime or verdict data', () => {
    const inst = instrument();
    delete inst.market_regime;
    delete inst.trade_signal.trade_verdict;
    store.instruments.set([inst]);
    const { text } = render();
    expect(text).toContain('TEST');
    expect(text).toContain('Conditions unavailable');
    expect(text).toContain('Verdict unavailable');
    expect(text).toContain('Canonical trade levels unavailable');
  });

  it('renders canonical conditional levels without substituting the current price', () => {
    const inst = instrument();
    inst.trade_plan = {
      direction: 'short', entry: 81.25, stop_loss: 83.5, take_profit_1: 78.75,
      take_profit_2: 77, take_profit_3: 75, risk_reward: 1.11, is_actionable: false,
      entry_basis: 'Wait for a close below the trigger.', stop_basis: 'Invalid above structure.',
      target_basis: 'Canonical targets', narrative: '',
    };
    store.instruments.set([inst]);
    const { fixture, text } = render();
    const levels = (fixture.nativeElement as HTMLElement).querySelector('.plan-levels')!.textContent!;
    expect(levels).toContain('81.25');
    expect(levels).toContain('83.50');
    expect(levels).toContain('78.75');
    expect(levels).not.toContain('100');
    expect(text).toContain('Conditional reference levels');
    expect(text).toContain('Wait for a close below the trigger.');
  });

  it('does not present an immature observation profile as a performance record', () => {
    const { text } = render();
    expect(text).toContain('3 analysis observations');
    expect(text).toContain('not completed trades or proof of profitability');
    expect(text).not.toContain('worthy:');
    expect(text).not.toContain('fav:');
  });

  it('retains explicit strategy restrictions alongside the backend signal state', () => {
    const inst = instrument();
    inst.trade_signal.execution_state = 'ready';
    inst.strategy_selection!.action = 'STAND_ASIDE';
    store.instruments.set([inst]);
    const { fixture, text } = render();
    expect(text).toContain('Strategy restriction: stand aside');
    expect(text).toContain('Avoid new entries');
    expect(fixture.componentInstance.signalStates().find(state => state.key === 'ready')!.count).toBe(1);
    expect(text).toContain('not execution approvals');
  });

  it('does not request chart data when opening or switching instrument details', () => {
    const getChartData = jasmine.createSpy('getChartData').and.returnValue(of([]));
    TestBed.overrideProvider(MarketAnalyzerService, { useValue: { getChartData } });
    const component = TestBed.runInInjectionContext(() => new InstrumentCardComponent());
    component.analysis = instrument();
    component.ngOnChanges({ analysis: new SimpleChange(undefined, component.analysis, true) });
    const previous = component.analysis;
    component.analysis = { ...instrument(), symbol: 'SECOND' };
    component.ngOnChanges({ analysis: new SimpleChange(previous, component.analysis, false) });
    expect(getChartData).not.toHaveBeenCalled();
    expect(component.isLoadingChart).toBeFalse();
  });

  it('warns about stale data and counts unknown signal states explicitly', () => {
    const inst = instrument();
    inst.trade_signal.execution_state = 'unexpected' as typeof inst.trade_signal.execution_state;
    store.instruments.set([inst]);
    store.dataFreshnessClass.set('stale');
    store.error.set('Refresh failed');
    const { fixture, text } = render();
    expect(text).toContain('Analysis is stale');
    expect(text).toContain('Refresh failed');
    expect(fixture.componentInstance.signalStates().find(state => state.key === 'unknown')!.count).toBe(1);
  });
});
