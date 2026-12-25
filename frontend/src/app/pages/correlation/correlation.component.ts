import { Component, inject } from '@angular/core';
import { Router } from '@angular/router';
import { MarketDataStore } from '../../services/market-data.store';
import { CorrelationModalComponent } from '../../components/correlation-modal/correlation-modal.component';

@Component({
  selector: 'app-correlation-page',
  standalone: true,
  imports: [CorrelationModalComponent],
  template: `
    @if (store.correlationData(); as data) {
      <app-correlation-modal [data]="data" (close)="goHome()"></app-correlation-modal>
    } @else {
      <div class="page-placeholder">Run an analysis on the dashboard first to generate correlation data.</div>
    }
  `,
  styles: [`.page-placeholder { padding: 40px; color: var(--text-secondary); text-align: center; }`]
})
export class CorrelationPageComponent {
  store = inject(MarketDataStore);
  private router = inject(Router);
  goHome() { this.router.navigate(['/']); }
}
