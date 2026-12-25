import { Component, inject } from '@angular/core';
import { Router } from '@angular/router';
import { TradingPoliciesComponent } from '../../components/trading-policies/trading-policies.component';

@Component({
  selector: 'app-policies-page',
  standalone: true,
  imports: [TradingPoliciesComponent],
  template: `<app-trading-policies [show]="true" (close)="goHome()"></app-trading-policies>`
})
export class PoliciesPageComponent {
  private router = inject(Router);
  goHome() { this.router.navigate(['/']); }
}
