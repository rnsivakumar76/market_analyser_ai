import { Component, inject } from '@angular/core';
import { Router } from '@angular/router';
import { MarketDataStore } from '../../services/market-data.store';
import { SignalScannerComponent } from '../../components/signal-scanner/signal-scanner.component';

@Component({
  selector: 'app-scanner-page',
  standalone: true,
  imports: [SignalScannerComponent],
  template: `<app-signal-scanner [instruments]="store.instruments()" (close)="goHome()"></app-signal-scanner>`
})
export class ScannerPageComponent {
  store = inject(MarketDataStore);
  private router = inject(Router);
  goHome() { this.router.navigate(['/']); }
}
