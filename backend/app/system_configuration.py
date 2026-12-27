import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Response

from . import execution_config, capital_broker, db
from .features import optional_features
from .models import SystemConfigurationItem, SystemTradingConfiguration, SystemConfigurationResponse
from .practice_access import get_practice_owner

router = APIRouter(prefix='/api/system', tags=['Read-only system configuration'])


def item(key, label, active, detail, source=None, presence=False):
    state = ('configured' if active else 'missing') if presence else ('enabled' if active else 'disabled')
    return SystemConfigurationItem(key=key, label=label, state=state, detail=detail, source=source)


def unknown(key, label, detail):
    return SystemConfigurationItem(key=key, label=label, state='not_checked', detail=detail)


def scope_configuration(broker, environment):
    if broker == 'capital' and environment == 'live':
        return SystemTradingConfiguration(broker=broker, environment=environment, supported=False, items=[
            SystemConfigurationItem(key='integration', label='Capital live integration', state='unsupported',
                                    detail='Live Capital trading is not implemented. Demo flags never enable live operations.')])
    with execution_config.use_broker(broker), execution_config.use_environment(environment):
        capital = broker == 'capital'
        entry_key = 'CAPITAL_DEMO_EXECUTION_ENABLED' if capital else ('LIVE_TRADING_ENABLED' if environment == 'live' else 'AUTO_PRACTICE_ENABLED')
        credential_keys = ('CAPITAL_DEMO_API_KEY', 'CAPITAL_DEMO_IDENTIFIER', 'CAPITAL_DEMO_API_PASSWORD', 'CAPITAL_DEMO_ACCOUNT_ID') if capital else (
            ('OANDA_ACCOUNT_ID', 'OANDA_API_TOKEN') if environment == 'live' else ('OANDA_TRADING_ACCOUNT_ID', 'OANDA_TRADING_API_TOKEN'))
        missing_keys = [key for key in credential_keys if not os.environ.get(key, '').strip()]
        credential_detail = ('Missing: ' + ', '.join(missing_keys) + '. ' if missing_keys else '') + 'Presence check only—not credential validity, account identity, currency or broker connectivity. Values are never returned.'
        entries = [item('entry_switch', 'New-entry server switch', execution_config.enabled(),
                        'This permits evaluation only. It does not enable any plan, authorize a trade or establish readiness.', entry_key)]
        if capital:
            entries.append(item('connectivity_switch', 'Capital demo connectivity switch', capital_broker.enabled(),
                                'Required for demo access even when the new-entry switch is on. Does not authenticate a broker connection.', 'CAPITAL_DEMO_ENABLED'))
        elif environment == 'live':
            entries.append(item('live_environment_guard', 'Live broker environment guard', os.environ.get('OANDA_ENVIRONMENT') == 'live',
                                'OANDA live execution also requires OANDA_ENVIRONMENT=live. Practice credentials never fall back to live.', 'OANDA_ENVIRONMENT'))
        entries.extend([
            item('credentials', 'Required broker configuration', not missing_keys,
                 credential_detail, ', '.join(credential_keys), presence=True),
            item('management', 'Position management server switch', execution_config.management_enabled(),
                 'Not implemented for Capital.' if capital else 'Independent of the new-entry switch; plan-specific management authorization is still required. Legacy fallback applies only to the server default environment.',
                 None if capital else f'{environment.upper()}_POSITION_MANAGEMENT_ENABLED / POSITION_MANAGEMENT_ENABLED'),
            item('pyramiding', 'Pyramiding server capability', execution_config.campaign_enabled(),
                 'Not implemented for Capital.' if capital else 'Requires both the management switch and the matching pyramiding switch, plus explicit plan authorization.',
                 None if capital else f'{environment.upper()}_PYRAMIDING_ENABLED / PYRAMIDING_ENABLED'),
            unknown('connection', 'Broker/account verification', 'Not contacted by this screen. Use Execution to check account connectivity and plan readiness.'),
            unknown('plans', 'Plan authorization and entry eligibility', 'Not evaluated here. Plan state, saved rules, session, signal, quote freshness and account risk are checked separately.'),
        ])
        return SystemTradingConfiguration(broker=broker, environment=environment, items=entries)


@router.get('/configuration', response_model=SystemConfigurationResponse)
def configuration(response: Response, user_id: str = Depends(get_practice_owner)):
    response.headers['Cache-Control'] = 'no-store'
    flags = optional_features()
    provider = os.environ.get('DATA_PROVIDER', 'oanda').lower()
    shared = [
        item('storage', 'Durable execution storage', db.is_dynamo_enabled(),
             'DynamoDB table configuration is present only; table connectivity and permissions are not checked.', 'DYNAMODB_TABLE', presence=True),
        item('worker_reference', 'Automation schedule reference', bool(os.environ.get('AUTOMATION_RULE_ARN', '').strip()),
             'A schedule reference is not proof that the rule is enabled or invoking the worker.', 'AUTOMATION_RULE_ARN', presence=True),
        unknown('scheduler', 'Deployed scheduler state', 'Not queried. In particular, a Capital demo entry flag alone does not prove the shared schedule is enabled.'),
        unknown('heartbeat', 'Latest worker execution', 'No heartbeat was read. Review plan last-checked timestamps in Execution.'),
        SystemConfigurationItem(key='provider', label='Shared analysis data provider', state='configured' if provider in ('oanda', 'twelvedata') else 'missing',
                                detail=f'{provider.upper()} selected; provider availability is not checked. Analysis is shared across execution accounts.' if provider in ('oanda', 'twelvedata') else 'The configured provider is unsupported. Review DATA_PROVIDER; no arbitrary environment value is exposed.', source='DATA_PROVIDER'),
    ]
    for name, active in flags.model_dump().items():
        shared.append(item(f'feature_{name}', f'{name.title()} feature flag', active,
                           'Scanner and policy scanning require both Scanner and Policies flags.' if name in ('scanner', 'policies') else 'This controls optional application availability, not trading risk safeguards.',
                           f'FEATURE_{name.upper()}_ENABLED'))
    return SystemConfigurationResponse(checked_at=datetime.now(timezone.utc).isoformat(), shared=shared,
                                       scopes=[scope_configuration(broker, environment) for broker, environment in (
                                           ('oanda', 'practice'), ('oanda', 'live'), ('capital', 'practice'), ('capital', 'live'))])
