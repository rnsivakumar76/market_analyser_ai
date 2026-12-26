import os
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from botocore.exceptions import ClientError

from domain.constants import EXEC_MAX_AUTOMATION_PLANS
from domain.trading.practice import inside_session
from .models import (AutomationPlanRequest, AutomationArmRequest, StrategyMode,
                     PracticeAccountStatus, AutomationPlanStatus, AutomationPlansResponse,
                     PracticeActivityResponse, PracticeExecutionDecision)
from .practice_access import get_practice_owner, get_trading_user
from . import automation_store as storage, practice_broker as broker, practice_execution as execution, execution_config


router = APIRouter(prefix='/api/automation', tags=['Account-bound trading automation'])


def strategy(user_id):
    return execution.current_strategy(user_id)


def load_plan(user_id, plan_id):
    if not plan_id.isalnum():
        raise HTTPException(status_code=422, detail='Invalid plan identifier')
    plan = storage.get(user_id, f'PLAN#{plan_id}')
    if not plan:
        raise HTTPException(status_code=404, detail='Plan not found')
    return plan


def save(user_id, plan):
    return storage.put_plan(user_id, plan, expected_version=plan['version'])


@router.get('/account', response_model=PracticeAccountStatus)
def account(user_id: str = Depends(get_trading_user)):
    try:
        execution.require_owner(user_id)
    except ValueError as exc:
        return {'connected': False, 'environment': execution_config.environment(), 'execution_enabled': False,
                'owner_authorized': False, 'authenticated_user_id': user_id, 'error': str(exc)}
    try:
        status = broker.account_status()
        eligible = True
        allocation_error = None
        try:
            execution_config.validate_allocation(None, status['currency'])
        except ValueError as exc:
            eligible, allocation_error = False, str(exc)
        return {**status, 'connected': True, 'execution_enabled': execution.enabled() and eligible,
                'allocation_eligible': eligible, 'authenticated_user_id': user_id, 'error': allocation_error,
                'storage_ready': bool(os.environ.get('DYNAMODB_TABLE')),
                'connection_type': 'Server-configured OANDA account; credentials never returned to the browser'}
    except Exception as exc:
        return {'connected': False, 'environment': execution_config.environment(), 'execution_enabled': False, 'error': str(exc)}


@router.get('/plans', response_model=AutomationPlansResponse)
def plans(user_id: str = Depends(get_practice_owner)):
    return {'plans': sorted(storage.listing(user_id, 'PLAN#'), key=lambda plan: plan['updated_at'], reverse=True)}


@router.post('/plans', response_model=AutomationPlanStatus)
def create_plan(body: AutomationPlanRequest, user_id: str = Depends(get_practice_owner)):
    from .config_loader import load_config, get_instruments
    try:
        if sum(plan['state'] in ('DRAFT', 'ARMED', 'FIRING', 'PAUSED') for plan in storage.listing(user_id, 'PLAN#')) >= EXEC_MAX_AUTOMATION_PLANS:
            raise ValueError('Too many active plans; archive an unused plan first')
        allowed = {item['symbol'].upper() for item in get_instruments(load_config(user_id=user_id))}
        if body.symbol.upper() not in allowed:
            raise ValueError('Add this instrument to your Settings watchlist first')
        status = broker.account_status()
        if body.environment != execution_config.environment():
            raise ValueError('The draft environment does not match the configured broker environment')
        if body.environment == 'live' and body.allocation_currency != status['currency']:
            raise ValueError('Confirm the live allocation currency against the broker account before saving')
        execution_config.validate_allocation(body.allocation, status['currency'])
        if body.allocation > status['equity']:
            raise ValueError('Allocation exceeds broker equity')
        rules = strategy(user_id)
        if body.risk_pct > rules['risk_per_trade_percent']:
            raise ValueError('Plan risk exceeds the lower risk limit in Strategy settings')
        request = body.model_dump(mode='json')
        request['symbol'] = request['symbol'].upper()
        plan = {**request, 'plan_id': uuid.uuid4().hex, 'account_id': status['account_id'],
                'currency': status['currency'], 'state': 'DRAFT', 'run_status': 'NOT_ARMED',
                'reason': 'Draft only. No orders can be submitted until explicitly armed.',
                'strategy_settings': rules, 'created_at': datetime.now(timezone.utc).isoformat()}
        return storage.put_plan(user_id, plan)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post('/plans/{plan_id}/arm', response_model=AutomationPlanStatus)
def arm_plan(plan_id: str, body: AutomationArmRequest, user_id: str = Depends(get_practice_owner)):
    plan = load_plan(user_id, plan_id)
    try:
        live = execution_config.environment() == 'live'
        if live and (not body.confirm_live or body.account_id != plan['account_id']):
            raise ValueError('Explicit live-money confirmation for this exact account is required')
        if not execution.enabled() or (not live and not body.confirm_practice):
            raise ValueError('Explicit confirmation and the matching server execution switch are required')
        candidate = {**plan, 'live_authorized': body.confirm_live if live else False}
        execution_config.require_plan_context(candidate)
        if not os.environ.get('AUTOMATION_RULE_ARN'):
            raise ValueError('The scheduled automation worker has not been deployed')
        if plan['state'] not in ('DRAFT', 'PAUSED'):
            raise ValueError('Only draft or paused plans may be armed; completed plans are one-shot')
        if strategy(user_id) != plan['strategy_settings']:
            raise ValueError('Strategy settings changed. Create a new plan to review the new rules.')
        snapshot = broker.snapshot(plan['symbol'])
        if snapshot['account_id'] != plan['account_id'] or snapshot['currency'] != plan['currency']:
            raise ValueError('The broker account changed. Recreate the plan.')
        if plan['allocation'] > snapshot['equity']:
            raise ValueError('Allocation exceeds current broker equity')
        plan.update(live_authorized=live, live_authorized_at=datetime.now(timezone.utc).isoformat() if live else None,
                    state='ARMED', run_status='WAITING', reason=f'Armed for one {execution_config.environment()} entry when all rules pass.',
                    expires_at=(datetime.now(timezone.utc) + timedelta(hours=plan['expires_hours'])).isoformat())
        return save(user_id, plan)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post('/plans/{plan_id}/pause', response_model=AutomationPlanStatus)
def pause_plan(plan_id: str, user_id: str = Depends(get_practice_owner)):
    plan = load_plan(user_id, plan_id)
    if plan['state'] not in ('DRAFT', 'ARMED', 'PAUSED'):
        raise HTTPException(status_code=409, detail='An in-flight or completed attempt cannot be paused. Check Activity and OANDA.')
    plan.update(state='PAUSED', live_authorized=False, run_status='PAUSED', reason='Future checks paused. Existing broker positions are not closed.')
    return save(user_id, plan)


@router.post('/plans/{plan_id}/archive', response_model=AutomationPlanStatus)
def archive_plan(plan_id: str, user_id: str = Depends(get_practice_owner)):
    plan = load_plan(user_id, plan_id)
    if plan['state'] in ('ARMED', 'FIRING'):
        raise HTTPException(status_code=409, detail='Pause this plan before archiving; an in-flight attempt cannot be archived')
    plan.update(state='ARCHIVED')
    return save(user_id, plan)


@router.get('/activity', response_model=PracticeActivityResponse)
def activity(user_id: str = Depends(get_practice_owner)):
    decisions = execution.history(user_id, limit=100)
    try:
        account_id, _ = broker.configuration()
        for decision in decisions:
            if decision.get('environment', 'practice') == execution_config.environment() and decision.get('status') in ('OPEN', 'FILLED') and decision.get('trade_id') and decision.get('account_id') == account_id:
                try:
                    trade = broker.trade_status(decision['trade_id'])
                    decision.update(status=trade['state'], broker_trade=trade)
                    if trade['state'] == 'OPEN' and not trade['has_protective_stop']:
                        decision.update(status='NEEDS_REVIEW', execution_blocked='Open trade has no active protective stop. Check OANDA immediately.')
                    storage.save_attempt(user_id, decision['request_id'], decision)
                except Exception:
                    decision['status_warning'] = 'Broker status refresh failed; the displayed state is the last known state'
    except ValueError:
        pass
    return {'decisions': decisions}


@router.post('/activity/{request_id}/reconcile', response_model=PracticeExecutionDecision)
def reconcile(request_id: str, user_id: str = Depends(get_practice_owner)):
    try:
        request_id = uuid.UUID(request_id).hex
        decision = storage.get(user_id, f'ATTEMPT#{request_id}')
        if not decision:
            raise ValueError('Execution attempt not found')
        account_id, _ = broker.configuration()
        if decision.get('environment', 'practice') != execution_config.environment() or decision.get('account_id') != account_id:
            raise ValueError('Account mismatch; check the original OANDA account')
        if decision.get('trade_id'):
            trade = broker.trade_status(decision['trade_id'])
            if trade['state'] == 'OPEN' and not trade['has_protective_stop']:
                raise ValueError('The open broker trade has no active protective stop. Resolve this in OANDA first.')
            decision.update(status=trade['state'], broker_trade=trade)
        else:
            order = broker.request('GET', f"/orders/@nexus-{request_id}")['order']
            if order['state'] == 'FILLED':
                tx = broker.request('GET', f"/transactions/{order['fillingTransactionID']}")['transaction']
                opened = tx.get('tradeOpened', {})
                if not opened.get('tradeID'):
                    raise ValueError('Filled order requires manual reconciliation in OANDA')
                decision.update(order_placed=True, trade_id=str(opened['tradeID']), status='FILLED')
            elif order['state'] == 'CANCELLED':
                decision.update(status='REJECTED', execution_blocked='Broker confirmed cancellation')
            else:
                raise ValueError('Order outcome is not final; leave this attempt under review')
        storage.save_attempt(user_id, request_id, decision)
        return decision
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))


def session_reason(plan, now):
    if datetime.fromisoformat(plan['expires_at']) <= now:
        return 'EXPIRED'
    if not inside_session(now.astimezone(ZoneInfo(plan['timezone'])), plan['weekdays'], plan['start_time'], plan['end_time']):
        return 'Outside the configured trading session'
    return None


def verify_plan_before_submission(user_id, plan):
    execution_config.require_plan_context(plan)
    if session_reason(plan, datetime.now(timezone.utc)):
        raise ValueError('The plan session ended or expired before submission')
    current = storage.get(user_id, f"PLAN#{plan['plan_id']}")
    if not current or current['state'] != 'FIRING' or current.get('request_id') != plan['request_id']:
        raise ValueError('The plan no longer authorises this submission')
    execution_config.require_plan_context(current)
    if strategy(user_id) != plan['strategy_settings']:
        raise ValueError('Strategy rules changed before submission')


async def run_cycle():
    from .main import analyze_all, _latest_analysis_for
    owner = os.environ.get('AUTOMATION_OWNER_ID', '')
    if not execution.enabled():
        return {'status': 'DISABLED'}
    execution.require_owner(owner)
    candidates = [plan for plan in storage.listing(owner, 'PLAN#') if plan['state'] == 'ARMED']
    results = {}
    for plan in candidates:
        try:
            execution_config.require_plan_context(plan)
            now = datetime.now(timezone.utc)
            reason = session_reason(plan, now)
            if reason:
                plan.update(reason=reason, run_status='WAITING', last_checked_at=now.isoformat())
                if reason == 'EXPIRED':
                    plan.update(state='EXPIRED', run_status='EXPIRED')
                save(owner, plan)
                continue
            if strategy(owner) != plan['strategy_settings']:
                plan.update(state='PAUSED', run_status='RULES_CHANGED', reason='Strategy settings changed. Create a new plan.')
                save(owner, plan)
                continue
            if plan['mode'] not in results:
                response = await analyze_all(mode=StrategyMode(plan['mode']), user_id=owner)
                if response.get('is_stale', True):
                    raise ValueError('Only fresh owner-specific analysis can drive automation')
                results[plan['mode']] = response
            analysis = _latest_analysis_for(plan['symbol'], plan['mode'], owner)
            if analysis is None:
                raise ValueError('No current analysis for this watched instrument')
            quality = analysis.trade_signal.trade_quality
            direction = getattr(analysis.trade_plan, 'direction', 'neutral')
            if quality is None or quality.quality_score < plan['minimum_quality']:
                reason = 'Waiting for the minimum setup-quality score'
            elif plan['direction'] != 'either' and direction != plan['direction']:
                reason = 'Waiting for the permitted direction'
            else:
                assessment, _ = execution.assess(analysis, plan['allocation'], plan['risk_pct'], owner)
                reason = '; '.join(assessment['gateway_reasons']) if not assessment['approved'] else None
            plan['last_checked_at'] = datetime.now(timezone.utc).isoformat()
            if reason:
                plan.update(run_status='WAITING', reason=reason)
                save(owner, plan)
                continue
            if session_reason(plan, datetime.now(timezone.utc)):
                continue
            plan.update(state='FIRING', run_status='SUBMITTING', reason='One-shot execution attempt claimed.', request_id=uuid.uuid4().hex)
            claimed = save(owner, plan)
            decision = execution.execute(analysis, owner, confirm=True, request_id=claimed['request_id'],
                                         allocation=plan['allocation'], risk_pct=plan['risk_pct'], expected_account=plan['account_id'],
                                         before_submit=lambda: verify_plan_before_submission(owner, claimed),
                                         confirm_live=claimed.get('environment') == 'live' and claimed.get('live_authorized') is True)
            claimed.update(state='COMPLETED' if decision.get('order_placed') else 'PAUSED',
                           run_status=decision['status'], reason=decision.get('execution_blocked') or '; '.join(decision.get('gateway_reasons', [])))
            if decision['status'] in ('SUBMITTING', 'NEEDS_REVIEW'):
                claimed['state'] = 'NEEDS_REVIEW'
            save(owner, claimed)
        except ClientError as exc:
            if exc.response['Error']['Code'] != 'ConditionalCheckFailedException':
                raise
        except Exception as exc:
            current = storage.get(owner, f"PLAN#{plan['plan_id']}")
            if current and current['state'] in ('ARMED', 'FIRING'):
                current.update(run_status='BLOCKED', reason=str(exc), last_checked_at=datetime.now(timezone.utc).isoformat())
                if current['state'] == 'FIRING':
                    current.update(state='NEEDS_REVIEW', run_status='NEEDS_REVIEW', reason='Attempt interrupted. Check Activity and OANDA before creating another plan.')
                save(owner, current)
    return {'status': 'CHECKED', 'armed_plans_checked': len(candidates)}
