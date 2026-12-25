import { Component, inject } from '@angular/core';
import { Router } from '@angular/router';
import { MarketDataStore } from '../../services/market-data.store';
import { SmartAlertsComponent } from '../../components/smart-alerts/smart-alerts.component';

@Component({
  selector: 'app-alerts-page',
  standalone: true,
  imports: [SmartAlertsComponent],
  template: `<app-smart-alerts [instruments]="store.instruments()" (close)="goHome()"></app-smart-alerts>`
})
export class AlertsPageComponent {
  store = inject(MarketDataStore);
  private router = inject(Router);
  goHome() { this.router.navigate(['/']); }
}
