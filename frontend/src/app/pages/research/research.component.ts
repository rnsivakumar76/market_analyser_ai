import { Component, OnInit, OnDestroy, inject, signal, computed } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { Subject, forkJoin, takeUntil, timeout, finalize } from 'rxjs';
import { MarketAnalyzerService, AutomationPlan, StrategySettings } from '../../services/market-analyzer.service';
import { ResearchService, ResearchDraftStore, ReplayParameters, ReplayPoint, ReplayResult, ReplaySession, replayParameters } from '../../services/research.service';
import { apiErrorMessage } from '../../services/api-error';

@Component({
  selector: 'app-research-page', standalone: true, imports: [CommonModule, FormsModule],
  template: `
  <section class="research-page">
    <header><span class="eyebrow">Research · no trading authorization</span><h1>Strategy Replay</h1>
      <p>Investigate missed entries and compare a research copy of your parameters.</p></header>
    <p class="notice">Price-signal reconstruction, not a full execution backtest. Historical news, account exposure and broker quotes are unknown. An incomplete check is not a valid trade.</p>
    <div class="panel">
      <h2>1. Select a frozen baseline</h2>
      <div class="grid">
        <label>Workspace<select [(ngModel)]="workspace" (ngModelChange)="loadWorkspace()" [disabled]="loading() || busy() || applying()">
          <option value="capital:practice">Capital · Demo</option><option value="oanda:practice">OANDA · Practice</option><option value="oanda:live">OANDA · Live research</option></select></label>
        <label>Strategy source<select [(ngModel)]="planId" (ngModelChange)="selectSource()" [disabled]="!loaded() || busy() || applying()">
          <option value="">Current shared Strategy defaults</option>@for (plan of plans(); track plan.plan_id) {
          <option [value]="plan.plan_id">{{plan.name}} · {{plan.symbol}} · v{{plan.version}} · {{plan.state}}</option>}</select></label>
        <label>Instrument<input [(ngModel)]="symbol" (ngModelChange)="invalidate()" [disabled]="!!planId || busy() || applying()" maxlength="12"></label>
        <label>Strategy mode<select [(ngModel)]="mode" (ngModelChange)="invalidate()" [disabled]="!!planId || busy() || applying()">
          <option value="long_term">Long-term · monthly / weekly / daily</option><option value="short_term">Short-term · daily / 4h / hourly</option><option value="intraday">Intraday · 4h / hourly / 15m</option></select></label>
        <label>Compare a different strategy (research only)<select [(ngModel)]="comparisonMode" (ngModelChange)="invalidate()" [disabled]="busy() || applying()"><option value="">Not run</option><option value="short_term">Short-term</option><option value="intraday">Intraday</option><option value="long_term">Long-term</option></select></label>
        <label>Period<select aria-label="Replay period" [(ngModel)]="period" (ngModelChange)="selectPeriod()" [disabled]="busy() || applying()">
          @for (preset of periods; track preset.hours) { <option [value]="preset.hours" [disabled]="preset.hours > maxPeriodHours()">{{preset.label}}{{preset.hours > maxPeriodHours() ? ' — exceeds current replay limit' : ''}}</option> }
          <option value="custom">Custom dates</option></select></label>
        @if (period === 'custom') {
          <label>From · UTC<input type="datetime-local" [(ngModel)]="start" (ngModelChange)="invalidate()" [disabled]="busy() || applying()"></label>
          <label>To · UTC<input type="datetime-local" [(ngModel)]="end" (ngModelChange)="invalidate()" [disabled]="busy() || applying()"></label>
        }
      </div>
      <p class="muted">Selected interval · UTC: {{start}} → {{end}}. Presets refresh when you run and end within the last two minutes to avoid double-counting candle boundaries. Missing history is never replaced with older dates.</p>

      <p class="muted">Up to 64 execution-candle closes per run; choose a shorter interval for Intraday. Data availability depends on the configured analysis provider, not the selected execution broker.</p>
      <div class="grid">
        <label>Session timezone<input [(ngModel)]="session.timezone" (ngModelChange)="invalidate()" [disabled]="!!planId || busy() || applying()"></label>
        <label>Session starts<input type="time" [(ngModel)]="session.start_time" (ngModelChange)="invalidate()" [disabled]="!!planId || busy() || applying()"></label>
        <label>Session ends<input type="time" [(ngModel)]="session.end_time" (ngModelChange)="invalidate()" [disabled]="!!planId || busy() || applying()"></label>
        <label>Minimum quality<input type="number" min="0" max="100" [(ngModel)]="session.minimum_quality" (ngModelChange)="invalidate()" [disabled]="!!planId || busy() || applying()"></label>
      </div>
      <p class="muted">Days: {{session.weekdays.join(', ')}} (Mon=0). Direction: {{session.direction}}. Saved-plan sessions are preserved. Without a saved plan, research uses every day / either direction.</p>
      <button class="primary" (click)="run(false)" [disabled]="!loaded() || busy() || applying()">{{busy() ? 'Replaying…' : 'Run baseline replay'}}</button>
    </div>
    @if (error()) { <p class="error" role="alert">{{error()}}</p> }
    @if (feedback()) { <p class="notice" role="status">{{feedback()}}</p> }
    @if (loaded()) {
    <div class="panel">
      <h2>2. Compare candidate parameters</h2><p>These are manual research variations—not optimized recommendations. No allocation or risk limits can be changed here.</p>
      <div class="table-wrap"><table><thead><tr><th>Shared Strategy parameter</th><th>Baseline</th><th>Research candidate</th></tr></thead><tbody>
        @for (field of fields; track field.key) { <tr><th>{{field.label}}</th><td>{{baseline()[field.key]}}</td><td><input type="number" [attr.aria-label]="field.label" [min]="field.min" [max]="field.max" [step]="field.step" [(ngModel)]="candidate[field.key]" (ngModelChange)="invalidate()" [disabled]="busy() || applying()"></td></tr> }
        <tr><th>Aggressiveness</th><td>{{baseline().aggressiveness_mode}}</td><td><select aria-label="Candidate aggressiveness" [(ngModel)]="candidate.aggressiveness_mode" (ngModelChange)="invalidate()" [disabled]="busy() || applying()"><option value="conservative">Conservative</option><option value="balanced">Balanced</option><option value="aggressive">Aggressive</option></select></td></tr>
      </tbody></table></div>
      <button (click)="resetCandidate()" [disabled]="busy() || applying()">Reset candidate</button>
      <button class="primary" (click)="run(true)" [disabled]="busy() || applying()">Run comparison</button>
      <p class="muted">Session, direction and minimum quality stay fixed in this first comparison version. Changing the candidate invalidates previous results.</p>
    </div> }
    @if (result(); as replay) {
    <div class="panel">
      <section aria-label="Rules not met">
        <h2>Rules not met</h2>
        <p>{{blockedCount()}} of {{replay.baseline_points.length}} available baseline checks had blockers. These are replay checks—not recorded worker decisions or trades.</p>
        @for (rule of ruleSummary(); track rule.name) {
          <p><strong>{{rule.name}}</strong> — {{rule.blocked}} blocked / {{rule.passed}} passed / {{rule.unknown}} unknown of {{replay.baseline_points.length}} checks. @if (rule.detail) { {{rule.detail}} }</p>
        }
        <p class="notice">Evidence limited: {{replay.baseline_points.length}} checks available. @if (replay.coverage_warnings?.length) { Coverage warnings present; do not infer decisions in missing periods. } Historical broker/account eligibility is unknown. Passing reconstructed rules does not establish an executable trade.</p>
      </section>
      <details><summary>View data coverage and session details</summary>
      @for (warning of replay.coverage_warnings; track warning) { <p class="notice" role="alert">{{warning}}</p> }
      @if (!replay.source_version) { <p class="notice">Current shared Strategy research—not a saved-plan replay. Session and timezone may differ from your enabled plan.</p> }
      <h3>Actual data coverage · UTC</h3>
      @for (entry of replay.coverage | keyvalue; track entry.key) { <p>{{entry.key}} · {{entry.value.timeframe}}: {{entry.value.first_candle}} → {{entry.value.last_candle}} · warmup {{entry.value.completed_warmup_bars}} · evaluation {{entry.value.evaluation_bars}} · largest opening gap {{entry.value.largest_opening_gap_seconds}} seconds · {{entry.value.gap_assessment || 'none observed'}}</p> }
      @if (replay.session_coverage; as sessionCoverage) {
        <h3>Session coverage · {{replay.baseline_session.timezone}}</h3>
        <p><strong>{{sessionCoverage.inside_session}} of {{sessionCoverage.total_checks}} checks inside the configured session</strong> ({{replay.baseline_session.start_time}}–{{replay.baseline_session.end_time}}). Requested local interval: {{sessionCoverage.requested_start_local | date:'MMM d, HH:mm':replay.baseline_session.timezone}} → {{sessionCoverage.requested_end_local | date:'MMM d, HH:mm':replay.baseline_session.timezone}}.</p>
        <p>Plan-local dates with checks: {{sessionCoverage.local_dates_with_checks.join(', ') || 'None'}}</p>
        <p>Plan-local dates without checks: {{sessionCoverage.local_dates_without_checks.join(', ') || 'None'}}. Closure versus missing provider data remains unverified.</p>
      }
      </details>
      <details><summary>View check-by-check details and chart</summary>
      <h2>Decision timeline · {{replay.source}} @if (replay.source_version) { · v{{replay.source_version}} }</h2>
      <p>{{replay.symbol}} · {{replay.mode}} · {{replay.broker}} / {{replay.environment}} · provider {{replay.provider}}</p>
      <div class="metrics"><div><strong>{{replay.baseline_points.length}}</strong><span>Candle-close checks</span></div><div><strong>{{replay.session_coverage?.inside_session ?? 'Unknown'}}/{{replay.session_coverage?.total_checks ?? replay.baseline_points.length}}</strong><span>Checks inside session</span></div><div><strong>{{blockedCount()}}</strong><span>Baseline blocked checks</span></div><div><strong>Not evaluated</strong><span>Fills, costs and profitability</span></div></div>
      <svg viewBox="0 0 800 180" role="img" aria-label="Historical execution candle closing prices"><polyline [attr.points]="chartPoints()" fill="none" stroke="currentColor" stroke-width="2"/></svg>
      <p class="muted">Chart shows sampled candle-close prices; not intrabar highs/lows or broker fills. All timeline times below are UTC.</p>
      <div class="table-wrap"><table><thead><tr><th>UTC check</th><th>Plan-local check</th><th>Close</th><th>Baseline score / ADX / quality</th><th>Baseline</th><th>Candidate</th><th></th></tr></thead><tbody>
        @for (point of replay.baseline_points; track point.checked_at; let i = $index) { <tr><td>{{point.checked_at | date:'MMM d HH:mm':'UTC'}}</td><td>{{point.checked_at | date:'MMM d HH:mm':replay.baseline_session.timezone}}</td><td>{{point.price | number:'1.2-4'}}</td><td>{{point.score}} / {{point.adx | number:'1.0-1'}} / {{point.quality}}</td><td>{{point.result}}</td><td>{{replay.candidate_points[i]?.result || 'Not run'}}</td><td><button (click)="selectedIndex.set(i)">Explain</button></td></tr> }
      </tbody></table></div>
      @if (selectedPoint(); as point) {
        <h3>Baseline · {{point.checked_at | date:'medium':'UTC'}} UTC · {{point.checked_at | date:'MMM d, HH:mm':replay.baseline_session.timezone}} {{replay.baseline_session.timezone}}</h3>
        @if (point.effective_conviction_threshold !== null && point.effective_conviction_threshold !== undefined) { <p><strong>Effective conviction threshold:</strong> {{point.effective_conviction_threshold}}; baseline setting {{replay.baseline.conviction_threshold}}.</p> }
        @for (check of point.checks; track check.name) { <p><strong>{{check.status | uppercase}} · {{check.name}}</strong> — {{check.detail}}</p> }
        <h3>Exact signal blockers</h3>@for (blocker of point.entry_blockers; track $index) { <p>{{blocker}}</p> }
        <p>Entry-reference distance: {{point.entry_distance}} · allowed price distance: {{point.entry_tolerance}}. Later reference touch: {{point.reference_reached_later === null || point.reference_reached_later === undefined ? 'Unknown / no later completed candles' : point.reference_reached_later ? 'Yes' : 'Not observed'}}. Hindsight only—not a fill or an entry signal.</p>
        <details><summary>Signal evidence</summary>@for (reason of point.reasons; track $index) { <p>{{reason}}</p> }</details>
        @if (replay.candidate_points[selectedIndex()]; as other) { <h3>Candidate · same timestamp</h3>@for (check of other.checks; track check.name) { <p><strong>{{check.status | uppercase}} · {{check.name}}</strong> — {{check.detail}}</p> } }
      }
      @if (replay.strategy_comparison; as different) {
        <h3>Different strategy comparison · {{different.mode}}</h3><p class="notice">Same baseline parameter snapshot, session and UTC interval; different timeframes and check frequency. This is not a parameter improvement, profitability test or change to your saved plan. No apply action is provided for this strategy.</p>
        @for (warning of different.coverage_warnings; track warning) { <p class="notice">{{warning}}</p> }
        <p>{{different.baseline_points.length}} completed-candle checks; {{different.session_coverage?.inside_session ?? 'unknown'}} inside the configured session. Compare only overlapping data coverage; check counts are not trade counts.</p>
        <div class="table-wrap"><table><thead><tr><th>UTC check</th><th>Direction</th><th>Score / ADX / quality</th><th>Result & blockers</th></tr></thead><tbody>
          @for (other of different.baseline_points; track other.checked_at) { <tr><td>{{other.checked_at | date:'MMM d HH:mm':'UTC'}}</td><td>{{other.direction}}</td><td>{{other.score}} / {{other.adx}} / {{other.quality}}</td><td>{{other.result}}@for (check of other.checks; track check.name) { <p>{{check.name}}: {{check.status}} · {{check.detail}}</p> }</td></tr> }
        </tbody></table></div>
      }
      </details>
      <details><summary>View strategy research diagnostics</summary>
      <h3>Strategy research diagnostics</h3>
      @for (line of replay.research_findings; track line) { <p class="notice">{{line}}</p> }
      @for (line of replay.comparison; track line) { <p class="notice">{{line}}</p> }
      <details><summary>Coverage, dataset identities and limitations</summary><p>Run {{replay.run_id}} · {{replay.methodology}}</p>@for (entry of replay.dataset_ids | keyvalue; track entry.key) { <p class="identity">{{entry.key}}: {{entry.value}}</p> }@for (line of replay.limitations; track line) { <p>{{line}}</p> }</details>
      </details>
      <button (click)="download()">Download replay evidence</button>
      @if (replay.candidate) { <button class="primary" (click)="review.set(true); acknowledged = false" [disabled]="applying()">Review & apply parameters…</button> }
    </div> }
    @if (review() && result()?.candidate) {
    <div class="panel review" role="region" aria-label="Review parameter changes">
      <h2>3. Review & apply</h2><p class="notice">In-sample, incomplete reconstruction. This is not evidence of a profitable strategy.</p>
      <p>Review both the replay source and the shared defaults that will actually be replaced.</p>
      @for (field of fields; track field.key) { <p>{{field.label}} — replay baseline {{result()!.baseline[field.key]}}; current shared {{shared?.[field.key]}} → candidate {{result()!.candidate![field.key]}}</p> }
      <p>Aggressiveness — replay baseline {{result()!.baseline.aggressiveness_mode}}; current shared {{shared?.aggressiveness_mode}} → candidate {{result()!.candidate!.aggressiveness_mode}}</p>
      <p>Saving updates shared Strategy defaults for analysis and newly saved plans. Existing plan snapshots are not rewritten. Existing enabled plans may pause when they detect changed shared settings. Session and minimum quality are not changed.</p>
      <p>Allocation and risk percentages remain unchanged. No plan will be enabled or order submitted.</p>
      <label class="ack"><input type="checkbox" [(ngModel)]="acknowledged" [disabled]="applying()"> I understand this changes shared defaults and the research is not independently validated.</label>
      <button (click)="review.set(false)" [disabled]="applying()">Cancel</button>
      <button class="primary" (click)="apply()" [disabled]="!acknowledged || applying()">{{applying() ? 'Saving…' : 'Save shared Strategy defaults'}}</button>
      @if (selectedPlan()) { <button (click)="prepareDraft()" [disabled]="!acknowledged || applying()">Open same-account unsaved draft</button><p class="muted">Draft creation requires current shared defaults to match the candidate. Original plans are not paused automatically; review overlapping enabled plans in Execution. Saving and enabling remain separate actions.</p> }
    </div> }
  </section>`,
  styles: [`
    .research-page{max-width:1200px;margin:0 auto;padding:24px;color:var(--text-primary)}h1{margin:8px 0;font-size:1.8rem}h2{font-size:1.1rem}p{line-height:1.6;font-size:.86rem}.eyebrow,.muted{color:var(--text-secondary)}.eyebrow{text-transform:uppercase;letter-spacing:.08em;font-size:.72rem}
    .panel{margin:20px 0;padding:22px;border:1px solid var(--border-color);border-radius:12px;background:var(--bg-secondary)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:16px}label{display:flex;flex-direction:column;gap:8px;font-size:.8rem;color:var(--text-secondary)}input,select{box-sizing:border-box;width:100%;min-height:40px;padding:8px;border:1px solid var(--border-color);border-radius:6px;background:var(--bg-primary);color:var(--text-primary)}button{min-height:40px;padding:8px 14px;margin:8px 8px 0 0;border:1px solid var(--border-color);border-radius:8px;background:var(--bg-tertiary);color:var(--text-primary);cursor:pointer}button.primary{background:var(--button-primary-bg,var(--accent-primary));color:var(--button-primary-text,#fff)}button:disabled{opacity:.5;cursor:not-allowed}button:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{outline:2px solid var(--accent-primary);outline-offset:3px}.notice{padding:12px;border-left:3px solid var(--accent-primary);background:var(--bg-tertiary)}.error{color:var(--danger);overflow-wrap:anywhere}.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:.8rem;text-align:left}th,td{padding:12px 8px;border-bottom:1px solid var(--border-color)}td input{min-width:90px}.metrics{display:flex;flex-wrap:wrap;gap:16px}.metrics>div{flex:1;padding:16px;background:var(--bg-primary);border:1px solid var(--border-color);border-radius:8px;display:flex;flex-direction:column;gap:8px}.metrics span{font-size:.8rem;color:var(--text-secondary)}svg{width:100%;height:180px;color:var(--accent-primary);margin-top:20px}.identity{overflow-wrap:anywhere}details{margin:16px 0}summary{cursor:pointer}.ack{flex-direction:row;align-items:flex-start}.ack input{width:18px;min-height:18px;flex-shrink:0}.review{border-color:var(--accent-primary)}@media(max-width:600px){.research-page{padding:12px}.panel{padding:14px}.metrics{flex-direction:column}}
  `]
})
export class ResearchPageComponent implements OnInit, OnDestroy {
  private service = inject(MarketAnalyzerService);
  private research = inject(ResearchService);
  private drafts = inject(ResearchDraftStore);
  private router = inject(Router);
  private destroyed$ = new Subject<void>();
  private workspaceChanged$ = new Subject<void>();
  workspace = 'capital:practice'; planId = ''; symbol = 'BTC'; mode = 'short_term'; comparisonMode = '';
  period = '16';
  periods = [{hours:16,label:'Last 16 hours'}, {hours:24,label:'Last 24 hours'}, {hours:48,label:'Last 2 days'}, {hours:168,label:'Last week'}];
  end = new Date().toISOString().slice(0,16);
  start = new Date(Date.now() - 16 * 3600000).toISOString().slice(0,16);
  maxPeriodHours() { return [this.mode, this.comparisonMode].includes('intraday') ? 16 : [this.mode, this.comparisonMode].includes('short_term') ? 63 : 336; }
  selectPeriod() {
    this.invalidate();
    if (this.period === 'custom') return;
    const minute = Math.floor(Date.now() / 60000);
    const end = (minute % 15 === 0 ? minute - 1 : minute) * 60000;
    this.end = new Date(end).toISOString().slice(0,16);
    this.start = new Date(end - Number(this.period) * 3600000).toISOString().slice(0,16);
  }
  session: ReplaySession = {timezone: 'UTC', weekdays: [0,1,2,3,4,5,6], start_time: '08:00', end_time: '17:00', minimum_quality: 60, direction: 'either'};
  plans = signal<AutomationPlan[]>([]); loading = signal(false); loaded = signal(false); busy = signal(false); applying = signal(false);
  error = signal(''); feedback = signal(''); result = signal<ReplayResult | null>(null); review = signal(false); acknowledged = false;
  selectedIndex = signal(0); shared: StrategySettings | null = null;
  baseline = signal<ReplayParameters>({conviction_threshold:70, adx_threshold:25, atr_multiplier_sl:1.5, atr_multiplier_tp:3, aggressiveness_mode:'balanced'});
  candidate: ReplayParameters = {...this.baseline()};
  fields: {key: 'conviction_threshold'|'adx_threshold'|'atr_multiplier_sl'|'atr_multiplier_tp'; label:string; min:number; max:number; step:number}[] = [
    {key:'conviction_threshold',label:'Conviction threshold',min:20,max:95,step:1}, {key:'adx_threshold',label:'ADX threshold',min:10,max:50,step:1},
    {key:'atr_multiplier_sl',label:'Stop ATR multiplier',min:.1,max:10,step:.1}, {key:'atr_multiplier_tp',label:'Final target ATR multiplier',min:.1,max:10,step:.1}];
  selectedPoint = computed(() => this.result()?.baseline_points[this.selectedIndex()] ?? null);
  blockedCount = computed(() => this.result()?.baseline_points.filter(point => point.result === 'blocked').length ?? 0);
  ruleSummary = computed(() => {
    const replay = this.result();
    if (!replay) return [];
    const rows = new Map<string, {name:string; blocked:number; passed:number; unknown:number; detail:string}>();
    const add = (name:string, status:'blocked'|'passed'|'unknown', detail='') => {
      const row = rows.get(name) ?? {name, blocked:0, passed:0, unknown:0, detail};
      row[status]++; rows.set(name,row);
    };
    for (const point of replay.baseline_points) {
      for (const check of point.checks) {
        if (check.name === 'Price signal' || check.name === 'Canonical entry') {
          if (check.status === 'blocked' && !(point.entry_blockers?.length)) add(`${check.name} — see detailed evidence`, 'blocked');
          continue;
        }
        add(check.name, check.status);
      }
      const threshold = point.effective_conviction_threshold;
      add('Conviction', point.score == null || threshold == null ? 'unknown' : Math.abs(point.score) >= threshold ? 'passed' : 'blocked');
      const blockers = new Set((point.entry_blockers ?? []).map(blocker =>
        blocker.startsWith('Trigger Filter:') ? 'Candle confirmation missing' :
        blocker.startsWith('Conviction ') ? 'Conviction' :
        blocker.includes('canonical entry zone') ? 'Entry reference too far from price' : blocker));
      for (const blocker of blockers) if (blocker !== 'Conviction' && blocker !== 'Entry reference too far from price') add(blocker, 'blocked');
      add('Entry reference distance', point.entry_distance == null || point.entry_tolerance == null ? 'unknown' : point.entry_distance > point.entry_tolerance ? 'blocked' : 'passed');
    }
    const quality = replay.baseline_points.map(p=>p.quality).filter((value):value is number=>value != null);
    const row = rows.get('Setup quality');
    if (row && quality.length) row.detail = `Required ${replay.baseline_session.minimum_quality}; observed ${Math.min(...quality)}–${Math.max(...quality)}.`;
    return [...rows.values()].map(row => ({...row, unknown: row.unknown + replay.baseline_points.length - row.blocked - row.passed - row.unknown}))
      .sort((a,b)=>b.blocked-a.blocked || a.name.localeCompare(b.name));
  });
  chartPoints = computed(() => {
    const rows = this.result()?.baseline_points ?? []; if (!rows.length) return '';
    const prices = rows.map(point => point.price); const min = Math.min(...prices), max = Math.max(...prices);
    return rows.map((point,i) => `${20 + i * 760 / Math.max(1,rows.length-1)},${160 - (point.price-min) * 140 / (max-min || 1)}`).join(' ');
  });
  ngOnInit() { this.loadWorkspace(); }
  ngOnDestroy() { this.workspaceChanged$.next(); this.workspaceChanged$.complete(); this.destroyed$.next(); this.destroyed$.complete(); }
  selectedPlan() { return this.plans().find(plan => plan.plan_id === this.planId); }
  private scope() { const [broker,environmentName] = this.workspace.split(':'); return {broker, environmentName}; }
  invalidate() { this.result.set(null); this.review.set(false); this.acknowledged = false; this.feedback.set(''); }
  loadWorkspace() {
    this.workspaceChanged$.next(); this.invalidate(); this.loaded.set(false); this.shared=null; this.plans.set([]); this.planId=''; this.error.set(''); this.loading.set(true);
    const {broker,environmentName} = this.scope();
    forkJoin({settings:this.service.getSettings(),plans:this.service.getAutomationPlans(environmentName,broker)}).pipe(timeout(25000),takeUntil(this.workspaceChanged$),takeUntil(this.destroyed$),finalize(() => this.loading.set(false))).subscribe({next:data => {
      this.shared=data.settings; this.plans.set(data.plans.plans); this.planId=data.plans.plans.find(plan=>plan.symbol===this.symbol && plan.state==='ARMED')?.plan_id ?? data.plans.plans.find(plan=>plan.symbol===this.symbol)?.plan_id ?? ''; this.loaded.set(true); this.selectSource();
    },error:err => this.error.set(apiErrorMessage(err,'Cannot load this research workspace. No settings changed.'))});
  }
  selectSource() {
    this.invalidate(); const plan=this.selectedPlan(); if (!this.shared) return;
    if (plan) {this.symbol=plan.symbol;this.mode=plan.mode;this.session={timezone:plan.timezone,weekdays:[...plan.weekdays],start_time:plan.start_time,end_time:plan.end_time,direction:plan.direction,minimum_quality:plan.minimum_quality};}
    if (!plan) this.session={timezone:'UTC',weekdays:[0,1,2,3,4,5,6],start_time:'08:00',end_time:'17:00',minimum_quality:60,direction:'either'};
    this.baseline.set(replayParameters(plan?.strategy_settings ?? this.shared)); this.candidate={...this.baseline()};
  }
  resetCandidate() { this.candidate={...this.baseline()}; this.invalidate(); }
  run(compare:boolean) {
    if (!this.loaded() || this.busy() || this.applying()) return;
    this.selectPeriod(); this.error.set('');
    if (this.comparisonMode === this.mode) this.comparisonMode = '';
    const start=new Date(`${this.start}Z`),end=new Date(`${this.end}Z`);
    if (end.getTime() - start.getTime() > this.maxPeriodHours() * 3600000) {this.error.set('This period exceeds the current replay limit for the selected modes. Choose a shorter period.');return;}
    if (!Number.isFinite(start.getTime()) || !Number.isFinite(end.getTime()) || start>=end) {this.error.set('Select a valid UTC interval.');return;}
    const {broker,environmentName}=this.scope(); this.busy.set(true);
    this.research.replay({symbol:this.symbol.toUpperCase(),mode:this.mode,start:start.toISOString(),end:end.toISOString(),plan_id:this.planId || undefined,session:{...this.session},comparison_mode:this.comparisonMode || undefined,candidate:compare ? {...this.candidate} : undefined},broker,environmentName).pipe(timeout(30000),takeUntil(this.workspaceChanged$),takeUntil(this.destroyed$),finalize(() => this.busy.set(false))).subscribe({next:result=>{this.result.set(result);this.selectedIndex.set(0);},error:err=>this.error.set(apiErrorMessage(err,'Replay failed; no settings or plan changed.'))});
  }
  apply() {
    const candidate=this.result()?.candidate;
    if (!candidate || !this.shared || !this.acknowledged || this.applying()) return;
    this.applying.set(true); this.error.set('');const {broker,environmentName}=this.scope();
    this.research.apply(replayParameters(this.shared),candidate,broker,environmentName).pipe(timeout(25000),takeUntil(this.destroyed$),finalize(()=>this.applying.set(false))).subscribe({next:()=>{this.shared={...this.shared!,...candidate};this.feedback.set('Shared defaults saved. No plan enabled or order submitted. Recalculate in Analyst; existing plans can pause on rules mismatch.');this.review.set(false);},error:err=>this.error.set(apiErrorMessage(err,'Save was not confirmed. Reload Settings before retrying; the save outcome may be unknown.'))});
  }
  prepareDraft() {
    const plan=this.selectedPlan(),candidate=this.result()?.candidate;
    if (!plan || !candidate || !this.acknowledged || this.applying()) return;
    this.service.getSettings().pipe(timeout(25000),takeUntil(this.destroyed$)).subscribe({next:settings=>{
      if (JSON.stringify(replayParameters(settings))!==JSON.stringify(candidate)) {this.error.set('Save and verify the candidate as shared defaults first. New drafts capture current saved Strategy rules.');return;}
      this.drafts.draft.set({plan,parameters:{...candidate}});const {broker,environmentName}=this.scope();
      this.router.navigate(['/execution'],{queryParams:{broker,environment:environmentName}});
    },error:err=>this.error.set(apiErrorMessage(err,'Could not verify current saved defaults. No draft opened.'))});
  }
  download() {
    if (!this.result()) return; const url=URL.createObjectURL(new Blob([JSON.stringify(this.result(),null,2)],{type:'application/json'}));
    const link=document.createElement('a');link.href=url;link.download=`replay-${this.result()!.run_id}.json`;link.click();URL.revokeObjectURL(url);
  }
}
