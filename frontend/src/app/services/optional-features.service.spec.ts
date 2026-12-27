import { provideZonelessChangeDetection, signal } from '@angular/core';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router, UrlTree, provideRouter } from '@angular/router';
import { Observable, firstValueFrom, of } from 'rxjs';
import { OptionalFeaturesService, optionalFeatureGuard } from './optional-features.service';
import { MarketAnalyzerService } from './market-analyzer.service';
import { MarketDataStore } from './market-data.store';
import { AuthService } from './auth.service';
import { App } from '../app';
import { routes } from '../app.routes';
import { SettingsPageComponent } from '../pages/settings/settings.component';
import { StrategySettingsComponent } from '../components/strategy-settings/strategy-settings.component';
import { By } from '@angular/platform-browser';

const disabled = { scanner: false, policies: false, alerts: false, journal: false };

describe('Reversible optional features', () => {
  let features: OptionalFeaturesService;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [App], providers: [provideZonelessChangeDetection(),
      provideHttpClient(), provideHttpClientTesting(), provideRouter([]),
      { provide: AuthService, useValue: { isLoggedIn: true, user: signal(null), logout: jasmine.createSpy('logout') } },
      { provide: MarketDataStore, useValue: { init: jasmine.createSpy('init'), refreshAnalysis: jasmine.createSpy('refreshAnalysis') } },
    ] });
    features = TestBed.inject(OptionalFeaturesService);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  function load(flags = disabled) {
    features.load().subscribe();
    http.expectOne('/api/features').flush(flags);
  }

  it('fails closed before loading and shares a single capability request', () => {
    expect(features.flags()).toEqual(disabled);
    features.load().subscribe();
    features.load().subscribe();
    http.expectOne('/api/features').flush({ ...disabled, scanner: true });
    expect(features.flags().scanner).toBeTrue();
    expect(features.flags().journal).toBeFalse();
  });

  it('keeps optional modules disabled if capability verification fails', () => {
    features.load().subscribe();
    http.expectOne('/api/features').flush('Unavailable', { status: 503, statusText: 'Unavailable' });
    expect(features.flags()).toEqual(disabled);
  });

  it('hides all four desktop/mobile links without hiding Execution', () => {
    load();
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    for (const name of Object.keys(disabled)) expect(fixture.nativeElement.querySelector(`a[href="/${name}"]`)).toBeNull();
    expect(fixture.nativeElement.querySelector('a[href="/execution"]')).not.toBeNull();
  });

  it('keeps combined Settings available and redirects old Strategy bookmarks with optional features disabled', () => {
    load();
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelectorAll('a[href="/settings"]').length).toBe(2);
    expect(fixture.nativeElement.querySelector('a[href="/strategy"]')).toBeNull();
    expect(routes.find(route => route.path === 'settings')?.canMatch).toBeUndefined();
    const route = routes.find(route => route.path === 'strategy')!;
    expect(route.redirectTo).toBe('settings');
    expect(route.pathMatch).toBe('full');
    expect(route.canMatch).toBeUndefined();
  });

  it('renders saved Strategy and symbol controls together without changing settings or arming plans', () => {
    const fixture = TestBed.createComponent(SettingsPageComponent);
    fixture.detectChanges();
    http.expectOne('/api/instruments').flush({ instruments: [] });
    http.expectOne('/api/settings').flush({ conviction_threshold: 70, adx_threshold: 25,
      atr_multiplier_tp: 3, atr_multiplier_sl: 1.5, portfolio_value: 10000, risk_per_trade_percent: 0.25,
      aggressiveness_mode: 'conservative' });
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    expect(text).toContain('Manage Symbols');
    expect(text).toContain('Conviction Threshold');
    expect(text).toContain('Aggressiveness Profile');
    expect(text).toContain('Existing automation plans retain their saved rules');
    const strategy = fixture.debugElement.query(By.directive(StrategySettingsComponent)).componentInstance as StrategySettingsComponent;
    expect(strategy.settings().aggressiveness_mode).toBe('conservative');
    http.expectNone(request => request.method !== 'GET');
    expect(TestBed.inject(MarketDataStore).refreshAnalysis).not.toHaveBeenCalled();
    strategy.settings.update(value => ({ ...value, aggressiveness_mode: 'aggressive', conviction_threshold: 60,
      atr_multiplier_tp: 2, atr_multiplier_sl: 1 }));
    (fixture.nativeElement.querySelector('.save-btn') as HTMLButtonElement).click();
    const save = http.expectOne('/api/settings');
    expect(save.request.method).toBe('POST');
    expect(save.request.body).toEqual(strategy.settings());
    expect(TestBed.inject(MarketDataStore).refreshAnalysis).not.toHaveBeenCalled();
    save.flush({ message: 'Strategy settings updated successfully' });
    fixture.detectChanges();
    expect(TestBed.inject(MarketDataStore).refreshAnalysis).toHaveBeenCalledTimes(1);
    expect(fixture.nativeElement.textContent).toContain('Strategy settings saved');
    http.expectNone(request => request.url.includes('/automation/'));
  });

  it('shows Strategy save failures without recalculating or claiming success', () => {
    const fixture = TestBed.createComponent(SettingsPageComponent);
    fixture.detectChanges();
    http.expectOne('/api/instruments').flush({ instruments: [] });
    http.expectOne('/api/settings').flush({ conviction_threshold: 60, adx_threshold: 25,
      atr_multiplier_tp: 2, atr_multiplier_sl: 1, portfolio_value: 2000, risk_per_trade_percent: 1,
      aggressiveness_mode: 'aggressive' });
    fixture.detectChanges();
    (fixture.nativeElement.querySelector('.save-btn') as HTMLButtonElement).click();
    http.expectOne('/api/settings').flush({ detail: 'Settings storage unavailable' }, { status: 503, statusText: 'Unavailable' });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Cannot save Strategy settings. No recalculation was requested.');
    expect(fixture.nativeElement.textContent).toContain('HTTP 503');
    expect(fixture.nativeElement.textContent).not.toContain('Settings storage unavailable');
    expect(fixture.nativeElement.textContent).not.toContain('Strategy settings saved');
    expect(TestBed.inject(MarketDataStore).refreshAnalysis).not.toHaveBeenCalled();
  });

  it('blocks saving placeholder Strategy defaults when loading saved settings fails', () => {
    const fixture = TestBed.createComponent(SettingsPageComponent);
    fixture.detectChanges();
    http.expectOne('/api/instruments').flush({ instruments: [] });
    http.expectOne('/api/settings').flush({ detail: 'Cannot load saved rules' }, { status: 503, statusText: 'Unavailable' });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Cannot load saved Strategy settings. Reload before editing.');
    expect(fixture.nativeElement.textContent).toContain('HTTP 503');
    expect(fixture.nativeElement.textContent).not.toContain('Cannot load saved rules');
    expect((fixture.nativeElement.querySelector('.save-btn') as HTMLButtonElement).disabled).toBeTrue();
    const strategy = fixture.debugElement.query(By.directive(StrategySettingsComponent)).componentInstance as StrategySettingsComponent;
    strategy.save();
    http.expectNone(request => request.method === 'POST');
  });

  it('restores navigation when the server reenables a feature', () => {
    load({ ...disabled, scanner: true });
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelectorAll('a[href="/scanner"]').length).toBe(2);
    expect(fixture.nativeElement.querySelector('a[href="/journal"]')).toBeNull();
  });

  for (const name of Object.keys(disabled)) {
    it(`redirects a disabled /${name} bookmark rather than mounting its page`, async () => {
      load();
      const route = routes.find(route => route.path === name)!;
      expect(route.canMatch).toContain(optionalFeatureGuard);
      const result = await firstValueFrom(TestBed.runInInjectionContext(() => optionalFeatureGuard(route, [])) as Observable<boolean | UrlTree>);
      expect(TestBed.inject(Router).serializeUrl(result as UrlTree)).toBe('/');
    });
  }

  it('allows a reenabled page through the same guard', async () => {
    load({ ...disabled, journal: true });
    const result = await firstValueFrom(TestBed.runInInjectionContext(() => optionalFeatureGuard(routes.find(route => route.path === 'journal')!, [])) as Observable<boolean | UrlTree>);
    expect(result).toBeTrue();
  });
});

describe('Scanner suppression does not stop core analysis', () => {
  it('does not poll or trigger the optional scanner while disabled', () => {
    const analyzer = { getSignals: jasmine.createSpy('getSignals').and.returnValue(of({ signals: [] })),
      triggerSignalScan: jasmine.createSpy('triggerSignalScan') };
    TestBed.configureTestingModule({ providers: [provideZonelessChangeDetection(),
      { provide: MarketAnalyzerService, useValue: analyzer },
      { provide: OptionalFeaturesService, useValue: { flags: signal(disabled), load: () => of(disabled) } },
    ] });
    const store = TestBed.inject(MarketDataStore);
    spyOn(store, 'loadPreferences');
    spyOn<any>(store, 'startAutoRefresh');
    store.init();
    store.loadSignals();
    store.runSignalScan();
    expect(store.loadPreferences).toHaveBeenCalled();
    expect((store as any).startAutoRefresh).toHaveBeenCalled();
    expect(analyzer.getSignals).not.toHaveBeenCalled();
    expect(analyzer.triggerSignalScan).not.toHaveBeenCalled();
    store.ngOnDestroy();
  });
});
