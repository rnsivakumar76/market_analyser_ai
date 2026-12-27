import { Component, provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { throwError } from 'rxjs';
import { AnalystPageComponent } from './analyst.component';
import { DashboardPageComponent } from '../dashboard/dashboard.component';
import { TradingOverviewComponent } from '../../components/trading-overview/trading-overview.component';
import { MarketAnalyzerService } from '../../services/market-analyzer.service';
import { routes } from '../../app.routes';

@Component({ selector:'app-dashboard-page', standalone:true, template:'<input aria-label="Analysis view state" />' })
class AnalysisStub {}

describe('Dashboard and Analyst separation', () => {
  beforeEach(() => {
    TestBed.configureTestingModule({ imports:[AnalystPageComponent], providers:[provideZonelessChangeDetection(),
      {provide:MarketAnalyzerService,useValue:{getWeeklyReport:() => throwError(() => ({status:404}))}}] });
    TestBed.overrideComponent(AnalystPageComponent,{remove:{imports:[DashboardPageComponent]},add:{imports:[AnalysisStub]}});
  });
  it('routes the dashboard to the trading overview and keeps Analyst separate', () => {
    expect(routes.find(route => route.path === '')?.component).toBe(TradingOverviewComponent);
    expect(routes.find(route => route.path === 'analyst')?.component).toBe(AnalystPageComponent);
  });
  it('opens Market Analysis by default without embedding account/trading content', () => {
    const fixture = TestBed.createComponent(AnalystPageComponent); fixture.detectChanges();
    expect(fixture.componentInstance.view()).toBe('market');
    expect(fixture.nativeElement.querySelector('section[aria-label="Market Analysis"]').hidden).toBeFalse();
    expect(fixture.nativeElement.querySelector('.analyst-page').hidden).toBeTrue();
    expect(fixture.nativeElement.querySelector('app-trading-overview')).toBeNull();
  });
  it('retains analysis view state while switching to the weekly report and back', () => {
    const fixture = TestBed.createComponent(AnalystPageComponent); fixture.detectChanges();
    const input = fixture.nativeElement.querySelector('input') as HTMLInputElement; input.value = 'selected instrument';
    const buttons = fixture.nativeElement.querySelectorAll('.analyst-sections button') as NodeListOf<HTMLButtonElement>;
    buttons[1].click(); fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.analyst-page').hidden).toBeFalse();
    expect(fixture.nativeElement.querySelector('.analyst-page').textContent).toContain('No weekly report yet');
    buttons[0].click(); fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('input')).toBe(input);
    expect(input.value).toBe('selected instrument');
    expect(buttons[0].getAttribute('aria-pressed')).toBe('true');
  });
});
