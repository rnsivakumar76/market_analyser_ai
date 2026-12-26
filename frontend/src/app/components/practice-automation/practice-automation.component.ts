import { Component, inject, OnDestroy, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { forkJoin, interval, of, Subscription, switchMap } from 'rxjs';
import { MarketAnalyzerService, AutomationPlan, AutomationPlanInput, ExecutionDecision, PracticeAccount } from '../../services/market-analyzer.service';
import { MarketDataStore } from '../../services/market-data.store';
import { apiErrorMessage } from '../../services/api-error';

@Component({
  selector: 'app-practice-automation',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <section class="automation-page">
      <div class="section-top"><h2>Live-account automated trading</h2><button (click)="load()" [disabled]="loading() || busy()">Refresh status</button></div>
      <p>Verify your account, save a draft, then explicitly authorise the reviewed plan. Monitor broker outcomes in Activity.</p>
      <p class="muted">Status refreshes every 30 seconds while this page is open. Broker details show their own checked-at time; failed refreshes must be treated as stale.</p>
      <p class="notice">LIVE MONEY: losses are real. Connecting or saving a draft never enables execution. Each plan can submit at most one entry attempt per arming. Pausing or archiving does not close existing positions. A completed plan cannot run again.</p>
      @if (error()) { <p class="error" role="alert">{{ error() }}</p> }
      <section class="panel">
        <h3>Broker account and balance</h3>
        @if (account(); as a) {
          @if (a.connected) {
            <div class="account-grid">
              <div><span>Environment</span><strong>{{ a.environment | uppercase }}{{ a.environment === 'live' ? ' · REAL MONEY' : ' · NOT LIVE' }}</strong></div>
              <div><span>Account</span><strong>{{ a.account_id }}</strong></div>
              <div><span>Balance ({{ a.currency }})</span><strong>{{ a.balance | number:'1.2-2' }}</strong></div>
              <div><span>Equity / NAV ({{ a.currency }})</span><strong>{{ a.equity | number:'1.2-2' }}</strong></div>
              <div><span>Server execution switch</span><strong>{{ a.execution_enabled ? 'ENABLED' : 'DISABLED' }}</strong></div>
              <div><span>Durable plan storage</span><strong>{{ a.storage_ready ? 'Available' : 'Unavailable — cannot trade' }}</strong></div>
            </div>
            @if (a.error) { <p class="error">{{ a.error }}</p> }
          } @else { <p class="error">Not connected: {{ a.error }}</p> }
          @if (a.owner_authorized === false) {
            <p>Signed-in user ID: <code>{{ a.authenticated_user_id }}</code>. Ask the administrator to set AUTOMATION_OWNER_ID to this exact subject. No broker account details or trading controls are available until ownership is verified.</p>
          }
        } @else { <p>Account not verified. Automation controls remain disabled.</p> }
        @if (account()?.limits; as limits) { <p>Hard limits: {{ limits.risk_pct_max }}% planned risk per entry, {{ limits.aggregate_risk_pct_max }}% aggregate open risk, {{ limits.daily_loss_pct_max }}% daily loss limit, {{ limits.open_positions_max }} open trades maximum. Live risk limits use the sizing allocation, not your full account balance. Maximum live allocation: {{ limits.live_allocation_max }} {{ limits.live_currency }}; an account in another currency is blocked. Daily loss counts losing realised trades, fees and current unrealised losses since UTC midnight; profits do not offset this conservative loss measure. Stops can slip through gaps, so these are planned-risk controls, not guaranteed loss caps.</p> }
        <p>Balance is read from OANDA, never entered here. Allocation below is a sizing budget, not a deposit or reserved cash. This workflow uses your existing server-configured live OANDA account/token and is restricted to its configured owner. The separate LIVE_TRADING_ENABLED switch defaults to off. Broker sign-in/account switching is not available in the browser; tokens must be configured through deployment secrets.</p>
      </section>
      <section class="panel">
        <h3>Create a draft trading plan</h3>
        <form #planForm="ngForm" (ngSubmit)="create()">
          <div class="form-grid">
            <label>Plan name<input name="name" [(ngModel)]="draft.name" maxlength="80" required /></label>
            <label>Watched instrument<select name="symbol" [(ngModel)]="draft.symbol" required><option value="">Select instrument</option>@for (inst of store.instruments(); track inst.symbol) { <option [value]="inst.symbol">{{ inst.symbol }} · {{ inst.name }}</option> }</select></label>
            <label>Strategy horizon<select name="mode" [(ngModel)]="draft.mode"><option value="long_term">Long term</option><option value="short_term">Short term</option><option value="intraday">Intraday</option></select></label>
            <label>Permitted direction<select name="direction" [(ngModel)]="draft.direction"><option value="either">Either confirmed direction</option><option value="long">Long only</option><option value="short">Short only</option></select></label>
            <label>Allocation ({{ account()?.currency || 'account currency' }})<input name="allocation" type="number" [(ngModel)]="draft.allocation" min="1" [max]="allocationCeiling()" required /></label>
            <label>Risk per entry (%) · maximum {{ account()?.limits?.risk_pct_max }}<input name="risk" type="number" [(ngModel)]="draft.risk_pct" min="0.01" [max]="account()?.limits?.risk_pct_max ?? 0" step="0.01" required /></label>
            <label>Minimum setup quality / 100<input name="quality" type="number" [(ngModel)]="draft.minimum_quality" min="0" max="100" step="1" required /></label>
            <label>IANA timezone<input name="timezone" [(ngModel)]="draft.timezone" placeholder="Asia/Singapore" required /></label>
            <label>Session starts<input name="start" type="time" [(ngModel)]="draft.start_time" required /></label>
            <label>Session ends<input name="end" type="time" [(ngModel)]="draft.end_time" required /></label>
            <label>Expire after arming (hours)<input name="expiry" type="number" [(ngModel)]="draft.expires_hours" min="1" [max]="account()?.limits?.expiry_hours_max ?? 0" required /></label>
          </div>
          <fieldset><legend>Session starting days</legend>@for (day of days; track day.value) { <label class="inline"><input type="checkbox" [checked]="draft.weekdays.includes(day.value)" (change)="toggleDay(day.value)" />{{ day.label }}</label> }</fieldset>
          <p>Overnight sessions belong to the day they start. All plans require the backend's ready verdict, an actionable canonical TradePlan, fresh prices, and account risk checks. Active economic-event risk blocks entries. Orders use the canonical stop and first target; automated scale-outs and pyramiding are not included. Your current Strategy settings are captured with the draft; changing them requires a new plan.</p>
          <button type="submit" [disabled]="!planForm.valid || !draft.weekdays.length || !account()?.connected || !account()?.storage_ready || account()?.environment !== 'live' || !account()?.allocation_eligible || busy()">Save draft — no trading yet</button>
        </form>
      </section>
      <section class="panel">
        <h3>Plans and current status</h3>
        <p class="muted">A completed entry attempt is not a closed position. Check Activity for the broker trade state and current protection.</p>
        @for (plan of plans(); track plan.plan_id) {
          <article class="plan-card">
            <div class="section-top"><h4>{{ plan.name }} · {{ plan.symbol }} · {{ (plan.environment || 'practice') | uppercase }}</h4><strong>{{ plan.state }} / {{ liveStatus(plan) }}</strong></div>
            <p>{{ plan.reason }}</p>
            <p>{{ plan.mode.replace('_', ' ') }} horizon · {{ plan.direction }} · {{ plan.allocation | number:'1.2-2' }} {{ plan.currency }} allocation · {{ plan.risk_pct }}% risk · minimum quality {{ plan.minimum_quality }}</p>
            <p>{{ dayNames(plan.weekdays) }} · {{ plan.start_time }}–{{ plan.end_time }} {{ plan.timezone }}</p>
            <p>Saved rules: conviction {{ plan.strategy_settings.conviction_threshold }}, ADX {{ plan.strategy_settings.adx_threshold }}, stop {{ plan.strategy_settings.atr_multiplier_sl }}× ATR, final reference target {{ plan.strategy_settings.atr_multiplier_tp }}× ATR, {{ plan.strategy_settings.aggressiveness_mode }}. The current automated take-profit closes the entire position at TP1, not the final target.</p>
            @if (!plan.level_policy_version && plan.environment === 'live') { <p class="error">Legacy entry-level rules: review ATR settings and create a new draft before arming. Existing broker positions are unchanged.</p> }
            <p>Last checked: {{ plan.last_checked_at ? (plan.last_checked_at | date:'medium') : 'Not checked yet' }} · Expires: {{ plan.expires_at ? (plan.expires_at | date:'medium') : 'Set on arming' }}</p>
            @if (plan.state === 'DRAFT' || plan.state === 'PAUSED') {
              @if (plan.environment === 'live') {
                <label class="inline"><input type="checkbox" [checked]="confirmed.has(plan.plan_id)" (change)="toggleConfirmation(plan.plan_id)" />I understand this uses REAL MONEY and authorise one live entry on account {{ plan.account_id }} under these limits.</label>
                <label>Type the complete live account ID to confirm<input [name]="'confirm-' + plan.plan_id" [(ngModel)]="accountConfirmations[plan.plan_id]" autocomplete="off" /></label>
                <button (click)="change(plan, 'arm')" [disabled]="!canArm(plan)">Arm live-money plan</button>
              } @else { <p>Practice/legacy plans cannot execute on a live account. Create a new live draft.</p> }
            }
            @if (plan.state === 'ARMED') { <button (click)="change(plan, 'pause')" [disabled]="busy()">Pause future checks</button> }
            @if (plan.state !== 'ARMED' && plan.state !== 'FIRING' && plan.state !== 'ARCHIVED') { <button (click)="change(plan, 'archive')" [disabled]="busy()">Archive</button> }
            @if (plan.state === 'FIRING' || plan.state === 'NEEDS_REVIEW') { <p class="error">Do not re-submit. Check Activity and the OANDA account. Submission can be in flight or unresolved.</p> }
          </article>
        } @empty { <p>No saved plans. A watchlist entry alone never authorises trading.</p> }
      </section>
      <section class="panel">
        <h3>Activity and broker outcomes</h3>
        <p>Last refreshed: {{ refreshedAt() ? (refreshedAt() | date:'medium') : 'Not loaded' }}. Refresh polls every 30 seconds while this page is open; the deployed worker checks armed plans independently every minute.</p>
        @for (item of activity(); track item.request_id) {
          <article class="activity-row"><strong>{{ item.symbol }} · {{ item.status }}</strong><span>{{ item.evaluated_at | date:'medium' }}</span>
            <p>{{ item.execution_blocked || item.gateway_reasons?.join('; ') }}</p>
            @if (item.status_warning) { <p class="error">{{ item.status_warning }}</p> }
            @if (item.intent; as intent) {
              <p>Entry intent (not proof of a fill): planned entry {{ intent.entry_price | number:'1.2-8' }} · stop {{ intent.stop_loss | number:'1.2-8' }} · take-profit (TP1) {{ intent.take_profit | number:'1.2-8' }}.</p>
              @if (item.execution_reward_risk != null) { <p>Planned reward/risk to the submitted TP1: {{ item.execution_reward_risk | number:'1.2-2' }}:1 before spread, slippage and charges. This is not the final-target analysis ratio.</p> }
            }
            @if (item.canonical_plan; as levels) { <p>Canonical targets at entry: TP1 {{ levels.take_profit_1 | number:'1.2-8' }} · TP2 {{ levels.take_profit_2 | number:'1.2-8' }} · TP3 {{ levels.take_profit_3 | number:'1.2-8' }}. TP2/TP3 are references, not additional broker orders. Partial exits and trailing management are not active.</p> }
            @if (item.trade_id) {
              <p>OANDA trade {{ item.trade_id }} · {{ item.broker_trade?.state || item.status }}</p>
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
                @if (trade.state !== 'CLOSED' && !trade.has_protective_stop) { <p class="error">Protective stop is not confirmed. Check OANDA immediately.</p> }
                <p>Broker details checked: {{ trade.refreshed_at ? (trade.refreshed_at | date:'medium') : 'Timestamp unavailable — treat as last known' }}. P&amp;L is a polled broker snapshot, not a streaming price or guaranteed net exit amount. A refresh warning means these values are stale.</p>
              } @else { <p>Broker position details have not been refreshed. Planned levels above do not confirm active protection or a current profit.</p> }
            }
            @if (item.client_order_id) { <p>Broker client ID: {{ item.client_order_id }}</p> }
            @if (item.status === 'NEEDS_REVIEW' || item.status === 'SUBMITTING' || item.trade_id) { <button (click)="reconcile(item)" [disabled]="busy()">Reconcile with OANDA — no new order</button> }
          </article>
        } @empty { <p>No execution attempts recorded.</p> }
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
  `],
})
export class PracticeAutomationComponent implements OnInit, OnDestroy {
  store = inject(MarketDataStore);
  private service = inject(MarketAnalyzerService);
  private poll?: Subscription;
  private defaultsApplied = false;
  account = signal<PracticeAccount | null>(null);
  plans = signal<AutomationPlan[]>([]);
  activity = signal<ExecutionDecision[]>([]);
  loading = signal(false);
  busy = signal(false);
  error = signal('');
  refreshedAt = signal<Date | null>(null);
  confirmed = new Set<string>();
  accountConfirmations: Record<string, string> = {};
  readonly days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((label, value) => ({ label, value }));
  draft: AutomationPlanInput = { environment: 'live', allocation_currency: '', name: '', symbol: '', mode: 'long_term', direction: 'either', allocation: 0, risk_pct: 0,
    minimum_quality: 0, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', weekdays: [0, 1, 2, 3, 4], start_time: '08:00', end_time: '17:00', expires_hours: 0 };

  ngOnInit() { this.store.init(); this.load(); this.poll = interval(30000).subscribe(() => this.load()); }
  ngOnDestroy() { this.poll?.unsubscribe(); }

  load() {
    if (this.loading() || this.busy()) return;
    this.loading.set(true);
    this.service.getPracticeAccount().pipe(switchMap(account => account.owner_authorized === false
      ? of({ account, plans: { plans: [] as AutomationPlan[] }, activity: { decisions: [] as ExecutionDecision[] } })
      : forkJoin({ account: of(account), plans: this.service.getAutomationPlans(), activity: this.service.getAutomationActivity() }))).subscribe({
      next: data => {
        if (this.account()?.account_id !== data.account.account_id || this.account()?.environment !== data.account.environment) {
          this.confirmed.clear(); this.accountConfirmations = {};
        }
        this.account.set(data.account); this.plans.set(data.plans.plans); this.activity.set(data.activity.decisions);
        if (!this.defaultsApplied && data.account.limits) {
          this.draft.allocation = data.account.limits.live_allocation_max ?? 0;
          this.draft.allocation_currency = data.account.limits.live_currency ?? '';
          this.draft.risk_pct = data.account.limits.risk_pct_max;
          this.draft.minimum_quality = data.account.limits.minimum_quality_default;
          this.draft.expires_hours = data.account.limits.expiry_hours_default;
          this.defaultsApplied = true;
        }
        this.refreshedAt.set(new Date()); this.error.set(''); this.loading.set(false);
      },
      error: err => { this.error.set(apiErrorMessage(err, 'Cannot verify automation status')); this.account.set(null); this.loading.set(false); },
    });
  }

  toggleDay(day: number) { this.draft.weekdays = this.draft.weekdays.includes(day) ? this.draft.weekdays.filter(value => value !== day) : [...this.draft.weekdays, day].sort(); }
  toggleConfirmation(id: string) { this.confirmed.has(id) ? this.confirmed.delete(id) : this.confirmed.add(id); }
  dayNames(days: number[]) { return days.map(day => this.days[day].label).join(', '); }
  liveStatus(plan: AutomationPlan) { return this.activity().find(item => item.request_id === plan.request_id)?.status || plan.run_status; }

  allocationCeiling() { return Math.min(this.account()?.equity ?? 0, this.account()?.limits?.live_allocation_max ?? 0); }

  canArm(plan: AutomationPlan) {
    const account = this.account();
    return !this.busy() && account?.connected && account.owner_authorized !== false && account.environment === 'live'
      && account.allocation_eligible && account.execution_enabled && account.storage_ready
      && plan.environment === 'live' && !!plan.level_policy_version && plan.account_id === account.account_id && plan.currency === account.currency
      && this.confirmed.has(plan.plan_id) && this.accountConfirmations[plan.plan_id] === plan.account_id;
  }

  create() {
    if (!this.account()?.connected || !this.account()?.allocation_eligible || this.account()?.environment !== 'live') return;
    this.busy.set(true);
    this.service.createAutomationPlan(this.draft).subscribe({ next: () => { this.draft.name = ''; this.busy.set(false); this.load(); }, error: err => this.fail(err) });
  }

  change(plan: AutomationPlan, action: 'arm' | 'pause' | 'archive') {
    if (action === 'arm' && !this.canArm(plan)) return;
    this.busy.set(true);
    this.service.changeAutomationPlan(plan.plan_id, action, { environment: plan.environment, account_id: plan.account_id }).subscribe({ next: () => { this.confirmed.delete(plan.plan_id); this.busy.set(false); this.load(); }, error: err => this.fail(err) });
  }

  reconcile(item: ExecutionDecision) {
    if (!item.request_id) return;
    this.busy.set(true);
    this.service.reconcileAutomationAttempt(item.request_id).subscribe({ next: () => { this.busy.set(false); this.load(); }, error: err => this.fail(err) });
  }

  private fail(err: { error?: { detail?: string } }) { this.error.set(err.error?.detail || 'Operation failed. Check the last known plan and broker state before retrying.'); this.busy.set(false); }
}
