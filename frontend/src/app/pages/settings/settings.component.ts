import { Component, inject } from '@angular/core';
import { Router } from '@angular/router';
import { MarketDataStore } from '../../services/market-data.store';
import { SettingsComponent } from '../../components/settings/settings.component';
import { StrategySettingsComponent } from '../../components/strategy-settings/strategy-settings.component';

@Component({
  selector: 'app-settings-page',
  standalone: true,
  imports: [SettingsComponent, StrategySettingsComponent],
  template: `
    <div class="settings-page">
      <header class="page-heading">
        <h1>Settings</h1>
        <p>Manage your trading analysis preferences and instrument watchlist.</p>
      </header>
      <div class="settings-panel">
        <app-strategy-settings (close)="goHome()" (updated)="store.refreshAnalysis()"></app-strategy-settings>
      </div>
      <div class="settings-panel">
        <app-settings (close)="goHome()" (updated)="store.refreshAnalysis()"></app-settings>
      </div>
    </div>
  `,
  styles: [`
    :host { display: block; min-width: 0; color: var(--text-primary); }
    .settings-page { box-sizing: border-box; display: grid; gap: 24px; width: 100%; max-width: 1280px; margin: 0 auto; padding: clamp(16px, 3vw, 32px); }
    .page-heading h1 { margin: 0; color: var(--text-primary); font-size: 1.75rem; font-weight: 650; letter-spacing: -0.025em; }
    .page-heading p { margin: 8px 0 0; color: var(--text-secondary); font-size: 0.9375rem; line-height: 1.6; }
    .settings-panel { min-width: 0; padding: 24px; border: 1px solid var(--border-color); border-radius: 12px; background: var(--card-bg); }
    @media (max-width: 600px) { .settings-page { gap: 16px; } .settings-panel { padding: 16px; } }
  `]
})
export class SettingsPageComponent {
  store = inject(MarketDataStore);
  private router = inject(Router);
  goHome() { this.router.navigate(['/']); }
}
