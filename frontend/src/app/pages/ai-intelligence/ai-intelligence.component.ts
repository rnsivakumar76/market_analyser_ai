import { Component, inject, computed, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { MarketDataStore } from '../../services/market-data.store';
import { MarketAnalyzerService, ChallengerDefinition } from '../../services/market-analyzer.service';

interface RegimeGroup {
  key: string;
  label: string;
  icon: string;
  count: number;
  symbols: string;
}

/**
 * AI Intelligence — market regime overview (SRS V0.2 AI-FR-02, P1).
 * Read-only view of the rule-based regime classifier output attached to
 * each instrument analysis. Advisory only; never gates orders.
 */
@Component({
  selector: 'app-ai-intelligence-page',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink],
  template: `
  <div class="ai-page">
    <div class="ai-header">
      <div>
        <h2>AI Market Intelligence</h2>
        <p class="ai-sub">What is the setup, what is holding it back, and what needs to happen next?</p>
        <p class="ai-sub">Rule-based analysis, not a predictive AI forecast. No order approval on this page.</p>
      </div>
      <button class="ai-refresh" (click)="store.refreshAnalysis()" [disabled]="store.loading()">
        {{ store.loading() ? 'Analyzing…' : 'Refresh' }}
      </button>
    </div>

    @if (store.error()) {
      <p class="insight-alert" role="alert">{{ store.error() }} Existing analysis may be out of date.</p>
    }
    @if (store.dataFreshnessClass() === 'stale' || store.dataFreshnessClass() === 'outdated') {
      <p class="insight-alert" role="status">Analysis is stale ({{ store.dataAgeLabel() }}). Refresh before assessing a new entry.</p>
    }
    @if (store.lastUpdated()) {
      <p class="snapshot-time">Analysis updated {{ store.lastUpdated() }} · {{ store.strategyMode().replace('_', ' ') }} horizon</p>
    }
    @if (store.instruments().length === 0) {
      <div class="ai-empty">
        @if (store.loading()) { Running analysis… } @else { No analysis data yet — visit Analyst → Market Analysis first. }
      </div>
    } @else {

      <section class="setup-summary" aria-label="Backend signal states">
        <h3>Signal snapshot</h3>
        <div class="setup-counts">
          @for (state of signalStates(); track state.key) {
            <div><strong>{{ state.count }}</strong><span>{{ state.label }}</span></div>
          }
        </div>
        <p>These are signal-engine states, not execution approvals. Strategy restrictions and risk checks can still block a setup.</p>
      </section>
      <h3 class="section-heading">Market conditions — context, not entry signals</h3>
      <!-- Regime distribution -->
      <div class="regime-strip">
        @for (g of regimeGroups(); track g.key) {
          <div class="regime-chip" [class]="'rc-' + g.key" [title]="g.symbols">
            <span class="rc-icon">{{ g.icon }}</span>
            <span class="rc-count">{{ g.count }}</span>
            <span class="rc-label">{{ g.label }}</span>
          </div>
        }
      </div>

      <!-- AI Lab: challenger + optimiser management -->
      <div class="lab-block">
        <button class="lab-toggle" (click)="showLab.set(!showLab())">
          {{ showLab() ? '▾' : '▸' }} AI Lab — challengers &amp; optimiser
        </button>
        @if (showLab()) {
        <div class="lab-panel">
          <div class="lab-col">
            <h4>Challengers</h4>
            @for (c of challengers(); track c.challenger_id) {
              <div class="lab-ch">
                <div class="lab-ch-info">
                  <strong>{{ c.name }}</strong>
                  <span class="lab-ch-status" [class]="'chl-' + c.status.toLowerCase()">{{ c.status }}</span>
                  <code class="lab-ch-ov">{{ c.overrides | json }}</code>
                </div>
                <div class="lab-ch-actions">
                  @if (c.status === 'SHADOW') {
                    <button (click)="setChallengerStatus(c.challenger_id, 'PROMOTED')">Promote</button>
                    <button (click)="setChallengerStatus(c.challenger_id, 'RETIRED')">Retire</button>
                  }
                  @if (c.status === 'RETIRED') {
                    <button (click)="setChallengerStatus(c.challenger_id, 'SHADOW')">Restore</button>
                  }
                </div>
              </div>
            } @empty {
              <p class="lab-empty">No challengers yet.</p>
            }
            <div class="lab-form">
              <input [(ngModel)]="newChallengerName" placeholder="Challenger name" />
              <input [(ngModel)]="newChallengerOverrides" placeholder='Overrides JSON e.g. {"conviction_threshold":60}' />
              <button (click)="createChallenger()" [disabled]="!newChallengerName">Add challenger</button>
            </div>
          </div>

          <div class="lab-col">
            <h4>Parameter optimiser</h4>
            <div class="lab-form">
              <input [(ngModel)]="optSymbol" placeholder="Symbol e.g. XAUUSD" />
              <input type="number" [(ngModel)]="optTrials" min="4" max="40" style="width:70px" title="Trials" />
              <label class="lab-check"><input type="checkbox" [(ngModel)]="optCreateChallenger" /> auto-challenger</label>
              <button (click)="runOptimization()" [disabled]="optRunning() || !optSymbol">
                {{ optRunning() ? 'Running…' : 'Run' }}
              </button>
            </div>
            @if (optResult(); as r) {
              <div class="lab-opt-result">
                @if (r.error) { <p class="lab-error">{{ r.error }}</p> }
                @else {
                  <p>Winner: <code>{{ r.winner_params | json }}</code></p>
                  <p>Val expectancy {{ r.winner_val_expectancy }} · {{ r.winner_val_trades }} trades · Sharpe {{ r.winner_val_sharpe }}</p>
                  @if (r.challenger_id) { <p class="lab-ok">Challenger created: {{ r.challenger_id }}</p> }
                }
              </div>
            }
            @for (run of optRuns(); track run.run_id) {
              <div class="lab-run">
                <strong>{{ run.symbol }}</strong> · {{ run.n_trials }} trials · {{ run.started_at | date:'short' }}
                @if (run.winner_val_expectancy != null) {
                  <span> · exp {{ run.winner_val_expectancy }}</span>
                }
              </div>
            }
          </div>
        </div>
        }
      </div>

      <!-- Champion–challenger strip -->
      @if (challengers().length > 0) {
      <div class="chl-strip">
        <span class="chl-title">CHALLENGERS</span>
        @for (c of challengers(); track c.challenger_id) {
          <div class="chl-chip" [title]="c.description">
            <span class="chl-name">{{ c.name }}</span>
            <span class="chl-status" [class]="'chl-' + c.status.toLowerCase()">{{ c.status }}</span>
            @if (c.stats?.total_decisions) {
              <span class="chl-stats">{{ (c.stats?.agreement_rate ?? 0) * 100 | number:'1.0-0' }}% agree · {{ c.stats?.total_decisions }} evals</span>
            } @else {
              <span class="chl-stats">no evals yet</span>
            }
          </div>
        }
      </div>
      }

      <!-- Per-instrument regime cards -->
      <div class="regime-grid">
        @for (inst of store.instruments(); track inst.symbol) {
          @let reg = inst.market_regime;
          <div class="regime-card" [class]="'rc-' + regimeKey(reg?.regime ?? 'UNKNOWN')">
            <div class="rc-card-top">
              <span class="rc-symbol">{{ inst.symbol }}</span>
              <span class="rc-badge">{{ reg?.label || 'Conditions unavailable' }}</span>
            </div>
            <div class="rc-price">{{ inst.name }} &middot; {{ inst.current_price | number:'1.2-2' }}</div>
            <p class="metric-note">{{ (inst.strategy_mode || store.strategyMode()).replace('_', ' ') }} snapshot · {{ inst.last_updated ? (inst.last_updated | date:'medium') : 'Timestamp unavailable' }}</p>
            <section class="decision-read">
              <h3>{{ inst.trade_signal.trade_verdict?.headline || 'Verdict unavailable — review required' }}</h3>
              <p>{{ inst.trade_signal.trade_verdict?.detail || 'Refresh analysis. A market regime alone does not confirm an entry.' }}</p>
              <dl class="signal-facts">
                <div><dt>Signal bias</dt><dd>{{ inst.trade_signal.recommendation === 'neutral' ? 'No directional entry signal' : inst.trade_signal.recommendation }}</dd></div>
                <div><dt>Signal state</dt><dd>{{ signalStateLabel(inst.trade_signal.execution_state) }}</dd></div>
              </dl>
            </section>
            @if (inst.strategy_selection?.action === 'STAND_ASIDE') {
              <p class="insight-alert">Strategy restriction: stand aside. A directional bias or quality score does not override this restriction.</p>
            }
            @if (inst.trade_signal.signal_conflict; as conflict) {
              @if (conflict.conflict_type !== 'none') {
                <section class="insight-alert"><strong>{{ conflict.headline }}</strong>@if (conflict.guidance !== inst.trade_signal.trade_verdict?.detail) { <p>{{ conflict.guidance }}</p> }</section>
              }
            }
            @if (!inst.trade_signal.trade_worthy) {
              <p class="metric-note"><strong>Signal filter:</strong> this setup has not been marked trade-worthy by the signal engine.</p>
            }
            <section class="next-step">
              <h4>What needs to happen next</h4>
              <p>{{ inst.trade_signal.action_plan_details && inst.trade_signal.action_plan_details !== inst.trade_signal.trade_verdict?.detail ? inst.trade_signal.action_plan_details : 'No distinct entry trigger supplied by this snapshot. Review the full analysis; do not infer a trigger from the condition label.' }}</p>
              @if (inst.trade_plan; as plan) {
                @if (plan.direction === 'long' || plan.direction === 'short') {
                  <p class="plan-status">{{ plan.direction | titlecase }} plan · {{ plan.is_actionable ? 'Backend marks plan actionable; risk approval still required' : 'Conditional reference levels — not an entry instruction' }}</p>
                  <dl class="plan-levels">
                    <div><dt>Entry</dt><dd>{{ plan.entry | number:'1.2-5' }}</dd></div>
                    <div><dt>Stop</dt><dd>{{ plan.stop_loss | number:'1.2-5' }}</dd></div>
                    <div><dt>Target 1</dt><dd>{{ plan.take_profit_1 | number:'1.2-5' }}</dd></div>
                  </dl>
                  @if (plan.entry_basis) { <p><strong>Entry condition:</strong> {{ plan.entry_basis }}</p> }
                  @if (plan.stop_basis) { <p><strong>Invalidation / stop logic:</strong> {{ plan.stop_basis }}</p> }
                } @else { <p>No directional trade plan confirmed.</p> }
              } @else { <p>Canonical trade levels unavailable. No substitute levels are calculated here.</p> }
              <a routerLink="/">Review full analysis on Dashboard</a>
            </section>
            @if (reg) {
            <div class="rc-confidence">
              <div class="rc-conf-bar"><div class="rc-conf-fill" [style.width.%]="reg.confidence * 100"></div></div>
              <span class="rc-conf-val">{{ (reg.confidence * 100) | number:'1.0-0' }}% regime confidence</span>
            </div>
            <p class="metric-note">Confidence in the market-condition label, not the chance of a winning trade.</p>
            <ul class="rc-reasons">
              @for (r of reg.reasons; track r) {
                <li>{{ r }}</li>
              }
            </ul>
            <div class="rc-meta">
              <span>ADX {{ inst.daily_strength.adx | number:'1.1-1' }}</span>
              <span>ATR regime: {{ inst.volatility_risk.atr_regime }}</span>
            </div>
            }

            @if (inst.strategy_selection; as sel) {
            <div class="sel-block">
              <span class="sel-title">Strategy suitability</span>
              <span class="sel-mode">{{ sel.recommended_mode.replace('_', ' ') }}{{ sel.recommended_mode !== 'stand_aside' ? ' horizon' : '' }}</span>
              <span class="sel-action" [class]="'sel-' + sel.action.toLowerCase()">{{ suitabilityLabel(sel.action) }}</span>
              <div class="sel-reasons">
                <p>Horizon describes holding period, not buy/sell direction. Suitability does not confirm an entry.</p>
                <ul>@for (r of sel.reasons; track r) { <li>{{ r }}</li> }</ul>
              </div>
            </div>
            }

            @if (inst.instrument_profile; as prof) {
            <div class="profile-line">
              <span class="pl-tag">OBSERVATION HISTORY</span>
              <span>{{ prof.sample_count }} analysis observations — not completed trades or proof of profitability.</span>
              @if (prof.drift_status && prof.drift_status !== 'INSUFFICIENT_DATA') {
                <span class="drift-badge" [class]="'drift-' + prof.drift_status.toLowerCase()">{{ prof.drift_status }}</span>
              }
            </div>
            }

            @if (inst.instrument_profile?.drift_status === 'WARNING' || inst.instrument_profile?.drift_status === 'DRIFT') {
            <div class="drift-block">
              <span class="drift-title">Drift signals</span>
              <ul>
                @for (s of inst.instrument_profile!.drift_signals; track s) { <li>{{ s }}</li> }
              </ul>
            </div>
            }

            @if (inst.trade_signal.trade_quality; as tq) {
            <div class="tq-block">
              <div class="tq-row">
                <span class="tq-label">Rule-based setup quality</span>
                @if (tq.confidence !== 'INSUFFICIENT') {
                  <span class="tq-score" [class]="'tq-' + tq.confidence.toLowerCase()">{{ tq.quality_score }}/100</span>
                } @else { <span class="tq-score">Not assessed</span> }
                <span class="tq-conf">{{ tq.confidence === 'INSUFFICIENT' ? 'Assessment withheld' : tq.confidence + ' confidence' }}</span>
              </div>
              @if (tq.confidence !== 'INSUFFICIENT') {
                <div class="rc-conf-bar"><div class="rc-conf-fill" [style.width.%]="tq.quality_score"></div></div>
              }
              <p class="metric-note">A rule-based score, not a win probability or demonstrated return. A high score does not override a WAIT or stand-aside verdict.</p>
              @if (tq.confidence === 'LOW' || tq.confidence === 'INSUFFICIENT') {
                <p class="insight-alert">Assessment confidence is limited or withheld. Review the reasons below; do not interpret missing evidence as a trading edge.</p>
              }
              <div class="tq-factors">
                <h4>What helps or hurts this setup</h4>
                <ul>
                  @for (f of tq.factors; track f) { <li>{{ f }}</li> }
                </ul>
              </div>
            </div>
            }
            @if (inst.shadow_evals?.length) {
            <div class="shadow-block">
              <span class="shadow-title">Shadow challengers</span>
              @for (se of inst.shadow_evals; track se.challenger_id) {
                <div class="shadow-row">
                  <span class="shadow-name">{{ se.challenger_name }}</span>
                  <span class="shadow-agree" [class]="'sa-' + se.agreement.toLowerCase()">{{ se.agreement.replace('_', ' ') }}</span>
                  <span class="shadow-detail">{{ se.challenger_recommendation }}{{ se.challenger_trade_worthy ? ' · trade' : '' }}</span>
                </div>
              }
            </div>
            }
          </div>
        }
      </div>

      <p class="ai-disclaimer">
        Market conditions use the deterministic rule-based baseline ({{ modelVersion }}).
        Verdicts, next steps, and trade levels come from the existing backend analysis; this page
        does not generate new signals or calculate alternative levels. Strategy suitability is not
        execution approval. Execution still requires the advisory gates, account-level risk checks,
        and explicit practice-trading controls. No orders are placed here.
      </p>
    }
  </div>
  `,
  styles: [`
    .ai-page { padding: 20px; max-width: 1400px; margin: 0 auto; }
    .ai-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 18px; flex-wrap: wrap; gap: 12px; }
    .ai-header h2 { margin: 0; font-size: 1.3rem; }
    .ai-sub { margin: 4px 0 0; color: var(--text-secondary); font-size: 0.8rem; }
    .ai-sub code { background: var(--bg-tertiary); padding: 1px 6px; border-radius: 4px; font-size: 0.72rem; }
    .ai-refresh { padding: 8px 18px; border-radius: 8px; border: 1px solid var(--border-color); background: var(--bg-tertiary); color: var(--text-primary); font-weight: 700; cursor: pointer; }
    .ai-refresh:disabled { opacity: 0.5; cursor: default; }
    .ai-empty { padding: 60px; text-align: center; color: var(--text-secondary); }

    .regime-strip { display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 20px; }
    .regime-chip { display: flex; align-items: center; gap: 8px; padding: 10px 16px; border-radius: 10px; border: 1px solid var(--border-color); background: var(--bg-secondary); }
    .rc-icon { font-size: 1.1rem; }
    .rc-count { font-size: 1.3rem; font-weight: 800; }
    .rc-label { font-size: 0.65rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; color: var(--text-secondary); }

    .rc-TRENDING_BULL .rc-count, .regime-chip.rc-TRENDING_BULL .rc-count { color: var(--cell-bullish-text); }
    .rc-TRENDING_BEAR .rc-count, .regime-chip.rc-TRENDING_BEAR .rc-count { color: var(--cell-bearish-text); }
    .rc-RANGING .rc-count, .regime-chip.rc-RANGING .rc-count { color: var(--cell-neutral-text); }
    .rc-ELEVATED_VOL .rc-count, .regime-chip.rc-ELEVATED_VOL .rc-count { color: var(--warning); }
    .rc-ABNORMAL .rc-count, .regime-chip.rc-ABNORMAL .rc-count, .rc-UNKNOWN .rc-count { color: var(--danger); }

    .regime-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 360px), 1fr)); gap: 20px; }
    .regime-card { background: var(--bg-secondary); border: 1px solid var(--border-color); border-radius: 12px; padding: 16px; border-left: 3px solid var(--border-color); }
    .regime-card.rc-TRENDING_BULL { border-left-color: var(--success); }
    .regime-card.rc-TRENDING_BEAR { border-left-color: var(--danger); }
    .regime-card.rc-RANGING { border-left-color: var(--warning); }
    .regime-card.rc-ELEVATED_VOL { border-left-color: var(--warning); }
    .regime-card.rc-ABNORMAL, .regime-card.rc-UNKNOWN { border-left-color: var(--danger); }

    .rc-card-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
    .rc-symbol { font-weight: 800; font-size: 1rem; }
    .rc-badge { font-size: 0.6rem; font-weight: 800; text-transform: uppercase; letter-spacing: 0.5px; padding: 3px 8px; border-radius: 20px; background: var(--bg-tertiary); color: var(--text-secondary); }
    .regime-card.rc-TRENDING_BULL .rc-badge { color: var(--cell-bullish-text); }
    .regime-card.rc-TRENDING_BEAR .rc-badge { color: var(--cell-bearish-text); }
    .regime-card.rc-ELEVATED_VOL .rc-badge, .regime-card.rc-ABNORMAL .rc-badge { color: var(--warning); }

    .rc-confidence { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
    .rc-conf-bar { flex: 1; height: 5px; border-radius: 3px; background: var(--bg-tertiary); overflow: hidden; }
    .rc-conf-fill { height: 100%; background: var(--accent-primary); border-radius: 3px; }
    .rc-conf-val { font-size: 0.65rem; color: var(--text-tertiary); white-space: nowrap; }
    .rc-price { font-size: 0.75rem; color: var(--text-secondary); margin-bottom: 10px; }

    .rc-reasons { margin: 0 0 10px; padding-left: 16px; }
    .rc-reasons li { font-size: 0.68rem; color: var(--text-tertiary); line-height: 1.5; }

    .rc-meta { display: flex; gap: 12px; flex-wrap: wrap; font-size: 0.62rem; color: var(--text-tertiary); border-top: 1px solid var(--border-subtle); padding-top: 8px; }

    .tq-block { margin-top: 10px; border-top: 1px dashed var(--border-color); padding-top: 10px; }
    .tq-row { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
    .tq-label { font-size: 0.62rem; font-weight: 800; text-transform: uppercase; letter-spacing: 0.5px; color: var(--text-tertiary); flex: 1; }
    .tq-score { font-size: 0.85rem; font-weight: 800; }
    .tq-conf { font-size: 0.58rem; font-weight: 800; padding: 2px 7px; border-radius: 10px; background: var(--bg-tertiary); color: var(--text-secondary); }
    .tq-high .tq-score, .tq-conf.tq-high { color: var(--cell-bullish-text); }
    .tq-medium .tq-score { color: var(--cell-neutral-text); }
    .tq-low .tq-score, .tq-insufficient .tq-score { color: var(--cell-bearish-text); }
    .tq-stats { display: flex; gap: 14px; margin-top: 6px; font-size: 0.68rem; color: var(--text-secondary); }
    .tq-stats .positive { color: var(--cell-bullish-text); }
    .tq-stats .negative { color: var(--cell-bearish-text); }
    .tq-factors { margin-top: 6px; }
    .tq-factors summary { font-size: 0.62rem; color: var(--text-tertiary); cursor: pointer; }
    .tq-factors ul { margin: 6px 0 0; padding-left: 16px; }
    .tq-factors li { font-size: 0.64rem; color: var(--text-tertiary); line-height: 1.5; }

    .profile-line { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-top: 8px; font-size: 0.62rem; color: var(--text-tertiary); }
    .pl-tag { font-size: 0.55rem; font-weight: 800; letter-spacing: 0.5px; color: var(--accent-secondary); background: rgba(99,102,241,0.12); padding: 2px 6px; border-radius: 8px; }

    .drift-badge { font-size: 0.55rem; font-weight: 800; letter-spacing: 0.5px; padding: 2px 6px; border-radius: 8px; }
    .drift-ok { color: var(--cell-bullish-text); background: rgba(34,197,94,0.12); }
    .drift-warning { color: var(--warning); background: rgba(234,179,8,0.12); }
    .drift-drift { color: var(--danger); background: rgba(239,68,68,0.12); }
    .drift-block { margin-top: 8px; border-top: 1px dashed var(--border-color); padding-top: 8px; }
    .drift-title { font-size: 0.58rem; font-weight: 800; text-transform: uppercase; letter-spacing: 0.5px; color: var(--danger); }
    .drift-block ul { margin: 6px 0 0; padding-left: 16px; }
    .drift-block li { font-size: 0.62rem; color: var(--text-tertiary); line-height: 1.5; }

    .chl-strip { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 16px; padding: 10px 14px; border-radius: 10px; border: 1px dashed var(--border-color); background: var(--bg-secondary); }
    .chl-title { font-size: 0.58rem; font-weight: 800; letter-spacing: 0.5px; color: var(--text-tertiary); }
    .chl-chip { display: flex; gap: 8px; align-items: center; font-size: 0.65rem; color: var(--text-secondary); }
    .chl-name { font-weight: 700; color: var(--text-primary); }
    .chl-status { font-size: 0.55rem; font-weight: 800; padding: 2px 6px; border-radius: 8px; background: var(--bg-tertiary); }
    .chl-shadow { color: var(--accent-secondary); }
    .chl-promoted { color: var(--cell-bullish-text); }
    .chl-retired { color: var(--text-tertiary); opacity: 0.6; }
    .chl-stats { color: var(--text-tertiary); }

    .shadow-block { margin-top: 8px; border-top: 1px dashed var(--border-color); padding-top: 8px; }
    .shadow-title { font-size: 0.58rem; font-weight: 800; text-transform: uppercase; letter-spacing: 0.5px; color: var(--accent-secondary); }
    .shadow-row { display: flex; gap: 8px; align-items: center; margin-top: 5px; font-size: 0.64rem; flex-wrap: wrap; }
    .shadow-name { font-weight: 700; color: var(--text-primary); }
    .shadow-agree { font-size: 0.55rem; font-weight: 800; padding: 2px 6px; border-radius: 8px; }
    .sa-agree { color: var(--cell-bullish-text); background: rgba(34,197,94,0.12); }
    .sa-partial { color: var(--cell-neutral-text); background: rgba(234,179,8,0.12); }
    .sa-diverge, .sa-challenger_only { color: var(--danger); background: rgba(239,68,68,0.12); }
    .sa-champion_only { color: var(--warning); background: rgba(234,179,8,0.12); }
    .shadow-detail { color: var(--text-tertiary); }

    .sel-block { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 8px; font-size: 0.64rem; }
    .sel-title { font-size: 0.55rem; font-weight: 800; text-transform: uppercase; letter-spacing: 0.5px; color: var(--text-tertiary); }
    .sel-mode { font-weight: 700; color: var(--text-primary); text-transform: capitalize; }
    .sel-action { font-size: 0.55rem; font-weight: 800; padding: 2px 7px; border-radius: 10px; }
    .sel-trade { color: var(--cell-bullish-text); background: rgba(34,197,94,0.12); }
    .sel-caution { color: var(--warning); background: rgba(234,179,8,0.12); }
    .sel-stand_aside { color: var(--danger); background: rgba(239,68,68,0.12); }
    .sel-conf { color: var(--text-tertiary); }
    .sel-reasons summary { color: var(--text-tertiary); cursor: pointer; font-size: 0.6rem; }
    .sel-reasons ul { margin: 4px 0 0; padding-left: 14px; }
    .sel-reasons li { font-size: 0.6rem; color: var(--text-tertiary); }

    .lab-block { margin-bottom: 16px; }
    .lab-toggle { background: none; border: none; color: var(--accent-secondary); font-size: 0.75rem; font-weight: 700; cursor: pointer; padding: 4px 0; }
    .lab-panel { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 20px; padding: 14px; border: 1px solid var(--border-color); border-radius: 10px; background: var(--bg-secondary); margin-top: 6px; }
    .lab-col h4 { margin: 0 0 10px; font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.5px; color: var(--text-tertiary); }
    .lab-ch { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 8px; border: 1px solid var(--border-color); border-radius: 8px; margin-bottom: 6px; }
    .lab-ch-info { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
    .lab-ch-info strong { font-size: 0.78rem; }
    .lab-ch-ov { font-size: 0.6rem; color: var(--text-tertiary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 260px; }
    .lab-ch-actions { display: flex; gap: 6px; flex-shrink: 0; }
    .lab-ch-actions button { font-size: 0.62rem; padding: 4px 10px; border-radius: 6px; border: 1px solid var(--border-color); background: var(--bg-tertiary); color: var(--text-primary); cursor: pointer; }
    .lab-empty { font-size: 0.72rem; color: var(--text-tertiary); }
    .lab-form { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 10px; }
    .lab-form input { padding: 7px 10px; border-radius: 8px; border: 1px solid var(--border-color); background: var(--bg-tertiary); color: var(--text-primary); font-size: 0.78rem; }
    .lab-form button { padding: 7px 14px; border-radius: 8px; border: 1px solid var(--border-color); background: var(--accent-primary); color: #fff; font-weight: 700; font-size: 0.75rem; cursor: pointer; }
    .lab-form button:disabled { opacity: 0.5; }
    .lab-check { font-size: 0.72rem; color: var(--text-secondary); display: flex; gap: 4px; align-items: center; }
    .lab-opt-result { margin-top: 10px; font-size: 0.72rem; color: var(--text-secondary); }
    .lab-opt-result code { font-size: 0.65rem; }
    .lab-error { color: var(--danger); }
    .lab-ok { color: var(--cell-bullish-text); }
    .lab-run { font-size: 0.68rem; color: var(--text-tertiary); padding: 4px 0; border-bottom: 1px dashed var(--border-subtle); }

    .ai-disclaimer { margin-top: 24px; font-size: 0.8rem; color: var(--text-secondary); line-height: 1.6; max-width: 900px; }
    .setup-summary { padding: 18px; background: var(--bg-secondary); border: 1px solid var(--border-color); border-radius: 10px; margin-bottom: 20px; }
    .setup-summary h3, .section-heading { font-size: 0.9rem; margin: 0 0 12px; }
    .setup-counts { display: flex; flex-wrap: wrap; gap: 20px; }
    .setup-counts div { display: flex; align-items: center; gap: 8px; }
    .setup-counts strong { font-size: 1.4rem; color: var(--accent-primary); }
    .setup-counts span, .setup-summary p, .snapshot-time { font-size: 0.8rem; color: var(--text-secondary); }
    .setup-summary p, .snapshot-time { margin: 10px 0; line-height: 1.5; }
    .decision-read { margin: 12px 0; padding: 14px; border-left: 3px solid var(--accent-primary); background: var(--bg-tertiary); border-radius: 6px; }
    .decision-read h3 { font-size: 0.96rem; margin: 0 0 8px; line-height: 1.4; }
    .decision-read p, .next-step p { font-size: 0.82rem; line-height: 1.6; margin: 6px 0; color: var(--text-secondary); }
    .signal-facts, .plan-levels { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin: 12px 0 0; }
    .signal-facts dt, .plan-levels dt { font-size: 0.72rem; color: var(--text-secondary); }
    .signal-facts dd, .plan-levels dd { margin: 4px 0 0; font-size: 0.8rem; font-weight: 700; overflow-wrap: anywhere; }
    .signal-facts dd { text-transform: capitalize; }
    .plan-levels { grid-template-columns: repeat(3, minmax(0, 1fr)); margin-bottom: 12px; }
    .next-step { margin: 16px 0; padding-bottom: 16px; border-bottom: 1px solid var(--border-color); }
    .next-step h4, .tq-factors h4 { font-size: 0.8rem; margin: 8px 0; }
    .next-step a { color: var(--accent-secondary); font-size: 0.82rem; display: inline-block; margin-top: 8px; }
    .plan-status { font-weight: 700; }
    .insight-alert { padding: 10px 12px; border-left: 3px solid var(--warning); background: var(--bg-tertiary); color: var(--text-primary); font-size: 0.8rem; line-height: 1.5; margin: 12px 0; }
    .metric-note { color: var(--text-secondary); font-size: 0.75rem; line-height: 1.5; margin: 8px 0; }
    .sel-reasons { width: 100%; }
    .sel-reasons p, .sel-reasons li, .tq-factors li, .rc-reasons li { font-size: 0.78rem; line-height: 1.6; color: var(--text-secondary); }
    .rc-meta, .profile-line { font-size: 0.75rem; line-height: 1.6; color: var(--text-secondary); }
    .rc-conf-val { font-size: 0.75rem; white-space: normal; }
    .sel-title, .sel-action, .tq-label, .tq-conf { font-size: 0.7rem; }
    .regime-card { min-width: 0; }
    .tq-row { flex-wrap: wrap; }
    @media (max-width: 480px) { .ai-page { padding: 12px; } .signal-facts { grid-template-columns: 1fr; } }
  `]
})
export class AiIntelligencePageComponent implements OnInit {
  store = inject(MarketDataStore);
  private analyzer = inject(MarketAnalyzerService);
  modelVersion = 'regime-rules-v1';

  challengers = signal<ChallengerDefinition[]>([]);

  // AI Lab state
  showLab = signal(false);
  newChallengerName = '';
  newChallengerOverrides = '';
  optSymbol = 'XAUUSD';
  optTrials = 12;
  optCreateChallenger = true;
  optRunning = signal(false);
  optResult = signal<any>(null);
  optRuns = signal<any[]>([]);

  readonly signalStateLabels: Record<string, string> = {
    ready: 'Signal ready for review',
    conditional: 'Waiting for confirmation',
    stand_aside: 'Signal says stand aside',
  };

  signalStates = computed(() => {
    const instruments = this.store.instruments();
    const groups = Object.entries(this.signalStateLabels).map(([key, label]) => ({
      key, label, count: instruments.filter(inst => inst.trade_signal.execution_state === key).length,
    }));
    const unknown = instruments.filter(inst => !Object.hasOwn(this.signalStateLabels, inst.trade_signal.execution_state)).length;
    return unknown ? [...groups, { key: 'unknown', label: 'Signal state unavailable', count: unknown }] : groups;
  });

  signalStateLabel(state: string): string {
    return this.signalStateLabels[state] ?? 'Signal state unavailable';
  }

  suitabilityLabel(action: string): string {
    return ({ TRADE: 'Strategy suitable — not an entry', CAUTION: 'Use caution', STAND_ASIDE: 'Avoid new entries' } as Record<string, string>)[action] ?? 'Suitability unavailable';
  }

  ngOnInit(): void {
    this.store.init();
    this.loadChallengers();
    this.analyzer.getOptimizerRuns().subscribe({
      next: r => this.optRuns.set(r.runs ?? []),
      error: () => this.optRuns.set([]),
    });
  }

  loadChallengers(): void {
    this.analyzer.getChallengers().subscribe({
      next: r => this.challengers.set(r.challengers ?? []),
      error: () => this.challengers.set([]),
    });
  }

  createChallenger(): void {
    let overrides: Record<string, unknown> = {};
    try {
      overrides = this.newChallengerOverrides.trim()
        ? JSON.parse(this.newChallengerOverrides) : {};
    } catch {
      alert('Overrides must be valid JSON, e.g. {"conviction_threshold":60}');
      return;
    }
    this.analyzer.createChallenger({ name: this.newChallengerName, overrides }).subscribe({
      next: () => {
        this.newChallengerName = '';
        this.newChallengerOverrides = '';
        this.loadChallengers();
      },
      error: () => alert('Failed to create challenger'),
    });
  }

  setChallengerStatus(id: string, status: string): void {
    this.analyzer.setChallengerStatus(id, status).subscribe({ next: () => this.loadChallengers() });
  }

  runOptimization(): void {
    this.optRunning.set(true);
    this.optResult.set(null);
    this.analyzer.runOptimization({
      symbol: this.optSymbol,
      n_trials: this.optTrials,
      create_challenger: this.optCreateChallenger,
    }).subscribe({
      next: r => {
        this.optResult.set(r);
        this.optRunning.set(false);
        this.analyzer.getOptimizerRuns().subscribe({
          next: rr => this.optRuns.set(rr.runs ?? []),
          error: () => {},
        });
        this.loadChallengers();
      },
      error: () => { this.optRunning.set(false); this.optResult.set({ error: ' optimisation request failed' }); },
    });
  }

  regimeGroups = computed<RegimeGroup[]>(() => {
    const groups: Record<string, { key: string; label: string; icon: string; count: number; symbols: string[] }> = {
      TRENDING_BULL: { key: 'TRENDING_BULL', label: 'Bull Trend', icon: '📈', count: 0, symbols: [] },
      TRENDING_BEAR: { key: 'TRENDING_BEAR', label: 'Bear Trend', icon: '📉', count: 0, symbols: [] },
      RANGING:      { key: 'RANGING',      label: 'Ranging',    icon: '↔️', count: 0, symbols: [] },
      ELEVATED_VOL: { key: 'ELEVATED_VOL', label: 'High Vol',   icon: '🌊', count: 0, symbols: [] },
      ABNORMAL:     { key: 'ABNORMAL',     label: 'Abnormal',   icon: '⚠️', count: 0, symbols: [] },
      UNKNOWN:      { key: 'UNKNOWN',      label: 'Unknown',    icon: '❔', count: 0, symbols: [] },
    };
    for (const inst of this.store.instruments()) {
      const key = inst.market_regime?.regime ?? 'UNKNOWN';
      const g = groups[key] ?? groups['UNKNOWN'];
      g.count++;
      g.symbols.push(inst.symbol);
    }
    return Object.values(groups)
      .filter(g => g.count > 0)
      .map(g => ({ ...g, symbols: g.symbols.join(', ') }));
  });

  regimeKey(regime: string): string {
    return regime ?? 'UNKNOWN';
  }
}
