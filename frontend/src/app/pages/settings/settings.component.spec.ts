import { Component, output, provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { provideRouter } from '@angular/router';
import { SettingsPageComponent } from './settings.component';
import { SettingsComponent } from '../../components/settings/settings.component';
import { StrategySettingsComponent } from '../../components/strategy-settings/strategy-settings.component';
import { SystemConfigurationComponent } from '../../components/system-configuration/system-configuration.component';
import { MarketDataStore } from '../../services/market-data.store';

@Component({selector:'app-strategy-settings',template:'Strategy form'})
class StrategyStub {close=output();updated=output();}
@Component({selector:'app-settings',template:'Instruments form'})
class InstrumentsStub {close=output();updated=output();}
@Component({selector:'app-system-configuration',template:'Read-only status'})
class SystemStub {}

describe('Settings tabs',()=>{
  let store:{refreshAnalysis:jasmine.Spy};
  beforeEach(()=>{
    store={refreshAnalysis:jasmine.createSpy('refreshAnalysis')};
    TestBed.configureTestingModule({imports:[SettingsPageComponent],providers:[provideZonelessChangeDetection(),provideRouter([]),{provide:MarketDataStore,useValue:store}]});
    TestBed.overrideComponent(SettingsPageComponent,{remove:{imports:[SettingsComponent,StrategySettingsComponent,SystemConfigurationComponent]},add:{imports:[StrategyStub,InstrumentsStub,SystemStub]}});
  });
  it('starts on Strategy and initializes status only when selected',()=>{
    const fixture=TestBed.createComponent(SettingsPageComponent);fixture.detectChanges();
    expect(fixture.componentInstance.selected()).toBe('strategy');expect(fixture.debugElement.query(By.directive(SystemStub))).toBeNull();
    const tabs=fixture.nativeElement.querySelectorAll('[role=tab]') as NodeListOf<HTMLButtonElement>;
    expect(tabs.length).toBe(3);tabs[2].click();fixture.detectChanges();
    expect(fixture.componentInstance.selected()).toBe('system');expect(fixture.debugElement.query(By.directive(SystemStub))).not.toBeNull();
    expect(store.refreshAnalysis).not.toHaveBeenCalled();
  });
  it('preserves form and status instances across tab switches without mutations',()=>{
    const fixture=TestBed.createComponent(SettingsPageComponent);fixture.detectChanges();
    const strategy=fixture.debugElement.query(By.directive(StrategyStub)).componentInstance;
    fixture.componentInstance.select('system');fixture.detectChanges();const system=fixture.debugElement.query(By.directive(SystemStub)).componentInstance;
    fixture.componentInstance.select('instruments');fixture.detectChanges();fixture.componentInstance.select('system');fixture.detectChanges();
    expect(fixture.debugElement.query(By.directive(StrategyStub)).componentInstance).toBe(strategy);
    expect(fixture.debugElement.query(By.directive(SystemStub)).componentInstance).toBe(system);expect(store.refreshAnalysis).not.toHaveBeenCalled();
  });
  it('supports keyboard tab navigation and marks the active panel',()=>{
    const fixture=TestBed.createComponent(SettingsPageComponent);fixture.detectChanges();
    fixture.componentInstance.onTabKey(new KeyboardEvent('keydown',{key:'End'}));fixture.detectChanges();
    expect(fixture.componentInstance.selected()).toBe('system');
    const panel=fixture.nativeElement.querySelector('#settings-panel-system') as HTMLElement;expect(panel.hidden).toBeFalse();
    expect(fixture.nativeElement.querySelector('#settings-tab-system').getAttribute('aria-selected')).toBe('true');
    fixture.componentInstance.onTabKey(new KeyboardEvent('keydown',{key:'ArrowRight'}));expect(fixture.componentInstance.selected()).toBe('strategy');
  });
});
