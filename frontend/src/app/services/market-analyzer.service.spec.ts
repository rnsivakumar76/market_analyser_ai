import { provideZonelessChangeDetection } from '@angular/core';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { MarketAnalyzerService, AutomationPlanInput } from './market-analyzer.service';

describe('Account-bound automation requests', () => {
  let service: MarketAnalyzerService;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting()] });
    service = TestBed.inject(MarketAnalyzerService);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  for (const environment of ['practice', 'live'] as const) {
    it(`scopes all ${environment} account reads to the selected environment`, () => {
      service.getPracticeAccount(environment).subscribe();
      service.getAutomationPlans(environment).subscribe();
      service.getAutomationActivity(environment).subscribe();
      service.getManagedActions(environment).subscribe();
      for (const suffix of ['account', 'plans', 'activity', 'management/actions']) {
        const request = http.expectOne(`/api/automation/${suffix}?environment=${environment}`);
        expect(request.request.method).toBe('GET');
        request.flush({});
      }
    });

    it(`binds ${environment} arming and reconciliation to their original environment`, () => {
      service.changeAutomationPlan('plan', 'arm', { environment, account_id: 'account', confirm_management: true }).subscribe();
      const arm = http.expectOne(`/api/automation/plans/plan/arm?environment=${environment}`);
      expect(arm.request.body).toEqual({ confirm_live: environment === 'live', confirm_practice: environment === 'practice',
        account_id: 'account', confirm_management: true });
      arm.flush({});
      service.reconcileAutomationAttempt('attempt', environment).subscribe();
      http.expectOne(`/api/automation/activity/attempt/reconcile?environment=${environment}`).flush({});
      service.reconcileManagedAction('action', environment).subscribe();
      http.expectOne(`/api/automation/management/actions/action/reconcile?environment=${environment}`).flush({});
    });

    it(`binds ${environment} close and pause operations without changing the account`, () => {
      service.closeManagedTrade('attempt', 'action', 'account', environment === 'live').subscribe();
      const close = http.expectOne(`/api/automation/activity/attempt/close?environment=${environment}`);
      expect(close.request.body).toEqual({ action_id: 'action', account_id: 'account', confirm: true, confirm_live: environment === 'live' });
      close.flush({});
      service.changeAutomationPlan('plan', 'pause', { environment, account_id: 'account' }).subscribe();
      const pause = http.expectOne(`/api/automation/plans/plan/pause?environment=${environment}`);
      expect(pause.request.body.confirm_live).toBeFalse();
      expect(pause.request.body.confirm_practice).toBeFalse();
      pause.flush({});
    });

    it(`uses the selected ${environment} account for diagnostics as well as automation`, () => {
      service.evaluateExecution('SPX', 'short_term', environment).subscribe();
      const evaluation = http.expectOne(`/api/execution/evaluate?environment=${environment}`);
      expect(evaluation.request.body).toEqual({ symbol: 'SPX', mode: 'short_term' });
      evaluation.flush({});
      service.getExecutionDecisions('SPX', environment).subscribe();
      const history = http.expectOne(request => request.url === '/api/execution/decisions');
      expect(history.request.params.get('environment')).toBe(environment);
      expect(history.request.params.get('symbol')).toBe('SPX');
      history.flush({ decisions: [] });
    });

    it(`binds ${environment} draft creation to the same query and payload`, () => {
      const plan: AutomationPlanInput = { environment, allocation_currency: 'SGD', name: 'Draft', symbol: 'SPX', mode: 'short_term',
        direction: 'either', allocation: 1000, risk_pct: 0.25, minimum_quality: 60, timezone: 'UTC', weekdays: [1],
        start_time: '08:00', end_time: '17:00', expires_hours: 24 };
      service.createAutomationPlan(plan).subscribe();
      const request = http.expectOne(`/api/automation/plans?environment=${environment}`);
      expect(request.request.body).toEqual(plan);
      request.flush({});
    });
  }
});
