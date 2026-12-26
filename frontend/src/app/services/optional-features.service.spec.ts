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
import { SettingsComponent } from '../components/settings/settings.component';

const disabled = { scanner: false, policies: false, alerts: false, journal: false };

describe('Reversible optional features', () => {
  let features: OptionalFeaturesService;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [App], providers: [provideZonelessChangeDetection(),
      provideHttpClient(), provideHttpClientTesting(), provideRouter([]),
      { provide: AuthService, useValue: { isLoggedIn: true, user: signal(null), logout: jasmine.createSpy('logout') } },
      { provide: MarketDataStore, useValue: { init: jasmine.createSpy('init') } },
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

  it('keeps Strategy navigation and its route available with every optional feature disabled', () => {
    load();
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('a[href="/strategy"]')?.textContent).toContain('Strategy');
    const route = routes.find(route => route.path === 'strategy')!;
    expect(route.component).toBeDefined();
    expect(route.canMatch).toBeUndefined();
  });

  it('makes Strategy settings reachable from the mobile-accessible Settings page', () => {
    const fixture = TestBed.createComponent(SettingsComponent);
    http.expectOne('/api/instruments').flush({ instruments: [] });
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('a[href="/strategy"]')?.textContent).toContain('Strategy settings');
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
