import { Routes } from '@angular/router';
import { ResearchPageComponent } from './pages/research/research.component';
import { optionalFeatureGuard } from './services/optional-features.service';
import { TradingOverviewComponent } from './components/trading-overview/trading-overview.component';
import { AiIntelligencePageComponent } from './pages/ai-intelligence/ai-intelligence.component';
import { AnalystPageComponent } from './pages/analyst/analyst.component';
import { ExecutionPageComponent } from './pages/execution/execution.component';
import { JournalPageComponent } from './pages/journal/journal.component';
import { AlertsPageComponent } from './pages/alerts/alerts.component';
import { ScannerPageComponent } from './pages/scanner/scanner.component';
import { PoliciesPageComponent } from './pages/policies/policies.component';
import { SettingsPageComponent } from './pages/settings/settings.component';
import { ManualPageComponent } from './pages/manual/manual.component';
import { GeoPageComponent } from './pages/geo/geo.component';
import { CorrelationPageComponent } from './pages/correlation/correlation.component';
import { PyramidPageComponent } from './pages/pyramid/pyramid.component';

export const routes: Routes = [
  { path: '', component: TradingOverviewComponent, pathMatch: 'full' },
  { path: 'ai', component: AiIntelligencePageComponent },
  { path: 'analyst', component: AnalystPageComponent },
  { path: 'execution', component: ExecutionPageComponent },
  { path: 'research', component: ResearchPageComponent },
  { path: 'journal', component: JournalPageComponent, canMatch: [optionalFeatureGuard], data: { optionalFeature: 'journal' } },
  { path: 'alerts', component: AlertsPageComponent, canMatch: [optionalFeatureGuard], data: { optionalFeature: 'alerts' } },
  { path: 'scanner', component: ScannerPageComponent, canMatch: [optionalFeatureGuard], data: { optionalFeature: 'scanner' } },
  { path: 'policies', component: PoliciesPageComponent, canMatch: [optionalFeatureGuard], data: { optionalFeature: 'policies' } },
  { path: 'settings', component: SettingsPageComponent },
  { path: 'strategy', redirectTo: 'settings', pathMatch: 'full' },
  { path: 'manual', component: ManualPageComponent },
  { path: 'geo', component: GeoPageComponent },
  { path: 'correlation', component: CorrelationPageComponent },
  { path: 'pyramid', component: PyramidPageComponent },
  { path: '**', redirectTo: '' },
];
