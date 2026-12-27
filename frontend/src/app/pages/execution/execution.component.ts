import { Component, inject, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { MarketAnalyzerService, ExecutionDecision } from '../../services/market-analyzer.service';
import { MarketDataStore } from '../../services/market-data.store';
import { PracticeAutomationComponent } from '../../components/practice-automation/practice-automation.component';
import { CapitalAccountComponent } from '../../components/capital-account/capital-account.component';

/**
 * Execution console — practice-only order path (SRS V0.2 P4).
 * Champion signals only; every intent passes advisory gates + the pure
 * risk gateway. Real orders require confirm + AUTO_PRACTICE_ENABLED +
 * OANDA_ENVIRONMENT=practice on the backend.
 */
@Component({
  selector: 'app-execution-page',
  standalone: true,
  imports: [CommonModule, FormsModule, PracticeAutomationComponent, CapitalAccountComponent],
  template: `
  <div class="exec-page">
    <header class="execution-heading"><div><span class="execution-eyebrow">Trading workspace</span><h1>Execution</h1><p>Review plans, verify readiness and monitor broker-confirmed outcomes.</p></div><div class="ex-controls"><label>Broker workspace<select [(ngModel)]="broker"><option value="oanda">OANDA · account-bound automation</option><option value="capital">Capital.com · demo</option></select></label></div></header>
    @if (broker === 'capital') { <app-practice-automation broker="capital"></app-practice-automation><details class="evaluation-tools"><summary>Capital market discovery &amp; broker account positions · read only</summary><app-capital-account></app-capital-account></details> }
    <div [hidden]="broker !== 'oanda'">
    <app-practice-automation [environment]="environment" (environmentChange)="selectEnvironment($event)"></app-practice-automation>
    <details class="evaluation-tools">
    <summary>Read-only diagnostics · evaluate a setup without placing an order</summary>
    <div class="ex-header">
      <div>
        <h2>Read-only setup evaluation · {{ environment === 'live' ? 'LIVE ACCOUNT' : 'DEMO ACCOUNT' }}</h2>
        <p class="ex-sub">No orders &middot; champion signals &middot; risk gateway enforced</p>
      </div>
    </div>

    <div class="ex-banner">
      Evaluation does not place an order. Live entries require a saved account-bound plan, explicit live-money authorisation and a separately enabled server switch.
      Challenger and AI-advisory outputs cannot authorise execution.
    </div>

    <div class="ex-controls">
      <label>Symbol
        <select [(ngModel)]="symbol">
          @for (inst of store.instruments(); track inst.symbol) {
            <option [value]="inst.symbol">{{ inst.symbol }}</option>
          }
        </select>
      </label>
      <label>Mode
        <select [(ngModel)]="mode">
          <option value="long_term">Long Term</option>
          <option value="short_term">Short Term</option>
          <option value="intraday">Intraday</option>
        </select>
      </label>
      <button class="ex-btn ex-eval" (click)="evaluate()" [disabled]="busy()">
        {{ busy() ? 'Evaluating…' : 'Evaluate' }}
      </button>
    </div>

    @if (requestError()) { <p role="alert">{{ requestError() }}</p> }
    @if (lastDecision(); as d) {
    <div class="ex-decision" [class.ex-approved]="d.approved" [class.ex-rejected]="!d.approved">
      <div class="ex-d-top">
        <span class="ex-d-symbol">{{ d.symbol }}</span>
        <span class="ex-d-status" [class]="d.approved ? 'st-ok' : 'st-no'">
          {{ d.approved ? 'GATEWAY APPROVED' : 'BLOCKED' }}
        </span>
        @if (d.order_placed) { <span class="ex-d-order">ORDER PLACED</span> }
      </div>
      <div class="ex-d-meta">
        <span>equity: {{ d.equity | number:'1.0-0' }} ({{ d.account_state_source }})</span>
        <span>{{ d.evaluated_at | date:'medium' }}</span>
      </div>

      @if (d.advisory_gate_reasons?.length) {
        <div class="ex-reasons warn">
          <strong>Advisory gates:</strong>
          <ul>@for (r of d.advisory_gate_reasons; track r) { <li>{{ r }}</li> }</ul>
        </div>
      }
      @if (d.gateway_reasons?.length) {
        <div class="ex-reasons" [class.warn]="d.approved">
          <strong>Gateway:</strong>
          <ul>@for (r of d.gateway_reasons; track r) { <li>{{ r }}</li> }</ul>
        </div>
      }

      @if (d.intent; as it) {
      <div class="ex-intent">
        <div class="ex-intent-grid">
          <span>Direction <strong>{{ it.direction | uppercase }}</strong></span>
          <span>Entry <strong>{{ it.entry_price | number:'1.2-2' }}</strong></span>
          <span>Stop <strong>{{ it.stop_loss | number:'1.2-2' }}</strong></span>
          <span>Take-profit (TP1, full exit) <strong>{{ it.take_profit ? (it.take_profit | number:'1.2-2') : '—' }}</strong></span>
          @if (d.execution_reward_risk != null) { <span>Planned TP1 reward/risk before costs <strong>{{ d.execution_reward_risk | number:'1.2-2' }}:1</strong></span> }
          <span>Units <strong>{{ it.units | number:'1.0-2' }}</strong></span>
          <span>Risk <strong>{{ it.risk_amount | number:'1.0-2' }} ({{ it.risk_pct }}%)</strong></span>
        </div>
      </div>
      }

      @if (d.execution_blocked) {
        <div class="ex-blocked">{{ d.execution_blocked }}</div>
      }
    </div>
    }

    <h3 class="ex-history-title">Evaluation and execution audit history</h3>
    <p class="ex-sub">This audit can include read-only checks and order attempts. Broker-confirmed positions and current P&amp;L are shown in Activity above.</p>
    <div class="ex-history">
      @for (d of history(); track d.evaluated_at) {
        <div class="ex-h-row">
          <span class="ex-h-sym">{{ d.symbol }}</span>
          <span class="ex-h-status" [class]="d.approved ? 'st-ok' : 'st-no'">{{ d.approved ? 'APPROVED' : 'BLOCKED' }}</span>
          @if (d.order_placed) { <span class="ex-h-order">PLACED</span> }
          <span class="ex-h-time">{{ d.evaluated_at | date:'short' }}</span>
        </div>
      } @empty {
        <div class="ex-empty">No decisions yet — run an evaluation.</div>
      }
    </div>
    </details>
    </div>
  </div>
  `,
  styles: [`
    .exec-page { padding: clamp(16px, 3vw, 40px); width: 100%; min-width: 0; box-sizing: border-box; color: var(--text-primary); }
    .execution-heading { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:20px; margin-bottom:24px; padding-bottom:24px; border-bottom:1px solid var(--border-color); }
    .execution-heading h1 { font-size:1.8rem; margin:6px 0; } .execution-heading p { color:var(--text-secondary); font-size:.9rem; margin:0; line-height:1.6; }
    .execution-eyebrow { font-size:.72rem; text-transform:uppercase; letter-spacing:.1em; color:var(--text-secondary); font-weight:700; }
    .execution-heading .ex-controls { margin:0; } .evaluation-tools { background:var(--bg-secondary); border-radius:12px; padding:18px; }
    .evaluation-tools { margin-top: 24px; border-top: 1px solid var(--border-color); padding-top: 20px; }
    .evaluation-tools summary { cursor: pointer; font-weight: 700; margin-bottom: 20px; }
    .ex-header h2 { margin: 0; font-size: 1.3rem; }
    .ex-sub { margin: 4px 0 0; color: var(--text-secondary); font-size: 0.8rem; }
    .ex-banner { margin: 14px 0; padding: 12px 16px; border-radius: 10px; border: 1px solid var(--border-color); background: var(--bg-secondary); font-size: 0.78rem; color: var(--text-secondary); line-height: 1.6; }
    .ex-banner code { background: var(--bg-tertiary); padding: 1px 6px; border-radius: 4px; }

    .ex-controls { display: flex; gap: 12px; align-items: flex-end; flex-wrap: wrap; margin-bottom: 18px; }
    .ex-controls label { display: flex; flex-direction: column; gap: 4px; font-size: 0.68rem; font-weight: 700; color: var(--text-tertiary); text-transform: uppercase; letter-spacing: 0.4px; }
    .ex-controls select { padding: 8px 12px; border-radius: 8px; border: 1px solid var(--border-color); background: var(--bg-tertiary); color: var(--text-primary); font-size: 0.85rem; min-width: 140px; }
    .ex-btn { padding: 9px 20px; border-radius: 8px; border: 1px solid var(--border-color); font-weight: 700; cursor: pointer; font-size: 0.82rem; }
    .ex-btn:disabled { opacity: 0.5; cursor: default; }
    .ex-eval { background: var(--bg-tertiary); color: var(--text-primary); }
    .ex-exec { background: var(--accent-primary); color: #fff; border-color: var(--accent-primary); }

    .ex-decision { border: 1px solid var(--border-color); border-radius: 12px; padding: 16px; margin-bottom: 8px; background: var(--bg-secondary); }
    .ex-approved { border-left: 3px solid var(--success); }
    .ex-rejected { border-left: 3px solid var(--danger); }
    .ex-d-top { display: flex; gap: 10px; align-items: center; margin-bottom: 6px; }
    .ex-d-symbol { font-weight: 800; font-size: 1rem; }
    .ex-d-status, .ex-d-order { font-size: 0.6rem; font-weight: 800; padding: 3px 9px; border-radius: 20px; }
    .st-ok { color: var(--cell-bullish-text); background: rgba(34,197,94,0.12); }
    .st-no { color: var(--danger); background: rgba(239,68,68,0.12); }
    .ex-d-order { color: var(--accent-secondary); background: rgba(99,102,241,0.12); }
    .ex-d-meta { display: flex; gap: 16px; font-size: 0.7rem; color: var(--text-tertiary); margin-bottom: 10px; }

    .ex-reasons { margin: 8px 0; font-size: 0.75rem; }
    .ex-reasons ul { margin: 4px 0; padding-left: 18px; }
    .ex-reasons li { color: var(--text-secondary); }
    .ex-reasons.warn li { color: var(--warning); }

    .ex-intent { margin-top: 10px; border-top: 1px dashed var(--border-color); padding-top: 10px; }
    .ex-intent-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; font-size: 0.72rem; color: var(--text-secondary); }
    .ex-intent-grid strong { color: var(--text-primary); }

    .ex-blocked { margin-top: 10px; font-size: 0.72rem; color: var(--warning); }

    .ex-history-title { font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.5px; color: var(--text-tertiary); margin: 24px 0 10px; }
    .ex-history { display: flex; flex-direction: column; gap: 4px; }
    .ex-h-row { display: flex; gap: 12px; align-items: center; padding: 8px 12px; border-radius: 8px; background: var(--bg-secondary); font-size: 0.72rem; }
    .ex-h-sym { font-weight: 700; min-width: 70px; }
    .ex-h-status { font-size: 0.55rem; font-weight: 800; padding: 2px 7px; border-radius: 10px; }
    .ex-h-order { font-size: 0.55rem; font-weight: 800; color: var(--accent-secondary); }
    .ex-h-time { margin-left: auto; color: var(--text-tertiary); }
    .ex-empty { padding: 30px; text-align: center; color: var(--text-tertiary); font-size: 0.8rem; }
  `]
})
export class ExecutionPageComponent implements OnInit {
  store = inject(MarketDataStore);
  private service = inject(MarketAnalyzerService);
  private route = inject(ActivatedRoute, { optional: true });

  broker: 'oanda' | 'capital' = 'oanda';
  environment: 'practice' | 'live' = 'live';
  symbol = 'XAUUSD';
  mode = 'long_term';
  busy = signal(false);
  manualConfirmed = false;
  requestError = signal('');
  lastDecision = signal<ExecutionDecision | null>(null);
  history = signal<ExecutionDecision[]>([]);

  ngOnInit(): void {
    const query = this.route?.snapshot.queryParamMap;
    if (query?.get('broker') === 'capital') { this.broker = 'capital'; this.environment = 'practice'; }
    else if (query?.get('environment') === 'practice') this.environment = 'practice';
    const insts = this.store.instruments();
    if (insts.length && !insts.find(i => i.symbol === this.symbol)) {
      this.symbol = insts[0].symbol;
    }
    this.loadHistory();
  }

  selectEnvironment(environment: 'practice' | 'live'): void {
    this.environment = environment;
    this.history.set([]); this.lastDecision.set(null); this.requestError.set(''); this.manualConfirmed = false; this.busy.set(false);
    this.loadHistory();
  }

  loadHistory(): void {
    const environment = this.environment;
    this.service.getExecutionDecisions(undefined, environment).subscribe({
      next: r => { if (environment === this.environment) this.history.set(r.decisions ?? []); },
      error: () => { if (environment === this.environment) this.history.set([]); },
    });
  }

  evaluate(): void {
    if (this.busy()) return;
    const environment = this.environment;
    this.busy.set(true);
    this.service.evaluateExecution(this.symbol, this.mode, environment).subscribe({
      next: d => { if (environment !== this.environment) return; this.lastDecision.set(d); this.busy.set(false); this.loadHistory(); },
      error: err => { if (environment !== this.environment) return; this.requestError.set(err.error?.detail || 'Request failed. Check Activity and OANDA before retrying any order.'); this.busy.set(false); },
    });
  }

  execute(): void {
    if (!this.manualConfirmed || this.busy()) return;
    this.manualConfirmed = false;
    this.requestError.set('');
    this.busy.set(true);
    const environment = this.environment;
    this.service.executeTrade(this.symbol, this.mode, true, environment).subscribe({
      next: d => { if (environment !== this.environment) return; this.lastDecision.set(d); this.busy.set(false); this.loadHistory(); },
      error: err => { if (environment !== this.environment) return; this.requestError.set(err.error?.detail || 'Request failed. Check Activity and OANDA before retrying any order.'); this.busy.set(false); },
    });
  }
}
