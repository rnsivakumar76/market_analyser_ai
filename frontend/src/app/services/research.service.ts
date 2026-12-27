import { Injectable, inject, signal } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { environment } from '../../environments/environment';
import { AutomationPlan, StrategySettings } from './market-analyzer.service';

export type ReplayParameters = Pick<StrategySettings, 'conviction_threshold' | 'adx_threshold' | 'atr_multiplier_tp' | 'atr_multiplier_sl' | 'aggressiveness_mode'>;
export interface ReplaySession { timezone: string; weekdays: number[]; start_time: string; end_time: string; direction: string; minimum_quality: number; }
export interface ReplayPoint {
  checked_at: string; price: number; score: number | null; adx: number | null; quality: number | null;
  direction: string; result: 'blocked' | 'incomplete'; reasons: string[];
  entry_blockers?: string[]; entry_distance?: number|null; entry_tolerance?: number|null; effective_conviction_threshold?: number|null; reference_reached_later?: boolean|null;
  checks: {name: string; status: 'passed' | 'blocked' | 'unknown'; detail: string}[];
}
export interface ReplayRequest {
  symbol: string; mode: string; start: string; end: string; plan_id?: string;
  session: ReplaySession; candidate?: ReplayParameters; comparison_mode?: string;
}
export interface ReplaySessionCoverage {
  total_checks: number; inside_session: number; outside_session: number;
  requested_start_local: string; requested_end_local: string;
  local_dates_with_checks: string[]; local_dates_without_checks: string[];
}
export interface ReplayResult {
  run_id: string; methodology: string; source: string; source_version: number | null;
  symbol: string; mode: string; broker: string; environment: string; baseline: ReplayParameters;
  candidate: ReplayParameters | null; baseline_session: ReplaySession; provider: string;
  dataset_ids: Record<string, string>; limitations: string[];
  coverage_warnings?: string[]; research_findings?: string[]; timeframes?: Record<string,string>; strategy_comparison?: ReplayResult|null; session_coverage?: ReplaySessionCoverage;
  coverage?: Record<string,{timeframe:string;first_candle:string;last_candle:string;completed_warmup_bars:number;evaluation_bars:number;largest_opening_gap_seconds:number|null;gap_assessment?:string}>;
  baseline_points: ReplayPoint[]; candidate_points: ReplayPoint[]; comparison: string[];
}
export interface ResearchDraft { plan: AutomationPlan; parameters: ReplayParameters; }
export function replayParameters(settings: StrategySettings): ReplayParameters {
  return {conviction_threshold: settings.conviction_threshold, adx_threshold: settings.adx_threshold,
    atr_multiplier_tp: settings.atr_multiplier_tp, atr_multiplier_sl: settings.atr_multiplier_sl,
    aggressiveness_mode: settings.aggressiveness_mode};
}
@Injectable({providedIn: 'root'})
export class ResearchDraftStore {
  readonly draft = signal<ResearchDraft | null>(null);
}
@Injectable({providedIn: 'root'})
export class ResearchService {
  private http = inject(HttpClient);
  replay(body: ReplayRequest, broker: string, environmentName: string) {
    return this.http.post<ReplayResult>(`${environment.apiUrl}/research/replay`, body,
      {params: new HttpParams().set('broker', broker).set('environment', environmentName)});
  }
  apply(expected: ReplayParameters, candidate: ReplayParameters, broker: string, environmentName: string) {
    return this.http.post(`${environment.apiUrl}/research/apply`, {expected, candidate, confirm: true},
      {params: new HttpParams().set('broker', broker).set('environment', environmentName)});
  }
}
