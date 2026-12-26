import { Component, DestroyRef, inject, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { CapitalAccount, CapitalAccountDiscovery, CapitalMarket, CapitalMarketDetails, CapitalPosition, MarketAnalyzerService } from '../../services/market-analyzer.service';
import { apiErrorMessage } from '../../services/api-error';

@Component({
  selector: 'app-capital-account',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <section class="capital-workspace">
      <div class="heading"><h2>Capital.com · DEMO · READ ONLY</h2><button (click)="refresh()" [disabled]="loading() || positionsLoading() || discovering()">{{ loading() ? 'Checking…' : 'Refresh account and positions' }}</button></div>
      <p class="notice">USD demo CFD connectivity only. No orders, closes, stop changes, demo top-ups, or account switches can be sent from this integration. OANDA plans may continue independently; viewing Capital.com does not pause them.</p>
      <p>Broker-reported data below is not a trading signal or an execution authorization. Capital positions are not adopted or managed by this app. The existing SGD live-allocation policy and OANDA market-data feed are unchanged.</p>
      @if (error()) { <p class="warning" role="alert">{{ error() }} Displayed account values, if any, are last known, not verified current.</p> }
      @if (account(); as a) {
        @if (a.error) { <p class="warning" role="alert">{{ a.error }}</p> }
        <div class="metrics">
          <div>Account<strong>{{ a.account_id || 'Not connected' }}</strong></div>
          <div>Currency / type<strong>{{ a.currency || 'Unavailable' }} / {{ a.account_type || 'Unavailable' }}</strong></div>
          <div>Broker balance<strong>{{ a.balance != null ? (a.balance | number:'1.2-2') : 'Unavailable' }}</strong></div>
          <div>Broker deposit value<strong>{{ a.deposit != null ? (a.deposit | number:'1.2-2') : 'Unavailable' }}</strong></div>
          <div>Broker profit/loss<strong>{{ a.profit_loss != null ? (a.profit_loss | number:'1.2-2') : 'Unavailable' }}</strong></div>
          <div>Available funds<strong>{{ a.available != null ? (a.available | number:'1.2-2') : 'Unavailable' }}</strong></div>
        </div>
        <p>Account checked {{ a.checked_at | date:'medium' }} · {{ a.connected ? 'Connected' : 'Not connected' }} · Execution unavailable</p>
      }
      <h3>Find the demo API account ID</h3>
      <p>Account names such as DEMO-USD are not API IDs. Discovery reads account identity only and works even when the configured ID does not match. It does not connect a different account, update secrets, or enable positions and market access.</p>
      <button (click)="discover()" [disabled]="!account()?.enabled || loading() || positionsLoading() || searching() || detailsLoading() || discovering()">{{ discovering() ? 'Discovering…' : 'Discover demo accounts' }}</button>
      @if (discoveryError()) { <p class="warning" role="alert">{{ discoveryError() }} Account discovery is not verified; retry after any reported cooldown.</p> }
      @if (discovery(); as found) {
        <p>Discovered {{ found.checked_at | date:'medium' }} · Active API account ID: <code>{{ found.active_account_id }}</code> · Configured ID: <code>{{ found.configured_account_id || 'Not configured' }}</code></p>
        @if (found.configured_account_id !== found.active_account_id) { <p class="warning">Configured and active IDs do not match. Account-bound access remains blocked.</p> }
        @for (candidate of found.accounts; track candidate.account_id) {
          <article class="details"><h4>{{ candidate.name || 'Unnamed account' }} {{ candidate.active ? '· Active' : '' }} {{ candidate.preferred ? '· Preferred' : '' }}</h4>
            <div class="metrics"><div>API account ID<strong><code>{{ candidate.account_id }}</code></strong></div><div>Currency / type<strong>{{ candidate.currency }} / {{ candidate.account_type }}</strong></div><div>Broker status<strong>{{ candidate.status }}</strong></div></div>
          </article>
        }
        <p>Verify that the active account is your intended USD CFD demo account. Set its exact API account ID in the CAPITAL_DEMO_ACCOUNT_ID deployment secret, redeploy through the pipeline, then refresh account and positions. If the intended account is not active, review it in Capital.com first. No account is selected or switched here. Do not paste credentials into chat.</p>
      }
      <h3>Market discovery and broker quotes</h3>
      <p>Search terms are suggestions, not EPIC mappings or an approved trading allowlist. Select a returned market to inspect its actual rules. Fetch time is not quote time; closed or delayed quotes are not executable prices.</p>
      <div class="search-tools">
        <label>Market search<input [(ngModel)]="searchTerm" name="capital-search" maxlength="80" placeholder="Search Capital.com markets" /></label>
        <button (click)="search()" [disabled]="!canRead() || searching() || searchTerm.trim().length < 2">{{ searching() ? 'Searching…' : 'Search markets' }}</button>
      </div>
      <div class="presets">@for (term of suggestions; track term) { <button (click)="search(term)" [disabled]="!canRead() || searching()">{{ term }}</button> }<button (click)="search('Bitcoin')" [disabled]="!canRead() || searching()">Bitcoin / USD</button></div>
      <p>The Bitcoin / USD shortcut searches Bitcoin markets. Verify USD instrument currency and the returned EPIC in contract details; results are not automatically selected or enabled for trading.</p>
      @if (marketError()) { <p class="warning" role="alert">{{ marketError() }}</p> }
      @if (truncated()) { <p class="warning">Only the first returned markets are displayed. Narrow your search; this is not a complete instrument catalogue.</p> }
      @if (marketsCheckedAt()) { <p>Search fetched {{ marketsCheckedAt() | date:'medium' }}. Click a result to inspect its EPIC; nothing is selected automatically.</p> }
      <div class="market-list">
        @for (market of markets(); track market.epic) {
          <button class="market" (click)="inspect(market.epic)" [disabled]="!canRead() || detailsLoading()"><strong>{{ market.name }} · {{ market.epic }}</strong><span>{{ market.instrument_type }} · {{ market.market_status || 'Status unknown' }}</span><span>Bid {{ market.bid != null ? (market.bid | number:'1.0-8') : 'Unavailable' }} / Offer {{ market.offer != null ? (market.offer | number:'1.0-8') : 'Unavailable' }}</span><span>Broker quote time (as reported): {{ market.broker_quote_time || 'Unavailable' }}</span></button>
        } @empty { <p>No market results loaded.</p> }
      </div>
      @if (detailsLoading()) { <p>Fetching broker contract rules…</p> }
      @if (details(); as d) {
        <article class="details"><h3>{{ d.market.name }} · {{ d.market.epic }}</h3>
          <p>{{ d.market.market_status || 'Status unknown' }} · Bid {{ d.market.bid != null ? (d.market.bid | number:'1.0-8') : 'Unavailable' }} / Offer {{ d.market.offer != null ? (d.market.offer | number:'1.0-8') : 'Unavailable' }}</p>
          <div class="metrics">
            <div>Instrument currency<strong>{{ d.instrument_currency || 'Unavailable' }}</strong></div>
            <div>Broker lot size<strong>{{ d.market.lot_size ?? 'Unavailable' }}</strong></div>
            <div>Minimum deal size<strong>{{ d.min_deal_size.value ?? 'Unavailable' }} {{ d.min_deal_size.unit }}</strong></div>
            <div>Maximum deal size<strong>{{ d.max_deal_size.value ?? 'Unavailable' }} {{ d.max_deal_size.unit }}</strong></div>
            <div>Size increment<strong>{{ d.min_size_increment.value ?? 'Unavailable' }} {{ d.min_size_increment.unit }}</strong></div>
            <div>Minimum stop/profit distance<strong>{{ d.min_stop_or_profit_distance.value ?? 'Unavailable' }} {{ d.min_stop_or_profit_distance.unit }}</strong></div>
            <div>Margin factor<strong>{{ d.margin_factor ?? 'Unavailable' }} {{ d.margin_factor_unit }}</strong></div>
            <div>Reported quote delay<strong>{{ d.market.delay_time ?? 'Unavailable' }}</strong></div>
          </div>
          <p>Fetched {{ d.checked_at | date:'medium' }} · Broker quote time (as reported): {{ d.market.broker_quote_time || 'Unavailable' }}</p>
          <details><summary>Broker opening hours and timezone</summary><pre>{{ d.opening_hours | json }}</pre></details>
          <p>No sizing, protection compatibility, or execution approval is inferred from these values.</p>
        </article>
      }
      <h3>Broker positions · read only</h3>
      @if (positionsLoading()) { <p>Refreshing broker positions…</p> }
      @if (positionsError()) { <p class="warning" role="alert">{{ positionsError() }} Any displayed positions are last known, not current; an empty list does not confirm no exposure.</p> }
      @if (positionsCheckedAt()) { <p>Positions checked {{ positionsCheckedAt() | date:'medium' }}. Missing stop/target values mean not reported—not confirmed protection.</p> }
      @for (p of positions(); track p.deal_id) {
        <article class="details"><h4>{{ p.name }} · {{ p.epic }} · {{ p.direction }}</h4><p>Deal {{ p.deal_id }} · {{ p.market_status || 'Status unknown' }}</p>
          <div class="metrics"><div>Size<strong>{{ p.size ?? 'Unavailable' }}</strong></div><div>Broker entry<strong>{{ p.entry_price ?? 'Unavailable' }}</strong></div><div>Reported stop-loss<strong>{{ p.stop_loss ?? 'Not reported' }}</strong></div><div>Reported take-profit<strong>{{ p.take_profit ?? 'Not reported' }}</strong></div><div>Unrealized P&L ({{ p.currency || 'currency unavailable' }})<strong>{{ p.unrealized_pl != null ? (p.unrealized_pl | number:'1.2-2') : 'Unavailable — not assumed zero' }}</strong></div></div>
          <p>Broker quote time (as reported): {{ p.broker_quote_time || 'Unavailable' }}</p>
        </article>
      } @empty { <p>{{ positionsCheckedAt() && !positionsError() ? 'No positions returned at the last successful check.' : 'Positions not verified.' }}</p> }
    </section>
  `,
  styles: [`
    .capital-workspace { color: var(--text-primary); min-width: 0; }
    .heading, .search-tools, .presets { display: flex; align-items: end; gap: 12px; flex-wrap: wrap; }
    .heading { justify-content: space-between; }
    p { color: var(--text-secondary); line-height: 1.6; }
    .notice, .warning { padding: 14px; border: 1px solid var(--border-color); border-left: 4px solid var(--warning); background: var(--bg-secondary); color: var(--text-primary); }
    .metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 16px; margin: 18px 0; }
    .metrics div { color: var(--text-secondary); font-size: 0.85rem; }
    strong { display: block; color: var(--text-primary); margin-top: 5px; overflow-wrap: anywhere; }
    label { display: grid; gap: 6px; }
    input, button { padding: 10px 14px; border: 1px solid var(--border-color); border-radius: 6px; background: var(--bg-secondary); color: var(--text-primary); font: inherit; }
    button { cursor: pointer; } button:disabled { opacity: 0.55; cursor: default; }
    .presets { margin: 14px 0; }
    .market-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr)); gap: 12px; }
    .market { text-align: left; } .market span { display: block; margin-top: 6px; color: var(--text-secondary); font-size: 0.85rem; }
    .details { border-top: 1px solid var(--border-color); padding: 18px 0; margin-top: 16px; }
    pre { white-space: pre-wrap; overflow-wrap: anywhere; } summary { cursor: pointer; }
  `],
})
export class CapitalAccountComponent implements OnInit {
  private service = inject(MarketAnalyzerService);
  private destroyRef = inject(DestroyRef);
  account = signal<CapitalAccount | null>(null);
  discovery = signal<CapitalAccountDiscovery | null>(null);
  discovering = signal(false);
  discoveryError = signal('');
  positions = signal<CapitalPosition[]>([]);
  markets = signal<CapitalMarket[]>([]);
  details = signal<CapitalMarketDetails | null>(null);
  loading = signal(false);
  positionsLoading = signal(false);
  searching = signal(false);
  detailsLoading = signal(false);
  error = signal('');
  positionsError = signal('');
  marketError = signal('');
  positionsCheckedAt = signal<string | null>(null);
  marketsCheckedAt = signal<string | null>(null);
  truncated = signal(false);
  searchTerm = '';
  readonly suggestions = ['S&P 500', 'NASDAQ', 'Dow', 'Gold', 'Silver', 'EUR/USD', 'GBP/USD'];

  ngOnInit() { this.refresh(); }
  canRead() { return !!this.account()?.connected && !this.loading() && !this.discovering() && !this.error(); }

  discover() {
    if (!this.account()?.enabled || this.loading() || this.positionsLoading() || this.searching() || this.detailsLoading() || this.discovering()) return;
    this.discovering.set(true); this.discovery.set(null); this.discoveryError.set('');
    this.service.discoverCapitalAccounts().pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: result => {
        if (result.broker !== 'capital' || result.environment !== 'practice' || result.read_only !== true || result.execution_enabled !== false) {
          this.discoveryError.set('Unexpected account discovery context. No configuration was changed.');
        } else this.discovery.set(result);
        this.discovering.set(false);
      },
      error: err => { this.discoveryError.set(apiErrorMessage(err, 'Capital demo account discovery failed')); this.discovering.set(false); },
    });
  }

  refresh() {
    if (this.loading() || this.positionsLoading() || this.searching() || this.detailsLoading() || this.discovering()) return;
    this.loading.set(true);
    this.service.getCapitalAccount().pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: account => {
        if (account.account_id !== this.account()?.account_id || !account.connected) {
          this.positions.set([]); this.markets.set([]); this.details.set(null); this.positionsCheckedAt.set(null); this.marketsCheckedAt.set(null);
        }
        this.account.set(account); this.error.set(''); this.loading.set(false);
        if (account.connected) this.loadPositions();
      },
      error: err => { this.error.set(apiErrorMessage(err, 'Capital account verification failed')); this.loading.set(false); },
    });
  }

  private loadPositions() {
    this.positionsLoading.set(true);
    this.service.getCapitalPositions().pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: result => {
        if (result.account_id !== this.account()?.account_id || result.currency !== this.account()?.currency) { this.positionsError.set('Position account context mismatch.'); this.positionsLoading.set(false); return; }
        this.positions.set(result.positions); this.positionsCheckedAt.set(result.checked_at); this.positionsError.set(''); this.positionsLoading.set(false);
      },
      error: err => { this.positionsError.set(apiErrorMessage(err, 'Capital position refresh failed')); this.positionsLoading.set(false); },
    });
  }

  search(term = this.searchTerm) {
    if (!this.canRead() || this.searching() || this.detailsLoading() || term.trim().length < 2) return;
    this.searchTerm = term.trim(); this.searching.set(true); this.marketError.set(''); this.details.set(null); this.markets.set([]); this.marketsCheckedAt.set(null); this.truncated.set(false);
    this.service.searchCapitalMarkets(this.searchTerm).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: result => {
        if (result.account_id !== this.account()?.account_id) { this.marketError.set('Market account context mismatch.'); this.searching.set(false); return; }
        this.markets.set(result.markets); this.truncated.set(result.truncated); this.marketsCheckedAt.set(result.checked_at); this.searching.set(false);
      },
      error: err => { this.marketError.set(apiErrorMessage(err, 'Capital market search failed')); this.searching.set(false); },
    });
  }

  inspect(epic: string) {
    if (!this.canRead() || this.searching() || this.detailsLoading() || !this.markets().some(market => market.epic === epic)) return;
    this.detailsLoading.set(true); this.details.set(null); this.marketError.set('');
    this.service.getCapitalMarket(epic).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: result => {
        if (result.account_id !== this.account()?.account_id || result.market.epic !== epic) { this.marketError.set('Market account or EPIC mismatch.'); this.detailsLoading.set(false); return; }
        this.details.set(result); this.detailsLoading.set(false);
      },
      error: err => { this.marketError.set(apiErrorMessage(err, 'Capital contract lookup failed')); this.detailsLoading.set(false); },
    });
  }
}
