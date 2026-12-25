import { Component, inject } from '@angular/core';
import { Router } from '@angular/router';
import { GeopoliticalAnalysisComponent } from '../../components/geopolitical-analysis/geopolitical-analysis.component';

@Component({
  selector: 'app-geo-page',
  standalone: true,
  imports: [GeopoliticalAnalysisComponent],
  template: `<app-geopolitical-analysis (close)="goHome()"></app-geopolitical-analysis>`
})
export class GeoPageComponent {
  private router = inject(Router);
  goHome() { this.router.navigate(['/']); }
}
