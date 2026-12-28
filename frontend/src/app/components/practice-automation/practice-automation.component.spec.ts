import { provideZonelessChangeDetection, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, convertToParamMap } from '@angular/router';
import { of, Subject, throwError } from 'rxjs';
import { PracticeAutomationComponent } from './practice-automation.component';
import { MarketAnalyzerService, AutomationPlan, AutomationReadiness, ExecutionDecision } from '../../services/market-analyzer.service';
import { MarketDataStore } from '../../services/market-data.store';
import { ExecutionPageComponent } from '../../pages/execution/execution.component';
import { ResearchDraftStore, replayParameters } from '../../services/research.service';

const plan: AutomationPlan = {
  environment: 'live', allocation_currency: 'SGD', name: 'Euro plan', symbol: 'EURUSD', mode: 'long_term', direction: 'either', allocation: 1000, risk_pct: 0.25,
  minimum_quality: 60, timezone: 'UTC', weekdays: [0, 1, 2, 3, 4], start_time: '08:00', end_time: '17:00', expires_hours: 24,
  version: 1, plan_id: 'testplan', account_id: 'live-account', currency: 'SGD', state: 'DRAFT', run_status: 'NOT_ARMED',
  level_policy_version: 'saved-atr-v2', reason: 'Draft only', updated_at: '2026-12-25T12:00:00Z',
  strategy_settings: { conviction_threshold: 70, adx_threshold: 25, atr_multiplier_tp: 3, atr_multiplier_sl: 1.5,
    portfolio_value: 10000, risk_per_trade_percent: 1, aggressiveness_mode: 'balanced' },
};

const readiness: AutomationReadiness = {
  diagnostic_id: 'a'.repeat(32), checked_at: '2026-12-27T01:00:00Z', broker: 'oanda', environment: 'live',
  plan_id: plan.plan_id, plan_version: 1, prerequisites_passed: true, read_only: true,
  activation_authorized: false, order_submitted: false,
  checks: [{ stage: 'quote_identity', label: 'Exact quote instrument', status: 'passed', duration_ms: 4, message: 'Passed at the time of this check.' }],
};

describe('Live account automation controls', () => {
  let service: jasmine.SpyObj<MarketAnalyzerService>;

  beforeEach(() => {
    service = jasmine.createSpyObj('MarketAnalyzerService', ['getPracticeAccount', 'getAutomationPlans', 'getAutomationActivity',
      'getAutomationEvaluations', 'checkAutomationReadiness', 'createAutomationPlan', 'deleteUnusedAutomationPlan', 'changeAutomationPlan', 'reconcileAutomationAttempt', 'getManagedActions', 'closeManagedTrade', 'reconcileManagedAction', 'getExecutionDecisions', 'evaluateExecution']);
    service.getExecutionDecisions.and.returnValue(of({ decisions: [] }));
    service.getManagedActions.and.returnValue(of({ actions: [] }));
    service.getPracticeAccount.and.returnValue(of({ connected: true, level_policy_version: plan.level_policy_version!, environment: 'live', allocation_eligible: true, execution_enabled: false,
      storage_ready: true, account_id: 'live-account', currency: 'SGD', balance: 10000, equity: 10000 }));
    service.getAutomationPlans.and.returnValue(of({ plans: [plan] }));
    service.getAutomationActivity.and.returnValue(of({ decisions: [] }));
    service.createAutomationPlan.and.returnValue(of(plan));
    service.changeAutomationPlan.and.returnValue(of({ ...plan, state: 'ARMED' }));
    TestBed.configureTestingModule({ imports: [PracticeAutomationComponent, ExecutionPageComponent], providers: [provideZonelessChangeDetection(),
      { provide: MarketAnalyzerService, useValue: service },
      { provide: MarketDataStore, useValue: { init: jasmine.createSpy('init'), instruments: signal([{ symbol: 'EURUSD', name: 'Euro' }]) } },
    ] });
  });

  it('loads worker evidence only on request without trading mutations and clears stale records on failure', () => {
    service.getAutomationEvaluations.and.returnValue(of({evaluations:[],limit:50,complete_history:false}));
    const fixture=TestBed.createComponent(PracticeAutomationComponent);fixture.detectChanges();const component=fixture.componentInstance;
    expect(service.getAutomationEvaluations).not.toHaveBeenCalled();
    component.loadEvaluations(plan);fixture.detectChanges();
    expect(service.getAutomationEvaluations).toHaveBeenCalledWith(plan);
    expect(fixture.nativeElement.textContent).toContain('No recorded worker checks in this workspace');
    service.getAutomationEvaluations.and.returnValue(throwError(()=>new Error('failed')));
    component.loadEvaluations(plan);fixture.detectChanges();
    expect(component.evaluations()[plan.plan_id]).toBeUndefined();
    expect(component.evaluationErrors()[plan.plan_id]).toContain('unavailable');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('explains missing execution evidence without claiming no setup or no order', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent); fixture.detectChanges();
    const panel = fixture.nativeElement.querySelector('[aria-label="Why no trade?"]') as HTMLElement;
    expect(panel.textContent).toContain('No recorded check');
    expect(panel.textContent).toContain('No linked execution record');
    expect(panel.textContent).toContain('Scheduler heartbeat');
    panel.querySelector('button')!.click(); fixture.detectChanges();
    expect(fixture.componentInstance.workspaceSection()).toBe('activity');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('shows linked execution blockers without interpreting an uncertain submission as no trade', () => {
    service.getAutomationPlans.and.returnValue(of({plans: [{...plan, request_id: 'attempt-1', last_checked_at: '2026-12-27T00:00:00Z'}]}));
    service.getAutomationActivity.and.returnValue(of({decisions: [{symbol: 'EURUSD', request_id: 'attempt-1',
      evaluated_at: '2026-12-27T00:00:00Z', approved: false, order_placed: false, status: 'NEEDS_REVIEW',
      gateway_reasons: ['Quote is stale'], execution_blocked: 'Outcome unknown'}]}));
    const fixture = TestBed.createComponent(PracticeAutomationComponent); fixture.detectChanges();
    const text = fixture.nativeElement.querySelector('[aria-label="Why no trade?"]').textContent;
    expect(text).toContain('Quote is stale');
    expect(text).toContain('Outcome unknown');
    expect(text).toContain('does not exclude an unresolved submission');
    expect(text).toContain('a fill is not established');
  });

  it('imports a matching research source only into an unsaved same-account form', () => {
    const handoff=TestBed.inject(ResearchDraftStore);
    handoff.draft.set({plan,parameters:replayParameters(plan.strategy_settings!)});
    const fixture=TestBed.createComponent(PracticeAutomationComponent);fixture.detectChanges();
    expect(fixture.componentInstance.workspaceSection()).toBe('draft');
    expect(fixture.componentInstance.draft.name).toBe(`${plan.name} research`);
    expect(fixture.componentInstance.draft.allocation).toBe(plan.allocation);
    expect(fixture.componentInstance.confirmed.size).toBe(0);
    expect(handoff.draft()).toBeNull();
    expect(service.createAutomationPlan).not.toHaveBeenCalled();expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('rejects a stale research-source version without importing or mutating a plan', () => {
    TestBed.inject(ResearchDraftStore).draft.set({plan:{...plan,version:99},parameters:replayParameters(plan.strategy_settings!)});
    const fixture=TestBed.createComponent(PracticeAutomationComponent);fixture.detectChanges();
    expect(fixture.componentInstance.workspaceSection()).toBe('plans');
    expect(fixture.componentInstance.operationError()).toContain('Research source changed');
    expect(service.createAutomationPlan).not.toHaveBeenCalled();expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('opens Plans first and switches sections without account requests or trading actions', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent); fixture.detectChanges();
    const component = fixture.componentInstance;
    expect(component.workspaceSection()).toBe('plans');
    const accountCalls = service.getPracticeAccount.calls.count();
    const input = fixture.nativeElement.querySelector('input[name="name"]') as HTMLInputElement;
    input.value = 'Unsaved work'; input.dispatchEvent(new Event('input')); fixture.detectChanges();
    const buttons = fixture.nativeElement.querySelectorAll('.workspace-nav button') as NodeListOf<HTMLButtonElement>;
    for (let index = 0; index < buttons.length; index++) { buttons[index].click(); fixture.detectChanges(); }
    expect(component.workspaceSection()).toBe('account');
    expect(fixture.nativeElement.querySelector('[aria-label="Account and risk"]').hidden).toBeFalse();
    expect(fixture.nativeElement.querySelector('[aria-label="New draft plan"]').hidden).toBeTrue();
    buttons[1].click(); fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('input[name="name"]')).toBe(input);
    expect(input.value).toBe('Unsaved work');
    expect(service.getPracticeAccount.calls.count()).toBe(accountCalls);
    expect(service.createAutomationPlan).not.toHaveBeenCalled(); expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('keeps uncertain broker outcomes visible outside the selected section', () => {
    service.getAutomationActivity.and.returnValue(of({decisions:[{symbol:'EURUSD',evaluated_at:'2026-12-27T00:00:00Z',approved:false,order_placed:false,status:'NEEDS_REVIEW',request_id:'uncertain'}]}));
    const fixture = TestBed.createComponent(PracticeAutomationComponent); fixture.detectChanges();
    expect(fixture.componentInstance.attentionCount()).toBe(1);
    expect(fixture.nativeElement.querySelector('[aria-label="Positions and Activity"]').hidden).toBeTrue();
    const review = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>).find(button => button.textContent?.trim() === 'Review Activity')!;
    expect(review.closest('[hidden]')).toBeNull(); review.click(); fixture.detectChanges();
    expect(fixture.componentInstance.workspaceSection()).toBe('activity');
    expect(service.reconcileAutomationAttempt).not.toHaveBeenCalled(); expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  for (const width of [375,1280]) {
    it(`keeps the section navigation inside a ${width}px workspace`, () => {
      const fixture = TestBed.createComponent(PracticeAutomationComponent); fixture.detectChanges();
      const host = fixture.nativeElement as HTMLElement; host.style.display='block'; host.style.width=`${width}px`;
      expect(host.scrollWidth).toBeLessThanOrEqual(width + 1);
      expect(fixture.nativeElement.querySelector('button.primary')).not.toBeNull();
    });
  }

  for (const broker of ['oanda', 'capital']) {
    it(`opens the ${broker} practice workspace from overview navigation without enabling plans`, () => {
      TestBed.configureTestingModule({ providers:[{provide:ActivatedRoute,useValue:{snapshot:{queryParamMap:convertToParamMap({broker,environment:'practice'})}}}] });
      const fixture = TestBed.createComponent(ExecutionPageComponent); fixture.componentInstance.ngOnInit();
      expect(fixture.componentInstance.broker).toBe(broker);
      expect(fixture.componentInstance.environment).toBe('practice');
      expect(service.changeAutomationPlan).not.toHaveBeenCalled(); expect(service.createAutomationPlan).not.toHaveBeenCalled();
    });
  }

  it('loads read-only state without creating or arming a plan', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('10,000.00');
    expect(service.createAutomationPlan).not.toHaveBeenCalled();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('checks readiness only on request, without granting authorization or changing a plan', () => {
    service.checkAutomationReadiness.and.returnValue(of(readiness));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    expect(service.checkAutomationReadiness).not.toHaveBeenCalled();
    const button = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find(item => item.textContent?.includes('Check trading readiness'))!;
    expect(button.disabled).toBeFalse();
    button.click(); fixture.detectChanges();
    expect(service.checkAutomationReadiness).toHaveBeenCalledOnceWith(plan.plan_id, 'live');
    expect(fixture.nativeElement.textContent).toContain(readiness.diagnostic_id);
    expect(fixture.nativeElement.textContent).toContain('Historical result only');
    expect(fixture.componentInstance.confirmed.has(plan.plan_id)).toBeFalse();
    expect(fixture.componentInstance.account()?.execution_enabled).toBeFalse();
    expect(fixture.componentInstance.plans()[0].state).toBe('DRAFT');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
    expect(service.createAutomationPlan).not.toHaveBeenCalled();
  });

  it('shows failed readiness stages without erasing a previous plan rejection', () => {
    service.checkAutomationReadiness.and.returnValue(of({ ...readiness, prerequisites_passed: false,
      checks: [{ stage: 'quote_format', label: 'Quote response structure', status: 'failed', duration_ms: 8,
        error_code: 'QUOTE_FORMAT_FAILED', message: 'Expected one supported market row.' }] }));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    fixture.componentInstance.planErrors.set({ [plan.plan_id]: 'Previous server rejection' });
    fixture.componentInstance.checkReadiness(plan); fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('QUOTE_FORMAT_FAILED');
    expect(fixture.nativeElement.textContent).toContain('Previous server rejection');
    expect(fixture.nativeElement.textContent).toContain('Readiness check found blockers');
  });

  it('keeps readiness single-flight and prevents plan changes while it runs', () => {
    const pending = new Subject<AutomationReadiness>();
    service.checkAutomationReadiness.and.returnValue(pending);
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.checkReadiness(plan); component.checkReadiness(plan);
    component.change(plan, 'archive'); component.switchEnvironment('practice'); component.load();
    expect(service.checkAutomationReadiness).toHaveBeenCalledTimes(1);
    expect(service.getPracticeAccount).toHaveBeenCalledTimes(1);
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
    expect(component.environment).toBe('live');
    pending.next(readiness); pending.complete();
    expect(component.checkingReadiness()).toBeNull();
    expect(component.busy()).toBeFalse();
  });

  it('bounds a stalled readiness request without marking a mutation outcome unknown', () => {
    jasmine.clock().install();
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    try {
      service.checkAutomationReadiness.and.returnValue(new Subject<AutomationReadiness>());
      fixture.detectChanges();
      const component = fixture.componentInstance;
      component.checkReadiness(plan);
      jasmine.clock().tick(25001);
      expect(component.checkingReadiness()).toBeNull();
      expect(component.readinessErrors()[plan.plan_id]).toContain('timed out');
      expect(component.uncertainOperation()).toBe('');
      expect(service.changeAutomationPlan).not.toHaveBeenCalled();
      expect(service.checkAutomationReadiness).toHaveBeenCalledTimes(1);
    } finally { fixture.destroy(); jasmine.clock().uninstall(); }
  });

  it('does not treat readiness as reconciliation of an uncertain mutation', () => {
    service.checkAutomationReadiness.and.returnValue(of(readiness));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.uncertainOperation.set('Previous mutation outcome unknown'); component.reviewReady.set(false);
    component.checkReadiness(plan);
    expect(component.uncertainOperation()).toBe('Previous mutation outcome unknown');
    expect(component.reviewReady()).toBeFalse();
    expect(component.canArm(plan)).toBeFalse();
  });

  it('rejects a late readiness report for a changed plan version', () => {
    const pending = new Subject<AutomationReadiness>();
    service.checkAutomationReadiness.and.returnValue(pending);
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.checkReadiness(plan);
    const updated = { ...plan, version: 2 };
    component.plans.set([updated]); pending.next(readiness); pending.complete();
    expect(component.readinessFor(updated)).toBeUndefined();
    expect(component.readinessErrors()[plan.plan_id]).toContain('plan version');
    expect(component.readinessErrors()[plan.plan_id]).toContain(readiness.diagnostic_id);
  });

  it('displays a diagnostic reference for readiness failures without clearing other errors', () => {
    service.checkAutomationReadiness.and.returnValue(throwError(() => ({ status: 500,
      error: { diagnostic_id: readiness.diagnostic_id, error_code: 'QUOTE_LOOKUP_FAILED' } })));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    fixture.componentInstance.operationError.set('Previous rejection');
    fixture.componentInstance.checkReadiness(plan);
    expect(fixture.componentInstance.readinessErrors()[plan.plan_id]).toContain(readiness.diagnostic_id);
    expect(fixture.componentInstance.readinessErrors()[plan.plan_id]).toContain('QUOTE_LOOKUP_FAILED');
    expect(fixture.componentInstance.operationError()).toBe('Previous rejection');
    expect(fixture.componentInstance.uncertainOperation()).toBe('');
  });

  it('copies only concise safe diagnostics, not account identifiers or full broker state', async () => {
    const write = spyOn(navigator.clipboard, 'writeText').and.resolveTo();
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    await fixture.componentInstance.copyReadiness({ ...readiness, prerequisites_passed: false,
      checks: [...readiness.checks, { stage: 'quote_format', label: 'Quote structure', status: 'failed', duration_ms: 1,
        error_code: 'QUOTE_FORMAT_FAILED', message: 'Unsupported quote response structure.' }] });
    const text = write.calls.mostRecent().args[0];
    const summary = JSON.parse(text);
    expect(summary.diagnostic_id).toBe(readiness.diagnostic_id);
    expect(summary.failed_checks.length).toBe(1);
    expect(summary.failed_checks[0].error_code).toBe('QUOTE_FORMAT_FAILED');
    expect(summary.activation_authorized).toBeFalse();
    expect(text).not.toContain(plan.account_id);
    expect(text).not.toContain('quote_identity');
    expect(fixture.componentInstance.copyFeedback()?.message).toContain('Copied');
  });

  it('provides a manual-copy fallback when clipboard access is denied', async () => {
    spyOn(navigator.clipboard, 'writeText').and.rejectWith(new Error('Permission denied'));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    await fixture.componentInstance.copyReadiness(readiness);
    expect(fixture.componentInstance.copyFeedback()?.message).toContain('Select and copy');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('disables arming while the server execution switch is off', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const checkbox = fixture.nativeElement.querySelector('.plan-card input[type="checkbox"]') as HTMLInputElement;
    checkbox.click();
    fixture.detectChanges();
    const button = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>)
      .find(item => item.textContent?.includes('Authorize live automated trading'));
    expect(button?.disabled).toBeTrue();
  });

  it('requires explicit plan confirmation before sending an arm request', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    fixture.componentInstance.change(plan, 'arm');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('explains exact account punctuation and separate management/campaign server blockers', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    const managed = { ...plan, management: { enabled: true, break_even: true, trailing: true, partial_exits: true, pyramiding: true } };
    component.account.set({ connected: true, level_policy_version: plan.level_policy_version!, environment: 'live', allocation_eligible: true, execution_enabled: true,
      storage_ready: true, account_id: plan.account_id, currency: 'SGD', management_enabled: false, campaign_enabled: false });
    component.plans.set([managed]);
    component.confirmed.add(plan.plan_id); component.managementConfirmed.add(plan.plan_id);
    component.accountConfirmations[plan.plan_id] = 'liveaccount';
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    expect(text).toContain('including every hyphen');
    expect(text).toContain('LIVE_POSITION_MANAGEMENT_ENABLED');
    expect(text).toContain('LIVE_PYRAMIDING_ENABLED');
    expect(component.canArm(managed)).toBeFalse();
    component.accountConfirmations[plan.plan_id] = plan.account_id;
    expect(component.armingBlockers(managed).some(reason => reason.includes('hyphen'))).toBeFalse();
    expect(component.canArm(managed)).toBeFalse();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('recreates an archived plan into an unsaved form without restoring old authorization or level rules', () => {
    const archived = { ...plan, state: 'ARCHIVED', level_policy_version: null };
    service.getAutomationPlans.and.returnValue(of({ plans: [archived] }));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.confirmed.add(plan.plan_id); component.managementConfirmed.add(plan.plan_id);
    component.accountConfirmations[plan.plan_id] = plan.account_id;
    const button = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>).find(item => item.textContent?.includes('Recreate as new draft'))!;
    button.click();
    fixture.detectChanges();
    expect(component.draft.name).toBe(plan.name);
    expect(component.draft.weekdays).toEqual(plan.weekdays);
    expect(component.draft.weekdays).not.toBe(plan.weekdays);
    expect('plan_id' in component.draft).toBeFalse();
    expect('level_policy_version' in component.draft).toBeFalse();
    expect('live_authorized' in component.draft).toBeFalse();
    expect(component.confirmed.size).toBe(0);
    expect(component.managementConfirmed.size).toBe(0);
    expect(component.accountConfirmations).toEqual({});
    expect(component.plans()[0].state).toBe('ARCHIVED');
    expect(component.canArm(archived)).toBeFalse();
    expect(service.createAutomationPlan).not.toHaveBeenCalled();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
    expect(fixture.nativeElement.textContent).toContain('into this form only');
  });

  it('never recreates or removes a plan from another account or environment', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    const foreign = { ...plan, state: 'ARCHIVED', account_id: 'other' };
    component.recreateDraft(foreign); component.beginDelete(foreign);
    expect(component.draftSource()).toBe('');
    expect(component.deleteCandidate()).toBeNull();
    expect(service.createAutomationPlan).not.toHaveBeenCalled();
    expect(service.deleteUnusedAutomationPlan).not.toHaveBeenCalled();
  });

  it('requires an explicit name confirmation before soft-removing an unused plan', () => {
    service.deleteUnusedAutomationPlan.and.returnValue(of({ ...plan, state: 'DELETED' }));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.deletePlan(plan);
    expect(service.deleteUnusedAutomationPlan).not.toHaveBeenCalled();
    component.beginDelete(plan);
    component.deleteConfirmations[plan.plan_id] = 'wrong';
    component.deletePlan(plan);
    expect(service.deleteUnusedAutomationPlan).not.toHaveBeenCalled();
    component.deleteConfirmations[plan.plan_id] = plan.name;
    component.deletePlan(plan);
    expect(service.deleteUnusedAutomationPlan).toHaveBeenCalledOnceWith(plan, plan.name);
    expect(component.deleteCandidate()).toBeNull();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
    expect(service.closeManagedTrade).not.toHaveBeenCalled();
  });

  it('requires reconfirmation if a refreshed plan version changes during removal confirmation', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.beginDelete(plan);
    component.deleteConfirmations[plan.plan_id] = plan.name;
    component.deletePlan({ ...plan, version: 2 });
    expect(service.deleteUnusedAutomationPlan).not.toHaveBeenCalled();
  });

  it('blocks removal for active plans or any known execution history and can hide archived rows locally', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    expect(component.canDelete({ ...plan, state: 'ARMED' })).toBeFalse();
    expect(component.canDelete({ ...plan, state: 'ARCHIVED', request_id: 'attempt' })).toBeFalse();
    component.activity.set([{ symbol: plan.symbol, plan_id: plan.plan_id, evaluated_at: '', approved: false, order_placed: false }]);
    expect(component.canDelete({ ...plan, state: 'ARCHIVED' })).toBeFalse();
    component.plans.set([plan, { ...plan, plan_id: 'archived', state: 'ARCHIVED' }]);
    component.showArchived.set(false);
    expect(component.visiblePlans()).toEqual([plan]);
    expect(service.deleteUnusedAutomationPlan).not.toHaveBeenCalled();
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

  for (const stalled of ['account', 'plans', 'activity'] as const) {
    it(`releases a stalled ${stalled} refresh without allowing unverified arming and can recover`, () => {
      jasmine.clock().install();
      const fixture = TestBed.createComponent(PracticeAutomationComponent);
      try {
        fixture.detectChanges();
        const component = fixture.componentInstance;
        const pending = new Subject<any>();
        const request = stalled === 'account' ? service.getPracticeAccount : stalled === 'plans' ? service.getAutomationPlans : service.getAutomationActivity;
        request.and.returnValue(pending);
        component.load();
        expect(component.loading()).toBeTrue();
        component.change(plan, 'arm');
        expect(service.changeAutomationPlan).not.toHaveBeenCalled();
        jasmine.clock().tick(25001);
        expect(component.loading()).toBeFalse();
        expect(component.account()).toBeNull();
        expect(component.error()).toContain('timed out');
        expect(component.error()).toContain(`/automation/${stalled}`);
        expect(component.canArm(plan)).toBeFalse();
        expect(pending.observed).toBeFalse();
        service.getPracticeAccount.and.returnValue(of({ connected: true, level_policy_version: plan.level_policy_version!, environment: 'live', allocation_eligible: true,
          execution_enabled: true, storage_ready: true, account_id: plan.account_id, currency: plan.currency }));
        service.getAutomationPlans.and.returnValue(of({ plans: [plan] }));
        service.getAutomationActivity.and.returnValue(of({ decisions: [] }));
        component.load();
        component.confirmed.add(plan.plan_id);
        component.accountConfirmations[plan.plan_id] = plan.account_id;
        expect(component.loading()).toBeFalse();
        expect(component.error()).toBe('');
        expect(component.canArm(plan)).toBeTrue();
        expect(service.changeAutomationPlan).not.toHaveBeenCalled();
      } finally {
        fixture.destroy();
        jasmine.clock().uninstall();
      }
    });
  }

  it('retains the actual Arm rejection next to the plan across successful and pending refreshes', () => {
    service.getPracticeAccount.and.returnValue(of({ connected: true, level_policy_version: plan.level_policy_version!, environment: 'live', allocation_eligible: true,
      execution_enabled: true, storage_ready: true, account_id: plan.account_id, currency: plan.currency }));
    service.changeAutomationPlan.and.returnValue(throwError(() => ({ status: 422, error: { detail: 'Broker price is stale' } })));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.confirmed.add(plan.plan_id);
    component.accountConfirmations[plan.plan_id] = plan.account_id;
    component.change(plan, 'arm');
    component.load();
    fixture.detectChanges();
    expect(component.error()).toContain('Broker price is stale');
    expect(fixture.nativeElement.querySelector('.plan-card').textContent).toContain('Broker price is stale');
    const pending = new Subject<any>();
    service.getAutomationActivity.and.returnValue(pending);
    component.load();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.plan-card').textContent).toContain('Broker price is stale');
    expect(component.armingBlockers(plan).join(' ')).toContain('/automation/activity');
    expect(component.armingBlockers(plan).join(' ')).not.toContain('Wait for the current operation or account refresh to finish.');
    expect(component.canArm(plan)).toBeFalse();
  });

  it('does not hide a disconnected account reason behind downstream status requests', () => {
    service.getPracticeAccount.and.returnValue(of({ connected: false, environment: 'live', execution_enabled: false, error: 'Broker account verification failed' }));
    service.getAutomationActivity.and.returnValue(new Subject<any>());
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Broker account verification failed');
    expect(fixture.componentInstance.loading()).toBeFalse();
    expect(service.getAutomationPlans).not.toHaveBeenCalled();
    expect(service.getAutomationActivity).not.toHaveBeenCalled();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('waits a full polling interval after a slow refresh completes', () => {
    jasmine.clock().install();
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    try {
      const pending = new Subject<any>();
      service.getAutomationActivity.and.returnValue(pending);
      fixture.detectChanges();
      jasmine.clock().tick(20000);
      pending.next({ decisions: [] }); pending.complete();
      service.getAutomationActivity.and.returnValue(of({ decisions: [] }));
      jasmine.clock().tick(10001);
      expect(service.getPracticeAccount).toHaveBeenCalledTimes(1);
      jasmine.clock().tick(20000);
      expect(service.getPracticeAccount).toHaveBeenCalledTimes(2);
    } finally { fixture.destroy(); jasmine.clock().uninstall(); }
  });

  it('does not let a failed management read release an in-flight Arm request', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.account.update(value => ({ ...value!, execution_enabled: true }));
    component.confirmed.add(plan.plan_id); component.accountConfirmations[plan.plan_id] = plan.account_id;
    const actions = new Subject<any>();
    service.getManagedActions.and.returnValue(actions);
    component.loadActions();
    service.changeAutomationPlan.and.returnValue(new Subject<any>());
    component.change(plan, 'arm');
    actions.error({ status: 503 });
    expect(component.busy()).toBeTrue();
    expect(component.canArm(plan)).toBeFalse();
  });

  it('cancels pending status requests when leaving the page', () => {
    const pending = new Subject<any>();
    service.getPracticeAccount.and.returnValue(pending);
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    fixture.destroy();
    expect(pending.observed).toBeFalse();
  });

  it('bounds a stalled Arm request and requires fresh status, review and new authorization rather than retrying', () => {
    jasmine.clock().install();
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    try {
      service.getPracticeAccount.and.returnValue(of({ connected: true, level_policy_version: plan.level_policy_version!, environment: 'live', allocation_eligible: true,
        execution_enabled: true, storage_ready: true, account_id: plan.account_id, currency: plan.currency }));
      fixture.detectChanges();
      const component = fixture.componentInstance;
      component.confirmed.add(plan.plan_id); component.accountConfirmations[plan.plan_id] = plan.account_id;
      const pending = new Subject<AutomationPlan>();
      service.changeAutomationPlan.and.returnValue(pending);
      component.change(plan, 'arm');
      expect(component.busy()).toBeTrue();
      expect(component.armingBlockers(plan).join(' ')).toContain('Enabling automated trading for plan Euro plan');
      jasmine.clock().tick(35001);
      expect(component.busy()).toBeFalse();
      expect(pending.observed).toBeFalse();
      expect(component.error()).toContain('Outcome unknown');
      expect(component.planErrors()[plan.plan_id]).toContain('timed out');
      expect(component.account()).toBeNull();
      component.acknowledgeStatusReview();
      expect(component.uncertainOperation()).not.toBe('');
      component.change(plan, 'arm');
      expect(service.changeAutomationPlan).toHaveBeenCalledTimes(1);
      component.load();
      expect(component.reviewReady()).toBeTrue();
      expect(component.canArm(plan)).toBeFalse();
      component.acknowledgeStatusReview();
      expect(component.uncertainOperation()).toBe('');
      expect(component.canArm(plan)).toBeFalse();
      component.confirmed.add(plan.plan_id); component.accountConfirmations[plan.plan_id] = plan.account_id;
      expect(component.canArm(plan)).toBeTrue();
      expect(service.changeAutomationPlan).toHaveBeenCalledTimes(1);
      pending.next({ ...plan, state: 'ARMED' });
      expect(component.plans()[0].state).toBe('DRAFT');
    } finally { fixture.destroy(); jasmine.clock().uninstall(); }
  });

  for (const status of [0, 408, 502]) {
    it(`does not interpret HTTP ${status} as a safe-to-retry Arm rejection`, () => {
      const fixture = TestBed.createComponent(PracticeAutomationComponent);
      fixture.detectChanges();
      const component = fixture.componentInstance;
      component.account.update(value => ({ ...value!, execution_enabled: true }));
      component.confirmed.add(plan.plan_id); component.accountConfirmations[plan.plan_id] = plan.account_id;
      service.changeAutomationPlan.and.returnValue(throwError(() => ({ status, error: { detail: 'Private upstream error' } })));
      component.change(plan, 'arm');
      expect(component.busy()).toBeFalse();
      expect(component.uncertainOperation()).not.toBe('');
      expect(component.canArm(plan)).toBeFalse();
      expect(component.confirmed.size).toBe(0);
      component.change(plan, 'arm');
      expect(service.changeAutomationPlan).toHaveBeenCalledTimes(1);
      if (status >= 500) expect(component.error()).not.toContain('Private upstream error');
    });
  }

  it('shows the accepted Arm response immediately even if the following Activity refresh stalls', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.account.update(value => ({ ...value!, execution_enabled: true }));
    component.confirmed.add(plan.plan_id); component.accountConfirmations[plan.plan_id] = plan.account_id;
    service.getAutomationActivity.and.returnValue(new Subject<any>());
    component.change(plan, 'arm');
    fixture.detectChanges();
    expect(component.plans()[0].state).toBe('ARMED');
    expect(fixture.nativeElement.querySelector('.plan-card').textContent).not.toContain('Cannot enable this plan yet:');
    expect(component.busy()).toBeFalse();
    expect(component.loading()).toBeTrue();
  });

  it('clears authorizations when a refreshed plan changes version', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.confirmed.add(plan.plan_id); component.managementConfirmed.add(plan.plan_id);
    component.accountConfirmations[plan.plan_id] = plan.account_id;
    service.getAutomationPlans.and.returnValue(of({ plans: [{ ...plan, version: 2 }] }));
    component.load();
    expect(component.confirmed.has(plan.plan_id)).toBeFalse();
    expect(component.managementConfirmed.has(plan.plan_id)).toBeFalse();
    expect(component.accountConfirmations[plan.plan_id]).toBeUndefined();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('keeps the Arm rejection and a subsequent status failure visible independently', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.account.update(value => ({ ...value!, execution_enabled: true }));
    component.confirmed.add(plan.plan_id); component.accountConfirmations[plan.plan_id] = plan.account_id;
    service.changeAutomationPlan.and.returnValue(throwError(() => ({ status: 422, error: { detail: 'Strategy settings changed' } })));
    component.change(plan, 'arm');
    service.getAutomationPlans.and.returnValue(throwError(() => ({ status: 403, error: { detail: 'Owner access denied' } })));
    component.load();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Strategy settings changed');
    expect(fixture.nativeElement.textContent).toContain('/automation/plans');
    expect(fixture.nativeElement.textContent).toContain('Owner access denied');
    expect(component.canArm(plan)).toBeFalse();
  });

  it('cancels a pending Arm subscription and never schedules another refresh after destruction', () => {
    jasmine.clock().install();
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    try {
      fixture.detectChanges();
      const component = fixture.componentInstance;
      component.account.update(value => ({ ...value!, execution_enabled: true }));
      component.confirmed.add(plan.plan_id); component.accountConfirmations[plan.plan_id] = plan.account_id;
      const pending = new Subject<AutomationPlan>();
      service.changeAutomationPlan.and.returnValue(pending);
      component.change(plan, 'arm');
      fixture.destroy();
      expect(pending.observed).toBeFalse();
      jasmine.clock().tick(90000);
      expect(service.getPracticeAccount).toHaveBeenCalledTimes(1);
      expect(service.changeAutomationPlan).toHaveBeenCalledTimes(1);
    } finally { fixture.destroy(); jasmine.clock().uninstall(); }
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
    service.getPracticeAccount.and.returnValue(of({ connected: true, level_policy_version: plan.level_policy_version!, environment: 'live', allocation_eligible: true,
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
    service.getPracticeAccount.and.returnValue(of({ connected: true, level_policy_version: plan.level_policy_version!, environment: 'live', allocation_eligible: true,
      execution_enabled: true, storage_ready: true, account_id: 'live-account', currency: 'SGD' }));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.confirmed.add(plan.plan_id);
    component.accountConfirmations[plan.plan_id] = 'live-account';
    component.change({ ...plan, environment: undefined }, 'arm');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('renders actual broker protection and unrealized profit distinctly from entry intent', () => {
    service.getAutomationActivity.and.returnValue(of({ decisions: [{ symbol: 'XAU', evaluated_at: '2026-12-25T12:00:00Z',
      request_id: 'attempt', trade_id: '99', approved: true, order_placed: true, status: 'OPEN', currency: 'SGD',
      execution_reward_risk: 0.67,
      intent: { direction: 'long', entry_price: 2000, stop_loss: 1990, take_profit: 2007, units: 0.2, risk_amount: 2 },
      broker_trade: { id: '99', state: 'OPEN', price: '2001.25', currentUnits: '0.2', stop_loss: '1990.00',
        take_profit: '2007.00', unrealizedPL: '-1.23', realizedPL: '0', has_protective_stop: true,
        financing: '-0.02', refreshed_at: '2026-12-25T12:00:00Z' } }] }));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    expect(text).toContain('Actual fill price');
    expect(text).toContain('2,001.25');
    expect(text).toContain('Broker stop-loss');
    expect(text).toContain('Broker take-profit');
    expect(text).toContain('Unrealized P&L (SGD)');
    expect(text).toContain('-1.23');
    expect(text).toContain('0.67:1');
    expect(text).toContain('not proof of a fill');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('does not manufacture zero profit when broker data is unavailable', () => {
    service.getAutomationActivity.and.returnValue(of({ decisions: [{ symbol: 'XAU', evaluated_at: '2026-12-25T12:00:00Z',
      request_id: 'attempt', trade_id: '99', approved: true, order_placed: true, status: 'OPEN', currency: 'SGD',
      status_warning: 'Broker refresh failed; last known values',
      broker_trade: { id: '99', state: 'OPEN', unrealizedPL: null, has_protective_stop: true } }] }));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Unavailable — not assumed zero');
    expect(fixture.nativeElement.textContent).toContain('Broker refresh failed; last known values');
  });

  it('does not arm a live draft saved under superseded trade-level rules', () => {
    service.getPracticeAccount.and.returnValue(of({ connected: true, level_policy_version: plan.level_policy_version!, environment: 'live', allocation_eligible: true,
      execution_enabled: true, storage_ready: true, account_id: 'live-account', currency: 'SGD' }));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.confirmed.add(plan.plan_id);
    component.accountConfirmations[plan.plan_id] = 'live-account';
    component.change({ ...plan, level_policy_version: null }, 'arm');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('saves campaign rules only on an explicitly selected new draft', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.draft = { ...plan };
    component.managementPreset = 'campaign';
    component.create();
    expect(service.createAutomationPlan.calls.mostRecent().args[0].management).toEqual({ enabled: true, break_even: true, trailing: true, partial_exits: true, pyramiding: true });
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
    expect(service.closeManagedTrade).not.toHaveBeenCalled();
  });

  it('requires separate management authorization and both server switches for a campaign', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    const managed = { ...plan, management: { enabled: true, break_even: true, trailing: true, partial_exits: true, pyramiding: true } };
    component.account.set({ connected: true, level_policy_version: plan.level_policy_version!, environment: 'live', allocation_eligible: true, execution_enabled: true,
      storage_ready: true, account_id: 'live-account', currency: 'SGD', management_enabled: true, campaign_enabled: true });
    component.confirmed.add(plan.plan_id);
    component.accountConfirmations[plan.plan_id] = 'live-account';
    expect(component.canArm(managed)).toBeFalsy();
    component.managementConfirmed.add(plan.plan_id);
    expect(component.canArm(managed)).toBeTrue();
    component.account.update(value => ({ ...value!, campaign_enabled: false }));
    expect(component.canArm(managed)).toBeFalsy();
    component.change(managed, 'arm');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('never closes a position from an unconfirmed click or wrong account', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.account.set({ connected: true, level_policy_version: plan.level_policy_version!, environment: 'live', execution_enabled: false, account_id: 'live-account', management_enabled: true });
    const item = { symbol: 'EURUSD', request_id: 'attempt', trade_id: '42', account_id: 'live-account', environment: 'live' as const,
      evaluated_at: '2026-12-25T12:00:00Z', status: 'OPEN', approved: true, order_placed: true };
    component.closePosition(item);
    expect(service.closeManagedTrade).not.toHaveBeenCalled();
    component.closeConfirmations['attempt'] = '42';
    component.closePosition({ ...item, account_id: 'other' });
    expect(service.closeManagedTrade).not.toHaveBeenCalled();
  });

  it('switches views without pausing, arming or transferring plans and clears authorizations', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.confirmed.add(plan.plan_id);
    component.managementConfirmed.add(plan.plan_id);
    component.accountConfirmations[plan.plan_id] = plan.account_id;
    component.draft.name = 'Live draft';
    service.getPracticeAccount.and.returnValue(of({ connected: true, level_policy_version: plan.level_policy_version!, environment: 'practice', allocation_eligible: true,
      execution_enabled: false, account_id: 'demo-account', currency: 'USD' }));
    service.getAutomationPlans.and.returnValue(of({ plans: [] }));
    component.switchEnvironment('practice');
    fixture.detectChanges();
    expect(service.getPracticeAccount).toHaveBeenCalledWith('practice');
    expect(service.getAutomationPlans).toHaveBeenCalledWith('practice');
    expect(service.getAutomationActivity).toHaveBeenCalledWith('practice');
    expect(component.confirmed.size).toBe(0);
    expect(component.managementConfirmed.size).toBe(0);
    expect(component.accountConfirmations).toEqual({});
    expect(component.draft.environment).toBe('practice');
    expect(component.draft.name).toBe('');
    expect(component.plans()).toEqual([]);
    expect(fixture.nativeElement.textContent).toContain('DEMO · VIRTUAL FUNDS');
    expect(fixture.nativeElement.textContent).toContain('does not pause plans');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
    expect(service.closeManagedTrade).not.toHaveBeenCalled();
  });

  it('requires demo confirmation and the exact demo account ID, without accepting a live plan', () => {
    service.getPracticeAccount.and.returnValue(of({ connected: true, level_policy_version: plan.level_policy_version!, environment: 'practice', allocation_eligible: true,
      execution_enabled: true, storage_ready: true, account_id: 'demo-account', currency: 'USD' }));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    const component = fixture.componentInstance;
    component.environment = 'practice';
    fixture.detectChanges();
    const demo = { ...plan, environment: 'practice' as const, account_id: 'demo-account', currency: 'USD' };
    expect(component.canArm(demo)).toBeFalsy();
    component.confirmed.add(demo.plan_id);
    component.accountConfirmations[demo.plan_id] = 'live-account';
    expect(component.canArm(demo)).toBeFalsy();
    component.accountConfirmations[demo.plan_id] = 'demo-account';
    expect(component.canArm(demo)).toBeTrue();
    expect(component.canArm(plan)).toBeFalsy();
    component.change(demo, 'arm');
    expect(service.changeAutomationPlan).toHaveBeenCalledWith(demo.plan_id, 'arm', { environment: 'practice', account_id: 'demo-account' });
  });

  it('saves a demo-only draft with the selected account currency', () => {
    service.getPracticeAccount.and.returnValue(of({ connected: true, level_policy_version: plan.level_policy_version!, environment: 'practice', allocation_eligible: true,
      execution_enabled: false, storage_ready: true, account_id: 'demo-account', currency: 'USD' }));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    const component = fixture.componentInstance;
    component.environment = 'practice';
    fixture.detectChanges();
    component.draft = { ...plan };
    component.create();
    const payload = service.createAutomationPlan.calls.mostRecent().args[0];
    expect(payload.environment).toBe('practice');
    expect(payload.allocation_currency).toBe('USD');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('does not switch accounts while an operation is in flight', () => {
    const component = TestBed.createComponent(PracticeAutomationComponent).componentInstance;
    component.busy.set(true);
    component.switchEnvironment('practice');
    expect(component.environment).toBe('live');
    expect(service.getPracticeAccount).not.toHaveBeenCalled();
  });

  it('ignores late management responses from the previously selected environment', () => {
    const pending = new Subject<{ actions: [] }>();
    service.getManagedActions.and.returnValue(pending);
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.loadActions();
    service.getPracticeAccount.and.returnValue(of({ connected: false, environment: 'practice', execution_enabled: false, error: 'Demo credentials required' }));
    service.getAutomationPlans.and.returnValue(of({ plans: [] }));
    component.switchEnvironment('practice');
    component.managedActions.set([]);
    const current = component.managedActions();
    pending.next({ actions: [] });
    expect(component.managedActions()).toBe(current);
    expect(component.account()?.connected).toBeFalse();
    expect(component.canArm(plan)).toBeFalsy();
  });

  it('switches read-only diagnostic history to the same selected environment', () => {
    const component = TestBed.createComponent(ExecutionPageComponent).componentInstance;
    component.lastDecision.set({ symbol: 'SPX', environment: 'live', evaluated_at: '', approved: false, order_placed: false });
    component.selectEnvironment('practice');
    expect(component.environment).toBe('practice');
    expect(component.lastDecision()).toBeNull();
    expect(service.getExecutionDecisions).toHaveBeenCalledWith(undefined, 'practice');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('ignores a diagnostic evaluation returning after switching away from its account', () => {
    const pending = new Subject<ExecutionDecision>();
    service.evaluateExecution.and.returnValue(pending);
    const component = TestBed.createComponent(ExecutionPageComponent).componentInstance;
    component.evaluate();
    expect(service.evaluateExecution).toHaveBeenCalledWith(component.symbol, component.mode, 'live');
    component.selectEnvironment('practice');
    pending.next({ symbol: 'SPX', environment: 'live', evaluated_at: '', approved: true, order_placed: false });
    expect(component.lastDecision()).toBeNull();
    expect(component.environment).toBe('practice');
  });

  it('rejects nonempty superseded versions using the server policy, not a hardcoded UI version', () => {
    const component = TestBed.createComponent(PracticeAutomationComponent).componentInstance;
    component.account.set({ connected: true, level_policy_version: 'current-server-policy', environment: 'live',
      account_id: plan.account_id, currency: 'SGD', execution_enabled: true, storage_ready: true, allocation_eligible: true });
    component.confirmed.add(plan.plan_id);
    component.accountConfirmations[plan.plan_id] = plan.account_id;
    expect(component.canArm(plan)).toBeFalse();
    expect(component.armingBlockers(plan).join(' ')).toContain('outdated analysis rules');
    expect(component.hasCurrentRules({ ...plan, level_policy_version: 'current-server-policy' })).toBeTrue();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('explains enabling a plan without changing the authorization or server-switch requirements', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const text = fixture.nativeElement.querySelector('.plan-card').textContent;
    expect(text).toContain('Authorize live automated trading');
    expect(text).toContain('Cannot enable this plan yet:');
    expect(text).toContain('LIVE_TRADING_ENABLED');
    expect(text).toContain('authorizes automatic order placement');
    expect(text).toContain('does not just enable tracking');
    expect(text).not.toContain('Arm live-money plan');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('shows enabled and blocked states distinctly with the matching entry-check reason beside the plan', () => {
    service.getAutomationPlans.and.returnValue(of({ plans: [{ ...plan, state: 'ARMED', run_status: 'WAITING', request_id: 'matching' }] }));
    service.getAutomationActivity.and.returnValue(of({ decisions: [{ request_id: 'matching', symbol: plan.symbol, status: 'BLOCKED',
      evaluated_at: '', approved: false, order_placed: false, gateway_reasons: ['Outside the permitted trading session'] }] }));
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    fixture.detectChanges();
    const text = fixture.nativeElement.querySelector('.plan-card').textContent;
    expect(text).toContain('Enabled — waiting for entry');
    expect(text).toContain('Entry blocked — see reason');
    expect(text).toContain('Latest entry check:');
    expect(text).toContain('Outside the permitted trading session');
    expect(text).toContain('This plan is enabled, not a confirmed trade');
    expect(text).toContain('Pause new entries');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('never attributes unrelated Activity to a plan with no entry-attempt ID', () => {
    const component = TestBed.createComponent(PracticeAutomationComponent).componentInstance;
    component.activity.set([{ symbol: 'XAU', status: 'OPEN', evaluated_at: '', approved: true, order_placed: true }]);
    expect(component.latestAttempt(plan)).toBeUndefined();
    expect(component.liveStatus(plan)).toBe('NOT_ARMED');
    expect(component.statusLabel(component.liveStatus(plan))).toBe('Not enabled');
    expect(component.statusLabel('COMPLETED')).toBe('Entry attempt complete');
    expect(component.statusLabel('SUBMITTED')).toContain('fill not yet confirmed');
  });

  it('uses the broker outcome instead of a stale plan status', () => {
    const fixture = TestBed.createComponent(PracticeAutomationComponent);
    const component = fixture.componentInstance;
    component.activity.set([{ symbol: 'EURUSD', status: 'CLOSED', request_id: 'attempt', approved: true, order_placed: true,
      evaluated_at: '2026-12-25T12:00:00Z', equity: 10000, account_state_source: 'live', gateway_reasons: [], advisory_gate_reasons: [] }]);
    expect(component.liveStatus({ ...plan, request_id: 'attempt', run_status: 'OPEN' })).toBe('CLOSED');
  });
});
