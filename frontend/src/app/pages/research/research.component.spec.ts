import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of, Subject, throwError } from 'rxjs';
import { ResearchPageComponent } from './research.component';
import { MarketAnalyzerService, StrategySettings } from '../../services/market-analyzer.service';
import { ResearchService, ReplayResult, replayParameters } from '../../services/research.service';

const settings: StrategySettings = {conviction_threshold:70,adx_threshold:25,atr_multiplier_sl:1.5,atr_multiplier_tp:3,portfolio_value:10000,risk_per_trade_percent:1,aggressiveness_mode:'balanced'};
const replay: ReplayResult = {
  run_id:'test',methodology:'price-signal-replay-v1',source:'Current settings',source_version:null,symbol:'BTC',mode:'short_term',
  broker:'capital',environment:'practice',baseline:replayParameters(settings),candidate:{...replayParameters(settings),conviction_threshold:60},
  baseline_session:{timezone:'UTC',weekdays:[0,1,2,3,4,5,6],start_time:'08:00',end_time:'17:00',minimum_quality:60,direction:'either'},
  provider:'oanda',dataset_ids:{execution:'abc'},limitations:['Unknown historical broker state'],comparison:['Not profitability evidence'],
  session_coverage:{total_checks:1,inside_session:0,outside_session:1,requested_start_local:'2024-01-01T08:00:00+00:00',requested_end_local:'2024-01-01T11:00:00+00:00',local_dates_with_checks:['2024-01-01'],local_dates_without_checks:[]},
  baseline_points:[{checked_at:'2024-01-01T10:00:00Z',price:100,score:50,adx:20,quality:55,direction:'long',result:'blocked',effective_conviction_threshold:45,checks:[{name:'Session',status:'passed',detail:'fixture'},{name:'Context',status:'unknown',detail:'Unknown broker state'}],reasons:['Wait']}],
  candidate_points:[{checked_at:'2024-01-01T10:00:00Z',price:100,score:65,adx:20,quality:65,direction:'long',result:'incomplete',checks:[{name:'Context',status:'unknown',detail:'Unknown broker state'}],reasons:[]}]
};

describe('Strategy Replay workspace',()=>{
  let api: jasmine.SpyObj<MarketAnalyzerService>;
  let research: jasmine.SpyObj<ResearchService>;
  beforeEach(()=>{
    api=jasmine.createSpyObj('MarketAnalyzerService',['getSettings','getAutomationPlans','getAutomationEvaluations','updateSettings','changeAutomationPlan','createAutomationPlan']);
    api.getAutomationEvaluations.and.returnValue(of({evaluations:[],limit:50,complete_history:false}));
    api.getSettings.and.returnValue(of(settings));api.getAutomationPlans.and.returnValue(of({plans:[]}));
    research=jasmine.createSpyObj('ResearchService',['replay','apply']);research.replay.and.returnValue(of(replay));research.apply.and.returnValue(of({}));
    TestBed.configureTestingModule({imports:[ResearchPageComponent],providers:[provideZonelessChangeDetection(),provideRouter([]),{provide:MarketAnalyzerService,useValue:api},{provide:ResearchService,useValue:research}]});
  });
  it('keeps tuning and rule evidence collapsed and shows only three headline blockers',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    component.result.set({...replay,baseline_points:[{...replay.baseline_points[0],checks:['Quality','Session','ADX','Direction'].map(name=>({name,status:'blocked' as const,detail:'failed'}))}]});fixture.detectChanges();
    expect(component.topBlockers().length).toBe(3);
    expect(fixture.nativeElement.textContent).toContain('Trade count and P/L not simulated');
    const advanced=Array.from(fixture.nativeElement.querySelectorAll('details') as NodeListOf<HTMLDetailsElement>);
    expect(advanced.every(details=>!details.open)).toBeTrue();
    expect(fixture.nativeElement.textContent).toContain('Run historical simulation');
  });
  it('reports recorded blockers without treating replay as actual execution or making writes',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    const plan={plan_id:'plan123',name:'Test',symbol:'BTC',mode:'intraday',state:'ARMED',timezone:'UTC',weekdays:[0,1,2,3,4,5,6],start_time:'00:00',end_time:'23:59',direction:'either',minimum_quality:60,strategy_settings:settings} as any;
    component.plans.set([plan]);component.planId=plan.plan_id;component.selectSource();
    api.getAutomationEvaluations.and.returnValue(of({evaluations:[{evaluation_id:'e',plan_id:'plan123',plan_version:2,checked_at:'2024-01-01T10:00:00Z',broker:'capital',environment:'practice',mode:'intraday',stage:'signal',checks:[{name:'Setup quality',status:'blocked',detail:'Observed 45; required 60'}]}],limit:50,complete_history:false}));
    component.activeTab.set('automation');component.refreshExecution();fixture.detectChanges();
    expect(research.replay).not.toHaveBeenCalled();
    expect(api.getAutomationEvaluations).toHaveBeenCalledWith(plan);
    expect(component.executionHeadline()).toBe('Blocked at the recorded check');
    const panel=fixture.nativeElement.querySelector('[aria-label="Actual execution evidence"]');
    expect(panel.textContent).toContain('Observed 45; required 60');
    expect(panel.textContent).toContain('not a complete history');
    expect(api.changeAutomationPlan).not.toHaveBeenCalled();expect(research.apply).not.toHaveBeenCalled();
    component.executionRecord.update(record=>({...record!,stage:'submission',request_id:'attempt'}));
    expect(component.executionHeadline()).toContain('broker outcome unverified');
  });
  it('discards stale worker evidence on selection changes and keeps failures independent of simulation',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    component.plans.set([{plan_id:'p',mode:'intraday',symbol:'BTC',timezone:'UTC',weekdays:[],start_time:'00:00',end_time:'23:59',direction:'either',minimum_quality:60,strategy_settings:settings} as any]);component.planId='p';component.selectSource();
    const pending=new Subject<any>();api.getAutomationEvaluations.and.returnValue(pending);
    component.refreshExecution();component.invalidate();pending.next({evaluations:[{stage:'submission'}]});
    expect(component.executionRecord()).toBeNull();expect(component.executionChecked()).toBeFalse();
    api.getAutomationEvaluations.and.returnValue(throwError(()=>new Error('unavailable')));
    component.run(false);component.refreshExecution();
    expect(component.executionHeadline()).toBe('Execution unverified');expect(component.result()).not.toBeNull();
  });
  it('summarizes failures per check and keeps absent evidence unknown',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    const first={...replay.baseline_points[0],entry_distance:70,entry_tolerance:50,entry_blockers:['Trigger Filter: Waiting for confirmation','Trigger Filter: Waiting for confirmation'],
      checks:[{name:'Setup quality',status:'blocked' as const,detail:'low'},{name:'Price signal',status:'blocked' as const,detail:'aggregate'},{name:'Canonical entry',status:'blocked' as const,detail:'aggregate'},{name:'Session',status:'passed' as const,detail:'session'}]};
    component.result.set({...replay,baseline_points:[first,{...first,checked_at:'2024-01-01T11:00:00Z',score:30,quality:10,entry_blockers:[],entry_distance:null,checks:[]}]});fixture.detectChanges();
    const rows=component.ruleSummary();
    expect(rows.some(row=>row.name.startsWith('Price signal') || row.name.startsWith('Canonical entry'))).toBeFalse();
    expect(rows.find(row=>row.name==='Conviction')?.blocked).toBe(1);
    expect(rows.find(row=>row.name==='Candle confirmation missing')?.blocked).toBe(1);
    expect(rows.find(row=>row.name==='Candle confirmation missing')?.unknown).toBe(1);
    expect(rows.find(row=>row.name==='Setup quality')?.detail).toContain('Required 60');
    expect(fixture.nativeElement.querySelector('[aria-label="Rules not met"]').textContent).toContain('Evidence limited');
    const details=Array.from(fixture.nativeElement.querySelectorAll('details') as NodeListOf<HTMLDetailsElement>);
    expect(details.every(detail=>!detail.open)).toBeTrue();
  });
  it('defaults to a rolling 16-hour preset and hides calendars until Custom',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    expect(fixture.nativeElement.querySelector('input[type="datetime-local"]')).toBeNull();
    component.selectPeriod();
    expect(new Date(component.end+'Z').getTime()-new Date(component.start+'Z').getTime()).toBe(16*3600000);
    component.period='custom';fixture.changeDetectorRef.markForCheck();fixture.detectChanges();
    expect(fixture.nativeElement.querySelectorAll('input[type="datetime-local"]').length).toBe(2);
  });
  it('runs long intraday periods in bounded non-overlapping chunks with progress',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    component.mode='intraday';component.period='168';component.run(false);
    const requests=research.replay.calls.allArgs().map(args=>args[0]);
    expect(requests.length).toBe(11);expect(component.progress()).toContain('Completed 11 of 11');
    for(let i=0;i<requests.length;i++){
      expect(new Date(requests[i].end).getTime()-new Date(requests[i].start).getTime()).toBeLessThanOrEqual(63*15*60000);
      if(i){expect(requests[i].start).toBe(requests[i-1].end);expect(requests[i].exclude_start).toBeTrue();}
    }
    expect(component.result()?.chunks?.length).toBe(11);
    expect(api.changeAutomationPlan).not.toHaveBeenCalled();
  });
  it('requires simulation consent and sends research assumptions without saving or enabling',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    component.simulationEnabled=true;component.run(false);expect(research.replay).not.toHaveBeenCalled();
    component.simulationAcknowledged=true;component.run(false);
    expect(research.replay.calls.mostRecent().args[0].simulation?.acknowledged).toBeTrue();
    expect(research.apply).not.toHaveBeenCalled();expect(api.changeAutomationPlan).not.toHaveBeenCalled();
    component.simulationEdited();expect(component.simulationAcknowledged).toBeFalse();
  });
  it('cancels a long run without queuing another chunk or displaying partial P/L',()=>{
    const pending=new Subject<ReplayResult>();research.replay.and.returnValue(pending);
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    component.mode='intraday_fast_v1';component.period='168';component.run(false);component.cancelRun();
    pending.next(replay);
    expect(research.replay).toHaveBeenCalledTimes(1);expect(component.result()).toBeNull();expect(component.busy()).toBeFalse();
  });
  it('rejects changed snapshots between chunks and clears the combined result',()=>{
    research.replay.and.returnValues(of(replay),of({...replay,source_version:999}));
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    component.mode='intraday';component.period='24';component.run(false);
    expect(component.result()).toBeNull();expect(component.error()).toBeTruthy();
  });
  it('loads explicitly scoped read-only data without saving or authorizing',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();
    expect(api.getAutomationPlans).toHaveBeenCalledWith('practice','capital');
    expect(research.apply).not.toHaveBeenCalled();expect(api.changeAutomationPlan).not.toHaveBeenCalled();expect(api.createAutomationPlan).not.toHaveBeenCalled();
  });
  it('compares the selected parameters and displays unknown context, not a confirmed trade',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    component.run(true);fixture.detectChanges();
    const [request,broker,environment]=research.replay.calls.mostRecent().args;
    expect(broker).toBe('capital');expect(environment).toBe('practice');expect(request.candidate).toEqual(replayParameters(settings));
    expect('risk_per_trade_percent' in request.candidate!).toBeFalse();
    expect(fixture.nativeElement.textContent).toContain('Unknown broker state');
    expect(fixture.nativeElement.textContent).toContain('incomplete');
    expect(research.apply).not.toHaveBeenCalled();
  });
  it('carries simulation state and replaces an open position with its later close instead of double-counting',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    const trade={signal_time:'2024-01-01T08:00:00Z',entry_time:'2024-01-01T08:00:00Z',direction:'long',reference_entry:100,raw_entry:100,entry:100,units:1,notional:100,risk_amount:1,stop:99,target:102,status:'open' as const,costs:0.2,unrealized_pl:0.8};
    let count=0;
    research.replay.and.callFake(body=>{
      const closed=count++>0;
      return of({...replay,simulation:{methodology:'ohlc-next-open-v1',settings:{...component.simulationSettings,acknowledged:true},trades:[closed?{...trade,status:'closed' as const,net_pl:1.8,unrealized_pl:null,exit_reason:'final target'}:trade],realized_pl:closed?1.8:0,unrealized_pl:closed?null:0.8,skipped:{},limitations:['Assumptions only'],
        state:{binding:'frozen',through:body.end,cash:closed?10001.8:10000,position:closed?null:trade,pending:null,last_bar:body.start,closed_trades:closed?1:0}}});
    });
    component.mode='intraday';component.period='24';component.simulationEnabled=true;component.simulationAcknowledged=true;component.run(false);fixture.detectChanges();
    const requests=research.replay.calls.allArgs().map(args=>args[0]);
    expect(requests[1].simulation_states?.baseline?.through).toBe(requests[1].start);
    expect(component.result()?.simulation?.trades.length).toBe(1);expect(component.result()?.simulation?.trades[0].status).toBe('closed');
    expect(component.result()?.simulation?.realized_pl).toBe(1.8);
    expect(fixture.nativeElement.textContent).toContain('Simulated entries');expect(fixture.nativeElement.textContent).toContain('Assumptions only');
  });
  it('defaults to historical trades and switching tabs neither runs nor mutates anything',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    expect(component.activeTab()).toBe('historical');
    const history=fixture.nativeElement.querySelector('#historical-results') as HTMLElement;
    const automation=fixture.nativeElement.querySelector('#automation-results') as HTMLElement;
    expect(history.hidden).toBeFalse();expect(automation.hidden).toBeTrue();
    fixture.nativeElement.querySelector('#automation-tab').click();fixture.detectChanges();
    expect(history.hidden).toBeTrue();expect(automation.hidden).toBeFalse();
    expect(research.replay).not.toHaveBeenCalled();expect(api.getAutomationEvaluations).not.toHaveBeenCalled();
    expect(api.changeAutomationPlan).not.toHaveBeenCalled();expect(research.apply).not.toHaveBeenCalled();
  });
  it('opens an accessible assumptions dialog and requires consent before the main simulation action',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    const dialog=fixture.nativeElement.querySelector('dialog') as HTMLDialogElement;
    expect(dialog.open).toBeFalse();component.startHistorical();fixture.detectChanges();
    expect(dialog.open).toBeTrue();expect(research.replay).not.toHaveBeenCalled();
    component.confirmAssumptions();expect(research.replay).not.toHaveBeenCalled();
    component.simulationAcknowledged=true;component.simulationSettings.contract_multiplier=0;component.confirmAssumptions();
    expect(research.replay).not.toHaveBeenCalled();
    component.simulationSettings.contract_multiplier=1;component.confirmAssumptions();fixture.detectChanges();
    expect(dialog.open).toBeFalse();expect(research.replay.calls.mostRecent().args[0].simulation?.acknowledged).toBeTrue();
    expect(api.getAutomationEvaluations).not.toHaveBeenCalled();
  });
  it('cancels assumptions without running and copies only saved sizing with explicit review required',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    component.plans.set([{plan_id:'p',symbol:'NDX',mode:'intraday',allocation:500,risk_pct:0.1,currency:'USD',timezone:'UTC',weekdays:[],start_time:'00:00',end_time:'23:59',direction:'either',minimum_quality:60,strategy_settings:settings} as any]);
    component.planId='p';component.selectSource();
    expect(component.simulationSettings.allocation).toBe(500);expect(component.simulationSettings.risk_pct).toBe(0.1);
    expect(component.simulationAcknowledged).toBeFalse();component.startHistorical();component.closeAssumptions();
    expect(research.replay).not.toHaveBeenCalled();
    component.simulationAcknowledged=true;component.simulationEdited();expect(component.simulationAcknowledged).toBeFalse();
    expect(api.createAutomationPlan).not.toHaveBeenCalled();
  });
  it('renders trade outcomes before rule failures and counts wins from closed net P/L only',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    const trade={signal_time:'2024-01-01T10:00:00Z',entry_time:'2024-01-01T10:00:00Z',direction:'long',reference_entry:100,raw_entry:100,entry:100,units:1,notional:100,risk_amount:1,stop:99,target:102,status:'closed' as const,costs:0.2,gross_pl:2,net_pl:1.8,exit:102,exit_time:'2024-01-01T11:00:00Z',exit_reason:'final target'};
    const trades=[trade,{...trade,entry_time:'2024-01-01T12:00:00Z',net_pl:-1.2},{...trade,entry_time:'2024-01-01T13:00:00Z',status:'open' as const,net_pl:null,unrealized_pl:5,exit:null}];
    component.result.set({...replay,simulation:{methodology:'ohlc-next-open-v1',settings:{...component.simulationSettings,acknowledged:true},trades,realized_pl:0.6,unrealized_pl:5,skipped:{},limitations:[],state:{binding:'x',through:'2024-01-01T14:00:00Z',cash:10000.6,position:trades[2],pending:null,last_bar:null,closed_trades:2}}});fixture.detectChanges();
    expect(component.tradeCount(trades,'win')).toBe(1);expect(component.tradeCount(trades,'loss')).toBe(1);
    const table=fixture.nativeElement.querySelector('[aria-label="Simulated trades"]') as HTMLElement;
    expect(table).not.toBeNull();expect(table.closest('details')).toBeNull();
    const text=fixture.nativeElement.querySelector('#historical-results').textContent as string;
    expect(text.indexOf('Simulated entries')).toBeLessThan(text.indexOf('Top reasons'));
    expect(text).toContain('1 wins · 1 losses');expect(text).toContain('Still open');
  });
  it('requires an explicit acknowledgement before saving defaults',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    component.run(true);component.apply();expect(research.apply).not.toHaveBeenCalled();
    component.acknowledged=true;component.apply();
    expect(research.apply).toHaveBeenCalledWith(replayParameters(settings),replay.candidate!,'capital','practice');
    expect(api.changeAutomationPlan).not.toHaveBeenCalled();expect(api.createAutomationPlan).not.toHaveBeenCalled();
  });
  it('invalidates old results and review consent after edits',()=>{
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    component.run(true);component.review.set(true);component.acknowledged=true;component.invalidate();
    expect(component.result()).toBeNull();expect(component.review()).toBeFalse();expect(component.acknowledged).toBeFalse();
  });
  it('discards delayed responses when switching workspaces',()=>{
    const pending=new Subject<ReplayResult>();research.replay.and.returnValue(pending);
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();const component=fixture.componentInstance;
    component.run(true);component.workspace='oanda:live';component.loadWorkspace();pending.next(replay);
    expect(component.result()).toBeNull();expect(api.getAutomationPlans).toHaveBeenCalledWith('live','oanda');
  });
  it('does not allow replay when initial settings cannot be verified',()=>{
    api.getSettings.and.returnValue(throwError(()=>new Error('unavailable')));
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();fixture.componentInstance.run(true);
    expect(research.replay).not.toHaveBeenCalled();expect(fixture.componentInstance.error()).toBeTruthy();
  });
  it('defaults to a matching enabled saved plan and preserves its Singapore session',()=>{
    api.getAutomationPlans.and.returnValue(of({plans:[{plan_id:'btc123',symbol:'BTC',mode:'short_term',state:'ARMED',
      timezone:'Asia/Singapore',weekdays:[0,1,2,3,4,5,6],start_time:'08:00',end_time:'17:00',direction:'either',minimum_quality:60,strategy_settings:settings} as any]}));
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();
    expect(fixture.componentInstance.planId).toBe('btc123');expect(fixture.componentInstance.session.timezone).toBe('Asia/Singapore');
    fixture.componentInstance.run(false);
    expect(research.replay.calls.mostRecent().args[0].plan_id).toBe('btc123');
    expect(api.changeAutomationPlan).not.toHaveBeenCalled();
  });
  it('renders partial coverage and exact blockers prominently and requests a separately labelled strategy',()=>{
    research.replay.and.returnValue(of({...replay,coverage_warnings:['PARTIAL COVERAGE: missing dates'],
      baseline_points:[{...replay.baseline_points[0],entry_blockers:['Primary trend and execution momentum disagree'],entry_distance:9,entry_tolerance:.2}],
      strategy_comparison:{...replay,mode:'intraday',candidate:null}}));
    const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();
    fixture.componentInstance.period='custom';fixture.componentInstance.start='2024-01-01T08:00';fixture.componentInstance.end='2024-01-01T11:00';
    fixture.componentInstance.comparisonMode='intraday';fixture.componentInstance.run(false);fixture.detectChanges();
    expect(research.replay.calls.mostRecent().args[0].comparison_mode).toBe('intraday');
    expect(fixture.nativeElement.textContent).toContain('PARTIAL COVERAGE');
    expect(fixture.nativeElement.textContent).toContain('0 of 1 checks inside the configured session');
    expect(fixture.nativeElement.textContent).toContain('Plan-local dates with checks');
    expect(fixture.nativeElement.textContent).toContain('Primary trend and execution momentum disagree');
    expect(fixture.nativeElement.textContent).toContain('Different strategy comparison');
    expect(research.apply).not.toHaveBeenCalled();
  });
  for(const width of [375,1280]){
    it(`fits a ${width}px host without full-page overflow`,()=>{
      const fixture=TestBed.createComponent(ResearchPageComponent);fixture.detectChanges();fixture.componentInstance.run(true);fixture.detectChanges();
      const host=fixture.nativeElement as HTMLElement;host.style.display='block';host.style.width=`${width}px`;
      expect(host.scrollWidth).toBeLessThanOrEqual(width+1);
    });
  }
});
