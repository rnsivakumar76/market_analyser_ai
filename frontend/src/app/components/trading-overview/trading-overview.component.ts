import { Component, computed, inject, OnDestroy, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterLink } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { finalize, Subscription, throwIfEmpty, timeout, timer } from 'rxjs';
import { AutomationPlan, ExecutionDecision, MarketAnalyzerService, PracticeAccount, TradingOverviewRecords } from '../../services/market-analyzer.service';
import { apiErrorMessage } from '../../services/api-error';

@Component({
  selector: 'app-trading-overview', standalone: true, imports: [CommonModule, FormsModule, RouterLink],
  template: `
    <section class="overview" aria-label="Trading overview">
      <header><div><h2>Trading overview</h2><p>Read-only account and automation status · no trading actions on this page</p></div>
        <label>Account workspace<select [ngModel]="scope()" (ngModelChange)="selectScope($event)">
          <option value="oanda:practice">OANDA · practice</option><option value="oanda:live">OANDA · LIVE — real money</option>
          <option value="capital:practice">Capital.com · demo</option>
        </select></label><a routerLink="/analyst">Market Analysis → Analyst</a><button (click)="refresh()" [disabled]="accountLoading() || recordsLoading()">Refresh overview</button>
      </header>
      <p class="context"><strong>{{ environment() === 'live' ? 'LIVE — REAL MONEY' : 'PRACTICE / DEMO' }}</strong> · {{ broker() === 'capital' ? 'Capital.com' : 'OANDA' }} · Account {{ account()?.account_id || records()?.account_id || 'not verified' }} · {{ account()?.currency || 'currency unavailable' }}</p>
      @if (accountError()) { <p role="alert" class="warning">Account: {{ accountError() }}</p> }
      @if (recordsError()) { <p role="alert" class="warning">Plans and Activity: {{ recordsError() }} Last retrieved values, if shown, are stale.</p> }
      <div class="metrics">
        <article><h3>Account equity</h3><strong>{{ money(account()?.equity) }}</strong><p>{{ accountLoading() ? 'Refreshing account…' : 'Broker account snapshot' }}</p></article>
        <article><h3>Open P&amp;L</h3><strong>{{ money(account()?.unrealized_pl) }}</strong><p>Account-wide unrealized P&amp;L, not strategy return</p></article>
        <article><h3>Enabled plans</h3><strong>{{ records() ? enabledPlans().length : '—' }}</strong><p>Authorization state; not confirmed trades</p></article>
        <article><h3>Tracked open positions</h3><strong>{{ records() ? positions().length : '—' }}</strong><p>Last broker snapshots for app-recorded trades; not all account positions</p></article>
      </div>
      <p class="muted">Account received {{ accountReceivedAt() ? (accountReceivedAt() | date:'medium') : '—' }} · Records retrieved {{ records()?.retrieved_at ? (records()!.retrieved_at | date:'medium') : '—' }}. Records are not refreshed from the broker here. Refreshing this page does not reconcile uncertain submissions.</p>
      @if (attention().length) { <aside class="warning" aria-label="Attention required"><h3>Attention required</h3><ul>@for (reason of attention(); track $index) { <li>{{ reason }}</li> }</ul></aside> }
      <div class="columns">
        <section class="panel"><h3>Trading plans</h3>
          <div class="table-wrap"><table><thead><tr><th>Plan / instrument</th><th>State</th><th>Latest check / reason</th><th>Review</th></tr></thead><tbody>
            @for (plan of visiblePlans(); track plan.plan_id) { <tr><td>{{ plan.name }}<small>{{ plan.symbol }} · version {{ plan.version }}</small></td><td>{{ stateLabel(plan.state) }}<small>{{ stateLabel(plan.run_status) }}</small></td><td>{{ plan.last_checked_at ? (plan.last_checked_at | date:'short') : 'Not checked' }}<small>{{ plan.reason }}</small></td><td><a routerLink="/execution" [queryParams]="context()" [fragment]="'plan-' + plan.plan_id">View plan</a></td></tr> }
          </tbody></table></div>
          @if (!visiblePlans().length) { <p>{{ recordsLoading() ? 'Loading plans…' : records() ? 'No current plans in this account.' : 'Plan records unavailable.' }}</p> }
        </section>
        <section class="panel"><h3>Execution status</h3><p>New entries: {{ account() ? account()!.execution_enabled ? 'Server enabled — plan authorization and entry checks still required' : 'Unavailable / server disabled' : 'Not verified' }}</p>
          <p>Plan storage: {{ account() ? account()!.storage_ready ? 'Configured' : 'Unavailable' : 'Not verified' }}</p>
          <p>Latest recorded plan check: {{ latestCheck() ? (latestCheck() | date:'medium') : 'No check recorded' }}. This is not a worker heartbeat.</p>
          @if (broker() === 'capital') { <p>Capital demo: entries only; no app-managed closes, campaigns or automatic reconciliation.</p> }
          <a routerLink="/execution" [queryParams]="context()">Review account, risk limits and readiness</a>
        </section>
      </div>
      <div class="columns">
        <section class="panel"><h3>Tracked positions — last known broker state</h3>
          @for (item of positions(); track item.trade_id) { <article class="row"><strong>{{ item.symbol }} · {{ item.broker_trade?.currentUnits || 'size unavailable' }} units</strong><p>Entry {{ item.broker_trade?.price || '—' }} · broker stop {{ item.broker_trade?.stop_loss || '—' }} · broker target {{ item.broker_trade?.take_profit || '—' }}</p><p>Unrealized P&amp;L {{ money(item.broker_trade?.unrealizedPL) }} · {{ item.broker_trade?.refreshed_at ? (item.broker_trade!.refreshed_at | date:'medium') : 'Snapshot time unavailable' }}</p><p>{{ item.status_warning }}</p></article> }
          @if (!positions().length) { <p>{{ records() ? 'No broker-confirmed open positions in the recorded app snapshots. Unknown attempts are shown separately.' : 'Position records unavailable.' }}</p> }
        </section>
        <section class="panel"><h3>Recent Activity</h3><p class="muted">Latest 8 recorded events; a check or approval is not a fill.</p>
          @for (item of recentActivity(); track $index) { <article class="row"><strong>{{ item.symbol }} · {{ stateLabel(item.status || 'UNKNOWN') }}</strong><small>{{ item.evaluated_at | date:'medium' }}</small><p>{{ item.execution_blocked || item.status_warning || 'Review execution details for broker confirmation.' }}</p></article> }
          @if (!recentActivity().length) { <p>{{ records() ? 'No recorded Activity for this account.' : 'Activity unavailable.' }}</p> }
          <a routerLink="/execution" [queryParams]="context()">View Trading and Activity</a>
        </section>
      </div>
    </section>
  `,
  styles: [`
    :host { display:block; min-width:0; }
    .overview { padding:clamp(16px,3vw,32px); color:var(--text-primary); border-bottom:1px solid var(--border-color); }
    header { display:flex; align-items:center; flex-wrap:wrap; gap:16px; } header div { flex:1; } h2,h3 { margin:0 0 8px; } h3 { font-size:1rem; } p { line-height:1.5; }
    label,small { display:block; } label { font-size:.85rem; } select,button { padding:10px; border:1px solid var(--border-color); border-radius:8px; background:var(--bg-secondary); color:var(--text-primary); max-width:100%; } select { display:block; margin-top:6px; } button { cursor:pointer; } button:disabled { opacity:.6; }
    .context { padding-block:10px; overflow-wrap:anywhere; } .metrics { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:16px; } .metrics article,.panel { border:1px solid var(--border-color); border-radius:12px; padding:18px; background:var(--bg-secondary); min-width:0; } .metrics strong { font-size:1.5rem; } .metrics p,.muted,small { color:var(--text-secondary); font-size:.85rem; }
    .columns { display:grid; grid-template-columns:2fr 1fr; gap:16px; margin-top:16px; } .warning { border-left:3px solid var(--warning); padding:12px; background:var(--bg-tertiary); overflow-wrap:anywhere; } .table-wrap { overflow-x:auto; } table { width:100%; border-collapse:collapse; text-align:left; } th,td { padding:12px 8px; border-bottom:1px solid var(--border-color); vertical-align:top; } small { margin-top:6px; } a { color:var(--accent-primary); } .row { border-bottom:1px solid var(--border-color); padding:12px 0; overflow-wrap:anywhere; }
    @media(max-width:1000px) { .metrics { grid-template-columns:repeat(2,minmax(0,1fr)); } .columns { grid-template-columns:1fr; } } @media(max-width:480px) { .metrics { grid-template-columns:1fr; } header label { width:100%; } }
  `]
})
export class TradingOverviewComponent implements OnInit, OnDestroy {
  private service = inject(MarketAnalyzerService);
  private requests = new Subscription();
  private poll?: Subscription;
  private generation = 0;
  private destroyed = false;
  scope = signal('oanda:practice');
  broker = computed(() => this.scope().split(':')[0] as 'oanda' | 'capital');
  environment = computed(() => this.scope().split(':')[1] as 'practice' | 'live');
  context = computed(() => ({ broker: this.broker(), environment: this.environment() }));
  account = signal<PracticeAccount | null>(null);
  records = signal<TradingOverviewRecords | null>(null);
  accountError = signal(''); recordsError = signal('');
  accountLoading = signal(false); recordsLoading = signal(false);
  accountReceivedAt = signal<string | null>(null);
  visiblePlans = computed(() => this.records()?.plans.filter(p => !['ARCHIVED', 'DELETED'].includes(p.state)) || []);
  enabledPlans = computed(() => this.visiblePlans().filter(p => ['ARMED', 'ACTIVE'].includes(p.state)));
  positions = computed(() => {
    const seen = new Set<string>();
    return (this.records()?.decisions || []).filter(item => {
      if (!item.trade_id || !['OPEN', 'CLOSE_WHEN_TRADEABLE'].includes(item.broker_trade?.state || '') || seen.has(item.trade_id)) return false;
      seen.add(item.trade_id); return true;
    });
  });
  recentActivity = computed(() => [...(this.records()?.decisions || [])].sort((a,b) => b.evaluated_at.localeCompare(a.evaluated_at)).slice(0,8));
  latestCheck = computed(() => this.records()?.plans.map(p => p.last_checked_at || '').sort().at(-1) || '');
  attention = computed(() => {
    const messages: string[] = [];
    const account = this.account();
    if (account && !account.execution_enabled) messages.push('New entries are unavailable. Review server switches, account eligibility and plan authorization in Trading.');
    for (const plan of this.visiblePlans()) if (['BLOCKED', 'NEEDS_REVIEW'].includes(plan.run_status)) messages.push(`${plan.name}: ${plan.reason}`);
    for (const item of this.records()?.decisions || []) {
      if (['NEEDS_REVIEW', 'SUBMITTING'].includes(item.status || '')) messages.push(`${item.symbol}: ${this.stateLabel(item.status!)}. Do not retry; review in Trading and at the broker.`);
      if (item.status_warning) messages.push(`${item.symbol}: ${item.status_warning}`);
    }
    return [...new Set(messages)];
  });
  ngOnInit() { this.refresh(); }
  ngOnDestroy() { this.destroyed = true; this.generation++; this.requests.unsubscribe(); this.poll?.unsubscribe(); }
  selectScope(value: string) {
    if (!['oanda:practice', 'oanda:live', 'capital:practice'].includes(value) || value === this.scope()) return;
    this.scope.set(value); this.account.set(null); this.records.set(null); this.accountReceivedAt.set(null); this.refresh();
  }
  refresh() {
    if (this.destroyed) return;
    const generation = ++this.generation, broker = this.broker(), environment = this.environment();
    this.requests.unsubscribe(); this.requests = new Subscription(); this.poll?.unsubscribe();
    this.accountLoading.set(true); this.recordsLoading.set(true); this.accountError.set(''); this.recordsError.set('');
    let pending = 2;
    const finished = () => {
      if (generation !== this.generation || this.destroyed) return;
      if (--pending === 0) this.poll = timer(30000).subscribe(() => this.refresh());
    };
    this.requests.add(this.service.getPracticeAccount(environment, broker).pipe(timeout(25000), throwIfEmpty(() => new Error('Overview response was empty')), finalize(() => { if (generation === this.generation) this.accountLoading.set(false); finished(); })).subscribe({
      next: account => {
        if (generation !== this.generation) return;
        if (!account.connected || !account.account_id || !account.currency || account.owner_authorized === false || account.environment !== environment || (account.broker || 'oanda') !== broker) {
          this.account.set(null); this.accountReceivedAt.set(null); this.accountError.set(account.error || 'Account could not be verified for this workspace.'); return;
        }
        if (this.records() && this.records()!.account_id !== account.account_id) { this.records.set(null); this.recordsError.set('Recorded account does not match the verified broker account.'); }
        this.account.set(account); this.accountReceivedAt.set(new Date().toISOString());
      },
      error: err => { if (generation === this.generation) { this.account.set(null); this.accountReceivedAt.set(null); this.accountError.set(apiErrorMessage(err, 'Cannot verify account')); } }
    }));
    this.requests.add(this.service.getTradingOverview(environment, broker).pipe(timeout(25000), throwIfEmpty(() => new Error('Overview response was empty')), finalize(() => { if (generation === this.generation) this.recordsLoading.set(false); finished(); })).subscribe({
      next: records => {
        if (generation !== this.generation) return;
        const matches = (row: AutomationPlan | ExecutionDecision) => (row.broker || 'oanda') === broker && (row.environment || 'practice') === environment && row.account_id === records.account_id;
        if (records.broker !== broker || records.environment !== environment || !records.account_id || (this.account() && this.account()!.account_id !== records.account_id) || !records.plans.every(matches) || !records.decisions.every(matches)) {
          this.records.set(null); this.recordsError.set('Overview response did not match this account workspace.'); return;
        }
        this.records.set(records);
      },
      error: err => { if (generation === this.generation) this.recordsError.set(apiErrorMessage(err, 'Cannot load recorded overview')); }
    }));
  }
  money(value: number | string | null | undefined) {
    if (value == null || value === '' || !Number.isFinite(Number(value)) || !this.account()?.currency) return '—';
    return `${Number(value).toLocaleString(undefined, { minimumFractionDigits:2, maximumFractionDigits:2 })} ${this.account()?.currency || ''}`.trim();
  }
  stateLabel(state: string) {
    const labels: Record<string,string> = { ARMED:'Enabled — waiting for entry', ACTIVE:'Enabled', DRAFT:'Draft — not enabled', PAUSED:'Paused — no new entries', FIRING:'Entry attempt in progress', NEEDS_REVIEW:'Outcome unknown — review required', SUBMITTING:'Submission in progress — outcome not confirmed', SUBMITTED:'Submitted — fill not confirmed', OPEN:'Broker position open', FILLED:'Broker-confirmed fill', BLOCKED:'Blocked', CLOSED:'Broker position closed' };
    return labels[state] || state.replaceAll('_',' ').toLowerCase();
  }
}
