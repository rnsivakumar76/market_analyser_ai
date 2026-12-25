import { Component, Input, Output, EventEmitter, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MarketAnalyzerService } from '../../services/market-analyzer.service';

@Component({
  selector: 'app-signal-scanner',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <div class="scanner-container">
      <div class="scanner-header">
        <h2>🔍 Signal Scanner</h2>
        <div class="scan-options">
          <label class="option-label">
            <input type="checkbox" [(ngModel)]="useAi" name="useAi">
            AI Explanation
          </label>
          <label class="option-label">
            <input type="checkbox" [(ngModel)]="sendTelegram" name="sendTelegram">
            Telegram Alert
          </label>
        </div>
        <button class="scan-btn" (click)="runScan()" [disabled]="scanning">
          {{ scanning ? 'Scanning...' : 'Run Scan' }}
        </button>
      </div>

      @if (scanning) {
        <div class="loading-state">
          <div class="spinner"></div>
          <p>Scanning instruments against trading policies...</p>
        </div>
      } @else if (results.length === 0 && !hasScanned) {
        <div class="empty-state">
          <span class="empty-icon">🔍</span>
          <p>Click "Run Scan" to evaluate instruments against your trading policies.</p>
        </div>
      } @else if (results.length === 0 && hasScanned) {
        <div class="empty-state">
          <span class="empty-icon">📊</span>
          <p>No signals generated. All instruments in WAIT state.</p>
        </div>
      } @else {
        <div class="scan-summary">
          <span>Scanned: {{ scannedCount }} instruments</span>
          <span>Active Policies: {{ activePolicies }}</span>
          <span>Signals: {{ results.length }}</span>
        </div>

        <div class="signals-list">
          @for (result of results; track result.symbol) {
            <div class="signal-card" [class]="'signal-' + result.recommendation.toLowerCase()">
              <div class="signal-header">
                <div class="signal-title">
                  <span class="signal-symbol">{{ result.symbol }}</span>
                  <span [class]="'signal-rec rec-' + result.recommendation.toLowerCase()">
                    {{ result.recommendation }}
                  </span>
                </div>
                <div class="signal-confidence">
                  Confidence: {{ result.confidence.toFixed(0) }}%
                </div>
              </div>

              <div class="signal-details">
                <div class="signal-detail">
                  <span class="detail-label">Price:</span>
                  <span class="detail-value">{{ result.current_price.toFixed(2) }}</span>
                </div>
                <div class="signal-detail">
                  <span class="detail-label">Trend:</span>
                  <span class="detail-value">{{ result.trend_status }}</span>
                </div>
                <div class="signal-detail">
                  <span class="detail-label">RSI:</span>
                  <span class="detail-value">{{ result.rsi_value.toFixed(1) }}</span>
                </div>
                <div class="signal-detail">
                  <span class="detail-label">ATR:</span>
                  <span class="detail-value">{{ result.atr_value.toFixed(4) }}</span>
                </div>
              </div>

              @if (result.recommendation !== 'WAIT' && result.entry_zone) {
                <div class="signal-levels">
                  <div class="level-row">
                    <span class="level-label">Entry:</span>
                    <span class="level-value">{{ result.entry_zone.toFixed(2) }}</span>
                  </div>
                  <div class="level-row">
                    <span class="level-label">Stop:</span>
                    <span class="level-value stop">{{ result.stop_loss.toFixed(2) }}</span>
                  </div>
                  <div class="level-row">
                    <span class="level-label">Target:</span>
                    <span class="level-value target">{{ result.take_profit.toFixed(2) }}</span>
                  </div>
                  <div class="level-row">
                    <span class="level-label">R:R:</span>
                    <span class="level-value">{{ result.risk_reward_ratio?.toFixed(2) || 'N/A' }}</span>
                  </div>
                </div>
              }

              <div class="signal-reason">{{ result.reason }}</div>

              @if (result.violation_reason) {
                <div class="signal-violation">{{ result.violation_reason }}</div>
              }

              @if (result.ai_explanation) {
                <div class="ai-explanation">
                  <div class="ai-title">🤖 AI Analysis</div>
                  <div class="ai-summary">{{ result.ai_explanation.summary }}</div>
                  <div class="ai-section">
                    <div class="ai-section-title">Technical Rationale</div>
                    <div class="ai-content">{{ result.ai_explanation.technical_rationale }}</div>
                  </div>
                  <div class="ai-section">
                    <div class="ai-section-title">Risk Assessment</div>
                    <div class="ai-content">{{ result.ai_explanation.risk_assessment }}</div>
                  </div>
                  @if (result.ai_explanation.confidence_factors && result.ai_explanation.confidence_factors.length > 0) {
                    <div class="ai-section">
                      <div class="ai-section-title">Confidence Factors</div>
                      <ul class="ai-list">
                        @for (factor of result.ai_explanation.confidence_factors; track factor) {
                          <li>{{ factor }}</li>
                        }
                      </ul>
                    </div>
                  }
                  @if (result.ai_explanation.caution_notes && result.ai_explanation.caution_notes.length > 0) {
                    <div class="ai-section">
                      <div class="ai-section-title">Caution Notes</div>
                      <ul class="ai-list">
                        @for (note of result.ai_explanation.caution_notes; track note) {
                          <li>{{ note }}</li>
                        }
                      </ul>
                    </div>
                  }
                  <div class="ai-section">
                    <div class="ai-section-title">Trading Guidance</div>
                    <div class="ai-content guidance">{{ result.ai_explanation.trading_guidance }}</div>
                  </div>
                </div>
              }

              <div class="signal-conditions">
                <div class="conditions-title">Conditions:</div>
                @for (cond of result.conditions; track cond.name) {
                  <div class="condition-item" [class]="'cond-' + cond.status.toLowerCase()">
                    <span class="cond-name">{{ cond.name }}</span>
                    <span class="cond-status">{{ cond.status }}</span>
                  </div>
                }
              </div>
            </div>
          }
        </div>
      }
    </div>
  `,
  styles: [`
    .scanner-container {
      padding: 20px;
    }

    .scanner-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 20px;
    }

    .scanner-header h2 {
      margin: 0;
      font-size: 1.2rem;
      color: var(--text-primary);
    }

    .scan-btn {
      background: var(--accent-primary);
      color: var(--bg-primary);
      border: none;
      padding: 8px 16px;
      border-radius: 6px;
      font-weight: 600;
      cursor: pointer;
      transition: background 0.2s;

      &:hover:not(:disabled) { background: #b4befe; }
      &:disabled { opacity: 0.5; cursor: not-allowed; }
    }

    .scan-options {
      display: flex;
      gap: 16px;
      margin-right: 16px;
    }

    .option-label {
      display: flex;
      align-items: center;
      gap: 6px;
      font-size: 0.8rem;
      color: var(--text-secondary);
      cursor: pointer;

      input {
        cursor: pointer;
      }
    }

    .loading-state,
    .empty-state {
      text-align: center;
      padding: 40px 20px;
      color: var(--text-tertiary);
    }

    .spinner {
      width: 40px;
      height: 40px;
      border: 3px solid var(--border-color);
      border-top-color: var(--accent-primary);
      border-radius: 50%;
      animation: spin 1s linear infinite;
      margin: 0 auto 16px;
    }

    @keyframes spin {
      to { transform: rotate(360deg); }
    }

    .empty-icon {
      font-size: 3rem;
      margin-bottom: 12px;
      display: block;
    }

    .scan-summary {
      display: flex;
      gap: 16px;
      padding: 12px 16px;
      background: rgba(17, 17, 27, 0.4);
      border: 1px solid var(--border-color);
      border-radius: 8px;
      margin-bottom: 16px;
      font-size: 0.85rem;
      color: var(--text-secondary);
    }

    .signals-list {
      display: flex;
      flex-direction: column;
      gap: 12px;
    }

    .signal-card {
      background: rgba(17, 17, 27, 0.4);
      border: 1px solid var(--border-color);
      border-radius: 12px;
      padding: 16px;

      &.signal-long { border-left: 4px solid var(--success); }
      &.signal-short { border-left: 4px solid var(--danger); }
      &.signal-wait { border-left: 4px solid var(--text-tertiary); }
    }

    .signal-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 12px;
    }

    .signal-title {
      display: flex;
      align-items: center;
      gap: 8px;
    }

    .signal-symbol {
      font-size: 1.1rem;
      font-weight: 800;
      color: var(--text-primary);
    }

    .signal-rec {
      font-size: 0.85rem;
      font-weight: 700;
      padding: 4px 8px;
      border-radius: 4px;

      &.rec-long { background: rgba(166, 227, 161, 0.2); color: var(--success); }
      &.rec-short { background: rgba(243, 139, 168, 0.2); color: var(--danger); }
      &.rec-wait { background: rgba(108, 112, 134, 0.2); color: var(--text-tertiary); }
    }

    .signal-confidence {
      font-size: 0.8rem;
      color: var(--text-secondary);
    }

    .signal-details {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 8px;
      margin-bottom: 12px;
    }

    .signal-detail {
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
    }

    .signal-levels {
      background: rgba(0, 0, 0, 0.2);
      border-radius: 8px;
      padding: 12px;
      margin-bottom: 12px;
    }

    .level-row {
      display: flex;
      justify-content: space-between;
      margin-bottom: 6px;

      &:last-child { margin-bottom: 0; }
    }

    .level-label {
      font-size: 0.75rem;
      color: var(--text-tertiary);
      font-weight: 600;
    }

    .level-value {
      font-size: 0.85rem;
      font-weight: 700;
      color: var(--text-primary);

      &.stop { color: var(--danger); }
      &.target { color: var(--success); }
    }

    .signal-reason {
      font-size: 0.85rem;
      color: var(--text-secondary);
      margin-bottom: 8px;
      padding: 8px;
      background: rgba(137, 180, 250, 0.1);
      border-radius: 6px;
    }

    .signal-violation {
      font-size: 0.8rem;
      color: var(--danger);
      margin-bottom: 8px;
      padding: 8px;
      background: rgba(243, 139, 168, 0.1);
      border-radius: 6px;
    }

    .signal-conditions {
      margin-top: 12px;
      padding-top: 12px;
      border-top: 1px dashed var(--border-color);
    }

    .conditions-title {
      font-size: 0.7rem;
      font-weight: 700;
      color: var(--text-tertiary);
      text-transform: uppercase;
      margin-bottom: 8px;
    }

    .condition-item {
      display: flex;
      justify-content: space-between;
      padding: 4px 8px;
      border-radius: 4px;
      margin-bottom: 4px;
      font-size: 0.75rem;

      &.cond-pass { background: rgba(166, 227, 161, 0.1); }
      &.cond-fail { background: rgba(243, 139, 168, 0.1); }
      &.cond-neutral { background: rgba(108, 112, 134, 0.1); }
    }

    .cond-name {
      color: var(--text-secondary);
    }

    .cond-status {
      font-weight: 700;
      color: var(--text-primary);
    }

    .ai-explanation {
      margin-top: 12px;
      padding: 12px;
      background: rgba(137, 180, 250, 0.05);
      border: 1px solid rgba(137, 180, 250, 0.2);
      border-radius: 8px;
    }

    .ai-title {
      font-size: 0.8rem;
      font-weight: 700;
      color: var(--accent-primary);
      margin-bottom: 8px;
    }

    .ai-summary {
      font-size: 0.85rem;
      color: var(--text-primary);
      margin-bottom: 10px;
      padding: 8px;
      background: rgba(0, 0, 0, 0.2);
      border-radius: 6px;
    }

    .ai-section {
      margin-bottom: 10px;

      &:last-child { margin-bottom: 0; }
    }

    .ai-section-title {
      font-size: 0.7rem;
      font-weight: 700;
      color: var(--text-tertiary);
      text-transform: uppercase;
      margin-bottom: 4px;
    }

    .ai-content {
      font-size: 0.8rem;
      color: var(--text-secondary);
      line-height: 1.4;

      &.guidance {
        font-weight: 600;
        color: var(--text-primary);
      }
    }

    .ai-list {
      margin: 0;
      padding-left: 16px;
      font-size: 0.75rem;
      color: var(--text-secondary);

      li {
        margin-bottom: 2px;
      }
    }

    @media (max-width: 600px) {
      .signal-details { grid-template-columns: repeat(2, 1fr); }
      .scan-summary { flex-direction: column; gap: 8px; }
    }
  `]
})
export class SignalScannerComponent {
  @Input() instruments: any[] = [];
  @Output() close = new EventEmitter<void>();

  private service = inject(MarketAnalyzerService);

  results: any[] = [];
  scanning = false;
  hasScanned = false;
  scannedCount = 0;
  activePolicies = 0;
  useAi = false;
  sendTelegram = false;

  runScan() {
    this.scanning = true;
    this.service.runSignalScan(this.instruments, this.useAi, this.sendTelegram).subscribe({
      next: (data) => {
        this.results = data.results || [];
        this.scannedCount = data.scanned || 0;
        this.activePolicies = data.active_policies || 0;
        this.scanning = false;
        this.hasScanned = true;
      },
      error: (err) => {
        console.error('Scan failed:', err);
        this.scanning = false;
      }
    });
  }
}
