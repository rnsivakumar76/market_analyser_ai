import { Component, inject } from '@angular/core';
import { Router } from '@angular/router';
import { MarketDataStore } from '../../services/market-data.store';
import { StrategySettingsComponent } from '../../components/strategy-settings/strategy-settings.component';

@Component({
  selector: 'app-strategy-page',
  standalone: true,
  imports: [StrategySettingsComponent],
  template: `<app-strategy-settings (close)="goHome()" (updated)="store.runAnalysis()"></app-strategy-settings>`
})
export class StrategyPageComponent {
  store = inject(MarketDataStore);
  private router = inject(Router);
  goHome() { this.router.navigate(['/']); }
}
