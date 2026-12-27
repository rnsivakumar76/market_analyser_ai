import { Component, output, inject, signal, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MarketAnalyzerService, StrategySettings } from '../../services/market-analyzer.service';
import { apiErrorMessage } from '../../services/api-error';

@Component({
  selector: 'app-strategy-settings',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <div class="page-wrap">
      <section class="modal-content" aria-labelledby="strategy-heading">
        <header class="modal-header">
          <div>
            <h2 id="strategy-heading">Strategy settings</h2>
            <p>Configure signal selectivity, analysis sizing and ATR-based risk parameters.</p>
          </div>
          <span class="scope-label">Shared configuration</span>
        </header>

        <div class="modal-body">
          <fieldset class="settings-group" aria-label="Strategy parameters" [disabled]="!loaded() || saving()">
            <section class="risk-section portfolio" aria-labelledby="portfolio-heading">
              <h3 id="portfolio-heading">Portfolio & allocation</h3>
              <div class="setting-item">
                <label for="strategy-portfolio">Analysis portfolio value ($)</label>
                <input id="strategy-portfolio" type="number" [(ngModel)]="settings().portfolio_value" class="wide-input">
                <p class="help-text">Used for analysis sizing. Execution reads the verified broker balance.</p>
              </div>
              <div class="setting-item">
                <label for="strategy-risk">Max risk per trade (%)</label>
                <div class="input-row">
                  <input id="strategy-risk" type="number" step="0.1" min="0.1" max="5" [(ngModel)]="settings().risk_per_trade_percent">
                  <span class="unit">%</span>
                </div>
                <p class="help-text">Broker execution limits remain enforced independently.</p>
              </div>
            </section>

            <section class="risk-section" aria-labelledby="signals-heading">
              <h3 id="signals-heading">Signal selection</h3>
              <div class="setting-item">
                <label for="strategy-conviction">Conviction Threshold (0–100)</label>
                <div class="input-row">
                  <input id="strategy-conviction" type="range" min="20" max="95" [(ngModel)]="settings().conviction_threshold" class="slider">
                  <output for="strategy-conviction" class="value-tag">{{ settings().conviction_threshold }}</output>
                </div>
                <p class="help-text">Base score required. Trend strength and the profile adjust the effective threshold.</p>
              </div>
              <div class="setting-item">
                <label for="strategy-adx">ADX strength filter</label>
                <div class="input-row">
                  <input id="strategy-adx" type="range" min="10" max="40" [(ngModel)]="settings().adx_threshold" class="slider">
                  <output for="strategy-adx" class="value-tag">{{ settings().adx_threshold }}</output>
                </div>
                <p class="help-text">Minimum trend strength; weaker markets are filtered out.</p>
              </div>
              <div class="setting-item">
                <label for="strategy-profile">Aggressiveness Profile</label>
                <select id="strategy-profile" [(ngModel)]="settings().aggressiveness_mode" class="mode-select">
                  <option value="conservative">Conservative (Capital Preservation)</option>
                  <option value="balanced">Balanced (Swing Default)</option>
                  <option value="aggressive">Aggressive (Opportunity Capture)</option>
                </select>
                <p class="help-text">More aggressive profiles qualify earlier; all entry and risk checks still apply.</p>
              </div>
            </section>

            <section class="risk-section" aria-labelledby="atr-heading">
              <h3 id="atr-heading">ATR risk parameters</h3>
              <div class="setting-item">
                <label for="strategy-tp">Take profit (TP)</label>
                <div class="input-row">
                  <input id="strategy-tp" type="number" step="0.5" min="1" max="10" [(ngModel)]="settings().atr_multiplier_tp">
                  <span class="unit">× ATR</span>
                </div>
              </div>
              <div class="setting-item">
                <label for="strategy-sl">Stop loss (SL)</label>
                <div class="input-row">
                  <input id="strategy-sl" type="number" step="0.1" min="0.5" max="5" [(ngModel)]="settings().atr_multiplier_sl">
                  <span class="unit">× ATR</span>
                </div>
              </div>
              <p class="help-text">Inputs to the canonical trade plan, not an instruction to modify existing broker protection.</p>
            </section>
          </fieldset>
          <p class="section-desc">Shared by analysis and newly saved demo/live automation plans. Existing automation plans retain their saved rules and require separate review and authorization.</p>
        </div>

        <footer class="modal-footer">
          <div class="save-feedback" aria-live="polite">
            @if (error()) { <p class="error-text" role="alert">{{ error() }}</p> }
            @else if (!loaded()) { <p>Loading saved Strategy settings…</p> }
            @else if (saving()) { <p>Saving Strategy settings…</p> }
            @else if (saved()) { <p class="success-text" role="status">Strategy settings saved. Fresh analysis requested; check the dashboard for completion.</p> }
            @else { <p>Changes take effect after you apply them.</p> }
          </div>
          <button class="save-btn" (click)="save()" [disabled]="!loaded() || saving()">{{ saving() ? 'Saving…' : 'Apply & Recalculate' }}</button>
        </footer>
      </section>
    </div>
  `,
  styles: [`
    :host { display: block; min-width: 0; color: var(--text-primary); }
    .page-wrap { padding: 0; }
    .modal-content { width: 100%; min-width: 0; box-sizing: border-box; }
    .modal-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 20px; border-bottom: 1px solid var(--border-color); }
    h2 { margin: 0; color: var(--text-primary); font-size: 1.125rem; font-weight: 650; }
    .modal-header p { margin: 6px 0 0; color: var(--text-secondary); font-size: 0.875rem; line-height: 1.6; }
    .scope-label { flex-shrink: 0; padding: 5px 10px; border: 1px solid var(--border-color); border-radius: 6px; color: var(--text-secondary); font-size: 0.75rem; }
    .modal-body { padding: 24px 0 0; }
    .settings-group { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); align-items: stretch; gap: 20px; border: 0; margin: 0; padding: 0; min-width: 0; }
    .risk-section { display: flex; flex-direction: column; gap: 20px; min-width: 0; padding: 20px; border: 1px solid var(--border-color); border-radius: 10px; background: var(--bg-secondary); }
    h3 { margin: 0; color: var(--text-primary); font-size: 0.9375rem; font-weight: 650; }
    .setting-item { min-width: 0; }
    label { display: block; margin-bottom: 8px; color: var(--text-primary); font-size: 0.8125rem; font-weight: 600; }
    .input-row { display: flex; align-items: center; gap: 12px; min-width: 0; }
    input[type="number"], select { box-sizing: border-box; width: 100%; min-width: 0; min-height: 40px; padding: 9px 12px; border: 1px solid var(--border-color); border-radius: 6px; background: var(--card-bg); color: var(--text-primary); font: inherit; font-size: 0.875rem; }
    input:focus-visible, select:focus-visible, button:focus-visible { outline: 2px solid var(--accent-secondary); outline-offset: 3px; }
    .slider { flex: 1; width: 100%; min-width: 0; accent-color: var(--accent-secondary); }
    .value-tag { min-width: 36px; padding: 5px 8px; box-sizing: border-box; border: 1px solid var(--border-color); border-radius: 6px; background: var(--card-bg); color: var(--accent-secondary); text-align: center; font-size: 0.875rem; font-weight: 700; font-variant-numeric: tabular-nums; }
    .unit { flex-shrink: 0; color: var(--text-secondary); font-size: 0.8125rem; }
    .help-text { margin: 8px 0 0; color: var(--text-secondary); font-size: 0.75rem; line-height: 1.6; }
    .section-desc { margin: 20px 0; color: var(--text-secondary); font-size: 0.8125rem; line-height: 1.7; }
    .modal-footer { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 16px; padding-top: 20px; border-top: 1px solid var(--border-color); }
    .save-feedback { flex: 1; min-width: 200px; }
    .save-feedback p { margin: 0; color: var(--text-secondary); font-size: 0.8125rem; line-height: 1.6; }
    .save-feedback .error-text { color: var(--danger); }
    .save-feedback .success-text { color: var(--success); }
    .save-btn { min-height: 40px; padding: 10px 18px; border: 0; border-radius: 6px; background: var(--accent-secondary); color: var(--card-bg); font: inherit; font-size: 0.8125rem; font-weight: 650; cursor: pointer; }
    button:disabled { opacity: 0.55; cursor: not-allowed; }
    @media (max-width: 1000px) { .settings-group { grid-template-columns: minmax(0, 1fr); } }
    @media (max-width: 600px) {
      .modal-header { flex-direction: column; }
      .risk-section { padding: 16px; }
      .save-feedback { min-width: 0; flex-basis: 100%; }
      .save-btn { width: 100%; }
    }
  `]
})
export class StrategySettingsComponent implements OnInit {
  private analyzerService = inject(MarketAnalyzerService);

  close = output();
  updated = output();

  settings = signal<StrategySettings>({
    conviction_threshold: 70,
    adx_threshold: 25,
    atr_multiplier_tp: 3.0,
    atr_multiplier_sl: 1.5,
    portfolio_value: 10000.0,
    risk_per_trade_percent: 1.0,
    aggressiveness_mode: 'balanced'
  });

  saving = signal(false);
  loaded = signal(false);
  saved = signal(false);
  error = signal('');

  ngOnInit() {
    this.analyzerService.getSettings().subscribe({
      next: (data) => {
        this.settings.set({ ...data, aggressiveness_mode: data.aggressiveness_mode ?? 'balanced' });
        this.loaded.set(true);
      },
      error: (err) => this.error.set(apiErrorMessage(err, 'Cannot load saved Strategy settings. Reload before editing.'))
    });
  }

  save() {
    if (!this.loaded() || this.saving()) return;
    this.saving.set(true);
    this.saved.set(false);
    this.error.set('');
    this.analyzerService.updateSettings({ ...this.settings() }).subscribe({
      next: () => {
        this.saving.set(false);
        this.saved.set(true);
        this.updated.emit();
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(apiErrorMessage(err, 'Cannot save Strategy settings. No recalculation was requested.'));
      }
    });
  }
}
