import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';
import { UserManualComponent } from './user-manual.component';
import { SettingsComponent } from '../settings/settings.component';
import { MarketAnalyzerService } from '../../services/market-analyzer.service';
import { MarketDataStore } from '../../services/market-data.store';
import { SettingsPageComponent } from '../../pages/settings/settings.component';

describe('Routed page presentation', () => {
  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [UserManualComponent, SettingsComponent], providers: [
      provideZonelessChangeDetection(), provideRouter([]),
      { provide: MarketAnalyzerService, useValue: {
        getInstruments: () => of({ instruments: [{ symbol: 'XAU', name: 'Gold' }] }),
        getSettings: () => of({ conviction_threshold: 60, adx_threshold: 25, aggressiveness_mode: 'aggressive',
          atr_multiplier_tp: 2, atr_multiplier_sl: 1, portfolio_value: 2000, risk_per_trade_percent: 1 }),
      } },
      { provide: MarketDataStore, useValue: { refreshAnalysis: jasmine.createSpy('refreshAnalysis') } },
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

  for (const width of [375, 1280]) {
    for (const color of ['#202830', '#e8edf4']) {
      it(`aligns tabbed Settings panels without modal styling or overflow at ${width}px with ${color} text`, () => {
        const fixture = TestBed.createComponent(SettingsPageComponent);
        fixture.detectChanges();
        const frame = document.createElement('iframe');
        frame.style.cssText = `position:absolute;left:-10000px;width:${width}px;height:1000px;border:0;`;
        document.body.appendChild(frame);
        try {
          const doc = frame.contentDocument!;
          for (const style of Array.from(document.querySelectorAll('style'))) doc.head.appendChild(style.cloneNode(true));
          doc.documentElement.style.setProperty('--text-primary', color);
          doc.documentElement.style.setProperty('--text-secondary', color);
          doc.body.style.margin = '0';
          doc.documentElement.style.overflowY = 'scroll';
          doc.body.appendChild(fixture.nativeElement.cloneNode(true));
          const panels = Array.from(doc.querySelectorAll('.settings-panel')) as HTMLElement[];
          expect(panels.length).toBe(3);
          expect(panels[0].hidden).toBeFalse();
          expect(panels[1].hidden).toBeTrue();
          expect(panels[2].hidden).toBeTrue();
          expect(doc.querySelectorAll('[role=tab]').length).toBe(3);
          const strategyPanel = panels[0].getBoundingClientRect();
          const strategy = doc.querySelector('.modal-content') as HTMLElement;
          const symbols = doc.querySelector('.settings-modal') as HTMLElement;
          const strategyWidth = strategy.getBoundingClientRect().width;
          panels[0].hidden = true; panels[1].hidden = false;
          expect(strategyPanel.left).toBe(panels[1].getBoundingClientRect().left);
          expect(strategyPanel.width).toBe(panels[1].getBoundingClientRect().width);
          expect(strategyWidth).toBe(symbols.getBoundingClientRect().width);
          expect(symbols.getBoundingClientRect().width).toBeGreaterThan(0);
          expect(doc.documentElement.scrollWidth).toBeLessThanOrEqual(width);
          panels[0].hidden = false; panels[1].hidden = true;
          expect(frame.contentWindow!.getComputedStyle(strategy).boxShadow).toBe('none');
          expect(frame.contentWindow!.getComputedStyle(strategy).maxWidth).toBe('none');
          const headings = Array.from(doc.querySelectorAll('h2'));
          expect(frame.contentWindow!.getComputedStyle(headings[0]).fontSize).toBe(frame.contentWindow!.getComputedStyle(headings[1]).fontSize);
          expect(frame.contentWindow!.getComputedStyle(headings[0]).color).toBe(frame.contentWindow!.getComputedStyle(headings[1]).color);
          const cards = Array.from(doc.querySelectorAll('.risk-section')).map(card => card.getBoundingClientRect());
          expect(new Set(cards.map(card => card.left)).size).toBe(width < 1000 ? 1 : 3);
          if (width < 1000) {
            expect(cards[0].bottom).toBeLessThanOrEqual(cards[1].top);
            expect(cards[1].bottom).toBeLessThanOrEqual(cards[2].top);
          } else {
            expect(cards[0].top).toBe(cards[1].top);
            expect(cards[1].top).toBe(cards[2].top);
          }
          expect(doc.documentElement.scrollWidth).toBeLessThanOrEqual(width);
          expect(doc.querySelectorAll('h1').length).toBe(1);
          expect(doc.querySelector('.save-btn')).not.toBeNull();
          expect(doc.querySelector('.add-btn')).not.toBeNull();
        } finally {
          frame.remove();
        }
      });
    }
  }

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
