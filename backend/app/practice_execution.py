import os
import uuid
from dataclasses import asdict
from datetime import datetime, timezone

from domain.constants import EXEC_MAX_ANALYSIS_AGE_SECONDS, EXEC_MAX_RISK_PCT_TRADE, EXEC_LEVEL_POLICY_VERSION
from domain.trading.levels import reward_risk
from domain.trading.practice import finite_positive, conservative_loss_pct, account_risk_pct, effective_risk_pct
from domain.trading.risk_gateway import AccountState, evaluate_intent
from . import automation_store as storage, broker_dispatch as broker, execution_config


def require_owner(user_id):
    owner = os.environ.get('AUTOMATION_OWNER_ID', '')
    if not owner or owner == 'global_default' or user_id != owner:
        raise ValueError('Trading is restricted to the configured account owner. An administrator must set AUTOMATION_OWNER_ID to the signed-in user subject; account access cannot be self-authorised.')


def enabled():
    return execution_config.enabled()


def current_strategy(user_id):
    from .config_loader import load_config, get_strategy_config
    from .models import StrategySettings
    return StrategySettings(**get_strategy_config(load_config(user_id=user_id))).model_dump(mode='json')


def risk_limit(user_id, requested):
    return effective_risk_pct(requested, current_strategy(user_id)['risk_per_trade_percent'])


def require_analysis_context(analysis, user_id):
    if getattr(analysis, 'level_policy_version', None) != EXEC_LEVEL_POLICY_VERSION:
        raise ValueError('Fresh analysis using the corrected saved ATR settings is required')
    from domain.constants import INTRADAY_MOMENTUM_VERSION
    if getattr(getattr(analysis, 'strategy_mode', None), 'value', getattr(analysis, 'strategy_mode', None)) == INTRADAY_MOMENTUM_VERSION:
        quality = getattr(analysis.trade_signal, 'trade_quality', None)
        if quality is None or quality.model_version != INTRADAY_MOMENTUM_VERSION:
            raise ValueError('Momentum v1 requires matching versioned analysis and quality')
    stamp = datetime.fromisoformat(analysis.last_updated.replace('Z', '+00:00'))
    if stamp.tzinfo is None or not 0 <= (datetime.now(timezone.utc) - stamp).total_seconds() <= EXEC_MAX_ANALYSIS_AGE_SECONDS:
        raise ValueError('Analysis is stale; a fresh backend analysis is required')
    if user_id is not None:
        require_guardrail(analysis, user_id)
        saved = getattr(analysis, 'strategy_settings', None)
        if saved is None or saved.model_dump(mode='json') != current_strategy(user_id):
            raise ValueError('Analysis was produced with different or unknown Strategy settings. Wait for a fresh analysis.')


def require_guardrail(analysis, user_id):
    from . import db
    mode = getattr(analysis.strategy_mode, 'value', analysis.strategy_mode)
    cached = db.get_latest_analysis_results(user_id, mode, max_age_seconds=EXEC_MAX_ANALYSIS_AGE_SECONDS)
    guardrail = cached.get('psychological_guardrail') if cached else None
    if not guardrail or guardrail.get('status') != 'active':
        raise ValueError('A fresh ACTIVE psychological/risk guardrail is required')


def assess(analysis, allocation=None, risk_pct=EXEC_MAX_RISK_PCT_TRADE, user_id=None, plan_context=None):
    from .execution import _advisory_gate_reasons, build_intent
    decision = {'environment': execution_config.environment(), 'broker': execution_config.broker(), 'symbol': analysis.symbol,
                'evaluated_at': datetime.now(timezone.utc).isoformat(),
                'approved': False, 'order_placed': False, 'status': 'BLOCKED',
                'gateway_reasons': [], 'advisory_gate_reasons': [], 'intent': None,
                'account_state_source': 'unavailable'}
    snapshot = None
    try:
        require_analysis_context(analysis, user_id)
        for value in (analysis.trade_signal.trade_quality, analysis.market_regime, analysis.instrument_profile, analysis.strategy_selection, analysis.fundamentals):
            if value is None:
                raise ValueError('Required advisory data is missing')
        if analysis.market_regime.regime == 'UNKNOWN':
            raise ValueError('Market conditions are unknown')
        if analysis.fundamentals.pre_event_caution or analysis.fundamentals.risk_reduction_active:
            raise ValueError('Economic event risk is active')
        gates = _advisory_gate_reasons(analysis)
        decision['advisory_gate_reasons'] = gates
        blocking = [reason for reason in gates if 'CAUTION' not in reason]
        if blocking:
            decision['gateway_reasons'] = blocking
            return decision, snapshot
        snapshot = broker.snapshot(analysis.symbol)
        equity = finite_positive(snapshot['equity'])
        allocation = execution_config.validate_allocation(allocation, snapshot['currency'])
        allocation = finite_positive(allocation if allocation is not None else equity)
        if allocation > equity:
            raise ValueError('Trading allocation exceeds current broker equity')
        live = execution_config.environment() == 'live'
        risk_basis = allocation if live else equity
        aggregate = account_risk_pct(snapshot['open_risk_amounts'], allocation) if live else snapshot['aggregate_risk_pct']
        account = AccountState(equity=risk_basis, state_source='live',
                               open_position_symbols=snapshot['open_symbols'],
                               aggregate_risk_pct=aggregate,
                               daily_pnl_pct=conservative_loss_pct(snapshot['daily_losses'], snapshot['unrealized_pl'], allocation))
        decision.update(equity=equity, risk_basis=risk_basis, currency=snapshot['currency'], allocation=allocation,
                        account_state_source='live', account_id=snapshot['account_id'],
                        daily_loss_pct=account.daily_pnl_pct, aggregate_risk_pct=account.aggregate_risk_pct)
        intent, reason = build_intent(analysis, equity, risk_pct, snapshot=snapshot, allocation=allocation)
        if reason:
            raise ValueError(reason)
        if plan_context and (plan_context.get('management') or {}).get('enabled'):
            from .campaigns import prepare
            from domain.constants import MANAGEMENT_POLICY_VERSION
            intent, permitted, stage, splits = prepare(user_id, plan_context, snapshot, intent, analysis_stamp=analysis.last_updated)
            account.authorized_addition_symbol = permitted
            policy = plan_context['management']
            if policy.get('partial_exits'):
                from domain.trading.management import require_target_ladder
                require_target_ladder(analysis.trade_plan.entry,
                                      (analysis.trade_plan.take_profit_1, analysis.trade_plan.take_profit_2, analysis.trade_plan.take_profit_3), intent.direction)
                from dataclasses import replace
                intent = replace(intent, take_profit=finite_positive(analysis.trade_plan.take_profit_3))
                precision = int(snapshot['metadata']['displayPrecision'])
                from decimal import Decimal
                for value in (analysis.trade_plan.take_profit_1, analysis.trade_plan.take_profit_2, analysis.trade_plan.take_profit_3):
                    if Decimal(str(value)) != Decimal(str(value)).quantize(Decimal(1).scaleb(-precision)):
                        raise ValueError('Canonical partial targets do not match broker precision')
            decision.update(management=policy, management_authorized=True, management_policy_version=MANAGEMENT_POLICY_VERSION,
                            campaign_stage=stage, exit_units=splits)
        result = evaluate_intent(intent, account)
        decision.update(canonical_plan=analysis.trade_plan.model_dump(mode='json'),
                        mode=getattr(analysis.strategy_mode, 'value', analysis.strategy_mode),
                        execution_reward_risk=reward_risk(intent.entry_price, intent.stop_loss, intent.take_profit, intent.direction))
        decision.update(approved=result.approved, gateway_reasons=result.reasons,
                        status='EVALUATED' if result.approved else 'BLOCKED',
                        intent={**asdict(intent), 'risk_pct': account_risk_pct([intent.risk_amount], risk_basis)})
    except Exception as exc:
        decision['gateway_reasons'] = [str(exc)]
    return decision, snapshot


def evaluate(analysis, user_id, allocation=None, risk_pct=EXEC_MAX_RISK_PCT_TRADE):
    require_owner(user_id)
    decision, _ = assess(analysis, allocation, risk_limit(user_id, risk_pct), user_id)
    request_id = uuid.uuid4().hex
    decision['request_id'] = request_id
    storage.claim_attempt(user_id, request_id, decision)
    return decision


def execute(analysis, user_id, confirm=False, request_id=None, allocation=None,
            risk_pct=EXEC_MAX_RISK_PCT_TRADE, expected_account=None, before_submit=None, confirm_live=False, plan_id=None):
    require_owner(user_id)
    live = execution_config.environment() == 'live'
    if not confirm or not enabled() or (live and (not confirm_live or not expected_account or before_submit is None)):
        return {'environment': execution_config.environment(), 'broker': execution_config.broker(), 'symbol': analysis.symbol,
                'approved': False, 'order_placed': False,
                'evaluated_at': datetime.now(timezone.utc).isoformat(), 'status': 'BLOCKED',
                'execution_blocked': 'Live trading requires LIVE_TRADING_ENABLED, an account-bound live-authorised plan and final plan verification' if live
                else ('Explicit confirmation and CAPITAL_DEMO_EXECUTION_ENABLED are required' if execution_config.broker() == 'capital'
                      else 'Explicit confirmation and AUTO_PRACTICE_ENABLED are required')}
    try:
        request_id = uuid.UUID(str(request_id)).hex
    except (ValueError, TypeError, AttributeError):
        raise ValueError('A UUID request_id is required for idempotent order submission')
    try:
        account, _ = broker.configuration()
    except ValueError as exc:
        return {'symbol': analysis.symbol, 'approved': False, 'order_placed': False, 'broker': execution_config.broker(),
                'evaluated_at': datetime.now(timezone.utc).isoformat(), 'status': 'BLOCKED',
                'execution_blocked': str(exc)}
    if expected_account is not None and expected_account != account:
        raise ValueError('The configured broker account changed; the plan must be recreated')
    with storage.account_lock(account) as verify_lock:
        existing = storage.scoped_get(user_id, f'ATTEMPT#{request_id}')
        if existing:
            return existing
        if any(item.get('status') in ('SUBMITTING', 'NEEDS_REVIEW') for item in storage.scoped_listing(user_id, 'ATTEMPT#')):
            raise ValueError('An earlier submission is unresolved. Reconcile it before any further orders.')
        from . import position_manager
        if position_manager.unresolved(user_id):
            raise ValueError('An unresolved position-management action blocks new entries')
        context = storage.scoped_get(user_id, f'PLAN#{plan_id}') if plan_id else None
        if context and (context.get('management') or {}).get('enabled'):
            execution_config.require_plan_context(context)
            if context['state'] != 'FIRING' or context.get('request_id') != request_id or before_submit is None:
                raise ValueError('Managed entry requires an explicitly claimed campaign stage')
        extra = {'plan_context': context} if context and (context.get('management') or {}).get('enabled') else {}
        decision, snapshot = assess(analysis, allocation, risk_limit(user_id, risk_pct), user_id, **extra)
        decision.update(request_id=request_id, client_order_id=f'nexus-{request_id}', plan_id=plan_id)
        if not storage.claim_attempt(user_id, request_id, decision):
            return storage.scoped_get(user_id, f'ATTEMPT#{request_id}')
        if not decision['approved']:
            return decision
        decision['status'] = 'SUBMITTING'
        storage.save_attempt(user_id, request_id, decision)
        try:
            verify_lock()
            require_analysis_context(analysis, user_id)
            if not enabled():
                raise ValueError('Order execution was disabled before submission')
            if before_submit is not None:
                before_submit()
            response = broker.submit(decision['intent'], snapshot, decision['client_order_id'])
            fill = response.get('orderFillTransaction', {})
            opened = fill.get('tradeOpened', {})
            if opened.get('tradeID'):
                decision.update(order_placed=True, status='OPEN', trade_id=str(opened['tradeID']),
                                broker_transaction_id=fill.get('id'))
                if 'stopLossOrderTransaction' not in response:
                    decision.update(status='NEEDS_REVIEW', execution_blocked='Fill returned without protective-stop confirmation. Check OANDA immediately.')
            elif 'orderCancelTransaction' in response or 'orderRejectTransaction' in response:
                decision.update(status='REJECTED', execution_blocked='Broker rejected or cancelled the market order')
            else:
                decision.update(status='NEEDS_REVIEW', execution_blocked='Broker response did not confirm a new trade. Do not retry; reconcile in OANDA.')
        except ValueError as exc:
            decision.update(status='BLOCKED', execution_blocked=str(exc))
        except Exception:
            decision.update(status='NEEDS_REVIEW', execution_blocked='Submission outcome is uncertain. Do not retry; check OANDA using the client order ID.')
        storage.save_attempt(user_id, request_id, decision)
        return decision


def history(user_id, limit=20, include_open=False):
    require_owner(user_id)
    rows = sorted(storage.scoped_listing(user_id, 'ATTEMPT#'), key=lambda item: item['evaluated_at'], reverse=True)
    if include_open:
        from .position_tracking import TRACKED_STATES
        return rows[:limit] + [row for row in rows[limit:]
                               if row.get('status') in ('SUBMITTING', 'NEEDS_REVIEW')
                               or (row.get('trade_id') and row.get('status') in TRACKED_STATES)]
    return rows[:limit]
