"""Capital.com demo execution adapter.

Implements the same module contract as practice_broker.py so the shared
plan → arm → gateway → durable-attempt pipeline can target the configured
Capital DEMO account. Scope and limits of this phase:

- Demo account only (fixed demo origin; environment is always 'practice').
- Entries only: market positions opened with broker-held stopLevel and
  profitLevel. Position management, campaigns and in-app closes are not
  implemented (management_enabled() is False for this broker).
- Explicit internal-symbol → EPIC allowlist (CAPITAL_DEMO_EPIC_MAP); the
  market-search endpoint is never an execution allowlist.
- USD-quoted instruments only; no implicit currency conversion.
- 'size' is expressed in contracts: conversion = contract size (lotSize),
  so computed intent units map 1:1 onto the submitted contract size.
- No broker-side client-order ID: an uncertain submission outcome stays
  NEEDS_REVIEW and must be reconciled manually in the Capital demo account.
"""

import hashlib
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from domain.constants import EXEC_MAX_QUOTE_AGE_SECONDS, CAPITAL_DEMO_EPIC_MAP
from domain.trading.practice import finite_positive, open_risk_amount, account_risk_pct
from . import capital_broker as capital, execution_diagnostics as diagnostics
from .models import BrokerTradeStatus


def configuration() -> tuple:
    capital.execution_client()
    return os.environ['CAPITAL_DEMO_ACCOUNT_ID'], 'capital-demo'


def instrument_name(symbol: str) -> str:
    epic = CAPITAL_DEMO_EPIC_MAP.get(str(symbol).upper())
    if not epic:
        raise ValueError('No reviewed Capital demo EPIC mapping exists for this instrument')
    return epic


def _client():
    return capital.execution_client()


def _stamp(value):
    stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def require_fresh_quote(quote):
    try:
        stamp = _stamp(quote['time'])
    except (KeyError, TypeError, ValueError):
        raise ValueError('Broker quote UTC timestamp is unavailable or invalid') from None
    now = datetime.now(timezone.utc)
    age = (now - stamp).total_seconds()
    if not 0 <= age <= EXEC_MAX_QUOTE_AGE_SECONDS:
        logging.getLogger(__name__).warning(
            'Capital demo quote freshness rejected: epic=%s quote_utc=%s checked_utc=%s age_seconds=%.3f max_age_seconds=%s',
            quote.get('instrument'), stamp.isoformat(), now.isoformat(), age, EXEC_MAX_QUOTE_AGE_SECONDS)
        if age < 0:
            raise ValueError('Broker quote UTC timestamp is in the future; arming remains blocked')
        raise ValueError(f'Broker price is stale (quote age {age:.1f}s; maximum {EXEC_MAX_QUOTE_AGE_SECONDS}s). Wait for a fresh broker quote.')


def _state_token(status, positions):
    payload = json.dumps({'balance': status['balance'], 'margin': status['margin_available'],
                          'upl': status['unrealized_pl'],
                          'positions': sorted((row['position']['dealId'], row['position'].get('size'),
                                               row['position'].get('stopLevel'), row['position'].get('profitLevel'))
                                              for row in positions)},
                         sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def _state():
    client = _client()
    account = client.read('/accounts')
    balance = account.get('balance') or {}
    rows = client.read('/positions').get('positions')
    if not isinstance(rows, list):
        raise ValueError('Capital demo position list is unavailable')
    status = {'account_id': str(account['accountId']), 'environment': 'practice', 'currency': 'USD',
              'balance': float(balance['balance']), 'equity': finite_positive(balance['balance']),
              'unrealized_pl': float(balance.get('profitLoss') or 0.0), 'margin_available': float(balance['available']),
              'open_trade_count': len(rows), 'pending_order_count': 0}
    return status, rows, _state_token(status, rows)


def account_status() -> dict:
    status, _, token = _state()
    return {**status, 'last_transaction_id': token}


def _contract_size(detail):
    instrument = detail.get('instrument') or {}
    if instrument.get('currency') != 'USD':
        raise ValueError('Only USD-quoted Capital demo markets are executable; no currency conversion is assumed')
    return finite_positive(instrument.get('contractSize') or instrument.get('lotSize'))


def _metadata(detail):
    instrument = detail.get('instrument') or {}
    snap = detail.get('snapshot') or {}
    rules = detail.get('dealingRules') or {}

    def rule(name):
        return (rules.get(name) or {}).get('value')

    increment = Decimal(str(finite_positive(rule('minSizeIncrement'))))
    exponent = increment.as_tuple().exponent
    if exponent > 0 or increment != Decimal(1).scaleb(exponent):
        raise ValueError('Unsupported Capital demo size increment; cannot quantize deal size')
    precision = snap.get('decimalPlaces')
    if precision is None:
        precision = max(-Decimal(str(snap[key])).as_tuple().exponent for key in ('bid', 'offer'))
    margin = finite_positive(instrument.get('marginFactor'))
    if instrument.get('marginFactorUnit') == 'PERCENTAGE':
        margin /= 100.0
    return {'displayPrecision': int(precision), 'tradeUnitsPrecision': -exponent,
            'minimumTradeSize': finite_positive(rule('minDealSize')),
            'maximumOrderUnits': finite_positive(rule('maxDealSize') or 1e9),
            'marginRate': margin}


def _daily_losses(client):
    now = datetime.now(timezone.utc)
    data = client.read('/history/transactions', params={
        'from': now.replace(hour=0, minute=0, second=0, microsecond=0).strftime('%Y-%m-%dT%H:%M:%S'),
        'to': now.strftime('%Y-%m-%dT%H:%M:%S'), 'pageSize': '1000'})
    rows = data.get('transactions')
    if not isinstance(rows, list):
        raise ValueError('Capital demo daily transaction history is unavailable')
    losses = []
    for row in rows:
        kind = str(row.get('transactionType') or row.get('type') or '')
        if 'profitAndLoss' in row:
            losses.append(float(row['profitAndLoss']))
        elif kind == 'DEAL':
            raise ValueError('Capital demo trading transactions are missing P&L data')
    return losses


def _closed_recently(client, deal_id):
    now = datetime.now(timezone.utc)
    data = client.read('/history/activity', params={
        'from': (now - timedelta(days=2)).strftime('%Y-%m-%dT%H:%M:%S'),
        'to': now.strftime('%Y-%m-%dT%H:%M:%S'), 'detailed': 'true'})
    for item in data.get('activities') or []:
        if item.get('dealId') == deal_id and (item.get('activityType') == 'POSITION_CLOSE' or item.get('status') == 'DELETED'):
            return True
    return False


def _execution_market(data, epic, allow_details=True, search_results=False):
    prefix = f'Capital demo execution quote for {epic}'
    with diagnostics.stage('quote_format'):
        if 'markets' in data and 'marketDetails' in data:
            raise ValueError(f'{prefix}: ambiguous broker response contains both market lists')
        detailed = allow_details and not search_results and 'marketDetails' in data
        markets = data.get('marketDetails' if detailed else 'markets')
        if not isinstance(markets, list):
            raise ValueError(f'{prefix}: missing market list in broker response')
        if search_results:
            if any(not isinstance(row, dict) for row in markets):
                raise ValueError(f'{prefix}: invalid market row in broker response')
        else:
            if len(markets) != 1:
                instruments = [row.get('instrument') if detailed else row for row in markets if isinstance(row, dict)]
                matches = sum(isinstance(row, dict) and row.get('epic') == epic for row in instruments)
                raise ValueError(f'{prefix}: returned {len(markets)} markets; {matches} exact EPIC matches. Exactly one market is required; no substitute was selected.')
            market = markets[0]
            if not isinstance(market, dict):
                raise ValueError(f'{prefix}: invalid market row in broker response')
            if detailed:
                instrument, snap = market.get('instrument'), market.get('snapshot')
                if not isinstance(instrument, dict) or not isinstance(snap, dict):
                    raise ValueError(f'{prefix}: invalid detailed market row in broker response')
                _contract_size(market)
                market = {**snap, 'epic': instrument.get('epic')}
    with diagnostics.stage('quote_identity'):
        candidates = markets if search_results else [market]
        for row in candidates:
            returned_epic = row.get('epic')
            if not isinstance(returned_epic, str) or not re.fullmatch(capital.EPIC_PATTERN, returned_epic):
                raise ValueError(f'{prefix}: missing or invalid EPIC in broker response')
        if search_results:
            matches = [row for row in markets if row['epic'] == epic]
            if len(matches) != 1:
                raise ValueError(f'{prefix}: returned {len(markets)} markets; {len(matches)} exact EPIC matches. Exactly one exact EPIC match is required; no substitute was selected.')
            market = matches[0]
        if market['epic'] != epic:
            raise ValueError(f'{prefix}: broker returned a different EPIC. Verify the reviewed mapping; no substitute was selected.')
    with diagnostics.stage('quote_tradeability'):
        if market.get('marketStatus') != 'TRADEABLE' or market.get('delayTime') != 0:
            raise ValueError(f'{epic} does not have a tradeable, non-delayed broker quote')
    with diagnostics.stage('quote_prices'):
        try:
            bid, offer = (finite_positive(market.get(field)) for field in ('bid', 'offer'))
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f'{prefix}: missing or invalid executable bid/offer') from None
    return {**market, 'bid': bid, 'offer': offer}


def snapshot(symbol: str) -> dict:
    with diagnostics.stage('broker_account'):
        client = _client()
        status, positions, token = _state()
    with diagnostics.stage('pending_orders'):
        pending = client.read('/workingorders').get('workingOrders')
        if not isinstance(pending, list):
            raise ValueError('Pending-order snapshot is unavailable on the selected Capital demo account')
        if pending:
            raise ValueError('Unmanaged pending entry orders exist on the selected broker account')
    with diagnostics.stage('instrument_mapping'):
        epic = instrument_name(symbol)
    with diagnostics.stage('contract_rules'):
        epics = sorted({epic, *(row['market']['epic'] for row in positions)})
        details = {name: client.read(f'/markets/{name}') for name in epics}
        conversions = {name: _contract_size(detail) for name, detail in details.items()}
        snap = details[epic].get('snapshot') or {}
        if snap.get('marketStatus') != 'TRADEABLE':
            raise ValueError(f'{epic} is not currently tradeable')
        metadata = _metadata(details[epic])
    with diagnostics.stage('quote_lookup'):
        response = client.read('/markets', params={'epics': epic})
    market = _execution_market(response, epic)
    if 'marketDetails' in response and market.get('updateTimeUTC') is None:
        with diagnostics.stage('quote_lookup'):
            response = client.read('/markets', search=epic)
        market = _execution_market(response, epic, allow_details=False, search_results=True)
    quote = {'instrument': epic, 'bids': [{'price': str(market['bid'])}],
             'asks': [{'price': str(market['offer'])}],
             'time': market.get('updateTimeUTC'), 'status': 'tradeable'}
    with diagnostics.stage('quote_freshness'):
        require_fresh_quote(quote)
    with diagnostics.stage('account_risk_snapshot'):
        risks, trades = [], []
        for row in positions:
            pos, market = row['position'], row['market']
            size = finite_positive(pos['size']) * (1 if pos.get('direction') == 'BUY' else -1)
            stop = pos.get('stopLevel')
            if stop is None:
                raise ValueError('An open trade has no active protective stop')
            risks.append(open_risk_amount(finite_positive(market['bid'] if size > 0 else market['offer']),
                                          stop, size, conversions[market['epic']]))
            trades.append(pos)
        losses = _daily_losses(client)
        current, refreshed, _ = _state()
        if _state_token(current, refreshed) != token:
            raise ValueError('Account changed during risk evaluation; retry with a fresh snapshot')
    return {**status, 'instrument': epic, 'metadata': metadata, 'quotes': quote,
            'conversion': conversions[epic], 'open_symbols': tuple(row['market']['epic'] for row in positions),
            'open_trades': trades, 'open_risk_amounts': risks,
            'aggregate_risk_pct': account_risk_pct(risks, status['equity']), 'daily_losses': losses,
            'last_transaction_id': token}


def submit(intent: dict, snapshot_data: dict, request_id: str) -> dict:
    client = _client()
    status, positions, token = _state()
    if token != snapshot_data['last_transaction_id']:
        raise ValueError('Account changed before submission; order was not submitted')
    require_fresh_quote(snapshot_data['quotes'])
    metadata = snapshot_data['metadata']
    precision = int(metadata['displayPrecision'])
    quantum = Decimal(1).scaleb(-precision)
    for key in ('stop_loss', 'take_profit'):
        value = Decimal(str(intent[key]))
        if value != value.quantize(quantum):
            raise ValueError('Canonical stop/target precision is incompatible with this instrument')
    size = Decimal(str(intent['units']))
    body = {'epic': snapshot_data['instrument'],
            'direction': 'BUY' if intent['direction'] == 'long' else 'SELL',
            'size': format(size, 'f'), 'orderType': 'MARKET', 'forceOpen': True, 'guaranteedStop': False,
            'stopLevel': format(Decimal(str(intent['stop_loss'])).quantize(quantum), 'f'),
            'profitLevel': format(Decimal(str(intent['take_profit'])).quantize(quantum), 'f')}
    created = client.write('POST', '/positions', body)
    reference = created.get('dealReference')
    if not reference:
        raise RuntimeError('Broker submission outcome is uncertain; reconcile the Capital demo account manually')
    confirm = client.read(f'/confirms/{reference}')
    if confirm.get('dealStatus') != 'ACCEPTED' or not confirm.get('dealId'):
        return {'orderCancelTransaction': {'id': reference, 'reason': confirm.get('reason') or 'REJECTED'}}
    if confirm.get('epic') not in (None, snapshot_data['instrument']):
        raise RuntimeError('Broker confirmation does not match the submitted market; reconcile the Capital demo account')
    deal_id = str(confirm['dealId'])
    result = {'orderFillTransaction': {'id': reference, 'tradeOpened': {'tradeID': deal_id}}}
    for row in client.read('/positions').get('positions', []):
        pos = row.get('position') or {}
        if pos.get('dealId') == deal_id:
            if pos.get('stopLevel') is not None:
                result['stopLossOrderTransaction'] = {'id': f'{reference}-stop'}
            break
    return result


def trade_status(trade_id: str) -> dict:
    if not re.fullmatch(capital.EXECUTION_ID_PATTERN, str(trade_id)):
        raise ValueError('Invalid broker trade identifier')
    client = _client()
    rows = client.read('/positions').get('positions', [])
    match = next((row for row in rows if (row.get('position') or {}).get('dealId') == trade_id), None)
    if match is None:
        if not _closed_recently(client, trade_id):
            raise ValueError('Broker trade identity or state is invalid')
        return BrokerTradeStatus(id=trade_id, state='CLOSED', has_protective_stop=False,
                                 refreshed_at=datetime.now(timezone.utc).isoformat()).model_dump(mode='json')
    pos, market = match['position'], match['market']
    size = float(pos['size']) * (1 if pos.get('direction') == 'BUY' else -1)
    stop, target = pos.get('stopLevel'), pos.get('profitLevel')
    return BrokerTradeStatus(id=trade_id, state='OPEN', instrument=market['epic'],
                             price=str(pos['level']), initialUnits=str(size), currentUnits=str(size),
                             unrealizedPL=str(pos.get('upl', 0)),
                             openTime=pos.get('createdDateUTC') or pos.get('createdDate'),
                             has_protective_stop=stop is not None,
                             stop_loss=str(stop) if stop is not None else None,
                             stop_order_state='PENDING' if stop is not None else None,
                             take_profit=str(target) if target is not None else None,
                             take_profit_state='PENDING' if target is not None else None,
                             refreshed_at=datetime.now(timezone.utc).isoformat()).model_dump(mode='json')


def management_market(symbol, mode=None):
    raise ValueError('Capital demo position management is not implemented')


def request(method, suffix, management=False, **kwargs):
    raise ValueError('Capital demo attempts cannot be reconciled or managed through this endpoint; '
                     'inspect the Capital demo account directly')
