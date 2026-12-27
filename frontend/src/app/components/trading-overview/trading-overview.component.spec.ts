import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of, Subject, throwError } from 'rxjs';
import { AutomationPlan, MarketAnalyzerService, TradingOverviewRecords } from '../../services/market-analyzer.service';
import { TradingOverviewComponent } from './trading-overview.component';

const records: TradingOverviewRecords = { broker:'oanda', environment:'practice', account_id:'demo', retrieved_at:'2026-12-27T00:00:00Z', plans:[], decisions:[] };

const plan: AutomationPlan = {
  plan_id:'plan1', account_id:'demo', environment:'practice', broker:'oanda', currency:'USD', name:'Bitcoin plan', symbol:'BTC',
  mode:'long_term', direction:'either', allocation:1000, risk_pct:0.25, minimum_quality:60, timezone:'UTC', weekdays:[1], start_time:'08:00', end_time:'17:00', expires_hours:24,
  state:'ARMED',run_status:'BLOCKED',reason:'Quote is stale',updated_at:records.retrieved_at,last_checked_at:records.retrieved_at,version:1,
  strategy_settings:{conviction_threshold:70,adx_threshold:25,atr_multiplier_sl:1.5,atr_multiplier_tp:3,portfolio_value:10000,risk_per_trade_percent:1,aggressiveness_mode:'balanced'}
};

describe('Read-only trading overview', () => {
  let service: jasmine.SpyObj<MarketAnalyzerService>;
  beforeEach(() => {
    service = jasmine.createSpyObj('MarketAnalyzerService', ['getPracticeAccount','getTradingOverview','changeAutomationPlan','createAutomationPlan']);
    service.getPracticeAccount.and.returnValue(of({ connected:true, environment:'practice', broker:'oanda', account_id:'demo', currency:'USD', execution_enabled:false, equity:10000, unrealized_pl:0 }));
    service.getTradingOverview.and.returnValue(of(records));
    TestBed.configureTestingModule({ imports:[TradingOverviewComponent], providers:[provideZonelessChangeDetection(),provideRouter([]),{provide:MarketAnalyzerService,useValue:service}] });
  });
  it('loads explicit practice reads and shows zero P&L without authorizing anything', () => {
    const fixture = TestBed.createComponent(TradingOverviewComponent); fixture.detectChanges();
    expect(service.getPracticeAccount).toHaveBeenCalledWith('practice','oanda');
    expect(service.getTradingOverview).toHaveBeenCalledWith('practice','oanda');
    expect(fixture.nativeElement.textContent).toContain('10,000.00 USD');
    expect(fixture.nativeElement.textContent).toContain('0.00 USD');
    expect(fixture.nativeElement.textContent).toContain('New entries are unavailable');
    expect(service.changeAutomationPlan).not.toHaveBeenCalled(); expect(service.createAutomationPlan).not.toHaveBeenCalled();
  });
  it('counts enabled plans independently of positions and links to their exact workspace', () => {
    service.getTradingOverview.and.returnValue(of({...records,plans:[plan,{...plan,plan_id:'paused',state:'PAUSED'},{...plan,plan_id:'archived',state:'ARCHIVED'}]}));
    const fixture = TestBed.createComponent(TradingOverviewComponent); fixture.detectChanges();
    expect(fixture.componentInstance.enabledPlans().length).toBe(1); expect(fixture.componentInstance.positions().length).toBe(0);
    expect(fixture.componentInstance.visiblePlans().length).toBe(2);
    expect(fixture.nativeElement.textContent).toContain('Quote is stale');
    expect(fixture.componentInstance.latestCheck()).toBe(records.retrieved_at);
    const link = fixture.nativeElement.querySelector('a[href*="#plan-plan1"]') as HTMLAnchorElement;
    expect(link.href).toContain('environment=practice'); expect(link.href).toContain('broker=oanda');
  });

  it('does not turn unavailable account data into zero or hide available records', () => {
    service.getPracticeAccount.and.returnValue(throwError(() => ({status:502})));
    const fixture = TestBed.createComponent(TradingOverviewComponent); fixture.detectChanges();
    expect(fixture.componentInstance.account()).toBeNull(); expect(fixture.componentInstance.records()).not.toBeNull();
    expect(fixture.componentInstance.money(undefined)).toBe('—');
    expect(fixture.nativeElement.textContent).toContain('HTTP 502');
  });
  it('rejects cross-account records and keeps account data', () => {
    service.getTradingOverview.and.returnValue(of({...records,account_id:'wrong'}));
    const fixture = TestBed.createComponent(TradingOverviewComponent); fixture.detectChanges();
    expect(fixture.componentInstance.records()).toBeNull(); expect(fixture.componentInstance.account()?.equity).toBe(10000);
  });
  it('discards late responses and clears old values on workspace changes', () => {
    const pending = new Subject<TradingOverviewRecords>(); service.getTradingOverview.and.returnValue(pending);
    const fixture = TestBed.createComponent(TradingOverviewComponent); fixture.detectChanges();
    service.getPracticeAccount.and.returnValue(of({connected:true,broker:'capital',environment:'practice',account_id:'capital-demo',currency:'USD',execution_enabled:false}));
    service.getTradingOverview.and.returnValue(of({...records,broker:'capital',account_id:'capital-demo'}));
    fixture.componentInstance.selectScope('capital:practice'); pending.next(records);
    expect(fixture.componentInstance.records()?.account_id).toBe('capital-demo');
    expect(service.getTradingOverview).toHaveBeenCalledWith('practice','capital');
    fixture.componentInstance.selectScope('capital:live'); expect(fixture.componentInstance.scope()).toBe('capital:practice');
  });
  it('keeps records visibly stale after a failed refresh and clears failed account money', () => {
    const fixture = TestBed.createComponent(TradingOverviewComponent); fixture.detectChanges();
    service.getTradingOverview.and.returnValue(throwError(() => ({status:500})));
    service.getPracticeAccount.and.returnValue(throwError(() => ({status:500})));
    fixture.componentInstance.refresh(); fixture.detectChanges();
    expect(fixture.componentInstance.records()).toEqual(records); expect(fixture.componentInstance.account()).toBeNull();
    expect(fixture.nativeElement.textContent).toContain('are stale');
  });
  it('deduplicates tracked positions and keeps uncertain submissions separate from fills', () => {
    service.getTradingOverview.and.returnValue(of({...records,decisions:[
      {symbol:'BTC',account_id:'demo',environment:'practice',evaluated_at:records.retrieved_at,approved:false,order_placed:false,status:'NEEDS_REVIEW'},
      ...[1,2].map(() => ({symbol:'EURUSD',account_id:'demo',environment:'practice' as const,evaluated_at:records.retrieved_at,approved:true,order_placed:true,status:'OPEN',trade_id:'trade1',broker_trade:{state:'OPEN',unrealizedPL:'5',refreshed_at:records.retrieved_at}}))
    ]}));
    const fixture = TestBed.createComponent(TradingOverviewComponent); fixture.detectChanges();
    expect(fixture.componentInstance.positions().length).toBe(1);
    expect(fixture.componentInstance.attention().join(' ')).toContain('Outcome unknown');
    expect(fixture.nativeElement.textContent).toContain('last known broker state');
    const link = fixture.nativeElement.querySelector('a[href*="/execution"]') as HTMLAnchorElement;
    expect(link.href).toContain('environment=practice'); expect(link.href).toContain('broker=oanda');
  });
  for (const width of [375,1280]) {
    it(`fits the overview in a ${width}px container`, () => {
      const fixture = TestBed.createComponent(TradingOverviewComponent); fixture.detectChanges();
      const host = fixture.nativeElement as HTMLElement; host.style.width = `${width}px`;
      expect(host.scrollWidth).toBeLessThanOrEqual(width + 1);
    });
  }

  it('bounds hung requests and cancels on destruction', () => {
    jasmine.clock().install(); const fixture = TestBed.createComponent(TradingOverviewComponent);
    try {
      service.getTradingOverview.and.returnValue(new Subject()); service.getPracticeAccount.and.returnValue(new Subject()); fixture.detectChanges();
      jasmine.clock().tick(25001);
      expect(fixture.componentInstance.recordsLoading()).toBeFalse(); expect(fixture.componentInstance.accountLoading()).toBeFalse();
      fixture.destroy(); jasmine.clock().tick(60000); expect(service.getTradingOverview).toHaveBeenCalledTimes(1);
    } finally { jasmine.clock().uninstall(); }
  });
});
