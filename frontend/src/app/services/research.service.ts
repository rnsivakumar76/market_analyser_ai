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
export interface SimulationSettings {
  acknowledged:true; capital:number; allocation:number; risk_pct:number; currency:string;
  contract_multiplier:number; unit_step:number; spread:number; slippage:number; commission_per_unit:number;
}
export interface SimulatedTrade {
  signal_time:string; entry_time:string; direction:string; reference_entry:number; raw_entry:number; entry:number;
  units:number; notional:number; risk_amount:number; stop:number; target:number; status:'open'|'closed';
  exit_time?:string|null; exit?:number|null; exit_reason?:string|null; ambiguous?:boolean;
  gross_pl?:number|null; costs:number; net_pl?:number|null; unrealized_pl?:number|null;
}
export interface SimulationState {
  binding:string; through:string; cash:number; position:SimulatedTrade|null;
  pending:{checked_at:string;plan:unknown}|null;closed_trades:number;last_bar:string|null;
}
export interface SimulationResult {
  methodology:string; settings:SimulationSettings; trades:SimulatedTrade[]; realized_pl:number;
  unrealized_pl:number|null; skipped:Record<string,number>; state:SimulationState; limitations:string[];
}
export interface ReplayRequest {
  symbol: string; mode: string; start: string; end: string; plan_id?: string;
  session: ReplaySession; candidate?: ReplayParameters; comparison_mode?: string;
  exclude_start?:boolean; allow_empty?:boolean; simulation?:SimulationSettings;
  simulation_states?:Partial<Record<'baseline'|'candidate'|'strategy',SimulationState>>;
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
  requested_start?:string;requested_end?:string;analysis_params?:Record<string,unknown>;
  simulation?:SimulationResult|null;candidate_simulation?:SimulationResult|null;
  chunks?:{run_id:string;start?:string;end?:string;coverage:ReplayResult['coverage'];dataset_ids:Record<string,string>}[];
}
export function mergeReplaySlices(previous:ReplayResult|null, next:ReplayResult):ReplayResult {
  const chunk={run_id:next.run_id,start:next.requested_start,end:next.requested_end,coverage:next.coverage,dataset_ids:next.dataset_ids};
  if (!previous) return {...next,chunks:[chunk],comparison:next.comparison.map(line=>`${next.requested_start??'Chunk'} → ${next.requested_end??''}: ${line}`),
    research_findings:next.research_findings?.map(line=>`${next.requested_start??'Chunk'} → ${next.requested_end??''}: ${line}`)};
  const context=(value:ReplayResult)=>JSON.stringify([value.source,value.source_version,value.mode,value.symbol,value.broker,value.environment,value.provider,value.baseline,value.candidate,value.baseline_session,value.analysis_params]);
  if (context(previous)!==context(next)) throw new Error('Frozen research source changed between chunks. Discard this incomplete run and restart.');
  const mergeSimulation=(a:SimulationResult|null|undefined,b:SimulationResult|null|undefined)=>{
    if (!a || !b) return b;
    const trades=new Map(a.trades.map(trade=>[trade.entry_time,trade]));b.trades.forEach(trade=>trades.set(trade.entry_time,trade));
    const skipped={...a.skipped};for(const [reason,count] of Object.entries(b.skipped)) skipped[reason]=(skipped[reason]||0)+count;
    return {...b,trades:[...trades.values()],skipped};
  };
  const priorPoints=previous.baseline_points.map(point=>point.reference_reached_later===false?{...point,reference_reached_later:null}:point);
  const points=[...priorPoints,...next.baseline_points];
  const inside=points.filter(point=>point.checks.some(check=>check.name==='Session' && check.status==='passed')).length;
  let coverage=next.session_coverage;
  if (previous.session_coverage && coverage) {
    const dates=[...new Set([...previous.session_coverage.local_dates_with_checks,...coverage.local_dates_with_checks])].sort();
    coverage={...coverage,total_checks:points.length,inside_session:inside,outside_session:points.length-inside,
      requested_start_local:previous.session_coverage.requested_start_local,local_dates_with_checks:dates,
      local_dates_without_checks:[...new Set([...previous.session_coverage.local_dates_without_checks,...coverage.local_dates_without_checks])].filter(date=>!dates.includes(date)).sort()};
  }
  return {...next,run_id:previous.run_id,requested_start:previous.requested_start,baseline_points:points,
    candidate_points:[...previous.candidate_points.map(point=>point.reference_reached_later===false?{...point,reference_reached_later:null}:point),...next.candidate_points],session_coverage:coverage,
    comparison:[...previous.comparison,...next.comparison.map(line=>`${next.requested_start} → ${next.requested_end}: ${line}`)],
    research_findings:[...(previous.research_findings??[]),...(next.research_findings??[]).map(line=>`${next.requested_start} → ${next.requested_end}: ${line}`)],
    simulation:mergeSimulation(previous.simulation,next.simulation),candidate_simulation:mergeSimulation(previous.candidate_simulation,next.candidate_simulation),
    strategy_comparison:next.strategy_comparison ? mergeReplaySlices(previous.strategy_comparison??null,next.strategy_comparison):null,
    coverage_warnings:[...new Set([...(previous.coverage_warnings??[]),...(next.coverage_warnings??[]),'Multi-chunk run: inspect each chunk coverage and dataset identity; no continuous coverage is assumed.'])],
    coverage:undefined,dataset_ids:{},chunks:[...(previous.chunks??[]),chunk]};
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
