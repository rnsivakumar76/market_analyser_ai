import { Component, signal, inject, Output, EventEmitter } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MarketAnalyzerService } from '../../services/market-analyzer.service';

@Component({
    selector: 'app-settings',
    standalone: true,
    imports: [CommonModule, FormsModule],
    template: `
    <div class="page-wrap">
      <section class="settings-modal" aria-labelledby="symbols-heading">
        <header class="settings-header">
          <div>
            <h2 id="symbols-heading">Manage Symbols</h2>
            <p>Choose the instruments included in your analysis watchlist.</p>
          </div>
          @if (!isLoading()) { <span class="symbol-count">{{ instruments().length }} symbols</span> }
        </header>

        <section class="add-symbol-section" aria-labelledby="add-symbol-heading">
          <h3 id="add-symbol-heading">Add New Symbol</h3>
          <div class="input-group">
            <div class="symbol-field">
              <label for="settings-symbol">Ticker</label>
              <input id="settings-symbol" type="text" [(ngModel)]="newSymbol" placeholder="e.g. TSLA" [disabled]="isAdding()" (keyup.enter)="addInstrument()">
            </div>
            <div class="symbol-field">
              <label for="settings-symbol-name">Display name</label>
              <input id="settings-symbol-name" type="text" [(ngModel)]="newName" placeholder="e.g. Tesla Inc" [disabled]="isAdding()" (keyup.enter)="addInstrument()">
            </div>
            <button class="add-btn" (click)="addInstrument()" [disabled]="!newSymbol || !newName || isAdding()">{{ isAdding() ? 'Adding…' : 'Add symbol' }}</button>
          </div>
          @if (addError()) { <p class="error-text" role="alert">{{ addError() }}</p> }
        </section>

        <section class="instruments-list-section" aria-labelledby="current-symbols-heading">
          <h3 id="current-symbols-heading">Current Symbols</h3>
          @if (isLoading()) {
            <div class="loader" role="status">Loading symbols…</div>
          } @else {
            <div class="instruments-list">
              @for (inst of instruments(); track inst.symbol) {
                <div class="instrument-item">
                  <div class="inst-info">
                    <span class="inst-symbol">{{ inst.symbol }}</span>
                    <span class="inst-name">{{ inst.name }}</span>
                  </div>
                  <button class="delete-btn" (click)="deleteInstrument(inst.symbol)" [disabled]="isDeleting() === inst.symbol" [attr.aria-label]="'Remove ' + inst.symbol">{{ isDeleting() === inst.symbol ? '…' : '×' }}</button>
                </div>
              } @empty {
                <p class="empty-state">No symbols yet. Add an instrument to start your watchlist.</p>
              }
            </div>
          }
        </section>
      </section>
    </div>
  `,
    styles: [`
    :host { display: block; min-width: 0; color: var(--text-primary); }
    .page-wrap { padding: 0; }
    .settings-modal { width: 100%; min-width: 0; box-sizing: border-box; }
    .settings-header { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 24px; padding-bottom: 20px; border-bottom: 1px solid var(--border-color); }
    h2 { margin: 0; color: var(--text-primary); font-size: 1.125rem; font-weight: 650; }
    .settings-header p { margin: 6px 0 0; color: var(--text-secondary); font-size: 0.875rem; line-height: 1.6; }
    .symbol-count { flex-shrink: 0; padding: 5px 10px; border: 1px solid var(--border-color); border-radius: 6px; color: var(--text-secondary); font-size: 0.75rem; }
    h3 { margin: 0 0 16px; color: var(--text-primary); font-size: 0.9375rem; font-weight: 650; }
    .input-group { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.5fr) auto; align-items: end; gap: 12px; margin-bottom: 24px; }
    .symbol-field { min-width: 0; }
    label { display: block; margin-bottom: 8px; color: var(--text-primary); font-size: 0.8125rem; font-weight: 600; }
    input { box-sizing: border-box; width: 100%; min-width: 0; min-height: 40px; padding: 9px 12px; border: 1px solid var(--border-color); border-radius: 6px; background: var(--bg-secondary); color: var(--text-primary); font: inherit; font-size: 0.875rem; }
    input:focus-visible, button:focus-visible { outline: 2px solid var(--accent-secondary); outline-offset: 3px; }
    .add-btn { min-height: 40px; padding: 10px 18px; border: 0; border-radius: 6px; background: var(--accent-secondary); color: var(--card-bg); font: inherit; font-size: 0.8125rem; font-weight: 650; cursor: pointer; }
    button:disabled { opacity: 0.55; cursor: not-allowed; }
    .error-text { margin: 0 0 20px; color: var(--danger); font-size: 0.8125rem; }
    .instruments-list { height: auto; border: 1px solid var(--border-color); border-radius: 8px; background: var(--bg-secondary); }
    .instrument-item { display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 14px 16px; border-bottom: 1px solid var(--border-color); }
    .instrument-item:last-child { border-bottom: none; }
    .inst-info { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
    .inst-symbol { color: var(--text-primary); font-size: 0.875rem; font-weight: 650; }
    .inst-name { color: var(--text-secondary); font-size: 0.8125rem; overflow-wrap: anywhere; }
    .delete-btn { display: flex; align-items: center; justify-content: center; flex-shrink: 0; width: 32px; height: 32px; border: 1px solid var(--border-color); border-radius: 6px; background: var(--card-bg); color: var(--danger); font-size: 1.2rem; cursor: pointer; }
    .delete-btn:hover { border-color: var(--danger); }
    .loader, .empty-state { margin: 0; padding: 24px; color: var(--text-secondary); font-size: 0.875rem; text-align: center; }
    @media (max-width: 600px) {
      .settings-header { flex-direction: column; }
      .input-group { grid-template-columns: minmax(0, 1fr); }
      .add-btn { width: 100%; }
    }
  `]
})
export class SettingsComponent {
    private analyzerService = inject(MarketAnalyzerService);

    @Output() close = new EventEmitter<void>();
    @Output() updated = new EventEmitter<void>();

    instruments = signal<{ symbol: string; name: string }[]>([]);
    isLoading = signal(true);
    isAdding = signal(false);
    isDeleting = signal<string | null>(null);
    addError = signal<string | null>(null);

    newSymbol = '';
    newName = '';

    constructor() {
        this.loadInstruments();
    }

    loadInstruments() {
        this.isLoading.set(true);
        this.analyzerService.getInstruments().subscribe({
            next: (data) => {
                this.instruments.set(data.instruments);
                this.isLoading.set(false);
            },
            error: () => this.isLoading.set(false)
        });
    }

    addInstrument() {
        if (!this.newSymbol || !this.newName) return;

        this.isAdding.set(true);
        this.addError.set(null);

        this.analyzerService.addInstrument(this.newSymbol, this.newName).subscribe({
            next: (response) => {
                this.instruments.set(response.instruments);
                this.newSymbol = '';
                this.newName = '';
                this.isAdding.set(false);
                this.updated.emit();
            },
            error: (err) => {
                this.addError.set(err.error?.detail || 'Failed to add symbol. Invalid ticker?');
                this.isAdding.set(false);
            }
        });
    }

    deleteInstrument(symbol: string) {
        if (confirm(`Are you sure you want to remove ${symbol}?`)) {
            this.isDeleting.set(symbol);
            this.analyzerService.deleteInstrument(symbol).subscribe({
                next: (response) => {
                    this.instruments.set(response.instruments);
                    this.isDeleting.set(null);
                    this.updated.emit();
                },
                error: () => this.isDeleting.set(null)
            });
        }
    }
}
