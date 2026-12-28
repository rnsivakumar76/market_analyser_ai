import { Component, OnInit, OnDestroy, ElementRef, ViewChild, inject, signal, computed } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { Subject, forkJoin, takeUntil, timeout, finalize, range, concatMap, map, last } from 'rxjs';
import { MarketAnalyzerService, AutomationPlan, AutomationEvaluation, StrategySettings } from '../../services/market-analyzer.service';
import { ResearchService, ResearchDraftStore, ReplayParameters, ReplayPoint, ReplayResult, ReplayRequest, ReplaySession, SimulatedTrade, SimulationSettings, mergeReplaySlices, replayParameters } from '../../services/research.service';
import { apiErrorMessage } from '../../services/api-error';

@Component({
  selector: 'app-research-page', standalone: true, imports: [CommonModule, FormsModule],
  template: `
  <section class="research-page">
    <header><span class="eyebrow">Research · no trading authorization</span><h1>Strategy review</h1>
      <p>See the trades your saved rules would simulate—or check what automation actually recorded.</p></header>
    <p class="notice">Read only. This investigation never enables a plan or places an order.</p>
    <div class="review-tabs" role="tablist" aria-label="Strategy review views" (keydown)="navigateTabs($event)">
      <button id="historical-tab" role="tab" [attr.tabindex]="activeTab() === 'historical' ? 0 : -1" [attr.aria-selected]="activeTab() === 'historical'" aria-controls="historical-results" (click)="activeTab.set('historical')">Historical trades</button>
      <button id="automation-tab" role="tab" [attr.tabindex]="activeTab() === 'automation' ? 0 : -1" [attr.aria-selected]="activeTab() === 'automation'" aria-controls="automation-results" (click)="activeTab.set('automation')">Actual automation</button>
    </div>
    <div class="panel">
      <h2>{{activeTab() === 'historical' ? 'Which trades would my strategy take?' : 'Is my plan being evaluated?'}}</h2>
      <div class="grid">
        <label>Workspace<select [(ngModel)]="workspace" (ngModelChange)="loadWorkspace()" [disabled]="loading() || busy() || applying()">
          <option value="capital:practice">Capital · Demo</option><option value="oanda:practice">OANDA · Practice</option><option value="oanda:live">OANDA · Live research</option></select></label>
        <label>Strategy source<select [(ngModel)]="planId" (ngModelChange)="selectSource()" [disabled]="!loaded() || busy() || applying()">
          <option value="">Current shared Strategy defaults</option>@for (plan of plans(); track plan.plan_id) {
          <option [value]="plan.plan_id">{{plan.name}} · {{plan.symbol}} · v{{plan.version}} · {{plan.state}}</option>}</select></label>
      </div>
      <div [hidden]="activeTab() !== 'historical'">
      <label>Period<select aria-label="Replay period" [(ngModel)]="period" (ngModelChange)="selectPeriod()" [disabled]="busy() || applying()">
        @for (preset of periods; track preset.hours) { <option [value]="preset.hours">{{preset.label}}</option> }
        <option value="custom">Custom dates</option></select></label>
      @if (period === 'custom') {
        <div class="grid"><label>From · UTC<input type="datetime-local" [(ngModel)]="start" (ngModelChange)="invalidate()" [disabled]="busy() || applying()"></label>
        <label>To · UTC<input type="datetime-local" [(ngModel)]="end" (ngModelChange)="invalidate()" [disabled]="busy() || applying()"></label></div>
      }
      <details><summary>Advanced · instrument, strategy comparison and session</summary><div class="grid">
        <label>Instrument<input [(ngModel)]="symbol" (ngModelChange)="simulationEdited()" [disabled]="!!planId || busy() || applying()" maxlength="12"></label>
        <label>Strategy mode<select [(ngModel)]="mode" (ngModelChange)="invalidate()" [disabled]="!!planId || busy() || applying()">
          <option value="long_term">Long-term · monthly / weekly / daily</option><option value="short_term">Short-term · daily / 4h / hourly</option><option value="intraday">Intraday · 4h / hourly / 15m</option><option value="intraday_momentum_v1">Intraday Momentum v1 · experimental hourly / 15m</option><option value="intraday_fast_v1">Intraday Fast v1 · research only 15m / 5m</option></select></label>
        <label>Compare a different strategy (research only)<select [(ngModel)]="comparisonMode" (ngModelChange)="invalidate()" [disabled]="busy() || applying()"><option value="">Not run</option><option value="short_term">Short-term</option><option value="intraday">Intraday</option><option value="intraday_momentum_v1">Intraday Momentum v1 · experimental</option><option value="intraday_fast_v1">Intraday Fast v1 · research only 15m / 5m</option><option value="long_term">Long-term</option></select></label>
      </div>
      <p class="muted">Selected interval · UTC: {{start}} → {{end}}. Presets refresh when you run and end within the last two minutes to avoid double-counting candle boundaries. Missing history is never replaced with older dates.</p>

      <p class="muted">Up to 14 days, processed sequentially in bounded chunks of at most 64 checks. Progress counts completed chunks, not simulated trades. Missing history is not substituted. Data availability depends on the analysis provider, not the execution broker. Fast v1 is research-only: 1h context, 15m direction, 5m confirmation.</p>
      <div class="grid">
        <label>Session timezone<input [(ngModel)]="session.timezone" (ngModelChange)="invalidate()" [disabled]="!!planId || busy() || applying()"></label>
        <label>Session starts<input type="time" [(ngModel)]="session.start_time" (ngModelChange)="invalidate()" [disabled]="!!planId || busy() || applying()"></label>
        <label>Session ends<input type="time" [(ngModel)]="session.end_time" (ngModelChange)="invalidate()" [disabled]="!!planId || busy() || applying()"></label>
        <label>Minimum quality<input type="number" min="0" max="100" [(ngModel)]="session.minimum_quality" (ngModelChange)="invalidate()" [disabled]="!!planId || busy() || applying()"></label>
      </div>
      <p class="muted">Days: {{session.weekdays.join(', ')}} (Mon=0). Direction: {{session.direction}}. Saved-plan sessions are preserved. Without a saved plan, research uses every day / either direction.</p>
      </details>
      <section class="assumption-summary" aria-label="Simulation assumptions summary">
        <strong>Simulation assumptions</strong>
        <p>Allocation {{simulationSettings.allocation | number:'1.2-2'}} {{simulationSettings.currency}} · Risk {{simulationSettings.risk_pct}}% · {{selectedPlan() ? 'Allocation/risk copied from saved plan when available' : 'Illustrative defaults'}}.</p>
        <p>{{simulationAcknowledged ? 'Assumptions reviewed for this instrument.' : 'Contract sizing, currency and costs need your review.'}} No conversion, financing or margin simulation.</p>
        <button (click)="openAssumptions(false)" [disabled]="busy() || applying()">Review assumptions</button>
      </section>
      <button class="primary" (click)="startHistorical()" [disabled]="!loaded() || busy() || applying()">{{busy() ? 'Simulating…' : 'Run historical simulation'}}</button>
      <p class="muted">Uses the selected rule snapshot. No real orders. Missing data or failed calculations are not zero-trade results.</p>
      </div>
      <div [hidden]="activeTab() !== 'automation'">
        <p>Read the latest saved worker evaluation for this plan. This does not run the strategy or submit an order.</p>
        <button class="primary" (click)="refreshExecution()" [disabled]="!loaded() || executionLoading() || busy() || applying()">{{executionLoading() ? 'Loading records…' : 'Check actual automation'}}</button>
      </div>
    </div>
    <dialog #assumptionsDialog aria-labelledby="assumptions-title" (cancel)="assumptionsCancelled()">
      <h2 id="assumptions-title">Review simulation assumptions</h2>
      <p>Research inputs only. Nothing here changes your plan or broker settings.</p>
        <fieldset [disabled]="busy() || applying()"><legend>Research assumptions only · no trading settings change</legend><div class="grid">
          <label>Starting capital<input type="number" min="0.01" [(ngModel)]="simulationSettings.capital" (ngModelChange)="simulationEdited()"></label>
          <label>Allocation / maximum notional<input type="number" min="0.01" [(ngModel)]="simulationSettings.allocation" (ngModelChange)="simulationEdited()"></label>
          <label>Allocation risk (%) · max 0.25<input type="number" min="0.01" max="0.25" step="0.01" [(ngModel)]="simulationSettings.risk_pct" (ngModelChange)="simulationEdited()"></label>
          <label>Account AND quote currency<input maxlength="3" [(ngModel)]="simulationSettings.currency" (ngModelChange)="simulationEdited()"></label>
          <label>Contract multiplier · verify for instrument<input type="number" min="0.000001" [(ngModel)]="simulationSettings.contract_multiplier" (ngModelChange)="simulationEdited()"></label>
          <label>Unit / contract step<input type="number" min="0.000001" step="0.01" [(ngModel)]="simulationSettings.unit_step" (ngModelChange)="simulationEdited()"></label>
          <label>Full spread · price units<input type="number" min="0" step="0.01" [(ngModel)]="simulationSettings.spread" (ngModelChange)="simulationEdited()"></label>
          <label>Slippage per side · price units<input type="number" min="0" step="0.01" [(ngModel)]="simulationSettings.slippage" (ngModelChange)="simulationEdited()"></label>
          <label>Commission per unit per side<input type="number" min="0" step="0.01" [(ngModel)]="simulationSettings.commission_per_unit" (ngModelChange)="simulationEdited()"></label>
        </div>
        <p class="notice">Defaults are illustrative, NOT broker contract rules or quotes. Verify multiplier, unit step, costs and currency. No currency conversion, margin, financing, partial exits or account eligibility are reconstructed. One position per variant, original stop and final target only; positions can remain open after the session.</p>
        <label class="ack"><input type="checkbox" [(ngModel)]="simulationAcknowledged" (ngModelChange)="invalidate()">I reviewed these assumptions and accept that account and quote currency must match. Results are hypothetical, not verified fills or profitability.</label></fieldset>
      @if (!validSimulationSettings()) { <p class="error">Enter finite positive capital, allocation, multiplier and unit step; risk must be above 0 and at most 0.25%. Costs must be nonnegative and currency must have three uppercase letters.</p> }
      <button (click)="closeAssumptions()">Cancel</button>
      <button class="primary" (click)="confirmAssumptions()" [disabled]="!simulationAcknowledged || !validSimulationSettings()">{{pendingSimulation() ? 'Confirm & run simulation' : 'Confirm assumptions'}}</button>
    </dialog>
    @if (progress()) { <p role="status">{{progress()}} @if (busy()) { <button (click)="cancelRun()">Cancel research run</button> }</p> }
    @if (error()) { <p class="error" role="alert">{{error()}}</p> }
    @if (feedback()) { <p class="notice" role="status">{{feedback()}}</p> }
    @if (loaded()) {
    <div class="panel" [hidden]="activeTab() !== 'historical'">
      <details><summary>Advanced · compare candidate parameters</summary><h2>Compare candidate parameters</h2><p>These are manual research variations—not optimized recommendations. No allocation or risk limits can be changed here.</p>
      <div class="table-wrap"><table><thead><tr><th>Shared Strategy parameter</th><th>Baseline</th><th>Research candidate</th></tr></thead><tbody>
        @for (field of fields; track field.key) { <tr><th>{{field.label}}</th><td>{{baseline()[field.key]}}</td><td><input type="number" [attr.aria-label]="field.label" [min]="field.min" [max]="field.max" [step]="field.step" [(ngModel)]="candidate[field.key]" (ngModelChange)="invalidate()" [disabled]="busy() || applying()"></td></tr> }
        <tr><th>Aggressiveness</th><td>{{baseline().aggressiveness_mode}}</td><td><select aria-label="Candidate aggressiveness" [(ngModel)]="candidate.aggressiveness_mode" (ngModelChange)="invalidate()" [disabled]="busy() || applying()"><option value="conservative">Conservative</option><option value="balanced">Balanced</option><option value="aggressive">Aggressive</option></select></td></tr>
      </tbody></table></div>
      <button (click)="resetCandidate()" [disabled]="busy() || applying()">Reset candidate</button>
      <button class="primary" (click)="run(true)" [disabled]="busy() || applying()">Run comparison</button>
      <p class="muted">Session, direction and minimum quality stay fixed in this first comparison version. Changing the candidate invalidates previous results.</p>
      </details>
    </div> }
    <section id="automation-results" role="tabpanel" aria-labelledby="automation-tab" [hidden]="activeTab() !== 'automation'">
    @if (executionChecked()) {
      <section class="panel" aria-label="Actual execution evidence">
        <h2>Actual execution · latest recorded check</h2>
        <h3>{{executionHeadline()}}</h3>
        @if (executionLoading()) { <p>Loading recorded worker evidence…</p> }
        @if (executionError()) { <p class="notice">{{executionError()}}</p> }
        @if (executionRecord(); as record) {
          <p>Recorded {{record.checked_at | date:'medium':session.timezone}} · {{session.timezone}} · saved plan v{{record.plan_version}} · {{record.broker}} / {{record.environment}}</p>
          @if (selectedPlan(); as plan) { <p>Plan state at workspace load: {{plan.state}}. Evaluation records below may refer to an older plan version.</p> }
          @for (check of executionBlockers(); track $index) { <p><strong>{{check.name}}</strong> — {{check.detail}}</p> }
          <details><summary>View all recorded checks</summary>
            @for (check of record.checks; track $index) { <p>{{check.status | uppercase}} · {{check.name}} — {{check.detail}}</p> }
          </details>
        }
        <p class="muted">Latest available evidence, not a complete history for the selected period or proof of worker health now. Submission and broker outcome require Activity; missing records never mean no qualifying setup.</p>
        <button (click)="openExecution()">Review plan and execution Activity</button>
      </section>
    }
    @if (!executionChecked()) { <p class="panel">Select a saved plan and choose “Check actual automation”. No worker or broker status is assumed.</p> }
    </section>
    <section id="historical-results" role="tabpanel" aria-labelledby="historical-tab" [hidden]="activeTab() !== 'historical'">
    @if (result(); as replay) {
    <div class="panel">
      <h2>Historical result · {{replay.source}}</h2>
      <p>{{replay.requested_start | date:'medium':replay.baseline_session.timezone}} → {{replay.requested_end | date:'medium':replay.baseline_session.timezone}} · {{replay.baseline_session.timezone}}</p>
      <p class="notice">Hypothetical results, not broker fills. Costs are estimates; financing, margin and conversion are omitted. @if (replay.coverage_warnings?.length) { Coverage warnings present—results may omit opportunities or price paths. } No profitability guarantee or independent validation.</p>
      @if (!replay.simulation) { <p class="notice">Trade count and P/L not simulated. Review assumptions and choose “Run historical simulation”. No profit or loss is assumed.</p> }
      @if (!replay.baseline_points.length) { <p class="notice">Unable to calculate trade outcomes: no historical strategy checks are available. This is not a zero-trade result.</p> }
      @for (row of simulationRows(); track row.name) {
        <section aria-label="Hypothetical positions">
          <h2>Simulated entries · {{row.name}}</h2>
          <div class="metrics" aria-label="Simulated performance summary">
            <div><strong>{{row.value.trades.length}}</strong><span>Simulated entries</span></div>
            <div><strong>{{tradeCount(row.value.trades, 'win')}} wins · {{tradeCount(row.value.trades, 'loss')}} losses</strong><span>{{tradeCount(row.value.trades, 'flat')}} break-even · {{row.value.state.closed_trades}} closed · {{row.value.state.position ? 1 : 0}} still open</span></div>
            <div><strong [class.positive]="row.value.realized_pl > 0" [class.negative]="row.value.realized_pl < 0">{{row.value.realized_pl | number:'1.2-2'}} {{row.value.settings.currency}}</strong><span>Estimated net P/L · closed trades only</span></div>
          </div>
          @if (row.value.state.position) { <p>Open position estimate: {{row.value.unrealized_pl == null ? 'Unable to calculate' : (row.value.unrealized_pl | number:'1.2-2')}} {{row.value.settings.currency}} — separate from realized P/L.</p> }
          @if (row.value.unrealized_pl != null) { <p>Open-position estimate uses the last processed candle, opened {{row.value.state.last_bar | date:'medium':'UTC'}} UTC. Missing later candles may make this mark stale; positions are not forced closed at the period end.</p> }
          <p class="muted">Times use {{replay.baseline_session.timezone}}. Exit times are candle-completion bounds, not exact fills. Net P/L includes assumed costs; ambiguous stop/target candles use stop-first.</p>
          @if (!row.value.trades.length) {
            <div class="empty-result"><h3>No simulated trades</h3><p>Passing strategy checks does not guarantee an entry. The next-bar price, sizing and data must also permit a simulated fill.</p>
              @for (skip of row.value.skipped | keyvalue; track skip.key) { <p><strong>Entry prevented:</strong> {{skip.key}} · {{skip.value}} checks</p> }
              @if (!row.value.state.closed_trades && row.value.state.pending) { <p>A qualifying signal is awaiting a subsequent completed bar; no fill is assumed.</p> }
              <p>Review rule failures and coverage below. This is not evidence about the actual worker.</p></div>
          }
          @if (row.value.trades.length) {
          <div class="table-wrap"><table aria-label="Simulated trades"><thead><tr><th>Direction</th><th>Entry time</th><th>Entry price</th><th>Size</th><th>Exit price</th><th>Result</th><th>Net P/L · {{row.value.settings.currency}}</th></tr></thead><tbody>
            @for (trade of row.value.trades; track trade.entry_time) {
              <tr><td>{{trade.direction | uppercase}}</td><td>{{trade.entry_time | date:'MMM d HH:mm':replay.baseline_session.timezone}}</td>
                <td>{{trade.entry | number:'1.2-6'}}</td><td>{{trade.units | number:'1.0-8'}} units</td><td>{{trade.exit == null ? '—' : (trade.exit | number:'1.2-6')}}</td>
                <td>{{trade.status === 'open' ? 'Still open' : trade.exit_reason}} @if (trade.ambiguous) { <strong>Ambiguous path</strong> }</td>
                <td [class.positive]="(trade.net_pl ?? trade.unrealized_pl ?? 0) > 0" [class.negative]="(trade.net_pl ?? trade.unrealized_pl ?? 0) < 0">{{trade.net_pl == null ? (trade.unrealized_pl == null ? 'Unavailable' : (trade.unrealized_pl | number:'1.2-2')) : (trade.net_pl | number:'1.2-2')}} @if (trade.status === 'open') { estimated }</td>
              </tr>
              <tr><td colspan="7"><details><summary>Trade details · {{trade.direction}} · {{trade.entry_time | date:'MMM d HH:mm':replay.baseline_session.timezone}}</summary>
                <p>Signal: {{trade.signal_time | date:'medium':replay.baseline_session.timezone}} · Entry: {{trade.entry_time | date:'medium':replay.baseline_session.timezone}}</p>
                <p>Stop {{trade.stop | number:'1.2-6'}} · Final target {{trade.target | number:'1.2-6'}} · Initial modelled risk {{trade.risk_amount | number:'1.2-2'}} {{row.value.settings.currency}} (gaps can exceed this).</p>
                <p>Notional {{trade.notional | number:'1.2-2'}} · Gross P/L {{trade.gross_pl == null ? 'Not realized' : (trade.gross_pl | number:'1.2-2')}} · Costs {{trade.costs | number:'1.2-2'}}.</p>
                <p>Exit: {{trade.exit_time ? (trade.exit_time | date:'medium':replay.baseline_session.timezone) : 'Open — no forced close'}}. Gross uses mid-price movement; displayed entries/exits include spread/slippage. Costs are deducted once from gross.</p>
                @for (check of tradeChecks(trade.signal_time, row.points); track $index) { <p>{{check.status | uppercase}} · {{check.name}} — {{check.detail}}</p> }
              </details></td></tr>
            }
          </tbody></table></div>
          }
          <details><summary>Simulation assumptions and skipped entries</summary>
            @for (entry of row.value.settings | keyvalue; track entry.key) { <p>{{entry.key}}: {{entry.value}}</p> }
            @for (skip of row.value.skipped | keyvalue; track skip.key) { <p>{{skip.key}} · {{skip.value}} skipped</p> }
            @for (limitation of row.value.limitations; track limitation) { <p>{{limitation}}</p> }
          </details>
        </section>
      }
      <section aria-label="Rules not met">
        <h2>{{!replay.baseline_points.length ? 'No historical checks available' : blockedCount() ? 'Top reasons setups did not qualify' : 'No reconstructed rule failures recorded'}}</h2>
        <p>{{blockedCount()}} of {{replay.baseline_points.length}} available baseline checks had blockers. These are replay checks—not recorded worker decisions or trades.</p>
        @for (rule of topBlockers(); track rule.name) { <p><strong>{{rule.name}}</strong> — blocked {{rule.blocked}} checks. {{rule.detail}}</p> }
        <details><summary>View all rules · passed, blocked and unknown</summary>
        @for (rule of ruleSummary(); track rule.name) {
          <p><strong>{{rule.name}}</strong> — {{rule.blocked}} blocked / {{rule.passed}} passed / {{rule.unknown}} unknown of {{replay.baseline_points.length}} checks. @if (rule.detail) { {{rule.detail}} }</p>
        }
        </details>
        <p class="notice">Evidence limited: {{replay.baseline_points.length}} checks available. @if (replay.coverage_warnings?.length) { Coverage warnings present; do not infer decisions in missing periods. } Historical broker/account eligibility is unknown. Passing reconstructed rules does not establish an executable trade.</p>
      </section>
      <details><summary>View data coverage and session details</summary>
      @for (warning of replay.coverage_warnings; track warning) { <p class="notice" role="alert">{{warning}}</p> }
      @if (!replay.source_version) { <p class="notice">Current shared Strategy research—not a saved-plan replay. Session and timezone may differ from your enabled plan.</p> }
      <h3>Actual data coverage · UTC</h3>
      @if ((replay.chunks?.length ?? 0) > 1) {
        <p>Coverage and identities are retained per chunk; no continuous coverage is assumed.</p>
        @for (chunk of replay.chunks; track $index) { <details><summary>{{chunk.start}} → {{chunk.end}} · {{chunk.run_id}}</summary>
          @for (entry of chunk.coverage | keyvalue; track entry.key) { <p>{{entry.key}} · {{entry.value.timeframe}} · {{entry.value.first_candle}} → {{entry.value.last_candle}} · warmup {{entry.value.completed_warmup_bars}} · evaluation {{entry.value.evaluation_bars}} · gap {{entry.value.gap_assessment}}</p> }
          @for (entry of chunk.dataset_ids | keyvalue; track entry.key) { <p class="identity">{{entry.key}}: {{entry.value}}</p> }
        </details> }
      }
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
      <div class="metrics"><div><strong>{{replay.baseline_points.length}}</strong><span>Candle-close checks</span></div><div><strong>{{replay.session_coverage?.inside_session ?? 'Unknown'}}/{{replay.session_coverage?.total_checks ?? replay.baseline_points.length}}</strong><span>Checks inside session</span></div><div><strong>{{blockedCount()}}</strong><span>Baseline blocked checks</span></div><div><strong>{{replay.simulation ? 'Hypothetical only' : 'Not evaluated'}}</strong><span>Trade simulation · profitability unverified</span></div></div>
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
        <p>Entry-reference distance: {{point.entry_distance}} · allowed price distance: {{point.entry_tolerance}}. Later reference touch: {{point.reference_reached_later === null || point.reference_reached_later === undefined ? 'Unknown / beyond chunk or no later completed candles' : point.reference_reached_later ? 'Yes' : 'Not observed'}}. Hindsight only—not a fill or an entry signal.</p>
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
    </section>
  </section>`,
  styles: [`
    [hidden]{display:none!important}.review-tabs{display:flex;gap:8px;border-bottom:1px solid var(--border-color);padding-bottom:12px}.review-tabs button[aria-selected="true"]{background:var(--button-primary-bg,var(--accent-primary));color:var(--button-primary-text,#fff)}.assumption-summary{margin:20px 0;padding:16px;border:1px solid var(--border-color);border-radius:10px;background:var(--bg-primary)}.assumption-summary p{margin:8px 0}.positive{color:var(--success,#16834a)}.negative{color:var(--danger,#c0392b)}.empty-result{padding:16px;border:1px solid var(--border-color);border-radius:8px}dialog{box-sizing:border-box;width:min(850px,calc(100vw - 32px));max-height:85vh;overflow:auto;border:1px solid var(--border-color);border-radius:12px;background:var(--bg-secondary);color:var(--text-primary);padding:24px}dialog::backdrop{background:rgba(0,0,0,.5)}fieldset{min-width:0;border:1px solid var(--border-color);border-radius:8px;padding:16px}table details{margin:4px 0}th{white-space:nowrap}
    .research-page{max-width:1200px;margin:0 auto;padding:24px;color:var(--text-primary)}h1{margin:8px 0;font-size:1.8rem}h2{font-size:1.1rem}p{line-height:1.6;font-size:.86rem}.eyebrow,.muted{color:var(--text-secondary)}.eyebrow{text-transform:uppercase;letter-spacing:.08em;font-size:.72rem}
    .panel{margin:20px 0;padding:22px;border:1px solid var(--border-color);border-radius:12px;background:var(--bg-secondary)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:16px}label{display:flex;flex-direction:column;gap:8px;font-size:.8rem;color:var(--text-secondary)}input,select{box-sizing:border-box;width:100%;min-height:40px;padding:8px;border:1px solid var(--border-color);border-radius:6px;background:var(--bg-primary);color:var(--text-primary)}button{min-height:40px;padding:8px 14px;margin:8px 8px 0 0;border:1px solid var(--border-color);border-radius:8px;background:var(--bg-tertiary);color:var(--text-primary);cursor:pointer}button.primary{background:var(--button-primary-bg,var(--accent-primary));color:var(--button-primary-text,#fff)}button:disabled{opacity:.5;cursor:not-allowed}button:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{outline:2px solid var(--accent-primary);outline-offset:3px}.notice{padding:12px;border-left:3px solid var(--accent-primary);background:var(--bg-tertiary)}.error{color:var(--danger);overflow-wrap:anywhere}.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:.8rem;text-align:left}th,td{padding:12px 8px;border-bottom:1px solid var(--border-color)}td input{min-width:90px}.metrics{display:flex;flex-wrap:wrap;gap:16px}.metrics>div{flex:1;padding:16px;background:var(--bg-primary);border:1px solid var(--border-color);border-radius:8px;display:flex;flex-direction:column;gap:8px}.metrics span{font-size:.8rem;color:var(--text-secondary)}svg{width:100%;height:180px;color:var(--accent-primary);margin-top:20px}.identity{overflow-wrap:anywhere}details{margin:16px 0}summary{cursor:pointer}.ack{flex-direction:row;align-items:flex-start}.ack input{width:18px;min-height:18px;flex-shrink:0}.review{border-color:var(--accent-primary)}@media(max-width:600px){.research-page{padding:12px}.panel{padding:14px}.metrics{flex-direction:column}}
  `]
})
export class ResearchPageComponent implements OnInit, OnDestroy {
  @ViewChild('assumptionsDialog', {static:true}) assumptionsDialog!:ElementRef<HTMLDialogElement>;
  activeTab = signal<'historical'|'automation'>('historical');
  pendingSimulation = signal(false);
  navigateTabs(event:KeyboardEvent) {
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
    event.preventDefault();
    const tab=event.key==='Home'?'historical':event.key==='End'?'automation':this.activeTab()==='historical'?'automation':'historical';
    this.activeTab.set(tab);
    (event.currentTarget as HTMLElement).querySelector<HTMLButtonElement>(`#${tab}-tab`)?.focus();
  }
  startHistorical() {
    if(!this.loaded() || this.busy() || this.applying()) return;
    this.simulationEnabled=true;
    if(!this.simulationAcknowledged || !this.validSimulationSettings()) {this.openAssumptions(true);return;}
    this.run(false);
  }
  openAssumptions(runAfter:boolean) {
    if(this.busy() || this.applying()) return;
    this.pendingSimulation.set(runAfter);
    this.assumptionsDialog.nativeElement.showModal();
  }
  closeAssumptions() {this.pendingSimulation.set(false);this.assumptionsDialog.nativeElement.close();}
  assumptionsCancelled() {this.pendingSimulation.set(false);}
  validSimulationSettings() {
    const s=this.simulationSettings;
    return [s.capital,s.allocation,s.contract_multiplier,s.unit_step,s.risk_pct].every(value=>Number.isFinite(value) && value>0)
      && s.risk_pct<=0.25 && [s.spread,s.slippage,s.commission_per_unit].every(value=>Number.isFinite(value) && value>=0)
      && /^[A-Z]{3}$/.test(s.currency);
  }
  confirmAssumptions() {
    if(!this.simulationAcknowledged || !this.validSimulationSettings()) return;
    const runAfter=this.pendingSimulation();
    this.simulationEnabled=true;this.closeAssumptions();
    if(runAfter) this.run(false);
  }
  refreshExecution() {
    if(!this.loaded() || this.executionLoading() || this.busy() || this.applying()) return;
    this.evidenceChanged$.next();this.executionRecord.set(null);this.executionError.set('');this.loadExecutionEvidence();
  }
  tradeCount(trades:SimulatedTrade[],kind:'win'|'loss'|'flat') {
    return trades.filter(trade=>trade.status==='closed' && trade.net_pl!=null && (kind==='win'?trade.net_pl>0:kind==='loss'?trade.net_pl<0:trade.net_pl===0)).length;
  }
  tradeChecks(time:string,points:ReplayPoint[]) {return points.find(point=>Date.parse(point.checked_at)===Date.parse(time))?.checks??[];}
  private service = inject(MarketAnalyzerService);
  private research = inject(ResearchService);
  private drafts = inject(ResearchDraftStore);
  private router = inject(Router);
  private destroyed$ = new Subject<void>();
  private workspaceChanged$ = new Subject<void>();
  private evidenceChanged$ = new Subject<void>();
  executionChecked = signal(false);
  executionLoading = signal(false);
  executionError = signal('');
  executionRecord = signal<AutomationEvaluation|null>(null);
  executionBlockers = computed(()=>{
    const checks=this.executionRecord()?.checks??[];
    const blocked=checks.filter(check=>check.status==='blocked');
    return (blocked.length?blocked:checks.filter(check=>check.status==='unknown')).slice(0,3);
  });
  executionHeadline = computed(()=>{
    if(this.executionLoading()) return 'Checking worker records';
    if(this.executionError()) return 'Execution unverified';
    const record=this.executionRecord();
    if(!record) return 'No worker evidence available';
    if(record.stage==='submission' || record.request_id) return 'Attempt recorded · broker outcome unverified';
    if(record.checks.some(check=>check.status==='blocked')) return 'Blocked at the recorded check';
    if(record.checks.some(check=>check.status==='unknown')) return 'Check incomplete · execution unverified';
    return 'Checks passed · submission unverified';
  });
  loadExecutionEvidence() {
    this.executionChecked.set(true);
    const plan=this.selectedPlan();
    if(!plan){this.executionError.set('Select a saved plan to investigate actual worker checks. Shared defaults have no plan execution history.');return;}
    this.executionLoading.set(true);
    this.service.getAutomationEvaluations(plan).pipe(timeout(25000),takeUntil(this.evidenceChanged$),takeUntil(this.workspaceChanged$),takeUntil(this.destroyed$),finalize(()=>this.executionLoading.set(false))).subscribe({
      next:response=>this.executionRecord.set([...response.evaluations].sort((a,b)=>Date.parse(b.checked_at)-Date.parse(a.checked_at))[0]??null),
      error:()=>this.executionError.set('Worker records could not be loaded. Historical simulation cannot explain actual non-execution.'),
    });
  }
  openExecution(){const {broker,environmentName}=this.scope();this.router.navigate(['/execution'],{queryParams:{broker,environment:environmentName}});}
  workspace = 'capital:practice'; planId = ''; symbol = 'BTC'; mode = 'short_term'; comparisonMode = '';
  period = '16';
  periods = [{hours:16,label:'Last 16 hours'}, {hours:24,label:'Last 24 hours'}, {hours:48,label:'Last 2 days'}, {hours:168,label:'Last week'}];
  end = new Date().toISOString().slice(0,16);
  start = new Date(Date.now() - 16 * 3600000).toISOString().slice(0,16);
  maxPeriodHours() { return 336; }
  progress = signal('');
  simulationEnabled = false;
  simulationAcknowledged = false;
  simulationSettings:Omit<SimulationSettings,'acknowledged'> = {capital:10000,allocation:1000,risk_pct:0.25,currency:'USD',contract_multiplier:1,unit_step:0.01,spread:1,slippage:0.25,commission_per_unit:0};
  simulationRows = computed(()=>{
    const result=this.result();
    return [{name:`Baseline · ${result?.mode}`,value:result?.simulation,points:result?.baseline_points??[]},
      {name:'Parameter candidate',value:result?.candidate_simulation,points:result?.candidate_points??[]},
      {name:`Different strategy · ${result?.strategy_comparison?.mode}`,value:result?.strategy_comparison?.simulation,points:result?.strategy_comparison?.baseline_points??[]}]
      .filter((row):row is {name:string;value:NonNullable<typeof row.value>;points:ReplayPoint[]}=>!!row.value && row.points.length>0);
  });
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
  topBlockers = computed(()=>this.ruleSummary().filter(rule=>rule.blocked>0).slice(0,3));
  chartPoints = computed(() => {
    const rows = this.result()?.baseline_points ?? []; if (!rows.length) return '';
    const prices = rows.map(point => point.price); const min = Math.min(...prices), max = Math.max(...prices);
    return rows.map((point,i) => `${20 + i * 760 / Math.max(1,rows.length-1)},${160 - (point.price-min) * 140 / (max-min || 1)}`).join(' ');
  });
  ngOnInit() { this.loadWorkspace(); }
  ngOnDestroy() { this.evidenceChanged$.next();this.evidenceChanged$.complete();this.workspaceChanged$.next(); this.workspaceChanged$.complete(); this.destroyed$.next(); this.destroyed$.complete(); }
  selectedPlan() { return this.plans().find(plan => plan.plan_id === this.planId); }
  private scope() { const [broker,environmentName] = this.workspace.split(':'); return {broker, environmentName}; }
  invalidate() { this.evidenceChanged$.next();this.executionChecked.set(false);this.executionRecord.set(null);this.executionError.set('');this.result.set(null); this.review.set(false); this.acknowledged = false; this.feedback.set(''); this.progress.set(''); }
  simulationEdited() { this.simulationAcknowledged=false;this.invalidate(); }
  cancelRun() {this.workspaceChanged$.next();this.result.set(null);this.error.set('Research run cancelled. Partial results discarded; no settings or plan changed.');}
  loadWorkspace() {
    this.workspaceChanged$.next(); this.invalidate(); this.loaded.set(false); this.shared=null; this.plans.set([]); this.planId=''; this.error.set(''); this.loading.set(true);
    const {broker,environmentName} = this.scope();
    forkJoin({settings:this.service.getSettings(),plans:this.service.getAutomationPlans(environmentName,broker)}).pipe(timeout(25000),takeUntil(this.workspaceChanged$),takeUntil(this.destroyed$),finalize(() => this.loading.set(false))).subscribe({next:data => {
      this.shared=data.settings; this.plans.set(data.plans.plans); this.planId=data.plans.plans.find(plan=>plan.symbol===this.symbol && plan.state==='ARMED')?.plan_id ?? data.plans.plans.find(plan=>plan.symbol===this.symbol)?.plan_id ?? ''; this.loaded.set(true); this.selectSource();
    },error:err => this.error.set(apiErrorMessage(err,'Cannot load this research workspace. No settings changed.'))});
  }
  selectSource() {
    this.simulationAcknowledged=false;this.invalidate(); const plan=this.selectedPlan(); if (!this.shared) return;
    if (plan) {this.symbol=plan.symbol;this.mode=plan.mode;this.session={timezone:plan.timezone,weekdays:[...plan.weekdays],start_time:plan.start_time,end_time:plan.end_time,direction:plan.direction,minimum_quality:plan.minimum_quality};}
    if (!plan) this.session={timezone:'UTC',weekdays:[0,1,2,3,4,5,6],start_time:'08:00',end_time:'17:00',minimum_quality:60,direction:'either'};
    this.simulationSettings={...this.simulationSettings,allocation:plan?.allocation??1000,risk_pct:plan?.risk_pct??0.25,currency:plan?.allocation_currency??plan?.currency??'USD'};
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
    if (this.simulationEnabled && !this.simulationAcknowledged) {this.error.set('Review and acknowledge simulation assumptions first.');return;}
    const {broker,environmentName}=this.scope(); this.busy.set(true);
    const minutes=(mode:string)=>mode==='intraday_fast_v1'?5:mode.startsWith('intraday')?15:mode==='short_term'?60:1440;
    const step=63*Math.min(minutes(this.mode),this.comparisonMode?minutes(this.comparisonMode):Infinity)*60000;
    const total=Math.ceil((end.getTime()-start.getTime())/step);
    const body:ReplayRequest={symbol:this.symbol.toUpperCase(),mode:this.mode,start:start.toISOString(),end:end.toISOString(),plan_id:this.planId||undefined,session:{...this.session},comparison_mode:this.comparisonMode||undefined,candidate:compare?{...this.candidate}:undefined,
      simulation:this.simulationEnabled?{...this.simulationSettings,acknowledged:true}:undefined};
    let previous:ReplayResult|null=null,combined:ReplayResult|null=null;
    this.progress.set(`Completed 0 of ${total} chunks`);
    range(0,total).pipe(concatMap(index=>{
      const simulation_states:ReplayRequest['simulation_states']={};
      if(previous?.simulation) simulation_states.baseline=previous.simulation.state;
      if(previous?.candidate_simulation) simulation_states.candidate=previous.candidate_simulation.state;
      if(previous?.strategy_comparison?.simulation) simulation_states.strategy=previous.strategy_comparison.simulation.state;
      return this.research.replay({...body,start:new Date(start.getTime()+index*step).toISOString(),end:new Date(Math.min(end.getTime(),start.getTime()+(index+1)*step)).toISOString(),exclude_start:index>0,allow_empty:total>1,simulation_states},broker,environmentName).pipe(timeout(30000),map(result=>{
        combined=mergeReplaySlices(combined,result);previous=result;this.progress.set(`Completed ${index+1} of ${total} chunks`);return combined;
      }));
    }),last(),takeUntil(this.workspaceChanged$),takeUntil(this.destroyed$),finalize(()=>this.busy.set(false))).subscribe({
      next:result=>{this.result.set(result);this.selectedIndex.set(0);},
      error:err=>{this.result.set(null);this.error.set(apiErrorMessage(err,'Research run incomplete; no combined P/L is displayed. No settings or plan changed.'));},
    });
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
