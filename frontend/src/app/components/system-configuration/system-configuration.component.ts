import { Component, OnInit, OnDestroy, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterLink } from '@angular/router';
import { Subject, finalize, takeUntil, timeout } from 'rxjs';
import { SystemConfigurationService, SystemConfiguration, SystemConfigurationItem, SystemTradingConfiguration } from '../../services/system-configuration.service';
import { apiErrorMessage } from '../../services/api-error';

@Component({
  selector:'app-system-configuration',standalone:true,imports:[CommonModule,RouterLink],
  template:`
    <section aria-label="System status and configuration">
      <header><div><h2>System status & configuration</h2><p>Effective server switches, grouped by broker and environment.</p></div>
        <button type="button" (click)="refresh()" [disabled]="loading()">{{loading() ? 'Loading…' : 'Refresh configuration'}}</button></header>
      <p class="notice">Read-only configuration snapshot—not a trading-readiness check. Enabled switches do not enable plans or guarantee trades. No broker, scheduler or database connectivity checks are performed.</p>
      @if (error()) { <p class="error" role="alert">{{error()}}</p> }
      @if (data(); as config) {
        <p class="timestamp" [class.stale]="stale()">{{stale() ? 'STALE — last successful snapshot' : 'Snapshot'}}: {{config.checked_at | date:'medium'}} · policy {{config.level_policy_version}}</p>
        <div class="legend"><span>Enabled / Disabled = effective switch</span><span>Configured / Missing = presence only</span><span>Not checked = unknown runtime state</span></div>
        <div class="scopes">
          @for (scope of config.scopes; track scope.broker + scope.environment) {
            <article [attr.aria-label]="scopeTitle(scope)">
              <h3>{{scopeTitle(scope)}}</h3>
              @for (entry of scope.items; track entry.key) {
                <div class="entry"><div class="entry-heading"><strong>{{entry.label}}</strong><span class="badge" [attr.data-state]="entry.state">{{stateLabel(entry)}}</span></div>
                  <p>{{entry.detail}}</p>@if (entry.source) { <code>{{entry.source}}</code> }</div>
              }
              @if (scope.supported) { <a routerLink="/execution" [queryParams]="{broker:scope.broker,environment:scope.environment}">Review plans & readiness in Execution</a> }
            </article>
          }
        </div>
        <article class="shared"><h3>Shared services & optional features</h3>
          @for (entry of config.shared; track entry.key) {
            <div class="entry"><div class="entry-heading"><strong>{{entry.label}}</strong><span class="badge" [attr.data-state]="entry.state">{{stateLabel(entry)}}</span></div><p>{{entry.detail}}</p>@if (entry.source) { <code>{{entry.source}}</code> }</div>
          }
        </article>
        <article class="shared"><h3>Server risk ceilings</h3><p>These are server limits—not your saved Strategy risk, account balance or a plan's authorized allocation. Plans and broker constraints can be stricter.</p>
          <dl><div><dt>Maximum risk per trade</dt><dd>{{config.limits.risk_pct_max}}%</dd></div><div><dt>Maximum aggregate risk</dt><dd>{{config.limits.aggregate_risk_pct_max}}%</dd></div><div><dt>Maximum daily loss</dt><dd>{{config.limits.daily_loss_pct_max}}%</dd></div><div><dt>Maximum open positions</dt><dd>{{config.limits.open_positions_max}}</dd></div><div><dt>OANDA live allocation ceiling</dt><dd>{{config.limits.live_currency}} {{config.limits.live_allocation_max | number}}</dd></div></dl>
          <p>Shared analysis parameters remain in the Strategy tab; the Instruments tab controls the watchlist. Existing plans retain their saved rule snapshots.</p>
        </article>
      } @else if (!loading() && !error()) { <p>No configuration snapshot is available.</p> }
    </section>`,
  styles:[`
    :host{display:block;min-width:0;color:var(--text-primary)}header{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap}h2{margin:0;font-size:1.2rem}h3{font-size:1rem;margin:0 0 12px}p{font-size:.82rem;line-height:1.6;color:var(--text-secondary)}button{min-height:40px;padding:8px 14px;border:1px solid var(--border-color);border-radius:7px;background:var(--bg-tertiary);color:var(--text-primary);cursor:pointer}button:disabled{opacity:.6;cursor:wait}a{display:inline-block;margin-top:16px;color:var(--accent-primary);font-size:.85rem}button:focus-visible,a:focus-visible{outline:2px solid var(--accent-primary);outline-offset:3px}.notice{padding:12px;border-left:3px solid var(--accent-primary);background:var(--bg-tertiary)}.error{color:var(--danger);overflow-wrap:anywhere}.timestamp{font-size:.75rem}.stale{font-weight:700}.legend{display:flex;flex-wrap:wrap;gap:12px;font-size:.72rem;color:var(--text-secondary);margin:16px 0}.scopes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}article{min-width:0;border:1px solid var(--border-color);border-radius:10px;padding:18px;background:var(--bg-primary)}.shared{margin-top:16px}.entry{padding:13px 0;border-bottom:1px solid var(--border-color)}.entry:last-of-type{border-bottom:0}.entry-heading{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap}.entry strong{font-size:.8rem}.entry p{margin:6px 0}.badge{font-size:.7rem;font-weight:650;border:1px solid currentColor;border-radius:5px;padding:3px 7px;white-space:nowrap;color:var(--text-secondary)}.badge[data-state=enabled]{color:var(--success,#27836a)}.badge[data-state=missing]{color:var(--danger,#c44949)}.badge[data-state=configured]{color:var(--accent-primary)}code{font-size:.7rem;color:var(--text-secondary);overflow-wrap:anywhere}dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:18px;font-size:.8rem}dt{color:var(--text-secondary)}dd{margin:8px 0 0;font-weight:650}@media(max-width:700px){.scopes{grid-template-columns:minmax(0,1fr)}article{padding:14px}}
  `]
})
export class SystemConfigurationComponent implements OnInit,OnDestroy {
  private service=inject(SystemConfigurationService);
  private destroyed$=new Subject<void>();
  data=signal<SystemConfiguration|null>(null);loading=signal(false);error=signal('');stale=signal(false);
  ngOnInit(){this.refresh();}
  ngOnDestroy(){this.destroyed$.next();this.destroyed$.complete();}
  refresh(){
    if(this.loading())return;
    this.loading.set(true);this.error.set('');this.stale.set(!!this.data());
    this.service.getConfiguration().pipe(timeout(25000),takeUntil(this.destroyed$),finalize(()=>this.loading.set(false))).subscribe({
      next:value=>{this.data.set(value);this.stale.set(false);},
      error:err=>this.error.set(apiErrorMessage(err,'Cannot load server configuration. States are unknown; no settings were changed.'))
    });
  }
  stateLabel(entry:SystemConfigurationItem){return entry.state==='not_checked'?'Not checked':entry.state.charAt(0).toUpperCase()+entry.state.slice(1);}
  scopeTitle(scope:SystemTradingConfiguration){return `${scope.broker==='capital'?'Capital':'OANDA'} · ${scope.environment==='live'?'Live':scope.broker==='capital'?'Demo':'Practice'}`;}
}
