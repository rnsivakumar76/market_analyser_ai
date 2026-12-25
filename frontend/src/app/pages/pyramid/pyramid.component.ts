import { Component, inject } from '@angular/core';
import { Router } from '@angular/router';
import { PyramidManagerComponent } from '../../components/pyramid-manager/pyramid-manager.component';

@Component({
  selector: 'app-pyramid-page',
  standalone: true,
  imports: [PyramidManagerComponent],
  template: `<app-pyramid-manager (back)="goHome()"></app-pyramid-manager>`,
  styles: [`.pyramid-page { display: block; height: 100%; }`]
})
export class PyramidPageComponent {
  private router = inject(Router);
  goHome() { this.router.navigate(['/']); }
}
