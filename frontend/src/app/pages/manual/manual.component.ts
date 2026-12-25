import { Component, inject } from '@angular/core';
import { Router } from '@angular/router';
import { UserManualComponent } from '../../components/user-manual/user-manual.component';

@Component({
  selector: 'app-manual-page',
  standalone: true,
  imports: [UserManualComponent],
  template: `<app-user-manual (close)="goHome()"></app-user-manual>`
})
export class ManualPageComponent {
  private router = inject(Router);
  goHome() { this.router.navigate(['/']); }
}
