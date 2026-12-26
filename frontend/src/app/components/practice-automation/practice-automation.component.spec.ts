import { provideZonelessChangeDetection, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { PracticeAutomationComponent } from './practice-automation.component';
import { MarketAnalyzerService, AutomationPlan } from '../../services/market-analyzer.service';
import { MarketDataStore } from '../../services/market-data.store';

const plan: AutomationPlan = {
  environment: 'live', allocation_currency: 'SGD', name: 'Euro plan', symbol: 'EURUSD', mode: 'long_term', direction: 'either', allocation: 1000, risk_pct: 0.25,
  minimum_quality: 60, timezone: 'UTC', weekdays: [0, 1, 2, 3, 4], start_time: '08:00', end_time: '17:00', expires_hours: 24,
  plan_id: 'testplan', account_id: 'live-account', currency: 'SGD', state: 'DRAFT', run_status: 'NOT_ARMED',
  reason: 'Draft only', updated_at: '2026-12-25T12:00:00Z',
  strategy_settings: { conviction_threshold: 70, adx_threshold: 25, atr_multiplier_tp: 3, atr_multiplier_sl: 1.5,
    portfolio_value: 10000, risk_per_trade_percent: 1, aggressiveness_mode: 'balanced' },
};

describe('Live account automation controls', () => {
  let service: jasmine.SpyObj<MarketAnalyzerService>;

  beforeEach(() => {
    service = jasmine.createSpyObj('MarketAnalyzerService', ['getPracticeAccount', 'getAutomationPlans', 'getAutomationActivity',
      'createAutomationPlan', 'changeAutomationPlan', 'reconcileAutomationAttempt']);
    service.getPracticeAccount.and.returnValue(of({ connected: true, environment: 'live', allocation_eligible: true, execution_enabled: false,
      storage_ready: true, account_id: 'live-account', currency: 'SGD', balance: 10000, equity: 10000 }));
    service.getAutomationPlans.and.returnValue(of({ plans: [plan] }));
    service.getAutomationActivity.and.returnValue(of({ decisions: [] }));
    service.createAutomationPlan.and.returnValue(of(plan));
    service.changeAutomationPlan.and.returnValue(of({ ...plan, state: 'ARMED' }));
    TestBed.configureTestingModule({ imports: [PracticeAutomationComponent], providers: [provideZonelessChangeDetection(),
      { provide: MarketAnalyzerService, useValue: service },
      { provide: MarketDataStore, useValue: { init: jasmine.createSpy('init'), instruments: signal([{ symbol: 'EURUSD', name: 'Euro' }]) } },
    ] });
  });

  it('loads read-only state without creating or arming a plan', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('10,000.00');
    expect(service.createAutomationPlan).not.toHaveBeenCalled();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('disables arming while the server execution switch is off', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const checkbox = fixture.nativeElement.querySelector('.plan-card input[type="checkbox"]') as HTMLInputElement;
    checkbox.click();
    fixture.detectChanges();
    const button = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find(item => item.textContent?.includes('Arm live-money plan'));
    expect(button?.disabled).toBeTrue();
  });

  it('requires explicit plan confirmation before sending an arm request', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    fixture.componentInstance.change(plan, 'arm');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('saving a draft does not arm it', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    fixture.componentInstance.draft = { ...plan };
    fixture.componentInstance.create();
    expect(service.createAutomationPlan).toHaveBeenCalled();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('shows status errors and disables unverified account controls', () => {
    service.getPracticeAccount.and.returnValue(throwError(() => ({ error: { detail: 'Practice account owner is not configured' } })));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Practice account owner is not configured');
    expect(fixture.componentInstance.account()).toBeNull();
  });

  it('shows the signed-in subject without requesting protected plans when owner access is denied', () => {
    service.getPracticeAccount.and.returnValue(of({ connected: false, environment: 'live', execution_enabled: false,
      owner_authorized: false, authenticated_user_id: 'signed-in-subject', error: 'Owner setup required' }));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('signed-in-subject');
    expect(fixture.nativeElement.textContent).toContain('AUTOMATION_OWNER_ID');
    expect(service.getAutomationPlans).not.toHaveBeenCalled();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('requires real-money acknowledgement and the exact account ID even after server activation', () => {
    service.getPracticeAccount.and.returnValue(of({ connected: true, environment: 'live', allocation_eligible: true,
      execution_enabled: true, storage_ready: true, account_id: 'live-account', currency: 'SGD' }));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.confirmed.add(plan.plan_id);
    expect(component.canArm(plan)).toBeFalsy();
    component.accountConfirmations[plan.plan_id] = 'wrong-account';
    expect(component.canArm(plan)).toBeFalsy();
    component.accountConfirmations[plan.plan_id] = 'live-account';
    expect(component.canArm(plan)).toBeTrue();
    component.change(plan, 'arm');
    expect(service.changeAutomationPlan).toHaveBeenCalledWith(plan.plan_id, 'arm', { environment: 'live', account_id: 'live-account' });
  });

  it('never arms a legacy practice plan on the live account', () => {
    service.getPracticeAccount.and.returnValue(of({ connected: true, environment: 'live', allocation_eligible: true,
      execution_enabled: true, storage_ready: true, account_id: 'live-account', currency: 'SGD' }));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.confirmed.add(plan.plan_id);
    component.accountConfirmations[plan.plan_id] = 'live-account';
    component.change({ ...plan, environment: undefined }, 'arm');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('uses the broker outcome instead of a stale plan status', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    const component = fixture.componentInstance;
    component.activity.set([{ symbol: 'EURUSD', status: 'CLOSED', request_id: 'attempt', approved: true, order_placed: true,
      evaluated_at: '2026-12-25T12:00:00Z', equity: 10000, account_state_source: 'live', gateway_reasons: [], advisory_gate_reasons: [] }]);
    expect(component.liveStatus({ ...plan, request_id: 'attempt', run_status: 'OPEN' })).toBe('CLOSED');
  });
});
