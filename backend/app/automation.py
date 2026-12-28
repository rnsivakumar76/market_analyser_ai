import os
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from botocore.exceptions import ClientError

from domain.constants import EXEC_MAX_AUTOMATION_PLANS, EXEC_LEVEL_POLICY_VERSION, MANAGEMENT_POLICY_VERSION, MANAGEMENT_STAGE_WEIGHTS
from . import campaigns, position_manager, execution_diagnostics as diagnostics
from domain.trading.practice import inside_session
from .models import (AutomationPlanRequest, AutomationArmRequest, AutomationDeleteRequest, StrategyMode,
                     PracticeAccountStatus, AutomationPlanStatus, AutomationPlansResponse,
                     PracticeActivityResponse, PracticeExecutionDecision, ManagedActionRequest, ManagedActionStatus, ManagedActionsResponse,
                     AutomationReadinessResponse, TradingOverviewRecords, AutomationEvaluationsResponse)
from .practice_access import get_practice_owner, get_trading_user, trading_environment
from . import automation_store as storage, broker_dispatch as broker, practice_execution as execution, execution_config, position_tracking


router = APIRouter(prefix='/api/automation', tags=['Account-bound trading automation'], dependencies=[Depends(trading_environment)],
                   route_class=diagnostics.DiagnosticRoute)


def strategy(user_id):
    return execution.current_strategy(user_id)


def load_plan(user_id, plan_id):
    if not plan_id.isalnum():
        raise HTTPException(status_code=422, detail='Invalid plan identifier')
    try:
        plan = storage.scoped_get(user_id, f'PLAN#{plan_id}')
    except ValueError:
        raise HTTPException(status_code=404, detail='Plan not found on this account/environment')
    if not plan or plan['state'] == 'DELETED':
        raise HTTPException(status_code=404, detail='Plan not found')
    return plan


def save(user_id, plan):
    with diagnostics.stage('plan_persistence'):
        diagnostics.require_writable()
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
                'management_enabled': execution_config.management_enabled(), 'campaign_enabled': execution_config.campaign_enabled(),
                'storage_ready': bool(os.environ.get('DYNAMODB_TABLE')), 'broker': execution_config.broker(),
                'connection_type': ('Server-configured Capital demo account; credentials never returned to the browser'
                                    if execution_config.broker() == 'capital'
                                    else 'Server-configured OANDA account; credentials never returned to the browser')}
    except Exception as exc:
        return {'connected': False, 'environment': execution_config.environment(), 'execution_enabled': False, 'error': str(exc)}


@router.get('/plans', response_model=AutomationPlansResponse)
def plans(user_id: str = Depends(get_practice_owner)):
    return {'plans': sorted((plan for plan in storage.scoped_listing(user_id, 'PLAN#') if plan['state'] != 'DELETED'),
                            key=lambda plan: plan['updated_at'], reverse=True)}


@router.post('/plans', response_model=AutomationPlanStatus)
def create_plan(body: AutomationPlanRequest, user_id: str = Depends(get_practice_owner)):
    from .config_loader import load_config, get_instruments
    try:
        if sum(plan['state'] in ('DRAFT', 'ARMED', 'ACTIVE', 'FIRING', 'PAUSED') for plan in storage.scoped_listing(user_id, 'PLAN#')) >= EXEC_MAX_AUTOMATION_PLANS:
            raise ValueError('Too many active plans; archive an unused plan first')
        allowed = {item['symbol'].upper() for item in get_instruments(load_config(user_id=user_id))}
        if body.symbol.upper() not in allowed:
            raise ValueError('Add this instrument to your Settings watchlist first')
        status = broker.account_status()
        if body.broker != execution_config.broker():
            raise ValueError('The draft broker does not match the selected broker account')
        if execution_config.broker() == 'capital' and body.management.enabled:
            raise ValueError('Position management and campaigns are not implemented for the Capital demo account')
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
        request['broker'] = execution_config.broker()
        plan = {**request, 'management_policy_version': MANAGEMENT_POLICY_VERSION if body.management.enabled else None,
                'management_authorized': False, 'campaign_stage': 0, 'level_policy_version': EXEC_LEVEL_POLICY_VERSION,
                'plan_id': uuid.uuid4().hex, 'account_id': status['account_id'],
                'currency': status['currency'], 'state': 'DRAFT', 'run_status': 'NOT_ARMED',
                'reason': 'Draft only. No orders can be submitted until explicitly armed.',
                'strategy_settings': rules, 'created_at': datetime.now(timezone.utc).isoformat()}
        return storage.put_plan(user_id, plan)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get('/plans/{plan_id}/evaluations', response_model=AutomationEvaluationsResponse)
def evaluations(plan_id: str, user_id: str = Depends(get_practice_owner)):
    from domain.constants import AUTOMATION_EVALUATION_LIMIT
    load_plan(user_id, plan_id)
    return {'evaluations': storage.plan_evaluations(user_id, plan_id, AUTOMATION_EVALUATION_LIMIT),
            'limit': AUTOMATION_EVALUATION_LIMIT, 'complete_history': False}


def record_evaluation(user_id, plan, stage, checks=None):
    from .models import AutomationEvaluation
    record = AutomationEvaluation(evaluation_id=uuid.uuid4().hex, plan_id=plan['plan_id'], plan_version=plan['version'],
                                  checked_at=datetime.now(timezone.utc).isoformat(), broker=plan.get('broker', 'oanda'),
                                  environment=plan.get('environment', 'practice'), mode=plan['mode'], stage=stage,
                                  request_id=plan.get('request_id'), checks=checks or [])
    storage.put_evaluation(user_id, record.model_dump(mode='json'), plan['account_id'])


def evaluation_checks(plan, analysis):
    signal = analysis.trade_signal
    quality = signal.trade_quality
    direction = getattr(analysis.trade_plan, 'direction', 'neutral')
    checks = [
        {'name': 'Setup quality', 'status': 'unknown' if quality is None or getattr(quality, 'confidence', '') == 'INSUFFICIENT' else 'passed' if quality.quality_score >= plan['minimum_quality'] else 'blocked',
         'detail': f"Observed {getattr(quality, 'quality_score', None)}; required {plan['minimum_quality']}. " + '; '.join(getattr(quality, 'factors', []))},
        {'name': 'Direction', 'status': 'passed' if plan['direction'] == 'either' or direction == plan['direction'] else 'blocked',
         'detail': f"Observed {direction}; allowed {plan['direction']}"},
    ]
    for blocker in getattr(signal, 'entry_blockers', []):
        checks.append({'name': 'Signal rule', 'status': 'blocked', 'detail': blocker})
    return checks


def _require_worker():
    if not os.environ.get('AUTOMATION_RULE_ARN'):
        raise ValueError('The scheduled automation worker has not been deployed')


def _require_activation_state(plan):
    if plan['state'] not in ('DRAFT', 'PAUSED'):
        raise ValueError('Only draft or paused plans may be armed; completed plans are one-shot')


def _require_strategy_match(plan, user_id):
    if strategy(user_id) != plan['strategy_settings']:
        raise ValueError('Strategy settings changed. Create a new plan to review the new rules.')


def _require_snapshot_binding(plan, snapshot):
    if snapshot['account_id'] != plan['account_id'] or snapshot['currency'] != plan['currency']:
        raise ValueError('The broker account changed. Recreate the plan.')
    if plan['allocation'] > snapshot['equity']:
        raise ValueError('Allocation exceeds current broker equity')


def _require_rearm_history(plan, user_id):
    if (plan.get('management') or {}).get('enabled') and any(row.get('plan_id') == plan['plan_id'] for row in storage.scoped_listing(user_id, 'ATTEMPT#')):
        raise ValueError('A plan with an entry attempt cannot be rearmed; create a new plan after review')


def _readiness_rules(plan):
    execution_config.require_plan_binding(plan)
    execution_config.require_level_policy(plan)
    campaigns.require_policy(plan)


def _require_execution_switch():
    if not execution.enabled():
        raise ValueError('Explicit confirmation and the matching server execution switch are required')


def _require_storage():
    if not os.environ.get('DYNAMODB_TABLE'):
        raise ValueError('Durable automation storage is not configured')


def _require_current_plan(user_id, plan):
    if load_plan(user_id, plan['plan_id'])['version'] != plan['version']:
        raise ValueError('The plan changed during readiness verification')


@router.get('/plans/{plan_id}/readiness', response_model=AutomationReadinessResponse)
def plan_readiness(plan_id: str, user_id: str = Depends(get_practice_owner)):
    trace = diagnostics.current_trace() or diagnostics.DiagnosticTrace()
    with trace.scope(), diagnostics.read_only():
        with diagnostics.stage('plan_lookup'):
            plan = load_plan(user_id, plan_id)
        for key, operation in (
            ('storage', _require_storage), ('execution_switch', _require_execution_switch), ('worker', _require_worker),
            ('plan_state', lambda: _require_activation_state(plan)), ('plan_rules', lambda: _readiness_rules(plan)),
            ('strategy', lambda: _require_strategy_match(plan, user_id)),
            ('rearm_history', lambda: _require_rearm_history(plan, user_id)),
        ):
            trace.check(key, operation)
        complete, snapshot = trace.check('broker_snapshot', lambda: broker.snapshot(plan['symbol']))
        if complete:
            trace.check('snapshot_binding', lambda: _require_snapshot_binding(plan, snapshot))
            trace.check('quote_freshness', lambda: broker.require_fresh_quote(snapshot['quotes']))
        else:
            for key in ('broker_account', 'pending_orders', 'instrument_mapping', 'contract_rules', 'quote_lookup',
                        'quote_format', 'quote_identity', 'quote_tradeability', 'quote_prices', 'quote_freshness',
                        'account_risk_snapshot', 'snapshot_binding'):
                if not any(check.stage == key for check in trace.checks):
                    trace.skip(key)
        trace.check('plan_version', lambda: _require_current_plan(user_id, plan))
        trace.skip('authorization', 'Not checked or granted: this request never enables a plan or submits an order.')
        trace.skip('signal_and_order', diagnostics.STAGES['signal_and_order'][1])
        return {'diagnostic_id': trace.diagnostic_id, 'checked_at': datetime.now(timezone.utc).isoformat(),
                'broker': execution_config.broker(), 'environment': execution_config.environment(),
                'plan_id': plan['plan_id'], 'plan_version': plan['version'],
                'prerequisites_passed': not any(check.status == 'failed' for check in trace.checks), 'checks': trace.checks}


@router.post('/plans/{plan_id}/arm', response_model=AutomationPlanStatus)
def arm_plan(plan_id: str, body: AutomationArmRequest, user_id: str = Depends(get_practice_owner)):
    with diagnostics.stage('plan_lookup'):
        plan = load_plan(user_id, plan_id)
    try:
        with diagnostics.stage('authorization'):
            live = execution_config.environment() == 'live'
            if live and (not body.confirm_live or body.account_id != plan['account_id']):
                raise ValueError('Explicit live-money confirmation for this exact account is required')
            if not execution.enabled() or (not live and not body.confirm_practice):
                raise ValueError('Explicit confirmation and the matching server execution switch are required')
            candidate = {**plan, 'live_authorized': body.confirm_live if live else False}
            if (plan.get('management') or {}).get('enabled'):
                if not body.confirm_management:
                    raise ValueError('Explicit review and authorization of management and campaign rules is required')
                campaigns.require_policy(plan)
                candidate['management_authorized'] = True
        with diagnostics.stage('plan_rules'):
            execution_config.require_plan_context(candidate)
        with diagnostics.stage('worker'):
            _require_worker()
        with diagnostics.stage('plan_state'):
            _require_activation_state(plan)
        with diagnostics.stage('strategy'):
            _require_strategy_match(plan, user_id)
        with diagnostics.stage('broker_snapshot'):
            snapshot = broker.snapshot(plan['symbol'])
        with diagnostics.stage('snapshot_binding'):
            _require_snapshot_binding(plan, snapshot)
        with diagnostics.stage('rearm_history'):
            _require_rearm_history(plan, user_id)
        plan['management_authorized'] = candidate.get('management_authorized', False)
        plan.update(live_authorized=live, live_authorized_at=datetime.now(timezone.utc).isoformat() if live else None,
                    state='ARMED', run_status='WAITING', reason=f'Armed for one {execution_config.environment()} entry when all rules pass.',
                    expires_at=(datetime.now(timezone.utc) + timedelta(hours=plan['expires_hours'])).isoformat())
        return save(user_id, plan)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post('/plans/{plan_id}/pause', response_model=AutomationPlanStatus)
def pause_plan(plan_id: str, user_id: str = Depends(get_practice_owner)):
    plan = load_plan(user_id, plan_id)
    if plan['state'] not in ('DRAFT', 'ARMED', 'ACTIVE', 'PAUSED'):
        raise HTTPException(status_code=409, detail='An in-flight or completed attempt cannot be paused. Check Activity and OANDA.')
    plan.update(state='PAUSED', live_authorized=False, run_status='PAUSED', reason='Future checks paused. Existing broker positions are not closed.')
    return save(user_id, plan)


@router.post('/plans/{plan_id}/archive', response_model=AutomationPlanStatus)
def archive_plan(plan_id: str, user_id: str = Depends(get_practice_owner)):
    plan = load_plan(user_id, plan_id)
    if plan['state'] in ('ARMED', 'ACTIVE', 'FIRING'):
        raise HTTPException(status_code=409, detail='Pause this plan before archiving; an in-flight attempt cannot be archived')
    plan.update(state='ARCHIVED')
    return save(user_id, plan)


@router.post('/plans/{plan_id}/delete', response_model=AutomationPlanStatus)
def delete_unused_plan(plan_id: str, body: AutomationDeleteRequest, user_id: str = Depends(get_practice_owner)):
    plan = load_plan(user_id, plan_id)
    if not body.confirm or body.account_id != plan['account_id'] or body.confirm_name != plan['name'] or body.version != plan['version']:
        raise HTTPException(status_code=409, detail='Confirm this exact account, plan name and current plan version before removing it')
    if plan['state'] not in ('DRAFT', 'PAUSED', 'ARCHIVED'):
        raise HTTPException(status_code=409, detail='Only unused draft, paused or archived plans can be removed; pause entries first')
    if plan.get('request_id') or any(row.get('plan_id') == plan_id for row in storage.scoped_listing(user_id, 'ATTEMPT#')):
        raise HTTPException(status_code=409, detail='A plan with execution history cannot be deleted; archive it and retain Activity')
    plan.update(state='DELETED', run_status='DELETED', live_authorized=False, management_authorized=False,
                deleted_at=datetime.now(timezone.utc).isoformat(), reason='Removed from the plan list; audit record retained. No broker operation performed.')
    try:
        return save(user_id, plan)
    except ClientError as exc:
        if exc.response['Error']['Code'] != 'ConditionalCheckFailedException':
            raise
        raise HTTPException(status_code=409, detail='Plan changed before removal; refresh and review its current state') from None


@router.get('/overview', response_model=TradingOverviewRecords)
def overview(user_id: str = Depends(get_practice_owner)):
    with diagnostics.read_only():
        account_id = execution_config.account_id()
        if not account_id:
            raise HTTPException(status_code=422, detail='The selected broker account is not configured')
        saved = [plan for plan in storage.scoped_listing(user_id, 'PLAN#')
                 if plan.get('account_id') == account_id and plan['state'] != 'DELETED']
        decisions = [row for row in execution.history(user_id, limit=100, include_open=True)
                     if row.get('account_id') == account_id]
        return {'broker': execution_config.broker(), 'environment': execution_config.environment(),
                'account_id': account_id, 'retrieved_at': datetime.now(timezone.utc).isoformat(),
                'plans': sorted(saved, key=lambda plan: plan['updated_at'], reverse=True), 'decisions': decisions}


@router.get('/activity', response_model=PracticeActivityResponse)
def activity(user_id: str = Depends(get_practice_owner)):
    decisions = execution.history(user_id, limit=100, include_open=True)
    decisions, _ = position_tracking.refresh_positions(user_id, decisions)
    return {'decisions': decisions}


@router.post('/activity/{request_id}/reconcile', response_model=PracticeExecutionDecision)
def reconcile(request_id: str, user_id: str = Depends(get_practice_owner)):
    try:
        request_id = uuid.UUID(request_id).hex
        decision = storage.scoped_get(user_id, f'ATTEMPT#{request_id}')
        if not decision:
            raise ValueError('Execution attempt not found')
        account_id, _ = broker.configuration()
        if decision.get('environment', 'practice') != execution_config.environment() or decision.get('account_id') != account_id:
            raise ValueError('Account mismatch; check the original OANDA account')
        if decision.get('trade_id'):
            return position_tracking.refresh_trade(user_id, decision, reconcile=True)
        else:
            if execution_config.broker() != 'oanda':
                raise ValueError('Capital demo orders carry no client reference; inspect the Capital demo account and resolve this attempt manually')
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


@router.get('/management/actions', response_model=ManagedActionsResponse)
def managed_actions(user_id: str = Depends(get_practice_owner)):
    return {'actions': position_manager.actions(user_id)}


@router.post('/activity/{request_id}/close', response_model=ManagedActionStatus)
def close_managed_trade(request_id: str, body: ManagedActionRequest, user_id: str = Depends(get_practice_owner)):
    try:
        request_id = uuid.UUID(request_id).hex
        account_id, _ = broker.configuration()
        if not body.confirm or body.account_id != account_id or (execution_config.environment() == 'live' and not body.confirm_live):
            raise ValueError('Explicit close confirmation for this exact account is required')
        return position_manager.perform(user_id, request_id, body.action_id, 'CLOSE')
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post('/management/actions/{action_id}/reconcile', response_model=ManagedActionStatus)
def reconcile_managed_action(action_id: str, user_id: str = Depends(get_practice_owner)):
    try:
        return position_manager.reconcile_action(user_id, uuid.UUID(action_id).hex)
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
    current = storage.scoped_get(user_id, f"PLAN#{plan['plan_id']}")
    if not current or current['state'] != 'FIRING' or current.get('request_id') != plan['request_id']:
        raise ValueError('The plan no longer authorises this submission')
    execution_config.require_plan_context(current)
    if (current.get('management') or {}).get('enabled'):
        campaigns.require_policy(current, armed=True)
    if strategy(user_id) != plan['strategy_settings']:
        raise ValueError('Strategy rules changed before submission')


ACCOUNT_SCOPES = (('oanda', 'practice'), ('oanda', 'live'), ('capital', 'practice'))


async def run_cycle():
    results = {}
    for selected_broker, selected in ACCOUNT_SCOPES:
        key = 'capital' if selected_broker == 'capital' else selected
        with execution_config.use_broker(selected_broker), execution_config.use_environment(selected):
            try:
                blocked = manage_environment()
                if blocked:
                    results[key] = blocked
            except Exception:
                results[key] = {'status': 'BLOCKED', 'reason': 'Account management failed; verify configuration and Activity.'}
    for selected_broker, selected in ACCOUNT_SCOPES:
        key = 'capital' if selected_broker == 'capital' else selected
        if key in results:
            continue
        with execution_config.use_broker(selected_broker), execution_config.use_environment(selected):
            try:
                results[key] = await run_environment_cycle()
            except Exception:
                results[key] = {'status': 'BLOCKED', 'reason': 'Account cycle failed; verify this account configuration and Activity.'}
    status = 'BLOCKED' if any(result['status'] == 'BLOCKED' for result in results.values()) else 'CHECKED'
    return {'status': status, 'environments': results}


def manage_environment():
    owner = os.environ.get('AUTOMATION_OWNER_ID', '')
    if execution_config.management_enabled():
        execution.require_owner(owner)
        try:
            management_result = position_manager.run_cycle(owner) or {}
            if management_result.get('blocked'):
                return {'status': 'BLOCKED', 'reason': 'Position-management checks failed; see execution Activity.',
                        'unmanaged_attempts': management_result['request_ids']}
        except Exception:
            return {'status': 'BLOCKED', 'reason': 'Position management requires review; no new entries permitted.'}
        if position_manager.unresolved(owner):
            return {'status': 'BLOCKED', 'reason': 'Reconcile pending position-management actions before new entries.'}
    return None


async def run_environment_cycle():
    from .main import analyze_all, _latest_analysis_for
    owner = os.environ.get('AUTOMATION_OWNER_ID', '')
    if not execution.enabled():
        return {'status': 'DISABLED'}
    execution.require_owner(owner)
    _, refresh_errors = position_tracking.refresh_positions(owner)
    if refresh_errors:
        return {'status': 'BLOCKED', 'reason': 'Managed-position reconciliation failed; no new entries are permitted.',
                'unrefreshed_attempts': refresh_errors}
    candidates = [plan for plan in storage.scoped_listing(owner, 'PLAN#') if plan['state'] in ('ARMED', 'ACTIVE')]
    results = {}
    for plan in candidates:
        stage = 'policy'
        try:
            if plan.get('level_policy_version') != EXEC_LEVEL_POLICY_VERSION:
                plan.update(state='PAUSED', live_authorized=False, run_status='RULES_CHANGED',
                            reason='Trade-level rules were corrected. Review ATR settings and create a new plan; existing positions are unchanged.')
                record_evaluation(owner, plan, 'policy', [{'name': 'Calculation policy', 'status': 'blocked', 'detail': 'Saved calculation policy is no longer supported'}])
                save(owner, plan)
                continue
            stage = 'account_context'
            execution_config.require_plan_context(plan)
            now = datetime.now(timezone.utc)
            stage = 'session'
            reason = session_reason(plan, now)
            if reason:
                plan.update(reason=reason, run_status='WAITING', last_checked_at=now.isoformat())
                if reason == 'EXPIRED':
                    plan.update(state='EXPIRED', run_status='EXPIRED')
                record_evaluation(owner, plan, 'session', [{'name': 'Session and expiry', 'status': 'blocked', 'detail': reason}])
                save(owner, plan)
                continue
            if strategy(owner) != plan['strategy_settings']:
                plan.update(state='PAUSED', run_status='RULES_CHANGED', reason='Strategy settings changed. Create a new plan.')
                record_evaluation(owner, plan, 'settings', [{'name': 'Saved settings', 'status': 'blocked', 'detail': 'Shared settings differ from the saved snapshot'}])
                save(owner, plan)
                continue
            stage = 'analysis'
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
            checks = evaluation_checks(plan, analysis)
            stage = 'signal'
            if quality is None or getattr(quality, 'confidence', '') == 'INSUFFICIENT' or quality.quality_score < plan['minimum_quality']:
                reason = 'Waiting for the minimum setup-quality score'
            elif plan['direction'] != 'either' and direction != plan['direction']:
                reason = 'Waiting for the permitted direction'
            else:
                extra = {'plan_context': plan} if (plan.get('management') or {}).get('enabled') else {}
                stage = 'execution_assessment'
                assessment, _ = execution.assess(analysis, plan['allocation'], plan['risk_pct'], owner, **extra)
                if not assessment['approved']:
                    checks.extend({'name': 'Execution gate', 'status': 'blocked', 'detail': reason} for reason in assessment['gateway_reasons'])
                reason = '; '.join(assessment['gateway_reasons']) if not assessment['approved'] else None
            checks.append({'name': 'Execution assessment', 'status': 'unknown' if stage == 'signal' else 'blocked' if reason else 'passed',
                           'detail': 'Not run because a prerequisite failed' if stage == 'signal' else 'Assessment rejected entry' if reason else 'Passed at this evaluation; submission rechecks still apply'})
            record_evaluation(owner, plan, stage, checks)
            plan['last_checked_at'] = datetime.now(timezone.utc).isoformat()
            if reason:
                plan.update(run_status='WAITING', reason=reason)
                save(owner, plan)
                continue
            if session_reason(plan, datetime.now(timezone.utc)):
                continue
            plan.update(state='FIRING', run_status='SUBMITTING', reason='One-shot execution attempt claimed.', request_id=uuid.uuid4().hex)
            claimed = save(owner, plan)
            stage = 'submission'
            record_evaluation(owner, claimed, stage, [{'name': 'Order attempt', 'status': 'unknown', 'detail': 'Attempt claimed; submission or fill not established. Review linked Activity.'}])
            decision = execution.execute(analysis, owner, confirm=True, request_id=claimed['request_id'],
                                         allocation=plan['allocation'], risk_pct=plan['risk_pct'], expected_account=plan['account_id'],
                                         before_submit=lambda: verify_plan_before_submission(owner, claimed),
                                         confirm_live=claimed.get('environment') == 'live' and claimed.get('live_authorized') is True,
                                         plan_id=claimed['plan_id'])
            claimed.update(state='COMPLETED' if decision.get('order_placed') else 'PAUSED',
                           run_status=decision['status'], reason=decision.get('execution_blocked') or '; '.join(decision.get('gateway_reasons', [])))
            if decision.get('order_placed') and (claimed.get('management') or {}).get('pyramiding'):
                claimed['campaign_stage'] = decision['campaign_stage'] + 1
                if claimed['campaign_stage'] < len(MANAGEMENT_STAGE_WEIGHTS):
                    claimed.update(state='ACTIVE', run_status='WAITING_FOR_ADDITION', reason='Campaign entry confirmed. Further stages require fresh continuation and remaining campaign risk.')
            if decision['status'] in ('SUBMITTING', 'NEEDS_REVIEW'):
                claimed['state'] = 'NEEDS_REVIEW'
            save(owner, claimed)
        except ClientError as exc:
            if exc.response['Error']['Code'] != 'ConditionalCheckFailedException':
                raise
        except Exception as exc:
            record_evaluation(owner, plan, stage, [{'name': 'Worker stage failure', 'status': 'unknown', 'detail': f'Failed during {stage}; no successful evaluation is established. Review plan status and Activity.'}])
            current = storage.scoped_get(owner, f"PLAN#{plan['plan_id']}")
            if current and current['state'] in ('ARMED', 'FIRING'):
                current.update(run_status='BLOCKED', reason=str(exc), last_checked_at=datetime.now(timezone.utc).isoformat())
                if current['state'] == 'FIRING':
                    current.update(state='NEEDS_REVIEW', run_status='NEEDS_REVIEW', reason='Attempt interrupted. Check Activity and OANDA before creating another plan.')
                save(owner, current)
    return {'status': 'CHECKED', 'armed_plans_checked': len(candidates)}
