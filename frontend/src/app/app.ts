import { Component, inject, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterOutlet, RouterLink, RouterLinkActive } from '@angular/router';
import { AuthService, User } from './services/auth.service';
import { ThemeService } from './services/theme.service';
import { MarketDataStore } from './services/market-data.store';
import { ThemeToggleComponent } from './components/theme-toggle/theme-toggle.component';
import { LoginComponent } from './components/login/login.component';
import { OptionalFeaturesService } from './services/optional-features.service';

/**
 * App shell — auth gate, top navigation and mobile bottom nav.
 * All market state lives in MarketDataStore; routed pages consume it.
 */
@Component({
  selector: 'app-root',
  standalone: true,
  imports: [CommonModule, RouterOutlet, RouterLink, RouterLinkActive, ThemeToggleComponent, LoginComponent],
  templateUrl: './app.html',
  styleUrl: './app.scss'
})
export class App implements OnInit {
  public authService = inject(AuthService);
  readonly features = inject(OptionalFeaturesService);
  private themeService = inject(ThemeService);
  private marketData = inject(MarketDataStore);

  ngOnInit() {
    this.themeService.setTheme(this.themeService.currentTheme());

    // Check for auth token in URL (from Google callback)
    const urlParams = new URLSearchParams(window.location.search);
    const token = urlParams.get('token');

    if (token) {
      const user: User = {
        id: urlParams.get('id') || '',
        name: urlParams.get('name') || '',
        email: urlParams.get('email') || '',
        picture: urlParams.get('picture') || ''
      };

      this.authService.setToken(token);
      this.authService.setUser(user);

      window.history.replaceState({}, document.title, window.location.pathname);
    }

    this.features.load().subscribe();
    if (this.authService.isLoggedIn) {
      this.marketData.init();
    }
  }
}
