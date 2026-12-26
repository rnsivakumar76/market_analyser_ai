import { provideZonelessChangeDetection, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { InstrumentCardComponent } from './instrument-card.component';
import { InstrumentAnalysis, MarketAnalyzerService } from '../../services/market-analyzer.service';
import { OptionalFeaturesService } from '../../services/optional-features.service';

function snapshot(): InstrumentAnalysis {
  return {
    symbol: 'BTC', name: 'Bitcoin', current_price: 100, strategy_mode: 'short_term',
    analysis_date: '2026-12-26', last_updated: '2026-12-26T12:00:00Z',
    monthly_trend: { direction: 'bearish', description: 'Primary trend' },
    weekly_pullback: { detected: false, near_support: false },
    daily_strength: { signal: 'bullish', rsi: 61, adx: 70, price_change_percent: 3.61, volume_ratio: 1.01 },
    volatility_risk: { atr: 2, entry_price: 123456, stop_loss: 123457, take_profit: 123450, risk_reward_ratio: 2 },
    trade_signal: { recommendation: 'bearish', score: -60, trade_worthy: false, execution_state: 'conditional',
      opportunity_grade: 'C', reasons: ['Execution momentum opposes the primary trend'],
      entry_blockers: ['Primary trend and execution momentum disagree'],
      action_plan: 'WAIT', action_plan_details: 'No entry authorized',
      trade_verdict: { verdict: 'WAIT', headline: 'WAIT — timeframes disagree', detail: 'No entry authorized', color: 'amber' },
      evidence: [
        { source: 'Primary trend (1day)', value: 'BEARISH', impact: 'supports', detail: 'Primary context' },
        { source: 'Session VWAP', value: '$99.00 (+1.01%)', impact: 'opposes', detail: 'Session observation only' },
      ] },
    trade_plan: { direction: 'short', entry: 105, stop_loss: 110, take_profit_1: 100, take_profit_2: 95,
      take_profit_3: 90, risk_reward: 3, is_actionable: false, entry_basis: 'Reference entry', stop_basis: 'Canonical stop',
      target_basis: 'Authorized policy governs exits', narrative: 'Reference only', validation_errors: [] },
    expert_trade_plan: { battle_plan: 'LEGACY_EXPERT_SELL_NOW', rvol: 1.01, is_high_intent: false, or_high: 98, or_low: 95, or_broken: 'bullish' },
    technical_indicators: { pivot_points: { pivot: 99, r1: 102, r2: 104, r3: 106, s1: 97, s2: 95, s3: 93 } },
    session_vwap: { vwap: 99, upper_band: 102, lower_band: 96, distance_pct: 1.01, position: 'ABOVE', bar_count: 10,
      interpretation: 'LEGACY_VWAP_BUY_NOW' },
    volume_profile: { poc: 99, vah: 102, val: 96, buckets: [], interpretation: 'LEGACY_PROFILE_REVERSE_NOW' },
    position_exit: { position_confirmed: false, should_exit: true, exit_urgency: 'IMMEDIATE',
      recommended_action: 'LEGACY_UNVERIFIED_EXIT_NOW' },
  } as unknown as InstrumentAnalysis;
}

describe('Consolidated instrument decision', () => {
  beforeEach(() => TestBed.configureTestingModule({ imports: [InstrumentCardComponent], providers: [
    provideZonelessChangeDetection(),
    { provide: MarketAnalyzerService, useValue: {} },
    { provide: OptionalFeaturesService, useValue: { flags: signal({ scanner: false, policies: false, alerts: false, journal: false }) } },
  ] }));

  function render(analysis = snapshot()) {
    const fixture = TestBed.createComponent(InstrumentCardComponent);
    fixture.componentRef.setInput('analysis', analysis);
    fixture.detectChanges();
    return fixture;
  }

  it('shows one WAIT call with counterevidence rather than competing instructions', () => {
    const fixture = render();
    const element: HTMLElement = fixture.nativeElement;
    expect(element.querySelectorAll('.tv-headline').length).toBe(1);
    expect(element.querySelector('.tv-headline')?.textContent).toContain('WAIT');
    expect(element.querySelector('[data-impact="opposes"]')?.textContent).toContain('Session VWAP');
    expect(element.textContent).toContain('Caution: opposes bias');
    expect(element.textContent).toContain('Primary trend and execution momentum disagree');
    expect(element.textContent).not.toContain('LEGACY_EXPERT_SELL_NOW');
    expect(element.textContent).not.toContain('LEGACY_UNVERIFIED_EXIT_NOW');
    expect(element.querySelector('.plan-zone details')?.hasAttribute('open')).toBeFalse();
  });

  it('consolidates pivots and removes two-sided scenarios and independent VWAP/profile calls', () => {
    const fixture = render();
    fixture.componentInstance.analysisTab.set('technicals');
    fixture.detectChanges();
    const element: HTMLElement = fixture.nativeElement;
    expect(element.querySelectorAll('.pm-grid').length).toBe(1);
    expect(element.querySelectorAll('.mmr-scenarios').length).toBe(0);
    expect(element.textContent).not.toContain('LONG CONTINUATION SCENARIO');
    expect(element.textContent).not.toContain('SHORT REVERSAL SCENARIO');
    expect(element.textContent).not.toContain('LEGACY_VWAP_BUY_NOW');
    expect(element.textContent).not.toContain('LEGACY_PROFILE_REVERSE_NOW');
    expect(element.textContent).not.toContain('GATES PASSED');
  });

  it('uses only the canonical plan levels for a fully confirmed direction', () => {
    const analysis = snapshot();
    Object.assign(analysis.trade_signal, { trade_worthy: true, execution_state: 'ready', entry_blockers: [],
      trade_verdict: { verdict: 'TRADE_SHORT', headline: 'TRADE SHORT — setup confirmed', detail: 'Confirmed', color: 'red' } });
    analysis.trade_plan!.is_actionable = true;
    const fixture = render(analysis);
    const element: HTMLElement = fixture.nativeElement;
    expect(element.querySelector('.tv-headline')?.textContent).toContain('TRADE SHORT');
    expect(element.querySelector('.levels-stack')?.textContent).toContain('$105.00');
    expect(element.querySelector('.levels-stack')?.textContent).toContain('$110.00');
    expect(element.textContent).not.toContain('123456');
    expect(element.querySelector('.plan-zone details')?.hasAttribute('open')).toBeTrue();
  });

  it('fails closed instead of deriving a tradable plan from volatility when the canonical plan is missing', () => {
    const analysis = snapshot();
    analysis.trade_plan = null;
    Object.assign(analysis.trade_signal, { trade_worthy: true, execution_state: 'ready', entry_blockers: [],
      trade_verdict: { verdict: 'TRADE_SHORT', headline: 'TRADE SHORT', detail: 'Legacy', color: 'red' } });
    const fixture = render(analysis);
    expect(fixture.componentInstance.isConfirmedEntry()).toBeFalse();
    expect(fixture.componentInstance.getVerdictState()).toBe('WAIT');
    expect(fixture.nativeElement.querySelector('.tv-headline').textContent).toContain('WAIT');
    expect(fixture.nativeElement.textContent).toContain('No valid directional TradePlan');
  });

  it('does not promote a legacy tactical or missing verdict to an entry authorization', () => {
    const analysis = snapshot();
    Object.assign(analysis.trade_signal.trade_verdict!, { verdict: 'TACTICAL_SHORT' });
    const fixture = render(analysis);
    expect(fixture.componentInstance.getVerdictState()).toBe('WAIT');
    analysis.trade_signal.trade_verdict = undefined;
    fixture.componentRef.setInput('analysis', { ...analysis });
    fixture.detectChanges();
    expect(fixture.componentInstance.getVerdictState()).toBe('WAIT');
    expect(fixture.nativeElement.querySelector('.tv-headline').textContent).toContain('refresh analysis');
  });
});
