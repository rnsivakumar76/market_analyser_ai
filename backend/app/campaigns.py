from datetime import datetime

from domain.constants import MANAGEMENT_POLICY_VERSION, MANAGEMENT_STAGE_R, MANAGEMENT_CAMPAIGN_RISK_PCT
from domain.trading.management import favorable_r, capped_intent, split_units, require_margin, committed_campaign_risk
from . import automation_store as storage, execution_config


def require_policy(plan, armed=False):
    policy = plan.get('management') or {}
    if not policy.get('enabled'):
        return
    if plan.get('management_policy_version') != MANAGEMENT_POLICY_VERSION:
        raise ValueError('Create a new plan to review the current management policy')
    if not execution_config.management_enabled():
        raise ValueError('Position-management server switch is disabled')
    if policy.get('pyramiding') and (not execution_config.campaign_enabled() or plan['risk_pct'] > MANAGEMENT_CAMPAIGN_RISK_PCT):
        raise ValueError('Campaign switch is disabled or campaign risk exceeds its hard cap')
    if armed and plan.get('management_authorized') is not True:
        raise ValueError('Management rules have not been explicitly authorized for this plan')


def prepare(user_id, plan, snapshot, intent, analysis_stamp=None):
    from . import position_manager
    require_policy(plan, armed=True)
    if position_manager.unresolved(user_id):
        raise ValueError('Unresolved management actions block new entries')
    if snapshot['account_id'] != plan['account_id'] or snapshot['currency'] != plan['currency']:
        raise ValueError('Campaign account changed')
    records = sorted([row for row in storage.scoped_listing(user_id, 'ATTEMPT#') if row.get('plan_id') == plan['plan_id']],
                     key=lambda row: row['evaluated_at'])
    if any(row.get('status') not in ('OPEN', 'FILLED') or not row.get('order_placed') for row in records):
        raise ValueError('A previous campaign attempt is not an open confirmed entry; create a new plan')
    stage = len(records)
    policy = plan['management']
    permitted_symbol = None
    trades = {}
    if policy.get('pyramiding'):
        if stage >= len(MANAGEMENT_STAGE_R):
            raise ValueError('Campaign entry stages are exhausted')
        if records:
            owned = {row['trade_id']: row for row in records}
            trades = {str(trade['id']): trade for trade in snapshot['open_trades'] if trade['instrument'] == intent.symbol}
            if set(trades) != set(owned):
                raise ValueError('Manual, unrelated or closed trades prevent this campaign addition')
            first = records[0]
            origin = trades[first['trade_id']]
            entry = float(origin['price'])
            if any(row['intent']['direction'] != intent.direction for row in records):
                raise ValueError('Campaign direction cannot reverse')
            mark = float(snapshot['quotes']['bids' if intent.direction == 'long' else 'asks'][0]['price'])
            if favorable_r(entry, first['intent']['stop_loss'], mark, intent.direction) < MANAGEMENT_STAGE_R[stage]:
                raise ValueError('Waiting for the next favorable campaign threshold')
            latest_trade = trades[records[-1]['trade_id']]
            if not analysis_stamp or not latest_trade.get('openTime') or datetime.fromisoformat(analysis_stamp.replace('Z', '+00:00')) <= datetime.fromisoformat(latest_trade['openTime'].replace('Z', '+00:00')):
                raise ValueError('A new continuation analysis after the previous broker fill is required')
            previous = float(latest_trade['price'])
            if not (mark > previous if intent.direction == 'long' else mark < previous):
                raise ValueError('Campaign additions may never average down')
            for trade in trades.values():
                if not trade.get('stopLossOrder') or trade['stopLossOrder'].get('state') != 'PENDING':
                    raise ValueError('Every campaign leg must retain a broker-held fixed stop')
                original_stop = owned[str(trade['id'])]['intent']['stop_loss']
                stop = float(trade['stopLossOrder']['price'])
                if stop < original_stop if intent.direction == 'long' else stop > original_stop:
                    raise ValueError('A campaign leg stop was widened; further additions are blocked')
            if any(item['kind'] == 'CLOSE' and item['request_id'] in {row['request_id'] for row in records}
                   for item in position_manager.actions(user_id)):
                raise ValueError('Explicit campaign close prevents further additions')
            permitted_symbol = intent.symbol
        committed = committed_campaign_risk([
            {'budgeted_risk': row['intent']['risk_amount'], 'entry': trades[row['trade_id']]['price'],
             'stop': trades[row['trade_id']]['stopLossOrder']['price'], 'units': abs(float(trades[row['trade_id']]['currentUnits']))}
            for row in records], snapshot['conversion'], intent.direction)
        intent = capped_intent(intent, plan['allocation'], plan['risk_pct'], stage, committed,
                               snapshot['metadata']['tradeUnitsPrecision'], snapshot['metadata']['minimumTradeSize'],
                               records[0]['intent']['units'] if records else None)
    elif records:
        raise ValueError('Non-campaign plans permit only one entry')
    relevant = [trade for trade in snapshot['open_trades'] if trade['instrument'] == intent.symbol]
    require_margin(intent, snapshot['conversion'], snapshot['metadata']['marginRate'], snapshot['margin_available'], plan['allocation'],
                   existing_units=sum(abs(float(trade['currentUnits'])) for trade in relevant),
                   existing_entry=max([float(snapshot['quotes']['asks'][0]['price']), *(float(trade['price']) for trade in relevant)]))
    if policy.get('partial_exits'):
        splits = split_units(intent.units, snapshot['metadata']['tradeUnitsPrecision'], snapshot['metadata']['minimumTradeSize'])
    else:
        splits = None
    return intent, permitted_symbol, stage, splits
