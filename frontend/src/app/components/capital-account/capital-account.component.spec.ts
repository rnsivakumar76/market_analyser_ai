import { provideZonelessChangeDetection, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { of, throwError } from 'rxjs';
import { CapitalAccountComponent } from './capital-account.component';
import { CapitalAccount, CapitalContext, CapitalMarket, CapitalMarketDetails, CapitalPositions, MarketAnalyzerService } from '../../services/market-analyzer.service';
import { ExecutionPageComponent } from '../../pages/execution/execution.component';
import { MarketDataStore } from '../../services/market-data.store';

const context: CapitalContext = { broker: 'capital', environment: 'practice', read_only: true, execution_enabled: false,
  account_id: 'capital-demo', currency: 'USD', checked_at: '2026-12-01T12:00:00Z' };
const account: CapitalAccount = { ...context, enabled: true, connected: true, balance: 10000, account_type: 'CFD',
  deposit: 10000, profit_loss: 0, available: 10000 };
const market: CapitalMarket = { epic: 'US500', name: 'S&P 500', instrument_type: 'INDICES', market_status: 'TRADEABLE', bid: 5000, offer: 5001 };
const details: CapitalMarketDetails = { ...context, market, instrument_currency: 'USD', min_deal_size: { value: 0.1, unit: 'POINTS' },
  max_deal_size: {}, min_size_increment: { value: 0.1, unit: 'POINTS' }, min_stop_or_profit_distance: {}, opening_hours: { zone: 'UTC' } };

describe('Capital demo read-only workspace', () => {
  let service: jasmine.SpyObj<MarketAnalyzerService>;
  beforeEach(() => {
    service = jasmine.createSpyObj('MarketAnalyzerService', ['getCapitalAccount', 'getCapitalPositions', 'searchCapitalMarkets', 'getCapitalMarket', 'discoverCapitalAccounts',
      'getPracticeAccount', 'getExecutionDecisions', 'changeAutomationPlan', 'closeManagedTrade', 'createAutomationPlan']);
    service.getCapitalAccount.and.returnValue(of(account));
    service.getCapitalPositions.and.returnValue(of({ ...context, positions: [] }));
    service.searchCapitalMarkets.and.returnValue(of({ ...context, markets: [market], truncated: false }));
    service.getCapitalMarket.and.returnValue(of(details));
    service.getPracticeAccount.and.returnValue(of({ connected: false, environment: 'live', owner_authorized: false, execution_enabled: false }));
    service.getExecutionDecisions.and.returnValue(of({ decisions: [] }));
    TestBed.configureTestingModule({ imports: [CapitalAccountComponent, ExecutionPageComponent], providers: [provideZonelessChangeDetection(),
      { provide: MarketAnalyzerService, useValue: service },
      { provide: MarketDataStore, useValue: { init: jasmine.createSpy('init'), instruments: signal([]) } },
    ] });
  });

  it('shows demo/read-only labels and never creates, arms or closes a position', () => {
    const fixture = TestBed.createComponent(CapitalAccountComponent);
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    expect(text).toContain('DEMO · READ ONLY');
    expect(text).toContain('USD / CFD');
    expect(text).toContain('10,000.00');
    expect(text).toContain('Execution unavailable');
    expect(text).toContain('does not pause');
    expect(service.getCapitalPositions).toHaveBeenCalledTimes(1);
    expect(service.createAutomationPlan).not.toHaveBeenCalled();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
    expect(service.closeManagedTrade).not.toHaveBeenCalled();
  });

  it('does not fetch positions or markets when the server is disabled or unconfigured', () => {
    service.getCapitalAccount.and.returnValue(of({ ...account, connected: false, enabled: false, error: 'Capital demo is disabled' }));
    const fixture = TestBed.createComponent(CapitalAccountComponent);
    fixture.detectChanges();
    fixture.componentInstance.search('Gold');
    expect(fixture.nativeElement.textContent).toContain('Capital demo is disabled');
    expect(service.getCapitalPositions).not.toHaveBeenCalled();
    expect(service.searchCapitalMarkets).not.toHaveBeenCalled();
  });

  it('searches Bitcoin through the USD shortcut without assuming an EPIC or placing orders', () => {
    const fixture = TestBed.createComponent(CapitalAccountComponent);
    fixture.detectChanges();
    const button = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>).find(item => item.textContent?.trim() === 'Bitcoin / USD')!;
    expect(button).toBeDefined();
    button.click();
    expect(service.searchCapitalMarkets).toHaveBeenCalledOnceWith('Bitcoin');
    expect(service.getCapitalMarket).not.toHaveBeenCalled();
    expect(service.createAutomationPlan).not.toHaveBeenCalled();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('discovers account IDs explicitly after a mismatch without connecting or loading positions', () => {
    service.getCapitalAccount.and.returnValue(of({ ...account, connected: false, account_id: null, error: 'Configured account mismatch' }));
    service.discoverCapitalAccounts.and.returnValue(of({ ...context, configured_account_id: 'DEMO-USD', active_account_id: 'api-123',
      accounts: [{ account_id: 'api-123', name: 'DEMO-USD', currency: 'USD', account_type: 'CFD', status: 'ENABLED', preferred: true, active: true }] }));
    const fixture = TestBed.createComponent(CapitalAccountComponent);
    fixture.detectChanges();
    expect(service.discoverCapitalAccounts).not.toHaveBeenCalled();
    const button = Array.from(fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>).find(item => item.textContent?.includes('Discover demo accounts'))!;
    expect(button.disabled).toBeFalse();
    button.click();
    fixture.detectChanges();
    expect(service.discoverCapitalAccounts).toHaveBeenCalledTimes(1);
    expect(fixture.nativeElement.textContent).toContain('api-123');
    expect(fixture.nativeElement.textContent).toContain('Configured and active IDs do not match');
    expect(fixture.nativeElement.textContent).toContain('CAPITAL_DEMO_ACCOUNT_ID');
    expect(fixture.componentInstance.account()?.connected).toBeFalse();
    expect(service.getCapitalPositions).not.toHaveBeenCalled();
    expect(service.searchCapitalMarkets).not.toHaveBeenCalled();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
  });

  it('does not permit discovery when the server switch is off', () => {
    service.getCapitalAccount.and.returnValue(of({ ...account, connected: false, enabled: false }));
    const fixture = TestBed.createComponent(CapitalAccountComponent);
    fixture.detectChanges();
    fixture.componentInstance.discover();
    expect(service.discoverCapitalAccounts).not.toHaveBeenCalled();
  });

  it('clears old discovery results and shows a failure instead of claiming verified IDs', () => {
    service.discoverCapitalAccounts.and.returnValues(of({ ...context, active_account_id: 'capital-demo', accounts: [] }),
      throwError(() => ({ error: { detail: 'Authentication cooldown' } })));
    const fixture = TestBed.createComponent(CapitalAccountComponent);
    fixture.detectChanges();
    fixture.componentInstance.discover();
    expect(fixture.componentInstance.discovery()).not.toBeNull();
    fixture.componentInstance.discover();
    fixture.detectChanges();
    expect(fixture.componentInstance.discovery()).toBeNull();
    expect(fixture.nativeElement.textContent).toContain('Authentication cooldown');
    expect(fixture.componentInstance.discovering()).toBeFalse();
  });

  it('uses broker-returned EPICs and contract rules, never an inferred OANDA mapping', () => {
    const fixture = TestBed.createComponent(CapitalAccountComponent);
    fixture.detectChanges();
    const component = fixture.componentInstance;
    component.search('S&P 500');
    expect(service.searchCapitalMarkets).toHaveBeenCalledWith('S&P 500');
    expect(service.getCapitalMarket).not.toHaveBeenCalled();
    component.inspect('SPX500_USD');
    expect(service.getCapitalMarket).not.toHaveBeenCalled();
    component.inspect('US500');
    fixture.detectChanges();
    expect(service.getCapitalMarket).toHaveBeenCalledWith('US500');
    expect(fixture.nativeElement.textContent).toContain('0.1 POINTS');
    expect(fixture.nativeElement.textContent).toContain('No sizing, protection compatibility, or execution approval');
  });

  it('does not manufacture profit or broker protection from missing position fields', () => {
    service.getCapitalPositions.and.returnValue(of({ ...context, positions: [{ deal_id: 'deal', epic: 'US500', name: 'S&P 500', direction: 'BUY', currency: 'USD',
      unrealized_pl: null, stop_loss: null, take_profit: null }] }));
    const fixture = TestBed.createComponent(CapitalAccountComponent);
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    expect(text).toContain('Unavailable — not assumed zero');
    expect(text).toContain('Not reported');
    expect(text).toContain('not confirmed protection');
  });

  it('retains last known positions with a stale warning when the next refresh fails', () => {
    const snapshot: CapitalPositions = { ...context, positions: [{ deal_id: 'deal', epic: 'US500', name: 'S&P 500', direction: 'BUY', unrealized_pl: 5 }] };
    service.getCapitalPositions.and.returnValues(of(snapshot), throwError(() => ({ error: { detail: 'Broker unavailable' } })));
    const fixture = TestBed.createComponent(CapitalAccountComponent);
    fixture.detectChanges();
    fixture.componentInstance.refresh();
    fixture.detectChanges();
    expect(fixture.componentInstance.positions()).toEqual(snapshot.positions);
    expect(fixture.nativeElement.textContent).toContain('last known, not current');
    expect(fixture.nativeElement.textContent).toContain('Broker unavailable');
  });

  it('rejects position snapshots belonging to another account', () => {
    service.getCapitalPositions.and.returnValue(of({ ...context, account_id: 'other', positions: [] }));
    const fixture = TestBed.createComponent(CapitalAccountComponent);
    fixture.detectChanges();
    expect(fixture.componentInstance.positionsError()).toContain('context mismatch');
    expect(fixture.componentInstance.positionsCheckedAt()).toBeNull();
  });

  it('mounts Capital only when selected without sending any OANDA mutations', async () => {
    const fixture = TestBed.createComponent(ExecutionPageComponent);
    fixture.detectChanges();
    await fixture.whenStable();
    expect(service.getCapitalAccount).not.toHaveBeenCalled();
    const selector = fixture.nativeElement.querySelector('select') as HTMLSelectElement;
    selector.value = 'capital';
    selector.dispatchEvent(new Event('change'));
    await fixture.whenStable();
    fixture.detectChanges();
    expect(service.getCapitalAccount).toHaveBeenCalledTimes(1);
    expect(fixture.nativeElement.querySelector('app-capital-account')).not.toBeNull();
    selector.value = 'oanda';
    selector.dispatchEvent(new Event('change'));
    await fixture.whenStable();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('app-capital-account')).toBeNull();
    expect(service.changeAutomationPlan).not.toHaveBeenCalled();
    expect(service.closeManagedTrade).not.toHaveBeenCalled();
  });
});

describe('Capital service HTTP boundary', () => {
  let service: MarketAnalyzerService;
  let http: HttpTestingController;
  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting()] });
    service = TestBed.inject(MarketAnalyzerService);
    http = TestBed.inject(HttpTestingController);
  });
  afterEach(() => http.verify());

  it('uses only owner-protected Capital read routes and never sends credentials from the browser', () => {
    service.discoverCapitalAccounts().subscribe();
    service.getCapitalAccount().subscribe();
    service.getCapitalPositions().subscribe();
    service.searchCapitalMarkets('EUR/USD').subscribe();
    service.getCapitalMarket('EURUSD').subscribe();
    for (const path of ['accounts/discovery', 'account', 'positions', 'markets', 'markets/EURUSD']) {
      const request = http.expectOne(req => req.url === '/api/capital/' + path);
      expect(request.request.method).toBe('GET');
      expect(request.request.body).toBeNull();
      expect(request.request.headers.has('X-CAP-API-KEY')).toBeFalse();
      expect(request.request.headers.has('CST')).toBeFalse();
      if (path === 'markets') expect(request.request.params.get('search')).toBe('EUR/USD');
      request.flush({});
    }
  });
});
