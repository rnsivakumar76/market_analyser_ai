import { Component, inject, computed, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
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
  imports: [CommonModule, FormsModule],
  template: `
  <div class="ai-page">
    <div class="ai-header">
      <div>
        <h2>AI Market Intelligence</h2>
        <p class="ai-sub">Regime classification &middot; model <code>{{ modelVersion }}</code> &middot; advisory only</p>
      </div>
      <button class="ai-refresh" (click)="store.refreshAnalysis()" [disabled]="store.loading()">
        {{ store.loading() ? 'Analyzing…' : 'Refresh' }}
      </button>
    </div>

    @if (store.instruments().length === 0) {
      <div class="ai-empty">
        @if (store.loading()) { Running analysis… } @else { No analysis data yet — visit the Dashboard first. }
      </div>
    } @else {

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
          @if (inst.market_regime; as reg) {
          <div class="regime-card" [class]="'rc-' + regimeKey(reg.regime)">
            <div class="rc-card-top">
              <span class="rc-symbol">{{ inst.symbol }}</span>
              <span class="rc-badge">{{ reg.label }}</span>
            </div>
            <div class="rc-confidence">
              <div class="rc-conf-bar"><div class="rc-conf-fill" [style.width.%]="reg.confidence * 100"></div></div>
              <span class="rc-conf-val">{{ (reg.confidence * 100) | number:'1.0-0' }}% confidence</span>
            </div>
            <div class="rc-price">{{ inst.name }} &middot; {{ inst.current_price | number:'1.2-2' }}</div>
            <ul class="rc-reasons">
              @for (r of reg.reasons; track r) {
                <li>{{ r }}</li>
              }
            </ul>
            <div class="rc-meta">
              <span>ADX {{ inst.daily_strength.adx | number:'1.1-1' }}</span>
              <span>ATR regime: {{ inst.volatility_risk.atr_regime }}</span>
              <span>Signal: {{ inst.trade_signal.recommendation }}</span>
            </div>

            @if (inst.strategy_selection; as sel) {
            <div class="sel-block">
              <span class="sel-title">Strategy pick</span>
              <span class="sel-mode">{{ sel.recommended_mode.replace('_', ' ') }}</span>
              <span class="sel-action" [class]="'sel-' + sel.action.toLowerCase()">{{ sel.action }}</span>
              <span class="sel-conf">{{ (sel.confidence * 100) | number:'1.0-0' }}%</span>
              <details class="sel-reasons">
                <summary>Why</summary>
                <ul>@for (r of sel.reasons; track r) { <li>{{ r }}</li> }</ul>
              </details>
            </div>
            }

            @if (inst.instrument_profile; as prof) {
            <div class="profile-line">
              <span class="pl-tag">PROFILE</span>
              <span>{{ prof.sample_count }} samples</span>
              @if (prof.preferred_regime) {
                <span>fav: {{ prof.preferred_regime.replace('_', ' ') }}</span>
              }
              @if (prof.avg_quality_score != null) {
                <span>avgQ: {{ prof.avg_quality_score }}</span>
              }
              @if (prof.trade_worthy_rate != null) {
                <span>worthy: {{ (prof.trade_worthy_rate * 100) | number:'1.0-0' }}%</span>
              }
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
                <span class="tq-label">Trade Quality</span>
                <span class="tq-score" [class]="'tq-' + tq.confidence.toLowerCase()">{{ tq.quality_score }}</span>
                <span class="tq-conf">{{ tq.confidence }}</span>
              </div>
              <div class="rc-conf-bar"><div class="rc-conf-fill" [style.width.%]="tq.quality_score"></div></div>
              @if (tq.win_probability != null) {
              <div class="tq-stats">
                <span>Win prob: <strong>{{ (tq.win_probability * 100) | number:'1.0-0' }}%</strong></span>
                <span>Exp: <strong [class.positive]="(tq.expected_r ?? 0) > 0" [class.negative]="(tq.expected_r ?? 0) <= 0">{{ tq.expected_r != null ? (tq.expected_r > 0 ? '+' : '') + tq.expected_r + 'R' : '—' }}</strong></span>
              </div>
              }
              <details class="tq-factors">
                <summary>Why this score</summary>
                <ul>
                  @for (f of tq.factors; track f) { <li>{{ f }}</li> }
                </ul>
              </details>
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
        }
      </div>

      <p class="ai-disclaimer">
        Regimes are produced by the deterministic rule-based baseline ({{ modelVersion }}).
        They are advisory inputs to analysis and strategy selection — they do not place,
        size, or block orders. ABNORMAL / ELEVATED_VOL regimes flag conditions where
        new entries should be treated with caution.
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

    .regime-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 14px; }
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

    .ai-disclaimer { margin-top: 24px; font-size: 0.72rem; color: var(--text-tertiary); line-height: 1.6; max-width: 800px; }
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

  ngOnInit(): void {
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
