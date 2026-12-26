import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';
import { UserManualComponent } from './user-manual.component';
import { SettingsComponent } from '../settings/settings.component';
import { MarketAnalyzerService } from '../../services/market-analyzer.service';

describe('Routed page presentation', () => {
  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [UserManualComponent, SettingsComponent], providers: [
      provideZonelessChangeDetection(), provideRouter([]),
      { provide: MarketAnalyzerService, useValue: { getInstruments: () => of({ instruments: [{ symbol: 'XAU', name: 'Gold' }] }) } },
    ] });
  });

  it('lets Settings and its symbol list grow with the page rather than a modal viewport', () => {
    const fixture = TestBed.createComponent(SettingsComponent);
    fixture.detectChanges();
    const panel = getComputedStyle(fixture.nativeElement.querySelector('.settings-modal'));
    const list = getComputedStyle(fixture.nativeElement.querySelector('.instruments-list'));
    expect(panel.maxWidth).toBe('none');
    expect(panel.boxShadow).toBe('none');
    expect(list.maxHeight).toBe('none');
    expect(list.overflowY).not.toBe('auto');
  });

  it('renders Manual as a flowing page with readable theme-based text', () => {
    const fixture = TestBed.createComponent(UserManualComponent);
    fixture.nativeElement.style.setProperty('--text-primary', '#202830');
    fixture.nativeElement.style.setProperty('--text-secondary', '#465360');
    fixture.detectChanges();
    const panel = getComputedStyle(fixture.nativeElement.querySelector('.modal-content'));
    expect(panel.maxWidth).toBe('none');
    expect(panel.boxShadow).toBe('none');
    expect(panel.overflowY).not.toBe('hidden');
    expect(getComputedStyle(fixture.nativeElement.querySelector('.title-group h2')).color).toBe('rgb(32, 40, 48)');
    expect(getComputedStyle(fixture.nativeElement.querySelector('.html-content')).color).toBe('rgb(70, 83, 96)');
    expect(getComputedStyle(fixture.nativeElement.querySelector('.content-area')).overflowY).not.toBe('auto');
  });
});
