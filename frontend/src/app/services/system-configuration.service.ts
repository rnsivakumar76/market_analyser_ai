import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../environments/environment';

export interface SystemConfigurationItem {
  key: string; label: string;
  state: 'enabled'|'disabled'|'configured'|'missing'|'not_checked'|'unsupported';
  detail: string; source: string | null;
}
export interface SystemTradingConfiguration {
  broker: 'oanda'|'capital'; environment: 'practice'|'live'; supported: boolean;
  items: SystemConfigurationItem[];
}
export interface SystemConfiguration {
  checked_at: string; read_only: true; level_policy_version: string;
  scopes: SystemTradingConfiguration[]; shared: SystemConfigurationItem[];
  limits: {risk_pct_max:number;aggregate_risk_pct_max:number;daily_loss_pct_max:number;
    open_positions_max:number;live_allocation_max:number;live_currency:string};
}
@Injectable({providedIn:'root'})
export class SystemConfigurationService {
  private http = inject(HttpClient);
  getConfiguration() {
    return this.http.get<SystemConfiguration>(`${environment.apiUrl}/system/configuration`);
  }
}
