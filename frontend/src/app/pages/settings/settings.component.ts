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
    <app-strategy-settings (close)="goHome()" (updated)="store.refreshAnalysis()"></app-strategy-settings>
    <app-settings (close)="goHome()" (updated)="store.refreshAnalysis()"></app-settings>
  `
})
export class SettingsPageComponent {
  store = inject(MarketDataStore);
  private router = inject(Router);
  goHome() { this.router.navigate(['/']); }
}
