import { Component, inject } from '@angular/core';
import { Router } from '@angular/router';
import { TradeJournalComponent } from '../../components/trade-journal/trade-journal.component';

@Component({
  selector: 'app-journal-page',
  standalone: true,
  imports: [TradeJournalComponent],
  template: `<app-trade-journal (close)="goHome()"></app-trade-journal>`
})
export class JournalPageComponent {
  private router = inject(Router);
  goHome() { this.router.navigate(['/']); }
}
