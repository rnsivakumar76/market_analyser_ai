import { Component, Input, Output, EventEmitter, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MarketAnalyzerService } from '../../services/market-analyzer.service';

@Component({
  selector: 'app-trading-policies',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <div class="policies-container">
      <div class="policies-header">
        <h2>📋 Trading Policies</h2>
        <button class="add-policy-btn" (click)="showAddForm = !showAddForm">
          {{ showAddForm ? '✕' : '+ Add Policy' }}
        </button>
      </div>

      @if (showAddForm) {
        <div class="policy-form">
          <h3>{{ editingPolicy ? 'Edit Policy' : 'New Trading Policy' }}</h3>
          <form (submit)="submitPolicy($event)">
            <div class="form-row">
              <div class="form-group">
                <label>Symbol</label>
                <input type="text" [(ngModel)]="newPolicy.symbol" name="symbol" placeholder="WTI" required>
              </div>
              <div class="form-group">
                <label>Name</label>
                <input type="text" [(ngModel)]="newPolicy.name" name="name" placeholder="Crude Oil" required>
              </div>
            </div>
            <div class="form-row">
              <div class="form-group">
                <label>Allowed Direction</label>
                <select [(ngModel)]="newPolicy.allowed_direction" name="direction">
                  <option value="long">Long Only</option>
                  <option value="short">Short Only</option>
                  <option value="both">Both</option>
                  <option value="off">Off (Disabled)</option>
                </select>
              </div>
              <div class="form-group">
                <label>Entry Strategy</label>
                <select [(ngModel)]="newPolicy.entry_strategy" name="strategy">
                  <option value="pullback_uptrend">Pullback in Uptrend</option>
                  <option value="support_rebound">Support Rebound</option>
                  <option value="rally_resistance">Rally into Resistance</option>
                  <option value="breakout">Breakout</option>
                  <option value="mean_reversion">Mean Reversion</option>
                </select>
              </div>
            </div>
            <div class="form-row">
              <div class="form-group">
                <label>Max RSI (Long)</label>
                <input type="number" [(ngModel)]="newPolicy.max_rsi_entry" name="max_rsi" step="1" value="70">
              </div>
              <div class="form-group">
                <label>Min RSI (Short)</label>
                <input type="number" [(ngModel)]="newPolicy.min_rsi_entry" name="min_rsi" step="1" value="30">
              </div>
            </div>
            <div class="form-row">
              <div class="form-group">
                <label>Max Risk %</label>
                <input type="number" [(ngModel)]="newPolicy.max_risk_per_trade_percent" name="risk" step="0.1" value="0.5">
              </div>
              <div class="form-group checkbox-group">
                <label>
                  <input type="checkbox" [(ngModel)]="newPolicy.require_atr_filter" name="atr_filter">
                  Require ATR Filter
                </label>
                <label>
                  <input type="checkbox" [(ngModel)]="newPolicy.require_adx_filter" name="adx_filter">
                  Require ADX Filter
                </label>
              </div>
            </div>
            <div class="form-group full">
              <label>Notes</label>
              <input type="text" [(ngModel)]="newPolicy.notes" name="notes" placeholder="Strategy notes...">
            </div>
            <div class="form-actions">
              <button type="button" class="cancel-btn" (click)="cancelForm()">Cancel</button>
              <button type="submit" class="submit-btn" [disabled]="saving">
                {{ saving ? 'Saving...' : 'Save Policy' }}
              </button>
            </div>
          </form>
        </div>
      }

      @if (loading) {
        <div class="loading-state">Loading policies...</div>
      } @else if (policies.length === 0) {
        <div class="empty-state">
          <span class="empty-icon">📋</span>
          <p>No trading policies configured. Add a policy to start scanning.</p>
        </div>
      } @else {
        <div class="policies-list">
          @for (policy of policies; track policy.symbol) {
            <div class="policy-card" [class.disabled]="!policy.enabled">
              <div class="policy-header">
                <div class="policy-title">
                  <span class="policy-symbol">{{ policy.symbol }}</span>
                  <span class="policy-name">{{ policy.name }}</span>
                </div>
                <div class="policy-actions">
                  <button class="action-btn" (click)="editPolicy(policy)" title="Edit">✏️</button>
                  <button class="action-btn delete" (click)="deletePolicy(policy.symbol)" title="Delete">🗑️</button>
                </div>
              </div>
              <div class="policy-details">
                <div class="policy-detail">
                  <span class="detail-label">Direction:</span>
                  <span [class]="'detail-value direction-' + policy.allowed_direction">{{ policy.allowed_direction.toUpperCase() }}</span>
                </div>
                <div class="policy-detail">
                  <span class="detail-label">Strategy:</span>
                  <span class="detail-value">{{ formatStrategy(policy.entry_strategy) }}</span>
                </div>
                <div class="policy-detail">
                  <span class="detail-label">Risk:</span>
                  <span class="detail-value">{{ policy.max_risk_per_trade_percent }}%</span>
                </div>
                <div class="policy-detail">
                  <span class="detail-label">Filters:</span>
                  <span class="detail-value">
                    {{ policy.require_atr_filter ? 'ATR ' : '' }}{{ policy.require_adx_filter ? 'ADX' : '' }}
                  </span>
                </div>
              </div>
              @if (policy.notes) {
                <div class="policy-notes">{{ policy.notes }}</div>
              }
            </div>
          }
        </div>
      }
    </div>
  `,
  styles: [`
    .policies-container {
      padding: 20px;
    }

    .policies-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 20px;
    }

    .policies-header h2 {
      margin: 0;
      font-size: 1.2rem;
      color: var(--text-primary);
    }

    .add-policy-btn {
      background: var(--accent-primary);
      color: var(--bg-primary);
      border: none;
      padding: 8px 16px;
      border-radius: 6px;
      font-weight: 600;
      cursor: pointer;
      transition: background 0.2s;

      &:hover { background: #b4befe; }
    }

    .policy-form {
      background: rgba(17, 17, 27, 0.4);
      border: 1px solid var(--border-color);
      border-radius: 12px;
      padding: 20px;
      margin-bottom: 20px;
    }

    .policy-form h3 {
      margin: 0 0 16px 0;
      font-size: 1rem;
      color: var(--text-primary);
    }

    .form-row {
      display: flex;
      gap: 12px;
      margin-bottom: 12px;
    }

    .form-group {
      flex: 1;
      display: flex;
      flex-direction: column;
      gap: 4px;

      &.full { flex: 2; }
      &.checkbox-group { flex-direction: row; gap: 16px; }
    }

    .form-group label {
      font-size: 0.7rem;
      font-weight: 700;
      color: var(--text-tertiary);
      text-transform: uppercase;
    }

    .form-group input,
    .form-group select {
      background: var(--bg-primary);
      border: 1px solid var(--border-color);
      color: var(--text-primary);
      padding: 8px 10px;
      border-radius: 6px;
      font-size: 0.85rem;

      &:focus { outline: none; border-color: var(--accent-primary); }
    }

    .form-actions {
      display: flex;
      justify-content: flex-end;
      gap: 8px;
      margin-top: 16px;
    }

    .cancel-btn {
      background: transparent;
      border: 1px solid var(--border-color);
      color: var(--text-tertiary);
      padding: 8px 16px;
      border-radius: 6px;
      cursor: pointer;

      &:hover { border-color: var(--accent-primary); color: var(--text-primary); }
    }

    .submit-btn {
      background: var(--accent-primary);
      color: var(--bg-primary);
      border: none;
      padding: 8px 16px;
      border-radius: 6px;
      font-weight: 600;
      cursor: pointer;

      &:hover:not(:disabled) { background: #b4befe; }
      &:disabled { opacity: 0.5; cursor: not-allowed; }
    }

    .loading-state,
    .empty-state {
      text-align: center;
      padding: 40px 20px;
      color: var(--text-tertiary);
    }

    .empty-icon {
      font-size: 3rem;
      margin-bottom: 12px;
      display: block;
    }

    .policies-list {
      display: flex;
      flex-direction: column;
      gap: 12px;
    }

    .policy-card {
      background: rgba(17, 17, 27, 0.4);
      border: 1px solid var(--border-color);
      border-radius: 12px;
      padding: 16px;

      &.disabled {
        opacity: 0.5;
        border-style: dashed;
      }
    }

    .policy-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 12px;
    }

    .policy-title {
      display: flex;
      align-items: center;
      gap: 8px;
    }

    .policy-symbol {
      font-size: 1.1rem;
      font-weight: 800;
      color: var(--accent-primary);
    }

    .policy-name {
      font-size: 0.9rem;
      color: var(--text-secondary);
    }

    .policy-actions {
      display: flex;
      gap: 8px;
    }

    .action-btn {
      background: none;
      border: none;
      cursor: pointer;
      font-size: 0.9rem;
      padding: 4px 8px;
      border-radius: 4px;
      transition: background 0.2s;

      &:hover { background: rgba(137, 180, 250, 0.1); }
      &.delete:hover { background: rgba(243, 139, 168, 0.1); }
    }

    .policy-details {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 8px;
    }

    .policy-detail {
      display: flex;
      gap: 6px;
      font-size: 0.8rem;
    }

    .detail-label {
      color: var(--text-tertiary);
      font-weight: 600;
    }

    .detail-value {
      color: var(--text-primary);
      font-weight: 600;

      &.direction-long { color: var(--success); }
      &.direction-short { color: var(--danger); }
      &.direction-both { color: var(--accent-primary); }
      &.direction-off { color: var(--text-tertiary); }
    }

    .policy-notes {
      margin-top: 12px;
      padding-top: 12px;
      border-top: 1px dashed var(--border-color);
      font-size: 0.75rem;
      color: var(--text-secondary);
      font-style: italic;
    }

    @media (max-width: 600px) {
      .form-row { flex-direction: column; }
      .policy-details { grid-template-columns: 1fr; }
    }
  `]
})
export class TradingPoliciesComponent implements OnInit {
  @Input() show: boolean = false;
  @Output() close = new EventEmitter<void>();

  private service = inject(MarketAnalyzerService);

  policies: any[] = [];
  loading = false;
  saving = false;
  showAddForm = false;
  editingPolicy: any = null;

  newPolicy: any = {
    symbol: '',
    name: '',
    allowed_direction: 'long',
    entry_strategy: 'pullback_uptrend',
    max_rsi_entry: 70,
    min_rsi_entry: 30,
    max_risk_per_trade_percent: 0.5,
    require_atr_filter: true,
    require_adx_filter: true,
    enabled: true,
    notes: ''
  };

  ngOnInit() {
    if (this.show) {
      this.loadPolicies();
    }
  }

  ngOnChanges() {
    if (this.show) {
      this.loadPolicies();
    }
  }

  loadPolicies() {
    this.loading = true;
    this.service.getTradingPolicies().subscribe({
      next: (data) => {
        this.policies = data.policies || [];
        this.loading = false;
      },
      error: (err) => {
        console.error('Failed to load policies:', err);
        this.loading = false;
      }
    });
  }

  submitPolicy(event: Event) {
    event.preventDefault();
    this.saving = true;

    this.service.saveTradingPolicy(this.newPolicy).subscribe({
      next: (res) => {
        this.loadPolicies();
        this.cancelForm();
        this.saving = false;
      },
      error: (err) => {
        console.error('Failed to save policy:', err);
        this.saving = false;
      }
    });
  }

  editPolicy(policy: any) {
    this.editingPolicy = policy;
    this.newPolicy = { ...policy };
    this.showAddForm = true;
  }

  deletePolicy(symbol: string) {
    if (confirm(`Delete policy for ${symbol}?`)) {
      this.service.deleteTradingPolicy(symbol).subscribe({
        next: () => {
          this.loadPolicies();
        },
        error: (err) => {
          console.error('Failed to delete policy:', err);
        }
      });
    }
  }

  cancelForm() {
    this.showAddForm = false;
    this.editingPolicy = null;
    this.newPolicy = {
      symbol: '',
      name: '',
      allowed_direction: 'long',
      entry_strategy: 'pullback_uptrend',
      max_rsi_entry: 70,
      min_rsi_entry: 30,
      max_risk_per_trade_percent: 0.5,
      require_atr_filter: true,
      require_adx_filter: true,
      enabled: true,
      notes: ''
    };
  }

  formatStrategy(strategy: string): string {
    const map: Record<string, string> = {
      'pullback_uptrend': 'Pullback in Uptrend',
      'support_rebound': 'Support Rebound',
      'rally_resistance': 'Rally into Resistance',
      'breakout': 'Breakout',
      'mean_reversion': 'Mean Reversion'
    };
    return map[strategy] || strategy;
  }
}
