import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of, Subject, throwError } from 'rxjs';
import { SystemConfigurationComponent } from './system-configuration.component';
import { SystemConfiguration, SystemConfigurationService } from '../../services/system-configuration.service';

const snapshot:SystemConfiguration={checked_at:'2026-12-27T12:00:00Z',read_only:true,level_policy_version:'fixture',
  scopes:[{broker:'oanda',environment:'practice',supported:true,items:[{key:'entry_switch',label:'New-entry server switch',state:'enabled',source:'AUTO_PRACTICE_ENABLED',detail:'Evaluation only, not authorization.'}]},
    {broker:'capital',environment:'practice',supported:true,items:[{key:'connection',label:'Broker verification',state:'not_checked',source:null,detail:'No broker request made.'}]},
    {broker:'capital',environment:'live',supported:false,items:[{key:'integration',label:'Capital live integration',state:'unsupported',source:null,detail:'Not implemented.'}]}],
  shared:[{key:'scheduler',label:'Deployed scheduler state',state:'not_checked',source:null,detail:'Schedule reference is not proof of invocation.'}],
  limits:{risk_pct_max:1,aggregate_risk_pct_max:3,daily_loss_pct_max:2,open_positions_max:3,live_allocation_max:1000,live_currency:'SGD'}};

describe('System configuration panel',()=>{
  let service:jasmine.SpyObj<SystemConfigurationService>;
  beforeEach(()=>{
    service=jasmine.createSpyObj('SystemConfigurationService',['getConfiguration']);service.getConfiguration.and.returnValue(of(snapshot));
    TestBed.configureTestingModule({imports:[SystemConfigurationComponent],providers:[provideZonelessChangeDetection(),provideRouter([]),{provide:SystemConfigurationService,useValue:service}]});
  });
  it('shows scoped switches without treating unknown connectivity as enabled',()=>{
    const fixture=TestBed.createComponent(SystemConfigurationComponent);fixture.detectChanges();
    const text=fixture.nativeElement.textContent;
    expect(text).toContain('OANDA · Practice');expect(text).toContain('Capital · Demo');expect(text).toContain('Capital · Live');
    expect(text).toContain('Not checked');expect(text).toContain('Unsupported');expect(text).toContain('Enabled');
    expect(text).toContain('AUTO_PRACTICE_ENABLED');
    const links=Array.from(fixture.nativeElement.querySelectorAll('a')) as HTMLAnchorElement[];
    expect(links.some(link=>link.getAttribute('href')?.includes('broker=oanda') && link.getAttribute('href')?.includes('environment=practice'))).toBeTrue();
    expect(links.length).toBe(2);
  });
  it('retains the snapshot and labels it stale when refresh fails',()=>{
    const fixture=TestBed.createComponent(SystemConfigurationComponent);fixture.detectChanges();
    service.getConfiguration.and.returnValue(throwError(()=>new Error('unavailable')));
    fixture.componentInstance.refresh();fixture.detectChanges();
    expect(fixture.componentInstance.data()).toBe(snapshot);expect(fixture.componentInstance.stale()).toBeTrue();
    expect(fixture.nativeElement.textContent).toContain('STALE');expect(fixture.componentInstance.error()).toBeTruthy();
  });
  it('does not invent disabled statuses when the first request fails',()=>{
    service.getConfiguration.and.returnValue(throwError(()=>({status:403,error:{detail:'Owner access required'}})));
    const fixture=TestBed.createComponent(SystemConfigurationComponent);fixture.detectChanges();
    expect(fixture.componentInstance.data()).toBeNull();expect(fixture.nativeElement.querySelectorAll('article').length).toBe(0);
    expect(fixture.nativeElement.textContent).toContain('Owner access required');
  });
  it('cancels its bounded request on destruction and prevents overlapping refreshes',()=>{
    const pending=new Subject<SystemConfiguration>();service.getConfiguration.and.returnValue(pending);
    const fixture=TestBed.createComponent(SystemConfigurationComponent);fixture.detectChanges();fixture.componentInstance.refresh();
    expect(service.getConfiguration).toHaveBeenCalledTimes(1);expect(pending.observed).toBeTrue();
    fixture.destroy();expect(pending.observed).toBeFalse();
  });
  for(const width of [375,1280]) it(`fits a ${width}px host`,()=>{
    const fixture=TestBed.createComponent(SystemConfigurationComponent);fixture.detectChanges();
    const host=fixture.nativeElement as HTMLElement;host.style.width=`${width}px`;
    expect(host.scrollWidth).toBeLessThanOrEqual(width+1);
  });
});
