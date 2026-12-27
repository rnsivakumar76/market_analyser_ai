import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { MarketDataStore } from './market-data.store';
import { OptionalFeaturesService } from './optional-features.service';
import { AnalysisResponse, InstrumentAnalysis, MarketAnalyzerService, UserPreferences } from './market-analyzer.service';

function instrument(symbol: string, score: number, status?: string): InstrumentAnalysis {
  return {symbol, trade_signal: {score, recommendation: 'neutral', trade_worthy: false},
    ...(status ? {intraday_signals: [{status}]} : {})} as InstrumentAnalysis;
}

function response(instruments: InstrumentAnalysis[]): AnalysisResponse {
  return {analysis_timestamp: new Date().toISOString(), instruments, is_stale: false, served_from_cache: false,
    data_age_minutes: 0, weekly_performance: {total_pnl_percent: 0, total_trades: 0, win_rate: 0,
      best_trade_symbol: '', best_trade_pnl: 0, worst_trade_symbol: '', worst_trade_pnl: 0, description: ''},
    correlation_data: {labels: [], matrix: []}, psychological_guardrail: {status: 'active', daily_pnl: 0,
      daily_loss_limit: 1, consecutive_losses: 0, max_consecutive_losses: 3, lockdown_reason: '', message: ''}};
}

describe('MarketDataStore instrument visibility', () => {
  let store: MarketDataStore;
  let api: jasmine.SpyObj<MarketAnalyzerService>;
  beforeEach(() => {
    api = jasmine.createSpyObj('MarketAnalyzerService', ['analyzeAll', 'updatePreferences']);
    api.updatePreferences.and.returnValue(of({} as UserPreferences));
    TestBed.configureTestingModule({providers: [provideZonelessChangeDetection(),
      {provide: MarketAnalyzerService, useValue: api}, {provide: OptionalFeaturesService, useValue: {}}]});
    store = TestBed.inject(MarketDataStore);
  });
  afterEach(() => store.ngOnDestroy());

  it('keeps the full Intraday response when only SPX has an ACTIVE signal', () => {
    const rows = [instrument('BTC', 75), instrument('XAU', -60, 'EXPIRED'),
      instrument('SPX', 87, 'ACTIVE'), instrument('WTI', 30)];
    api.analyzeAll.and.returnValue(of(response(rows)));
    store.strategyMode.set('intraday');
    store.runAnalysis();
    expect(store.instruments().map(row => row.symbol)).toEqual(['SPX', 'BTC', 'XAU', 'WTI']);
    expect(store.instruments().every(row => !row.trade_signal.trade_worthy)).toBeTrue();
    expect(rows.map(row => row.symbol)).toEqual(['BTC', 'XAU', 'SPX', 'WTI']);
  });

  for (const mode of ['long_term', 'short_term', 'intraday'] as const) {
    it(`keeps instruments with empty or absent scanner signals in ${mode}`, () => {
      const first = instrument('BTC', 50); first.intraday_signals = [];
      api.analyzeAll.and.returnValue(of(response([first, instrument('XAU', -60)])));
      store.strategyMode.set(mode); store.runAnalysis();
      expect(store.instruments().map(row => row.symbol)).toEqual(['XAU', 'BTC']);
      expect(api.analyzeAll).toHaveBeenCalledWith(mode, false);
    });
  }

  it('exposes per-instrument analysis failures from the response', () => {
    const resp = response([instrument('SPX', 87)]);
    resp.analysis_failures = [{symbol: 'WTI', reason: 'no candles'}];
    api.analyzeAll.and.returnValue(of(resp));
    store.runAnalysis();
    expect(store.analysisFailures()).toEqual([{symbol: 'WTI', reason: 'no candles'}]);
    expect(store.instruments().length).toBe(1);
  });

  it('clears analysis failures on the next healthy response', () => {
    const resp = response([instrument('SPX', 87)]);
    resp.analysis_failures = [{symbol: 'WTI', reason: 'no candles'}];
    api.analyzeAll.and.returnValue(of(resp));
    store.runAnalysis();
    api.analyzeAll.and.returnValue(of(response([instrument('SPX', 87), instrument('WTI', 20)])));
    store.runAnalysis();
    expect(store.analysisFailures()).toEqual([]);
    expect(store.instruments().length).toBe(2);
  });

  it('updates the selected instrument across an Intraday mode switch even without an active scanner signal', () => {
    const previous = instrument('BTC', 10);
    const updated = instrument('BTC', 75);
    store.selectedInstrument.set(previous);
    api.analyzeAll.and.returnValue(of(response([updated, instrument('SPX', 87, 'ACTIVE')])));
    store.switchStrategyMode('intraday');
    expect(store.selectedInstrument()).toBe(updated);
    expect(store.instruments().length).toBe(2);
    expect(api.analyzeAll).toHaveBeenCalledWith('intraday', true);
  });
});
