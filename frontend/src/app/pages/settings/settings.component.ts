import { Component, ElementRef, inject, signal } from '@angular/core';
import { SystemConfigurationComponent } from '../../components/system-configuration/system-configuration.component';
import { Router } from '@angular/router';
import { MarketDataStore } from '../../services/market-data.store';
import { SettingsComponent } from '../../components/settings/settings.component';
import { StrategySettingsComponent } from '../../components/strategy-settings/strategy-settings.component';

@Component({
  selector: 'app-settings-page',
  standalone: true,
  imports: [SettingsComponent, StrategySettingsComponent, SystemConfigurationComponent],
  template: `
    <div class="settings-page">
      <header class="page-heading">
        <h1>Settings</h1>
        <p>Manage Strategy and Instruments, and inspect what is configured for each trading environment.</p>
      </header>
      <nav class="settings-tabs" role="tablist" aria-label="Settings sections">
        @for (tab of tabs; track tab.id) {
          <button type="button" role="tab" [id]="'settings-tab-' + tab.id" [attr.aria-controls]="'settings-panel-' + tab.id" [attr.aria-selected]="selected() === tab.id" [tabIndex]="selected() === tab.id ? 0 : -1" (click)="select(tab.id)" (keydown)="onTabKey($event)">{{tab.label}}</button>
        }
      </nav>
      <div class="settings-panel" id="settings-panel-strategy" role="tabpanel" aria-labelledby="settings-tab-strategy" [hidden]="selected() !== 'strategy'">
        <app-strategy-settings (close)="goHome()" (updated)="store.refreshAnalysis()"></app-strategy-settings>
      </div>
      <div class="settings-panel" id="settings-panel-instruments" role="tabpanel" aria-labelledby="settings-tab-instruments" [hidden]="selected() !== 'instruments'">
        <app-settings (close)="goHome()" (updated)="store.refreshAnalysis()"></app-settings>
      </div>
      <div class="settings-panel" id="settings-panel-system" role="tabpanel" aria-labelledby="settings-tab-system" [hidden]="selected() !== 'system'">
        @if (statusOpened()) { <app-system-configuration></app-system-configuration> }
      </div>
    </div>
  `,
  styles: [`
    :host { display: block; min-width: 0; color: var(--text-primary); }
    .settings-page { box-sizing: border-box; display: grid; gap: 24px; width: 100%; max-width: 1280px; margin: 0 auto; padding: clamp(16px, 3vw, 32px); }
    .page-heading h1 { margin: 0; color: var(--text-primary); font-size: 1.75rem; font-weight: 650; letter-spacing: -0.025em; }
    .page-heading p { margin: 8px 0 0; color: var(--text-secondary); font-size: 0.9375rem; line-height: 1.6; }
    .settings-panel { min-width: 0; padding: 24px; border: 1px solid var(--border-color); border-radius: 12px; background: var(--card-bg); }
    .settings-tabs { display: flex; gap: 8px; flex-wrap: wrap; }
    .settings-tabs button { min-height: 44px; padding: 10px 16px; border: 1px solid var(--border-color); border-radius: 8px; background: var(--bg-tertiary); color: var(--text-secondary); cursor: pointer; }
    .settings-tabs button[aria-selected=true] { border-color: var(--accent-primary); color: var(--accent-primary); background: var(--card-bg); }
    .settings-tabs button:focus-visible { outline: 2px solid var(--accent-primary); outline-offset: 3px; }
    @media (max-width: 600px) { .settings-page { gap: 16px; } .settings-panel { padding: 16px; } }
  `]
})
export class SettingsPageComponent {
  store = inject(MarketDataStore);
  private router = inject(Router);
  private host = inject<ElementRef<HTMLElement>>(ElementRef);
  readonly tabs = [{id:'strategy',label:'Strategy'},{id:'instruments',label:'Instruments'},{id:'system',label:'System status & configuration'}] as const;
  selected = signal<'strategy'|'instruments'|'system'>('strategy');
  statusOpened = signal(false);
  select(tab:'strategy'|'instruments'|'system') { if(tab === 'system') this.statusOpened.set(true); this.selected.set(tab); }
  onTabKey(event:KeyboardEvent) {
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
    event.preventDefault();
    const index=this.tabs.findIndex(tab=>tab.id===this.selected());
    const next=event.key==='Home'?0:event.key==='End'?this.tabs.length-1:(index+(event.key==='ArrowRight'?1:-1)+this.tabs.length)%this.tabs.length;
    this.select(this.tabs[next].id);
    this.host.nativeElement.querySelector<HTMLButtonElement>(`#settings-tab-${this.selected()}`)?.focus();
  }
  goHome() { this.router.navigate(['/']); }
}
