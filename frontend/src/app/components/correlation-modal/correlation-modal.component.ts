import { Component, output, input } from '@angular/core';
import { CommonModule } from '@angular/common';
import { CorrelationData } from '../../services/market-analyzer.service';
import { CorrelationHeatmapComponent } from '../correlation-heatmap/correlation-heatmap.component';

@Component({
    selector: 'app-correlation-modal',
    standalone: true,
    imports: [CommonModule, CorrelationHeatmapComponent],
    template: `
    <div class="page-wrap">
      <div class="modal-content">
        <div class="modal-header">
          <h2>Market Correlation Analysis</h2>
        </div>
        
        <div class="modal-body">
          <app-correlation-heatmap [data]="data()"></app-correlation-heatmap>
          
          <div class="info-section">
            <h4>How to Read Correlated Risk</h4>
            <ul>
              <li><strong>Positive (>0.7)</strong>: These assets move in lockstep. If you have bullish signals on both, you are doubling down on the same market move. Consider reducing size.</li>
              <li><strong>Neutral (-0.2 to 0.2)</strong>: These are independent assets. Excellent for diversification.</li>
              <li><strong>Negative (<-0.5)</strong>: These move in opposite directions. Useful for hedging your portfolio.</li>
            </ul>
          </div>
        </div>
      </div>
    </div>
  `,
    styles: [`
    .page-wrap {
      padding: 24px;
    }

    .modal-content {
      background: var(--card-bg);
      width: 100%;
      max-width: 900px;
      margin: 0 auto;
      border-radius: 16px;
      border: 1px solid var(--border-color);
      box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.5);
      overflow: hidden;
    }

    .modal-header {
      padding: 20px 24px;
      border-bottom: 1px solid var(--border-color);
      display: flex;
      justify-content: space-between;
      align-items: center;
    }

    .modal-header h2 {
      margin: 0;
      font-size: 1.25rem;
      color: var(--text-primary);
    }

    .close-btn {
      background: none;
      border: none;
      color: var(--text-tertiary);
      font-size: 2rem;
      cursor: pointer;
      line-height: 1;
    }

    .modal-body {
      padding: 24px;
    }

    .info-section {
      margin-top: 24px;
      padding: 16px;
      background: rgba(137, 180, 250, 0.1);
      border-radius: 8px;
    }

    .info-section h4 {
      margin: 0 0 12px 0;
      color: var(--accent-primary);
      font-size: 0.9rem;
      text-transform: uppercase;
    }

    .info-section ul {
      margin: 0;
      padding-left: 20px;
      color: var(--text-secondary);
      font-size: 0.85rem;
    }

    .info-section li {
      margin-bottom: 8px;
    }
  `]
})
export class CorrelationModalComponent {
    data = input<CorrelationData | null>(null);
    close = output();
}
