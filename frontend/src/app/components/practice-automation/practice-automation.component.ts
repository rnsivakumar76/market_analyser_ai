import { Component, computed, EventEmitter, inject, Input, OnDestroy, OnInit, Output, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { catchError, finalize, forkJoin, Observable, of, Subject, Subscription, switchMap, takeUntil, tap, throwError, throwIfEmpty, timeout, TimeoutError, timer } from 'rxjs';
import { MarketAnalyzerService, AutomationPlan, AutomationPlanInput, AutomationEvaluation, AutomationReadiness, ExecutionDecision, PracticeAccount, ManagedAction } from '../../services/market-analyzer.service';
import { MarketDataStore } from '../../services/market-data.store';
import { apiErrorMessage } from '../../services/api-error';
import { ResearchDraftStore } from '../../services/research.service';

@Component({
  selector: 'app-practice-automation',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <section class="automation-page">
      <div class="section-top"><h2>{{ broker === 'capital' ? 'Capital.com demo automated trading' : 'OANDA automated trading' }}</h2>@if (broker === 'oanda') {<label>Trading account<select [ngModel]="environment" (ngModelChange)="switchEnvironment($event)" [disabled]="loading() || busy() || !!checkingReadiness() || !!uncertainOperation()"><option value="practice">Demo / practice</option><option value="live">Live · real money</option></select></label>}<button (click)="load()" [disabled]="loading() || busy() || !!checkingReadiness()">Refresh status</button></div>
      <p class="notice account-context" [class.live-context]="environment === 'live'">Viewing {{ environment === 'live' ? 'LIVE · REAL MONEY' : 'DEMO · VIRTUAL FUNDS' }}. Switching this view does not pause plans, move positions, or enable trading. Enabled plans on the other account may continue independently. To stop entries, select that account and pause its plans.</p>
      <details class="workspace-help"><summary>How automated trading works · account safety</summary>
      <p>Verify your account, save a draft, then explicitly authorise the reviewed plan. Monitor broker outcomes in Activity.</p>
      <p class="muted">The next status refresh starts 30 seconds after the previous refresh or operation completes. Broker details show their own checked-at time; failed refreshes must be treated as stale.</p>
      <p class="notice">{{ environment === 'live' ? 'LIVE MONEY: losses are real.' : 'DEMO: orders use virtual funds, not your live account.' }} Connecting or saving a draft never enables execution. Legacy plans permit one entry attempt; explicitly authorized campaigns permit up to three entries under one total risk budget. Pausing or archiving does not close existing positions. A completed plan cannot run again.</p>
      </details>
      <div class="workspace-metrics" aria-label="Selected account summary">
        <div><span>Account equity / NAV</span><strong>{{ account()?.connected && account()?.equity != null ? (account()!.equity | number:'1.2-2') : 'Unavailable' }} {{ account()?.currency }}</strong><small>{{ loading() ? 'Refreshing verification…' : statusError() ? 'Last known — refresh failed' : 'Selected broker account' }}</small></div>
        <div><span>Enabled plans</span><strong>{{ refreshedAt() ? enabledPlanCount() : '—' }}</strong><small>Enabled does not mean a trade occurred</small></div>
        <div><span>New-entry execution</span><strong>{{ account()?.connected ? account()?.execution_enabled ? 'Server enabled' : 'Unavailable' : 'Not verified' }}</strong><small>Plan authorization and risk checks still apply</small></div>
      </div>
      <p class="muted">Last successful status refresh: {{ refreshedAt() ? (refreshedAt() | date:'medium') : 'Not verified' }}. Displayed values are polled snapshots, not streaming data.</p>
      @if (attentionCount()) { <div class="notice" role="alert"><strong>{{ attentionCount() }} recorded outcomes need review.</strong> Check position warnings and uncertain submissions before taking further action. <button (click)="workspaceSection.set('activity')">Review Activity</button></div> }
      <nav class="workspace-nav" aria-label="Trading workspace sections">
        <button (click)="workspaceSection.set('plans')" [attr.aria-pressed]="workspaceSection() === 'plans'">Plans <span>{{ plans().length }}</span></button>
        <button (click)="workspaceSection.set('draft')" [attr.aria-pressed]="workspaceSection() === 'draft'">New draft</button>
        <button (click)="workspaceSection.set('activity')" [attr.aria-pressed]="workspaceSection() === 'activity'">Positions &amp; Activity</button>
        <button (click)="workspaceSection.set('account')" [attr.aria-pressed]="workspaceSection() === 'account'">Account &amp; risk</button>
      </nav>
      @if (operationError()) { <p class="error" role="alert">{{ operationError() }}</p> }
      @if (statusError()) { <p class="error" role="alert">{{ statusError() }}</p> }
      @if (loading()) { <p class="notice" role="status">Verifying {{ pendingStatus().join(', ') || 'automation status' }}. Timeout: {{ statusTimeoutMs / 1000 }} seconds. No plan-changing request is sent during verification.</p> }
      @if (busy()) { <p class="notice" role="status">{{ operationLabel() }} is pending. Do not re-submit.</p> }
      @if (uncertainOperation()) {
        <div class="notice" role="alert"><strong>Previous request outcome unknown.</strong><p>The server may have accepted it. Do not re-submit blindly. Refresh status and review the plans and Activity; check the broker separately when a position action was involved. A review acknowledgement never submits an order or enables a plan.</p>
          <button (click)="acknowledgeStatusReview()" [disabled]="!reviewReady() || loading() || busy()">I reviewed the refreshed plans and Activity</button>
        </div>
      }
      <section class="panel" [hidden]="workspaceSection() !== 'account'" aria-label="Account and risk">
        <div class="panel-heading"><div><span class="eyebrow">Connection and safeguards</span><h3>Broker account and balance</h3></div></div>
        @if (account(); as a) {
          @if (a.connected) {
            <div class="account-grid">
              <div><span>Environment</span><strong>{{ a.environment | uppercase }}{{ a.environment === 'live' ? ' · REAL MONEY' : ' · NOT LIVE' }}</strong></div>
              <div><span>Account</span><strong>{{ a.account_id }}</strong></div>
              <div><span>Balance ({{ a.currency }})</span><strong>{{ a.balance | number:'1.2-2' }}</strong></div>
              <div><span>Equity / NAV ({{ a.currency }})</span><strong>{{ a.equity | number:'1.2-2' }}</strong></div>
              <div><span>New-entry execution</span><strong>{{ a.execution_enabled ? 'ENABLED' : 'DISABLED' }}</strong></div>
              <div><span>Position management / pyramiding</span><strong>{{ a.management_enabled ? 'ENABLED' : 'DISABLED' }} / {{ a.campaign_enabled ? 'ENABLED' : 'DISABLED' }}</strong></div>
              <div><span>Durable plan storage</span><strong>{{ a.storage_ready ? 'Available' : 'Unavailable — cannot trade' }}</strong></div>
            </div>
            @if (a.error) { <p class="error">{{ a.error }}</p> }
          } @else { <p class="error">Not connected: {{ a.error }}</p> }
          @if (a.owner_authorized === false) {
            <p>Signed-in user ID: <code>{{ a.authenticated_user_id }}</code>. Ask the administrator to set AUTOMATION_OWNER_ID to this exact subject. No broker account details or trading controls are available until ownership is verified.</p>
          }
        } @else { <p>Account not verified. Automation controls remain disabled.</p> }
        @if (account()?.limits; as limits) { <p>Hard limits: {{ limits.risk_pct_max }}% planned risk per entry, {{ limits.aggregate_risk_pct_max }}% aggregate open risk, {{ limits.daily_loss_pct_max }}% daily loss limit, {{ limits.open_positions_max }} open trades maximum. Live risk limits use the sizing allocation, not your full account balance. Maximum live allocation: {{ limits.live_allocation_max }} {{ limits.live_currency }}; an account in another currency is blocked. Daily loss counts losing realised trades, fees and current unrealised losses since UTC midnight; profits do not offset this conservative loss measure. Stops can slip through gaps, so these are planned-risk controls, not guaranteed loss caps.</p> }
        <p>Balance is read from the selected {{ broker === 'capital' ? 'Capital demo' : 'OANDA' }} account, never entered here. Allocation is a sizing budget, not a deposit or reserved cash. Demo and Live credentials are configured separately through deployment secrets and restricted to the configured owner. Selecting an account never changes its server execution switches. Strategy settings and the configured analysis market-data feed are shared; executable quotes and all account risk checks come from the selected account. Demo results do not establish live performance.</p>
      </section>
      <section class="panel" [hidden]="workspaceSection() !== 'draft'" aria-label="New draft plan">
        <div class="panel-heading"><div><span class="eyebrow">Step 1 · Prepare, then review</span><h3>Create a draft trading plan</h3><p>Saving creates an inactive draft. Review readiness and authorize it separately in Plans.</p></div></div>
        @if (draftSource()) { <p class="notice">Copied settings from {{ draftSource() }} into this form only. Review them and save a new draft using current Strategy/ATR rules. No saved trade levels, execution history or authorizations are copied. The original plan stays archived.</p> }
        <form #planForm="ngForm" (ngSubmit)="create()">
          <fieldset class="form-section"><legend>Plan identity</legend><div class="form-grid">
            <label>Plan name<input name="name" [(ngModel)]="draft.name" maxlength="80" required /></label>
            <label>Watched instrument<select name="symbol" [(ngModel)]="draft.symbol" required><option value="">Select instrument</option>@for (inst of store.instruments(); track inst.symbol) { <option [value]="inst.symbol">{{ inst.symbol }} · {{ inst.name }}</option> }</select></label>
            <label>Strategy horizon<select name="mode" [(ngModel)]="draft.mode"><option value="long_term">Long term</option><option value="short_term">Short term</option><option value="intraday">Intraday · original</option><option value="intraday_momentum_v1">Intraday Momentum v1 · experimental</option></select></label>
            @if (draft.mode === 'intraday_momentum_v1') { <p class="notice">Experimental version: hourly tactical direction, 4h context, completed 15m confirmation. Quality counts ATR once and excludes the trade-worthy bonus. Not validated for profitability. Saving does not enable trading; existing plans are unchanged.</p> }
            <label>Permitted direction<select name="direction" [(ngModel)]="draft.direction"><option value="either">Either confirmed direction</option><option value="long">Long only</option><option value="short">Short only</option></select></label>
          </div></fieldset>
          <fieldset class="form-section"><legend>Sizing and signal quality</legend><div class="form-grid">
            <label>Allocation ({{ account()?.currency || 'account currency' }})<input name="allocation" type="number" [(ngModel)]="draft.allocation" min="1" [max]="allocationCeiling()" required /></label>
            <label>Risk per entry (%) · maximum {{ account()?.limits?.risk_pct_max }}<input name="risk" type="number" [(ngModel)]="draft.risk_pct" min="0.01" [max]="account()?.limits?.risk_pct_max ?? 0" step="0.01" required /></label>
            <label>Minimum setup quality / 100<input name="quality" type="number" [(ngModel)]="draft.minimum_quality" min="0" max="100" step="1" required /></label>
          </div></fieldset>
          <fieldset class="form-section"><legend>Session and expiry</legend><div class="form-grid">
            <label>IANA timezone<input name="timezone" [(ngModel)]="draft.timezone" placeholder="Asia/Singapore" required /></label>
            <label>Session starts<input name="start" type="time" [(ngModel)]="draft.start_time" required /></label>
            <label>Session ends<input name="end" type="time" [(ngModel)]="draft.end_time" required /></label>
            <label>Expire after enabling (hours)<input name="expiry" type="number" [(ngModel)]="draft.expires_hours" min="1" [max]="account()?.limits?.expiry_hours_max ?? 0" required /></label>
          </div></fieldset>
          <fieldset><legend>Session starting days</legend>@for (day of days; track day.value) { <label class="inline"><input type="checkbox" [checked]="draft.weekdays.includes(day.value)" (change)="toggleDay(day.value)" />{{ day.label }}</label> }</fieldset>
          @if (broker === 'oanda') {
            <label>Position-management policy<select name="management" [(ngModel)]="managementPreset"><option value="none">Legacy: one entry, full exit at TP1</option><option value="managed">Managed exits: break-even, ATR trailing and 50/25/25 targets</option><option value="campaign">Livermore-style campaign: managed exits plus up to three entries</option></select></label>
          } @else {
            <p class="notice">Capital demo phase: market entries with broker-held stop/target only. Position management, campaigns, partial exits and in-app closes are not implemented for this account.</p>
          }
          @if (managementPreset !== 'none') {
            <p class="notice">Opt-in rules: at +1R tighten toward entry (costs not covered); at +2R trail 1.5× ATR from completed execution candles, never widening. Close 50% at canonical TP1, 25% at TP2 and the rest at TP3. Stop and final TP3 remain broker-held. App-managed exits may be delayed by outages or closed markets. A gap can trigger the broker-held final target before earlier partial exits run, closing the remainder instead. First two exit quantities round down to broker precision; the remainder stays for TP3. Minimum trade sizes can block this plan.</p>
            @if (managementPreset === 'campaign') { <p>Campaign: total planned risk no more than the selected risk percentage, capped at 0.25% of allocation across all entries. Unit caps 50/30/20; additions at +1R/+2R from the initial fill require fresh confirmation. No averaging down or automatic reactivation. Pausing stops additions, not protection management.</p> }
            @if (!account()?.management_enabled) { <p class="error">Position management is disabled on this account's server configuration. This policy can be saved as a draft but cannot be enabled for automated trading.</p> }
            @if (managementPreset === 'campaign' && !account()?.campaign_enabled) { <p class="error">Pyramiding is disabled on this account's server configuration. A campaign draft cannot be enabled for automated trading.</p> }
            <p>Management and pyramiding require separate non-live broker validation and explicit server activation. Existing positions do not inherit these policies. Saving or recreating a draft never enables a server switch.</p>
          }
          <p>Overnight sessions belong to the day they start. Entry expiry/session end only stops new entries and additions; it does not close positions. All entries require fresh strategy confirmation and account risk checks. Strategy settings and the selected management policy are captured with this draft.</p>
          <button type="submit" class="primary" [disabled]="!planForm.valid || !draft.weekdays.length || !account()?.connected || !account()?.storage_ready || account()?.environment !== environment || !account()?.allocation_eligible || loading() || busy() || !!checkingReadiness() || !!uncertainOperation()">Save draft — no trading yet</button>
        </form>
      </section>
      <section class="panel" [hidden]="workspaceSection() !== 'plans'" aria-label="Trading plans">
        <div class="panel-heading"><div><span class="eyebrow">Step 2 · Review and authorize</span><h3>Plans and current status</h3></div><button class="primary" (click)="workspaceSection.set('draft')">Create a new draft</button></div>
        <p class="muted">A completed entry attempt is not a closed position. Check Activity for the broker trade state and current protection.</p>
        <label class="inline"><input type="checkbox" [ngModel]="showArchived()" (ngModelChange)="showArchived.set($event)" />Show archived plans</label>
        <p>Archived plans cannot be activated in place. Recreate one as a new draft, review current rules and explicitly authorize it again. Delete from list is only for unused plans and retains an audit record; it never closes positions.</p>
        @for (plan of visiblePlans(); track plan.plan_id) {
          <article class="plan-card" [id]="'plan-' + plan.plan_id">
            <div class="section-top"><h4>{{ plan.name }} · {{ plan.symbol }} · {{ (plan.environment || 'practice') | uppercase }}</h4><strong>{{ statusLabel(plan.state) }} · {{ statusLabel(liveStatus(plan)) }}</strong></div>
            @if (plan.mode === 'intraday_momentum_v1') { <p class="notice">Intraday Momentum v1 · experimental, not independently validated. Existing original Intraday plans are unchanged.</p> }
            <p><strong>Latest plan status:</strong> {{ plan.reason }}</p>
            <section class="notice" aria-label="Why no trade?">
              <h5>Why no trade?</h5>
              <p><strong>Plan:</strong> {{ statusLabel(plan.state) }} · {{ broker }} / {{ environment }}</p>
              <p><strong>Last recorded plan check:</strong> {{ plan.last_checked_at ? (plan.last_checked_at | date:'medium') : 'No recorded check — worker evaluation is unverified' }}</p>
              <p><strong>Latest recorded reason:</strong> {{ plan.reason || 'No reason recorded' }}</p>
              <p><strong>Permitted session:</strong> {{ dayNames(plan.weekdays) }} · {{ plan.start_time }}–{{ plan.end_time }} {{ plan.timezone }}</p>
              @if (latestAttempt(plan); as evidence) {
                <p><strong>Linked execution evaluation:</strong> {{ evidence.evaluated_at | date:'medium' }} · {{ statusLabel(evidence.status) }}</p>
                <p><strong>Order placement recorded:</strong> {{ evidence.order_placed ? 'Yes — review broker evidence below' : 'No in this evaluation; this does not exclude an unresolved submission' }}</p>
                @for (blocker of evidence.gateway_reasons || []; track $index) { <p>{{ blocker }}</p> }
                @if (evidence.execution_blocked) { <p>{{ evidence.execution_blocked }}</p> }
                <p><strong>Broker trade reference:</strong> {{ evidence.trade_id || 'Not available — a fill is not established by this panel' }}</p>
                @if (evidence.status_warning) { <p class="error">{{ evidence.status_warning }}</p> }
              } @else {
                <p>No linked execution record is loaded. This is not evidence that no qualifying setup occurred or that no order was submitted.</p>
              }
              <p class="muted">Scheduler heartbeat, last qualifying setup and historical analysis freshness are not available here. A recorded plan check does not prove the worker is healthy now. This is a latest-evidence summary, not a complete evaluation history.</p>
              @if (statusError() || uncertainOperation()) { <p class="error">Status may be stale or incomplete. Refresh and review the operation warning before drawing conclusions.</p> }
              <button (click)="workspaceSection.set('activity')">Review execution Activity</button>
              <button (click)="loadEvaluations(plan)" [disabled]="!!evaluationLoading()">Load recorded worker checks — read only</button>
              @if (evaluationErrors()[plan.plan_id]; as error) { <p class="error">{{error}}</p> }
              @if (evaluations()[plan.plan_id]; as records) {
                <details><summary>Recorded worker checks · latest {{records.length}}</summary>
                  <p>Up to 50 records, newest first, from deployment onward. Missing records do not prove no signal or no order. Account-wide failures before plan evaluation and scheduler heartbeat are not recorded here.</p>
                  @for (record of records; track record.evaluation_id) {
                    <p><strong>{{record.checked_at | date:'medium'}} · {{record.stage}}</strong> · saved plan v{{record.plan_version}} · {{record.mode}}</p>
                    @for (check of record.checks; track $index) { <p>{{check.status | uppercase}} · {{check.name}} — {{check.detail}}</p> }
                    @if (record.request_id) { <p>Linked attempt: {{record.request_id}} — review Activity for broker outcome.</p> }
                  } @empty { <p>No recorded worker checks in this workspace. Evaluation is unverified.</p> }
                </details>
              }
            </section>
            @if (latestAttempt(plan); as attempt) {
              @if (attempt.execution_blocked || attempt.gateway_reasons?.length) { <p class="notice"><strong>Latest entry check:</strong> {{ attempt.execution_blocked || attempt.gateway_reasons?.join('; ') }}</p> }
              @if (attempt.status_warning) { <p class="error">{{ attempt.status_warning }}</p> }
            }
            @if (plan.state === 'ARMED' || plan.state === 'ACTIVE') { <p class="muted">This plan is enabled, not a confirmed trade. The worker checks approximately every minute, including when this page is closed. An entry requires the permitted session, an unexpired plan, a qualifying signal and all account/risk checks. No trade is guaranteed.</p> }
            @if (planErrors()[plan.plan_id]; as reason) { <p class="error" role="alert"><strong>Last plan-changing request:</strong> {{ reason }}</p> }
            <p>{{ plan.mode.replace('_', ' ') }} horizon · {{ plan.direction }} · {{ plan.allocation | number:'1.2-2' }} {{ plan.currency }} allocation · {{ plan.risk_pct }}% risk · minimum quality {{ plan.minimum_quality }}</p>
            @if (plan.management?.enabled) { <p>Management policy {{ plan.management_policy_version }} · {{ plan.management_authorized ? 'Authorized for resulting trades' : 'Not authorized yet' }}{{ plan.management?.pyramiding ? ' · Confirmed campaign stages: ' + (plan.campaign_stage ?? 0) + ' / 3' : '' }}</p> }
            <details class="workspace-help"><summary>Session and saved Strategy rules</summary>
            <p>{{ dayNames(plan.weekdays) }} · {{ plan.start_time }}–{{ plan.end_time }} {{ plan.timezone }}</p>
            <p>Saved rules: conviction {{ plan.strategy_settings.conviction_threshold }}, ADX {{ plan.strategy_settings.adx_threshold }}, stop {{ plan.strategy_settings.atr_multiplier_sl }}× ATR, final reference target {{ plan.strategy_settings.atr_multiplier_tp }}× ATR, {{ plan.strategy_settings.aggressiveness_mode }}. {{ plan.management?.partial_exits ? 'Managed exits: 50% TP1 / 25% TP2 / remainder TP3, with broker-held final TP3.' : 'Full-position take-profit at TP1.' }}</p>
            </details>
            @if (!hasCurrentRules(plan)) { <p class="error">Legacy or outdated analysis rules: refresh the account, review Strategy/ATR settings and create a new draft before enabling automated trading. Existing broker positions are unchanged.</p> }
            <p>Last checked: {{ plan.last_checked_at ? (plan.last_checked_at | date:'medium') : 'Not checked yet' }} · Expires: {{ plan.expires_at ? (plan.expires_at | date:'medium') : 'Set when enabled' }}</p>
            @if (plan.state === 'DRAFT' || plan.state === 'PAUSED') {
              <button (click)="checkReadiness(plan)" [disabled]="!canCheckReadiness(plan)">{{ checkingReadiness() === plan.plan_id ? 'Checking readiness — read only…' : 'Check trading readiness — no orders' }}</button>
              @if (readinessErrors()[plan.plan_id]; as reason) { <p class="error" role="alert">{{ reason }}</p> }
              @if (readinessFor(plan); as report) {
                <section class="notice readiness-report" aria-label="Read-only readiness results">
                  <h5>{{ report.prerequisites_passed ? 'Checked prerequisites passed' : 'Readiness check found blockers' }}</h5>
                  <p>Checked {{ report.checked_at | date:'medium' }} · plan version {{ report.plan_version }}. Historical result only: it does not enable trading, authorize this plan, guarantee an entry or replace execution-time checks.</p>
                  <p>Diagnostic reference: <code>{{ report.diagnostic_id }}</code></p>
                  <button (click)="copyReadiness(report)">Copy diagnostic summary</button>
                  @if (copyFeedback()?.id === report.diagnostic_id) { <p role="status">{{ copyFeedback()?.message }}</p> }
                  <ol>@for (check of report.checks; track $index) {
                    <li [class.error]="check.status === 'failed'"><strong>{{ check.label }} — {{ check.status.replace('_', ' ') }}</strong> · {{ check.duration_ms | number:'1.0-0' }} ms<p>{{ check.message }} @if (check.error_code) { <code>{{ check.error_code }}</code> }</p></li>
                  }</ol>
                </section>
              }
              @if (plan.environment === environment) {
                <label class="inline"><input type="checkbox" [checked]="confirmed.has(plan.plan_id)" (change)="toggleConfirmation(plan.plan_id)" />I authorize the reviewed {{ plan.environment === 'live' ? 'REAL MONEY' : 'DEMO / virtual funds' }} entry plan on account {{ plan.account_id }} under these limits.</label>
                @if (plan.management?.enabled) { <label class="inline"><input type="checkbox" [checked]="managementConfirmed.has(plan.plan_id)" (change)="toggleManagementConfirmation(plan.plan_id)" />I authorize +1R break-even, +2R / 1.5 ATR trailing, 50/25/25 exits{{ plan.management?.pyramiding ? ' and up to three campaign entries within the total risk cap' : '' }}. These rules remain active for the resulting trades even if I pause entries.</label> }
                <label>Type the complete {{ plan.environment === 'live' ? 'live' : 'demo' }} account ID to confirm<input [name]="'confirm-' + plan.plan_id" [(ngModel)]="accountConfirmations[plan.plan_id]" autocomplete="off" /></label>
                <p class="notice">Enabling this plan authorizes automatic order placement when its conditions and risk checks pass. It does not just enable tracking, and it does not necessarily place an order immediately. Pausing stops future entries, not existing positions.</p>
                @if (armingBlockers(plan).length) { <div class="notice" role="status"><strong>Cannot enable this plan yet:</strong><ul>@for (reason of armingBlockers(plan); track reason) { <li>{{ reason }}</li> }</ul><p>The server performs final account, strategy and risk checks before enabling automated trading.</p></div> }
                <button class="primary" (click)="change(plan, 'arm')" [disabled]="!canArm(plan)">{{ plan.environment === 'live' ? 'Authorize live automated trading' : 'Enable this demo trading plan' }}</button>
              } @else { <p>This plan cannot execute on the selected account. Select its original environment; it cannot be transferred.</p> }
            }
            @if (plan.state === 'ARMED' || plan.state === 'ACTIVE') { <button (click)="change(plan, 'pause')" [disabled]="busy() || !!checkingReadiness() || !!uncertainOperation()">Pause new entries</button> }
            @if (plan.state !== 'ARMED' && plan.state !== 'ACTIVE' && plan.state !== 'FIRING' && plan.state !== 'ARCHIVED') { <button (click)="change(plan, 'archive')" [disabled]="busy() || !!checkingReadiness() || !!uncertainOperation()">Archive</button> }
            @if (plan.state === 'ARCHIVED') { <button (click)="recreateDraft(plan)" [disabled]="!canRecreate(plan)">Recreate as new draft — review above</button> }
            @if (['DRAFT', 'PAUSED', 'ARCHIVED'].includes(plan.state)) {
              <button (click)="beginDelete(plan)" [disabled]="!canDelete(plan)">Delete from list…</button>
              @if (plan.request_id || hasHistory(plan)) { <p>This plan has execution history. Keep it archived; Activity and audit records must remain available.</p> }
              @if (deleteCandidate() === plan.plan_id) {
                <p class="notice">Remove this unused plan from the list? The audit record is retained. No orders, positions or broker protection will be changed.</p>
                @if (deleteVersion() !== plan.version) { <p class="error">This plan changed after you opened confirmation. Cancel, refresh and review it again.</p> }
                <label>Type plan name exactly: {{ plan.name }}<input [name]="'delete-' + plan.plan_id" [(ngModel)]="deleteConfirmations[plan.plan_id]" autocomplete="off" /></label>
                <button class="danger" (click)="deletePlan(plan)" [disabled]="!canDelete(plan) || deleteVersion() !== plan.version || deleteConfirmations[plan.plan_id] !== plan.name">Confirm delete from list</button><button (click)="cancelDelete()" [disabled]="busy() || !!checkingReadiness() || !!uncertainOperation()">Cancel</button>
              }
            }
            @if (plan.state === 'FIRING' || plan.state === 'NEEDS_REVIEW') { <p class="error">Do not re-submit. Check Activity and the {{ broker === 'capital' ? 'Capital demo' : 'OANDA' }} account. Submission can be in flight or unresolved.</p> }
          </article>
        } @empty { <p>No saved plans. A watchlist entry alone never authorises trading.</p> }
      </section>
      <section class="panel" [hidden]="workspaceSection() !== 'activity'" aria-label="Positions and Activity">
        <div class="panel-heading"><div><span class="eyebrow">Step 3 · Monitor broker outcomes</span><h3>Activity and broker outcomes</h3><p>Recorded positions, protection, P&amp;L and execution events. Snapshot times and warnings identify stale values.</p></div></div>
        @if (actionsError()) { <p class="error" role="alert">{{ actionsError() }}</p> }
        <p>Last refreshed: {{ refreshedAt() ? (refreshedAt() | date:'medium') : 'Not loaded' }}. Refresh waits 30 seconds after the preceding refresh or operation completes; the deployed worker checks enabled plans independently every minute.</p>
        @for (item of activity(); track item.request_id) {
          <article class="activity-row"><strong>{{ item.symbol }} · {{ item.status }}</strong><span>{{ item.evaluated_at | date:'medium' }}</span>
            <p>{{ item.execution_blocked || item.gateway_reasons?.join('; ') }}</p>
            @if (item.status_warning) { <p class="error">{{ item.status_warning }}</p> }
            @if (item.management_warning) { <p class="error">{{ item.management_warning }} · {{ item.management_checked_at | date:'medium' }}</p> }
            @if (item.intent; as intent) {
              <p>Entry intent (not proof of a fill): planned entry {{ intent.entry_price | number:'1.2-8' }} · stop {{ intent.stop_loss | number:'1.2-8' }} · broker take-profit ({{ item.management?.partial_exits ? 'TP3 final protection' : 'TP1 full exit' }}) {{ intent.take_profit | number:'1.2-8' }}.</p>
              @if (item.execution_reward_risk != null) { <p>Planned reward/risk to the submitted broker target: {{ item.execution_reward_risk | number:'1.2-2' }}:1 before spread, slippage and charges. This is not the final-target analysis ratio.</p> }
            }
            @if (item.canonical_plan; as levels) { <p>Canonical targets at entry: TP1 {{ levels.take_profit_1 | number:'1.2-8' }} · TP2 {{ levels.take_profit_2 | number:'1.2-8' }} · TP3 {{ levels.take_profit_3 | number:'1.2-8' }}. {{ item.management?.enabled ? 'This trade has an explicitly authorized management policy; check server management status and the action ledger below.' : 'Legacy trade: TP2/TP3 are references, not additional broker orders. Partial exits and trailing management are not active.' }}</p> }
            @if (item.trade_id) {
              <p>{{ item.broker === 'capital' ? 'Capital deal' : 'OANDA trade' }} {{ item.trade_id }} · {{ item.broker_trade?.state || item.status }}</p>
              @if (item.broker_trade; as trade) {
                <div class="account-grid broker-position">
                  <div><span>Actual fill price (instrument quote)</span><strong>{{ trade.price != null ? (trade.price | number:'1.2-8') : 'Unavailable' }}</strong></div>
                  <div><span>Remaining units (signed)</span><strong>{{ trade.currentUnits ?? 'Unavailable' }}</strong></div>
                  <div><span>Broker stop-loss (instrument quote)</span><strong>{{ trade.stop_loss != null ? (trade.stop_loss | number:'1.2-8') : 'No active fixed stop reported' }}</strong></div>
                  <div><span>Broker take-profit (instrument quote)</span><strong>{{ trade.take_profit != null ? (trade.take_profit | number:'1.2-8') : 'No active target reported' }}</strong></div>
                  <div><span>Unrealized P&amp;L ({{ item.currency || 'account currency' }})</span><strong>{{ trade.unrealizedPL != null ? (trade.unrealizedPL | number:'1.2-2') : 'Unavailable — not assumed zero' }}</strong></div>
                  <div><span>Realized P&amp;L ({{ item.currency || 'account currency' }})</span><strong>{{ trade.realizedPL != null ? (trade.realizedPL | number:'1.2-2') : 'Unavailable' }}</strong></div>
                  <div><span>Financing reported separately ({{ item.currency || 'account currency' }})</span><strong>{{ trade.financing != null ? (trade.financing | number:'1.2-2') : 'Unavailable' }}</strong></div>
                </div>
                @if (trade.trailing_stop_distance != null) { <p>Broker-reported trailing stop distance: {{ trade.trailing_stop_distance }} (instrument quote units).</p> }
                @if (trade.state !== 'CLOSED' && !trade.has_protective_stop) { <p class="error">Protective stop is not confirmed. Check {{ item.broker === 'capital' ? 'the Capital demo account' : 'OANDA' }} immediately.</p> }
                <p>Broker details checked: {{ trade.refreshed_at ? (trade.refreshed_at | date:'medium') : 'Timestamp unavailable — treat as last known' }}. P&amp;L is a polled broker snapshot, not a streaming price or guaranteed net exit amount. A refresh warning means these values are stale.</p>
              } @else { <p>Broker position details have not been refreshed. Planned levels above do not confirm active protection or a current profit.</p> }
            }
            @if (item.trade_id && item.broker_trade?.state === 'OPEN') {
              <label>Close this recorded position only — type trade ID {{ item.trade_id }}<input [name]="'close-' + item.request_id" [(ngModel)]="closeConfirmations[item.request_id!]" autocomplete="off" /></label>
              <button class="danger" (click)="closePosition(item)" [disabled]="busy() || !account()?.management_enabled || closeConfirmations[item.request_id!] !== item.trade_id">Close remaining position · {{ item.environment === 'live' ? 'REAL MONEY' : 'practice' }}</button>
            }
            @if (item.client_order_id) { <p>Broker client ID: {{ item.client_order_id }}</p> }
            @if (item.broker !== 'capital' && (item.status === 'NEEDS_REVIEW' || item.status === 'SUBMITTING' || item.trade_id)) { <button (click)="reconcile(item)" [disabled]="busy() || !!checkingReadiness() || !!uncertainOperation()">Reconcile with OANDA — no new order</button> }
            @if (item.broker === 'capital' && (item.status === 'NEEDS_REVIEW' || item.status === 'SUBMITTING')) { <p class="error">Capital demo orders carry no client reference; inspect the Capital demo account to resolve this attempt.</p> }
          </article>
        } @empty { <p>No execution attempts recorded.</p> }
        <h4>Position-management action ledger</h4>
        <button (click)="loadActions()" [disabled]="busy() || !!checkingReadiness() || !!uncertainOperation()">Refresh management actions — no orders</button>
        @for (action of managedActions(); track action.action_id) {
          <article class="activity-row"><strong>{{ action.kind }} · {{ action.state }} · trade {{ action.trade_id }}</strong><p>{{ action.created_at | date:'medium' }} · {{ action.reason }}</p>
            @if (action.state === 'NEEDS_REVIEW' || action.state === 'SUBMITTING') { <button (click)="reconcileAction(action)" [disabled]="busy() || !!checkingReadiness() || !!uncertainOperation()">Reconcile action — never resubmit</button> }
          </article>
        }
      </section>
    </section>
  `,
  styles: [`
    :host { display: block; margin-bottom: 36px; }
    .automation-page { color: var(--text-primary); }
    .section-top { display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; }
    h2 { font-size: 1.35rem; } h3 { font-size: 1rem; margin-bottom: 12px; } h4 { margin: 0; font-size: 0.95rem; }
    p { font-size: 0.83rem; color: var(--text-secondary); line-height: 1.65; margin: 10px 0; }
    .panel { border: 1px solid var(--border-color); border-radius: 10px; padding: 20px; margin: 18px 0; background: var(--card-bg); }
    .notice { border-left: 3px solid var(--warning); padding: 12px; background: var(--bg-tertiary); }
    .error { color: var(--danger); font-weight: 600; }
    .readiness-report code { overflow-wrap: anywhere; }
    .readiness-report li { margin-block: 12px; }
    .readiness-report li p { font-weight: 400; margin-block: 4px; }
    .form-grid, .account-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr)); gap: 14px; }
    label { display: flex; flex-direction: column; gap: 6px; font-size: 0.8rem; color: var(--text-secondary); }
    input, select { min-width: 0; padding: 9px; border: 1px solid var(--border-color); border-radius: 6px; background: var(--bg-primary); color: var(--text-primary); }
    button { padding: 9px 14px; border: 1px solid var(--border-color); border-radius: 6px; background: var(--accent-primary); color: #fff; cursor: pointer; margin: 6px 6px 6px 0; }
    button:disabled { opacity: 0.45; cursor: not-allowed; }
    .inline { display: inline-flex; flex-direction: row; align-items: center; margin: 8px 12px 8px 0; line-height: 1.5; }
    fieldset { border: 1px solid var(--border-color); margin-top: 14px; padding: 8px 12px; } legend { font-size: 0.8rem; color: var(--text-secondary); }
    .account-grid span { display: block; color: var(--text-secondary); font-size: 0.73rem; margin-bottom: 5px; }
    .account-grid strong { font-size: 0.9rem; overflow-wrap: anywhere; }
    .plan-card, .activity-row { border-top: 1px solid var(--border-color); padding: 16px 0; overflow-wrap: anywhere; }
    .activity-row > span { margin-left: 12px; font-size: 0.75rem; color: var(--text-secondary); }
    [hidden] { display:none !important; }
    .workspace-help { margin:16px 0; padding:12px 16px; border:1px solid var(--border-color); border-radius:10px; background:var(--bg-secondary); }
    summary { cursor:pointer; font-weight:600; font-size:.85rem; color:var(--text-secondary); }
    .workspace-metrics { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:16px; margin:20px 0; }
    .workspace-metrics > div { display:flex; flex-direction:column; gap:10px; padding:20px; border-radius:12px; border:1px solid var(--border-color); background:var(--bg-secondary); min-width:0; }
    .workspace-metrics span,.workspace-metrics small { color:var(--text-secondary); font-size:.8rem; line-height:1.5; } .workspace-metrics strong { font-size:1.35rem; overflow-wrap:anywhere; }
    .workspace-nav { display:flex; gap:8px; flex-wrap:wrap; border-bottom:1px solid var(--border-color); padding-bottom:12px; margin-bottom:20px; }
    .workspace-nav button { margin:0; } .workspace-nav button[aria-pressed="true"] { color:var(--accent-primary); border-color:var(--accent-primary); background:var(--bg-tertiary); }
    .workspace-nav span { border:1px solid var(--border-color); border-radius:12px; padding:1px 7px; margin-left:6px; font-size:.75rem; }
    .panel { background:var(--bg-secondary); border-radius:12px; padding:24px; } .panel-heading { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:16px; padding-bottom:16px; margin-bottom:16px; border-bottom:1px solid var(--border-color); }
    .panel-heading h3 { font-size:1.15rem; margin:6px 0; } .eyebrow { color:var(--text-secondary); text-transform:uppercase; font-size:.7rem; letter-spacing:.08em; font-weight:700; }
    .form-section { padding:18px; margin:18px 0; border-radius:10px; } .form-section legend { padding:0 8px; font-size:.85rem; font-weight:700; color:var(--text-primary); }
    button { background:var(--bg-tertiary); color:var(--text-primary); border-radius:8px; min-height:40px; transition:border-color .15s; } button:not(:disabled):hover { border-color:var(--accent-primary); }
    button.primary { background:var(--button-primary-bg, var(--accent-primary)); color:var(--button-primary-text, #fff); font-weight:700; } button.danger { color:var(--danger); border-color:var(--danger); background:var(--bg-secondary); }
    button:focus-visible,summary:focus-visible,input:focus-visible,select:focus-visible { outline:2px solid var(--accent-primary); outline-offset:3px; }
    .plan-card,.activity-row { border:1px solid var(--border-color); border-radius:10px; padding:20px; margin-top:16px; background:var(--bg-primary); }
    .plan-card h4 { font-size:1rem; } .plan-card > .section-top > strong { font-size:.8rem; border:1px solid var(--border-color); border-radius:8px; padding:8px 10px; color:var(--text-primary); background:var(--bg-secondary); }
    .broker-position > div,.account-grid > div { padding:12px; border:1px solid var(--border-color); border-radius:8px; background:var(--bg-secondary); }
    input:not([type="checkbox"]),select { min-height:40px; box-sizing:border-box; width:100%; } input[type="checkbox"] { flex-shrink:0; width:16px; height:16px; accent-color:var(--accent-primary); }
    .notice,.error { overflow-wrap:anywhere; } .notice { border-radius:6px; }
    .account-context { border-left-color:var(--accent-primary); } .account-context.live-context { border-left-color:var(--danger); }
    @media(max-width:700px) { .workspace-metrics { grid-template-columns:1fr; } .panel { padding:16px; } .plan-card,.activity-row { padding:14px; } .section-top { align-items:stretch; } .workspace-nav button { flex:1 1 140px; } }
  `],
})
export class PracticeAutomationComponent implements OnInit, OnDestroy {
  workspaceSection = signal<'plans' | 'draft' | 'activity' | 'account'>('plans');
  enabledPlanCount = computed(() => this.plans().filter(plan => ['ARMED', 'ACTIVE'].includes(plan.state)).length);
  attentionCount = computed(() => this.activity().filter(item => ['NEEDS_REVIEW', 'SUBMITTING'].includes(item.status || '') || item.status_warning || item.management_warning).length);
  store = inject(MarketDataStore);
  private service = inject(MarketAnalyzerService);
  private researchDrafts = inject(ResearchDraftStore);
  private poll?: Subscription;
  private readonly destroyed$ = new Subject<void>();
  private destroyed = false;
  private failedStatusStep = '';
  private defaultsApplied = false;
  readonly statusTimeoutMs = 25000;
  private readonly operationTimeoutMs = 35000;
  @Input() broker: 'oanda' | 'capital' = 'oanda';
  private get brokerArgs(): [] | ['capital'] { return this.broker === 'capital' ? ['capital'] : []; }
  @Input() environment: 'practice' | 'live' = 'live';
  @Output() environmentChange = new EventEmitter<'practice' | 'live'>();
  account = signal<PracticeAccount | null>(null);
  plans = signal<AutomationPlan[]>([]);
  showArchived = signal(true);
  draftSource = signal('');
  deleteCandidate = signal<string | null>(null);
  deleteVersion = signal<number | null>(null);
  deleteConfirmations: Record<string, string> = {};
  activity = signal<ExecutionDecision[]>([]);
  loading = signal(false);
  busy = signal(false);
  checkingReadiness = signal<string | null>(null);
  readinessResults = signal<Record<string, AutomationReadiness>>({});
  readinessErrors = signal<Record<string, string>>({});
  copyFeedback = signal<{ id: string; message: string } | null>(null);
  operationError = signal('');
  statusError = signal('');
  actionsError = signal('');
  error = computed(() => this.operationError() || this.statusError());
  pendingStatus = signal<string[]>([]);
  operationLabel = signal('');
  planErrors = signal<Record<string, string>>({});
  uncertainOperation = signal('');
  reviewReady = signal(false);
  refreshedAt = signal<Date | null>(null);
  managementPreset = 'none';
  managementConfirmed = new Set<string>();
  managedActions = signal<ManagedAction[]>([]);
  closeConfirmations: Record<string, string> = {};
  private closeActionIds: Record<string, string> = {};
  confirmed = new Set<string>();
  accountConfirmations: Record<string, string> = {};
  readonly days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((label, value) => ({ label, value }));
  draft: AutomationPlanInput = { environment: 'live', allocation_currency: '', name: '', symbol: '', mode: 'long_term', direction: 'either', allocation: 0, risk_pct: 0,
    minimum_quality: 0, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', weekdays: [0, 1, 2, 3, 4], start_time: '08:00', end_time: '17:00', expires_hours: 0 };

  ngOnInit() {
    if (this.broker === 'capital') this.environment = 'practice';
    this.draft.environment = this.environment;
    this.store.init(); this.load();
  }
  ngOnDestroy() { this.destroyed = true; this.poll?.unsubscribe(); this.destroyed$.next(); this.destroyed$.complete(); }

  private scheduleRefresh() {
    this.poll?.unsubscribe();
    if (!this.destroyed) this.poll = timer(30000).subscribe(() => this.load());
  }

  private statusRequest<T>(label: string, request: Observable<T>): Observable<T> {
    this.pendingStatus.update(pending => [...pending, label]);
    return request.pipe(tap(() => this.pendingStatus.update(pending => pending.filter(value => value !== label))),
      catchError(err => { this.failedStatusStep = label; return throwError(() => err); }));
  }

  switchEnvironment(value: 'practice' | 'live') {
    if (this.loading() || this.busy() || this.checkingReadiness() || this.uncertainOperation() || value === this.environment || !['practice', 'live'].includes(value)) return;
    this.environment = value;
    this.cancelDelete(); this.draftSource.set('');
    this.account.set(null); this.plans.set([]); this.activity.set([]); this.managedActions.set([]);
    this.confirmed.clear(); this.managementConfirmed.clear(); this.accountConfirmations = {}; this.closeConfirmations = {}; this.closeActionIds = {};
    this.defaultsApplied = false; this.managementPreset = 'none'; this.refreshedAt.set(null);
    this.operationError.set(''); this.statusError.set(''); this.actionsError.set(''); this.planErrors.set({});
    this.readinessResults.set({}); this.readinessErrors.set({});
    this.draft = { ...this.draft, environment: value, allocation_currency: '', name: '', allocation: 0, risk_pct: 0 };
    this.environmentChange.emit(value);
    this.load();
  }

  load() {
    if (this.destroyed || this.loading() || this.busy() || this.checkingReadiness()) return;
    this.poll?.unsubscribe();
    const environment = this.environment;
    this.loading.set(true);
    this.pendingStatus.set([]); this.failedStatusStep = ''; this.reviewReady.set(false);
    this.statusRequest('/automation/account', this.service.getPracticeAccount(environment, ...this.brokerArgs)).pipe(switchMap(account => !account.connected || account.owner_authorized === false
      ? of({ account, plans: { plans: [] as AutomationPlan[] }, activity: { decisions: [] as ExecutionDecision[] } })
      : forkJoin({ account: of(account), plans: this.statusRequest('/automation/plans', this.service.getAutomationPlans(environment, ...this.brokerArgs)), activity: this.statusRequest('/automation/activity', this.service.getAutomationActivity(environment, ...this.brokerArgs)) })),
      timeout(this.statusTimeoutMs), throwIfEmpty(() => new Error('Status response was empty')), takeUntil(this.destroyed$),
      finalize(() => { this.loading.set(false); this.pendingStatus.set([]); this.scheduleRefresh(); })).subscribe({
      next: data => {
        if (environment !== this.environment) return;
        if (this.account()?.account_id !== data.account.account_id || this.account()?.environment !== data.account.environment) {
          this.readinessResults.set({}); this.readinessErrors.set({});
          this.cancelDelete(); this.draftSource.set('');
          this.confirmed.clear(); this.managementConfirmed.clear(); this.accountConfirmations = {}; this.closeConfirmations = {}; this.closeActionIds = {}; this.managedActions.set([]);
        }
        for (const previous of this.plans()) {
          const current = data.plans.plans.find(plan => plan.plan_id === previous.plan_id);
          if (!current || current.version !== previous.version || current.state !== previous.state) {
            this.confirmed.delete(previous.plan_id); this.managementConfirmed.delete(previous.plan_id); delete this.accountConfirmations[previous.plan_id];
          }
        }
        this.account.set(data.account); this.plans.set(data.plans.plans); this.activity.set(data.activity.decisions);
        if (!this.defaultsApplied && data.account.limits) {
          this.draft.environment = environment;
          this.draft.allocation = Math.min(data.account.equity ?? 0, data.account.limits.live_allocation_max ?? 0);
          this.draft.allocation_currency = data.account.currency ?? '';
          this.draft.risk_pct = data.account.limits.risk_pct_max;
          this.draft.minimum_quality = data.account.limits.minimum_quality_default;
          this.draft.expires_hours = data.account.limits.expiry_hours_default;
          this.defaultsApplied = true;
        }
        const research = this.researchDrafts.draft();
        if (research) {
          this.researchDrafts.draft.set(null);
          const source = data.plans.plans.find(plan => plan.plan_id === research.plan.plan_id);
          if (source && source.version === research.plan.version && source.account_id === data.account.account_id && research.plan.account_id === data.account.account_id && source.environment === this.environment && research.plan.environment === this.environment && (source.broker || 'oanda') === this.broker && (research.plan.broker || 'oanda') === this.broker && data.account.connected) {
            this.draft = {environment:source.environment, allocation_currency:source.currency, name:`${source.name} research`, symbol:source.symbol,
              mode:source.mode,direction:source.direction,allocation:source.allocation,risk_pct:source.risk_pct,minimum_quality:source.minimum_quality,
              timezone:source.timezone,weekdays:[...source.weekdays],start_time:source.start_time,end_time:source.end_time,expires_hours:source.expires_hours};
            this.managementPreset = 'none'; this.confirmed.clear(); this.managementConfirmed.clear(); this.accountConfirmations = {};
            this.draftSource.set(`${source.name} — research copy; original remains unchanged. Saving captures current shared rules; verify them before saving.`);
            this.workspaceSection.set('draft');
          } else {
            this.operationError.set('Research source changed or belongs to a different account. Return to Research and review again; no draft was imported.');
          }
        }
        this.refreshedAt.set(new Date()); this.statusError.set('');
        this.reviewReady.set(data.account.connected && data.account.owner_authorized !== false);
        if (data.account.management_enabled) this.loadActions();
      },
      error: err => {
        if (environment !== this.environment) return;
        const step = this.failedStatusStep || this.pendingStatus().join(', ') || 'automation status';
        this.statusError.set(err instanceof TimeoutError ? `Status refresh timed out after ${this.statusTimeoutMs / 1000}s while waiting for ${step}. Account verification is stale; use Refresh status to retry. Enabling automated trading remains blocked until verification succeeds.` : apiErrorMessage(err, `Cannot verify ${step}`));
        this.account.set(null); this.refreshedAt.set(null);
      },
    });
  }

  toggleManagementConfirmation(id: string) { this.managementConfirmed.has(id) ? this.managementConfirmed.delete(id) : this.managementConfirmed.add(id); }

  loadActions() {
    const environment = this.environment;
    this.service.getManagedActions(environment, ...this.brokerArgs).pipe(timeout(this.statusTimeoutMs), takeUntil(this.destroyed$)).subscribe({
      next: result => { if (environment === this.environment) { this.managedActions.set(result.actions); this.actionsError.set(''); } },
      error: err => { if (environment === this.environment) this.actionsError.set(apiErrorMessage(err, 'Cannot refresh management actions; displayed actions are last known')); },
    });
  }

  closePosition(item: ExecutionDecision) {
    const account = this.account();
    if (this.busy() || this.loading() || this.checkingReadiness() || this.uncertainOperation() || account?.environment !== this.environment || !account?.management_enabled || !account.account_id || !item.request_id || !item.trade_id || item.account_id !== account.account_id || item.environment !== account.environment || this.closeConfirmations[item.request_id] !== item.trade_id) return;
    const key = this.closeActionIds[item.request_id] ??= crypto.randomUUID().replaceAll('-', '');
    this.runOperation('Closing the confirmed position', this.service.closeManagedTrade(item.request_id, key, account.account_id, item.environment === 'live', ...this.brokerArgs),
      () => { this.closeConfirmations = {}; this.load(); this.loadActions(); });
  }

  reconcileAction(action: ManagedAction) {
    if (this.busy() || this.loading() || this.checkingReadiness() || this.uncertainOperation() || action.environment !== this.environment || action.account_id !== this.account()?.account_id) return;
    this.runOperation('Reconciling the management action', this.service.reconcileManagedAction(action.action_id, this.environment, ...this.brokerArgs),
      () => { this.load(); this.loadActions(); });
  }

  toggleDay(day: number) { this.draft.weekdays = this.draft.weekdays.includes(day) ? this.draft.weekdays.filter(value => value !== day) : [...this.draft.weekdays, day].sort(); }
  toggleConfirmation(id: string) { this.confirmed.has(id) ? this.confirmed.delete(id) : this.confirmed.add(id); }
  dayNames(days: number[]) { return days.map(day => this.days[day].label).join(', '); }
  evaluations = signal<Record<string,AutomationEvaluation[]>>({});
  evaluationErrors = signal<Record<string,string>>({});
  evaluationLoading = signal('');
  loadEvaluations(plan: AutomationPlan) {
    if (this.evaluationLoading()) return;
    const environment = this.environment, broker = this.broker;
    this.evaluationLoading.set(plan.plan_id);
    this.evaluationErrors.update(errors=>({...errors,[plan.plan_id]:''}));
    this.evaluations.update(records=>{const next={...records};delete next[plan.plan_id];return next;});
    this.service.getAutomationEvaluations(plan).pipe(timeout(this.statusTimeoutMs),takeUntil(this.destroyed$),finalize(()=>this.evaluationLoading.set(''))).subscribe({
      next: result=>{if (this.environment===environment && this.broker===broker) this.evaluations.update(records=>({...records,[plan.plan_id]:result.evaluations}));},
      error: ()=>{if (this.environment===environment && this.broker===broker) this.evaluationErrors.update(errors=>({...errors,[plan.plan_id]:'Worker history unavailable. No conclusion about execution can be drawn.'}));},
    });
  }

  latestAttempt(plan: AutomationPlan) { return plan.request_id ? this.activity().find(item => item.request_id === plan.request_id) : undefined; }
  liveStatus(plan: AutomationPlan) { return this.latestAttempt(plan)?.status || plan.run_status; }
  statusLabel(status?: string) {
    const labels: Record<string, string> = {
      DRAFT: 'Draft — trading not enabled', NOT_ARMED: 'Not enabled', ARMED: 'Enabled — waiting for entry',
      ACTIVE: 'Enabled', WAITING: 'Waiting for qualifying entry', BLOCKED: 'Entry blocked — see reason',
      PAUSED: 'Paused — no new entries', ARCHIVED: 'Archived', EXPIRED: 'Expired — no new entries',
      FIRING: 'Entry attempt in progress — do not retry', SUBMITTING: 'Submitting order — do not retry',
      SUBMITTED: 'Order submitted — fill not yet confirmed', FILLED: 'Broker-confirmed fill', OPEN: 'Broker position open',
      CLOSED: 'Broker position closed', COMPLETED: 'Entry attempt complete', NEEDS_REVIEW: 'Outcome unknown — review required',
    };
    return labels[status ?? ''] || status?.replaceAll('_', ' ').toLowerCase() || 'Not reported';
  }

  allocationCeiling() { return this.environment === 'live' ? Math.min(this.account()?.equity ?? 0, this.account()?.limits?.live_allocation_max ?? 0) : this.account()?.equity ?? 0; }

  armingBlockers(plan: AutomationPlan): string[] {
    const account = this.account();
    const reasons: string[] = [];
    if (this.busy()) reasons.push(`${this.operationLabel() || 'A plan-changing request'} is still pending. Do not re-submit while its outcome is unknown.`);
    if (this.checkingReadiness()) reasons.push('A read-only readiness check is pending; no authorization or order request is being sent.');
    if (this.loading()) reasons.push(`Waiting for status verification: ${this.pendingStatus().join(', ') || 'account, plans and Activity'}. This refresh is limited to ${this.statusTimeoutMs / 1000}s.`);
    if (this.uncertainOperation()) reasons.push('A previous request has an unknown outcome. Refresh status, review plans and Activity, then acknowledge that review before making another change.');
    if (!['DRAFT', 'PAUSED'].includes(plan.state)) reasons.push('Only draft or paused plans can be enabled for automated trading. Recreate archived plans as new drafts.');
    if (!account?.connected) return [...reasons, this.statusError() || account?.error || 'The broker account is not connected and verified.'];
    if (account.owner_authorized === false) reasons.push('The signed-in user is not the configured trading owner.');
    if (account.environment !== this.environment || plan.environment !== this.environment) reasons.push('This plan does not belong to the selected account environment.');
    if (plan.account_id !== account.account_id || plan.currency !== account.currency) reasons.push('The plan account ID or currency does not match the verified broker account.');
    if (!account.allocation_eligible) reasons.push('This account is not eligible under the current allocation/currency policy.');
    if (!account.storage_ready) reasons.push('Durable plan storage is unavailable.');
    if (!account.execution_enabled) reasons.push(`New-entry execution is unavailable; check account eligibility and the server switch (${this.broker === 'capital' ? 'CAPITAL_DEMO_EXECUTION_ENABLED' : this.environment === 'live' ? 'LIVE_TRADING_ENABLED' : 'AUTO_PRACTICE_ENABLED'}).`);
    if (!this.hasCurrentRules(plan)) reasons.push('Legacy or outdated analysis rules: refresh the account, review Strategy/ATR settings and create a new draft.');
    if (plan.management?.enabled && !account.management_enabled) reasons.push(`Position management is disabled on the server (${this.environment === 'live' ? 'LIVE' : 'PRACTICE'}_POSITION_MANAGEMENT_ENABLED).`);
    if (plan.management?.pyramiding && !account.campaign_enabled) reasons.push(`Pyramiding is disabled on the server (${this.environment === 'live' ? 'LIVE' : 'PRACTICE'}_PYRAMIDING_ENABLED).`);
    if (plan.management?.enabled && !this.managementConfirmed.has(plan.plan_id)) reasons.push('Review and explicitly authorize the management/campaign rules.');
    if (!this.confirmed.has(plan.plan_id)) reasons.push('Explicitly authorize this reviewed entry plan.');
    if (this.accountConfirmations[plan.plan_id] !== plan.account_id) reasons.push('Type the complete account ID exactly as displayed, including every hyphen; do not omit separators.');
    return reasons;
  }

  canCheckReadiness(plan: AutomationPlan) {
    return !this.destroyed && !this.busy() && !this.loading() && !this.checkingReadiness()
      && ['DRAFT', 'PAUSED'].includes(plan.state) && !!plan.version
      && plan.environment === this.environment && (plan.broker || 'oanda') === this.broker;
  }

  readinessFor(plan: AutomationPlan) {
    const report = this.readinessResults()[plan.plan_id];
    return report && report.plan_version === plan.version && report.environment === this.environment && report.broker === this.broker ? report : undefined;
  }

  async copyReadiness(report: AutomationReadiness) {
    const summary = JSON.stringify({ diagnostic_id: report.diagnostic_id, checked_at: report.checked_at,
      broker: report.broker, environment: report.environment, plan_version: report.plan_version,
      prerequisites_passed: report.prerequisites_passed, read_only: report.read_only,
      activation_authorized: report.activation_authorized, order_submitted: report.order_submitted,
      failed_checks: report.checks.filter(check => check.status === 'failed').map(({ stage, error_code, message }) => ({ stage, error_code, message })),
      not_checked: report.checks.filter(check => check.status === 'not_checked').map(check => check.stage) }, null, 2);
    try {
      if (!navigator.clipboard) throw new Error('Clipboard is unavailable');
      await navigator.clipboard.writeText(summary);
      this.copyFeedback.set({ id: report.diagnostic_id, message: 'Copied a concise diagnostic summary without credentials, account IDs or broker payloads.' });
    } catch {
      this.copyFeedback.set({ id: report.diagnostic_id, message: 'Clipboard unavailable. Select and copy the diagnostic reference and failed stage codes above.' });
    }
  }

  checkReadiness(plan: AutomationPlan) {
    if (!this.canCheckReadiness(plan)) return;
    const environment = this.environment, broker = this.broker;
    this.poll?.unsubscribe(); this.checkingReadiness.set(plan.plan_id);
    this.readinessErrors.update(errors => ({ ...errors, [plan.plan_id]: '' }));
    this.readinessResults.update(results => Object.fromEntries(Object.entries(results).filter(([id]) => id !== plan.plan_id)));
    this.service.checkAutomationReadiness(plan.plan_id, environment, ...this.brokerArgs).pipe(
      timeout(this.statusTimeoutMs), throwIfEmpty(() => new Error('Readiness response was empty')), takeUntil(this.destroyed$),
      finalize(() => { this.checkingReadiness.set(null); this.scheduleRefresh(); })).subscribe({
      next: report => {
        if (environment !== this.environment || broker !== this.broker) return;
        const current = this.plans().find(item => item.plan_id === plan.plan_id);
        if (report.plan_id !== plan.plan_id || report.plan_version !== current?.version || report.environment !== environment || report.broker !== broker
          || report.read_only !== true || report.activation_authorized !== false || report.order_submitted !== false) {
          const message = apiErrorMessage({ status: 409, error: { detail: 'Readiness response did not match this plan version and account view. Refresh status and check again; it does not grant trading authorization.',
            diagnostic_id: report.diagnostic_id, error_code: 'READINESS_CONTEXT_MISMATCH' } }, 'Cannot use readiness result');
          this.readinessErrors.update(errors => ({ ...errors, [plan.plan_id]: message }));
          return;
        }
        this.readinessResults.update(results => ({ ...results, [plan.plan_id]: report }));
      },
      error: err => {
        if (environment !== this.environment || broker !== this.broker) return;
        const message = err instanceof TimeoutError ? `Read-only readiness check timed out after ${this.statusTimeoutMs / 1000}s. It sent no request to enable this plan or place an order. No automatic retry will run.`
          : apiErrorMessage(err, 'Read-only readiness check failed');
        this.readinessErrors.update(errors => ({ ...errors, [plan.plan_id]: message }));
      },
    });
  }

  hasCurrentRules(plan: AutomationPlan) { return !!this.account()?.level_policy_version && plan.level_policy_version === this.account()?.level_policy_version; }
  canArm(plan: AutomationPlan) { return this.armingBlockers(plan).length === 0; }
  visiblePlans() { return this.plans().filter(plan => plan.state !== 'DELETED' && (this.showArchived() || plan.state !== 'ARCHIVED')); }
  hasHistory(plan: AutomationPlan) { return this.activity().some(item => item.plan_id === plan.plan_id || (!!plan.request_id && item.request_id === plan.request_id)); }

  private matchesAccount(plan: AutomationPlan) {
    const account = this.account();
    return !this.busy() && !this.loading() && !this.checkingReadiness() && !this.uncertainOperation() && account?.connected && account.owner_authorized !== false && account.storage_ready
      && account.environment === this.environment && plan.environment === this.environment && plan.account_id === account.account_id && plan.currency === account.currency;
  }

  canRecreate(plan: AutomationPlan) { return this.matchesAccount(plan) && plan.state === 'ARCHIVED'; }

  recreateDraft(plan: AutomationPlan) {
    if (!this.canRecreate(plan)) return;
    this.draft = { environment: plan.environment, allocation_currency: plan.currency, name: plan.name, symbol: plan.symbol,
      mode: plan.mode, direction: plan.direction, allocation: plan.allocation, risk_pct: plan.risk_pct, minimum_quality: plan.minimum_quality,
      timezone: plan.timezone, weekdays: [...plan.weekdays], start_time: plan.start_time, end_time: plan.end_time, expires_hours: plan.expires_hours };
    this.managementPreset = plan.management?.enabled ? (plan.management.pyramiding ? 'campaign' : 'managed') : 'none';
    this.confirmed.clear(); this.managementConfirmed.clear(); this.accountConfirmations = {}; this.cancelDelete();
    this.draftSource.set(plan.name);
    this.workspaceSection.set('draft');
  }

  canDelete(plan: AutomationPlan) {
    return this.matchesAccount(plan) && ['DRAFT', 'PAUSED', 'ARCHIVED'].includes(plan.state) && !!plan.version && !plan.request_id && !this.hasHistory(plan);
  }

  beginDelete(plan: AutomationPlan) {
    if (!this.canDelete(plan)) return;
    this.deleteConfirmations = {}; this.deleteCandidate.set(plan.plan_id); this.deleteVersion.set(plan.version!);
  }

  cancelDelete() { this.deleteCandidate.set(null); this.deleteVersion.set(null); this.deleteConfirmations = {}; }

  deletePlan(plan: AutomationPlan) {
    if (!this.canDelete(plan) || this.deleteCandidate() !== plan.plan_id || this.deleteVersion() !== plan.version || this.deleteConfirmations[plan.plan_id] !== plan.name) return;
    this.runOperation('Removing the confirmed unused plan', this.service.deleteUnusedAutomationPlan(plan, this.deleteConfirmations[plan.plan_id]), () => {
      this.cancelDelete(); this.confirmed.delete(plan.plan_id); this.managementConfirmed.delete(plan.plan_id); delete this.accountConfirmations[plan.plan_id];
      this.plans.update(plans => plans.filter(previous => previous.plan_id !== plan.plan_id)); this.load();
    }, plan.plan_id);
  }

  create() {
    if (this.busy() || this.loading() || this.checkingReadiness() || this.uncertainOperation() || !this.account()?.connected || !this.account()?.allocation_eligible || this.account()?.environment !== this.environment) return;
    const managed = this.broker === 'oanda' && this.managementPreset !== 'none';
    const management = { enabled: managed, break_even: managed, trailing: managed, partial_exits: managed, pyramiding: this.managementPreset === 'campaign' };
    this.runOperation('Saving the draft plan', this.service.createAutomationPlan({ ...this.draft, ...(this.broker === 'capital' ? { broker: 'capital' as const } : {}), environment: this.environment, allocation_currency: this.account()?.currency, management }),
      saved => { this.updatePlan(saved); this.draft.name = ''; this.draftSource.set(''); this.workspaceSection.set('plans'); this.load(); });
  }

  change(plan: AutomationPlan, action: 'arm' | 'pause' | 'archive') {
    if (this.busy() || this.loading() || this.checkingReadiness() || this.uncertainOperation() || plan.environment !== this.environment || plan.account_id !== this.account()?.account_id || (action === 'arm' && !this.canArm(plan))) return;
    this.runOperation(`${action === 'arm' ? 'Enabling automated trading for' : action === 'pause' ? 'Pausing' : 'Archiving'} plan ${plan.name}`, this.service.changeAutomationPlan(plan.plan_id, action, { environment: plan.environment, ...(plan.broker && plan.broker !== 'oanda' ? { broker: plan.broker } : {}), account_id: plan.account_id, ...(plan.management?.enabled ? { confirm_management: this.managementConfirmed.has(plan.plan_id) } : {}) }),
      saved => { this.updatePlan(saved); this.confirmed.delete(plan.plan_id); this.load(); }, plan.plan_id);
  }

  reconcile(item: ExecutionDecision) {
    if (this.busy() || this.loading() || this.checkingReadiness() || this.uncertainOperation() || !item.request_id || item.environment !== this.environment || item.account_id !== this.account()?.account_id) return;
    this.runOperation('Reconciling the entry attempt', this.service.reconcileAutomationAttempt(item.request_id, this.environment, ...this.brokerArgs), () => this.load());
  }

  private runOperation<T>(label: string, request: Observable<T>, success: (result: T) => void, planId?: string) {
    if (this.destroyed || this.busy() || this.loading() || this.checkingReadiness() || this.uncertainOperation()) return;
    this.poll?.unsubscribe();
    this.busy.set(true); this.operationLabel.set(label); this.operationError.set('');
    if (planId) this.planErrors.update(errors => ({ ...errors, [planId]: '' }));
    request.pipe(timeout(this.operationTimeoutMs), throwIfEmpty(() => new Error('Operation response was empty')), takeUntil(this.destroyed$),
      finalize(() => { this.busy.set(false); this.operationLabel.set(''); this.scheduleRefresh(); })).subscribe({
      next: result => { this.busy.set(false); success(result); },
      error: err => {
        const rejected = err.status >= 400 && err.status < 500 && err.status !== 408;
        const message = err instanceof TimeoutError
          ? `${label} timed out after ${this.operationTimeoutMs / 1000}s. Outcome unknown; the server may still complete the request. Do not re-submit. Refresh status and review plans and Activity.`
          : apiErrorMessage(err, `${label} ${rejected ? 'was rejected' : 'has an unknown outcome; do not re-submit; refresh status and review plans and Activity'}`);
        this.operationError.set(message);
        if (planId) this.planErrors.update(errors => ({ ...errors, [planId]: message }));
        if (!rejected) {
          this.uncertainOperation.set(message); this.reviewReady.set(false); this.account.set(null); this.refreshedAt.set(null);
          this.confirmed.clear(); this.managementConfirmed.clear(); this.accountConfirmations = {};
        }
      },
    });
  }

  acknowledgeStatusReview() {
    if (!this.uncertainOperation() || !this.reviewReady() || this.loading() || this.busy()) return;
    this.uncertainOperation.set(''); this.operationError.set('');
  }

  private updatePlan(plan: AutomationPlan) {
    this.plans.update(plans => [...plans.filter(previous => previous.plan_id !== plan.plan_id), plan]);
  }
}
