import os
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN, ROUND_UP
from urllib.parse import urlsplit

import requests

from domain.constants import EXEC_MAX_QUOTE_AGE_SECONDS
from domain.trading.practice import finite_positive, open_risk_amount, account_risk_pct, transaction_losses
from .oanda_fetcher import OandaFetcher
from .models import BrokerTradeStatus
from . import execution_config, execution_diagnostics as diagnostics


BASE = 'https://api-fxpractice.oanda.com'


def base_url():
    return 'https://api-fxtrade.oanda.com' if execution_config.environment() == 'live' else BASE


class OrderOutcomeUnknown(RuntimeError):
    pass


class BrokerResponseError(RuntimeError):
    def __init__(self, status_code):
        self.status_code = status_code
        super().__init__(f'OANDA broker request failed (HTTP {status_code})')


class BrokerOrderRejected(ValueError):
    pass


def configuration() -> tuple:
    environment = execution_config.environment()
    if environment == 'live':
        if os.environ.get('OANDA_ENVIRONMENT') != 'live':
            raise ValueError('Live execution requires OANDA_ENVIRONMENT=live and matching live credentials')
        account = os.environ.get('OANDA_ACCOUNT_ID', '')
        token = os.environ.get('OANDA_API_TOKEN', '')
    else:
        account = os.environ.get('OANDA_TRADING_ACCOUNT_ID', '')
        token = os.environ.get('OANDA_TRADING_API_TOKEN', '')
    if not account or not token:
        raise ValueError(f'A server-configured OANDA {environment} account is required')
    if '/' in account or '?' in account:
        raise ValueError('Invalid account configuration')
    return account, token


def request(method: str, suffix: str, management=False, **kwargs) -> dict:
    diagnostics.require_broker_operation(method, suffix)
    account, token = configuration()
    if management:
        parts = suffix.split('/')
        if not execution_config.management_enabled() or method != 'PUT' or len(parts) != 4 or parts[1] != 'trades' or not parts[2].isdigit() or parts[3] not in ('orders', 'close'):
            raise ValueError('Position management is disabled or the broker operation is not permitted')
    elif method != 'GET' and not execution_config.enabled():
        raise ValueError('Broker order execution is disabled on the server')
    response = requests.request(method, f'{base_url()}/v3/accounts/{account}{suffix}',
                                headers={'Authorization': f'Bearer {token}'}, timeout=diagnostics.request_timeout(15),
                                allow_redirects=False, **kwargs)
    if not 200 <= response.status_code < 300:
        raise BrokerResponseError(response.status_code)
    return response.json()


def instrument_name(symbol: str) -> str:
    account, token = configuration()
    return OandaFetcher(token, account, execution_config.environment()).get_symbol_mapping(symbol)


def account_status() -> dict:
    account, _ = configuration()
    summary = request('GET', '/summary')['account']
    if summary.get('id') != account:
        raise ValueError('Broker account identity mismatch')
    return {'account_id': account, 'environment': execution_config.environment(), 'currency': summary['currency'],
            'balance': float(summary['balance']), 'equity': finite_positive(summary['NAV']),
            'unrealized_pl': float(summary['unrealizedPL']), 'margin_available': float(summary['marginAvailable']),
            'last_transaction_id': summary['lastTransactionID'],
            'open_trade_count': int(summary['openTradeCount']), 'pending_order_count': int(summary['pendingOrderCount'])}


def require_fresh_quote(quote):
    stamp = datetime.fromisoformat(quote['time'].replace('Z', '+00:00'))
    if stamp.tzinfo is None or not 0 <= (datetime.now(timezone.utc) - stamp).total_seconds() <= EXEC_MAX_QUOTE_AGE_SECONDS:
        raise ValueError('Broker price is stale')


def snapshot(symbol: str) -> dict:
    with diagnostics.stage('broker_account'):
        status = account_status()
    with diagnostics.stage('pending_orders'):
        trades = request('GET', '/openTrades')['trades']
        pending = request('GET', '/pendingOrders')['orders']
        if len(trades) != status['open_trade_count'] or len(pending) != status['pending_order_count']:
            raise ValueError('Open trade/order snapshot is incomplete or changed during evaluation')
        if any(order.get('type') not in ('STOP_LOSS', 'TAKE_PROFIT', 'TRAILING_STOP_LOSS', 'GUARANTEED_STOP_LOSS') for order in pending):
            raise ValueError('Unmanaged pending entry orders exist on the selected broker account')
    with diagnostics.stage('instrument_mapping'):
        instrument = instrument_name(symbol)
    with diagnostics.stage('contract_rules'):
        instruments = request('GET', '/instruments')['instruments']
        metadata = next((item for item in instruments if item['name'] == instrument), None)
        if metadata is None:
            raise ValueError('Instrument is not available on the selected broker account')
    names = sorted({instrument, *(trade['instrument'] for trade in trades)})
    with diagnostics.stage('quote_lookup'):
        prices = request('GET', '/pricing', params={'instruments': ','.join(names), 'includeHomeConversions': 'true'})
    with diagnostics.stage('quote_format'):
        quotes = {price['instrument']: price for price in prices['prices']}
        conversions = {item['currency']: finite_positive(item['accountLoss']) for item in prices.get('homeConversions', [])}
        conversions[status['currency']] = 1.0
    now = datetime.now(timezone.utc)
    for name in names:
        with diagnostics.stage('quote_identity'):
            quote = quotes.get(name)
            if quote is None:
                raise ValueError(f'{name} is not currently tradeable')
        with diagnostics.stage('quote_tradeability'):
            if quote.get('status') != 'tradeable':
                raise ValueError(f'{name} is not currently tradeable')
        with diagnostics.stage('quote_freshness'):
            require_fresh_quote(quote)
        with diagnostics.stage('quote_prices'):
            finite_positive(quote['bids'][0]['price'])
            finite_positive(quote['asks'][0]['price'])
    with diagnostics.stage('account_risk_snapshot'):
        risks = []
        for trade in trades:
            stop = trade.get('stopLossOrder') or trade.get('guaranteedStopLossOrder')
            if not stop or stop.get('state') != 'PENDING':
                raise ValueError('An open trade has no active protective stop')
            name = trade['instrument']
            conversion = conversions.get(name.rsplit('_', 1)[-1])
            if conversion is None:
                raise ValueError('Home-currency conversion unavailable for an open trade')
            units = float(trade['currentUnits'])
            mark = quotes[name]['bids' if units > 0 else 'asks'][0]['price']
            risks.append(open_risk_amount(mark, stop['price'], units, conversion))
        since = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        listing = request('GET', '/transactions', params={'from': since, 'to': now.isoformat(), 'pageSize': 1000})
        pages = listing.get('pages')
        if pages is None or len(pages) > 20:
            raise ValueError('Complete daily transaction history is unavailable')
        transactions = []
        account, _ = configuration()
        for page in pages:
            parsed = urlsplit(page)
            if parsed.scheme != 'https' or parsed.netloc != urlsplit(base_url()).netloc or parsed.path != f'/v3/accounts/{account}/transactions/idrange':
                raise ValueError('Unexpected broker transaction page')
            transactions.extend(request('GET', '/transactions/idrange?' + parsed.query)['transactions'])
        losses = []
        for tx in transactions:
            if tx.get('type') == 'ORDER_FILL':
                losses.extend(transaction_losses(*(float(tx.get(key, 0)) for key in ('pl', 'financing', 'commission', 'guaranteedExecutionFee'))))
            elif tx.get('type') == 'DAILY_FINANCING':
                losses.append(float(tx['financing']))
        current = account_status()
        if current['last_transaction_id'] != status['last_transaction_id']:
            raise ValueError('Account changed during risk evaluation; retry with a fresh snapshot')
        conversion = conversions.get(instrument.rsplit('_', 1)[-1])
        if conversion is None:
            raise ValueError('Home-currency conversion unavailable for the selected instrument')
    return {**status, 'instrument': instrument, 'metadata': metadata, 'quotes': quotes[instrument],
            'conversion': conversion, 'open_symbols': tuple(trade['instrument'] for trade in trades),
            'open_trades': trades, 'open_risk_amounts': risks, 'aggregate_risk_pct': account_risk_pct(risks, status['equity']), 'daily_losses': losses}


def submit(intent: dict, snapshot_data: dict, request_id: str) -> dict:
    latest = account_status()
    if latest['last_transaction_id'] != snapshot_data['last_transaction_id']:
        raise ValueError('Account changed before submission; order was not submitted')
    require_fresh_quote(snapshot_data['quotes'])
    metadata = snapshot_data['metadata']
    precision = int(metadata['displayPrecision'])
    quantum = Decimal(1).scaleb(-precision)
    for key in ('stop_loss', 'take_profit'):
        value = Decimal(str(intent[key]))
        if value != value.quantize(quantum):
            raise ValueError('Canonical stop/target precision is incompatible with this instrument')
    rounding = ROUND_DOWN if intent['direction'] == 'long' else ROUND_UP
    bound = Decimal(str(intent['price_bound'])).quantize(quantum, rounding=rounding)
    units = Decimal(str(intent['units'])) * (1 if intent['direction'] == 'long' else -1)
    order = {'type': 'MARKET', 'instrument': snapshot_data['instrument'], 'units': format(units, 'f'),
             'timeInForce': 'FOK', 'positionFill': 'OPEN_ONLY', 'priceBound': format(bound, 'f'),
             'stopLossOnFill': {'price': f"{intent['stop_loss']:.{precision}f}"},
             'takeProfitOnFill': {'price': f"{intent['take_profit']:.{precision}f}"},
             'clientExtensions': {'id': request_id}}
    try:
        return request('POST', '/orders', json={'order': order})
    except BrokerResponseError as exc:
        if 400 <= exc.status_code < 500 and exc.status_code not in (408, 409, 429):
            raise BrokerOrderRejected(str(exc)) from exc
        raise OrderOutcomeUnknown('Broker submission outcome is uncertain') from exc
    except Exception as exc:
        raise OrderOutcomeUnknown('Broker submission outcome is uncertain') from exc


def management_market(symbol, mode=None):
    from domain.constants import INDICATOR_ATR_PERIOD, MANAGEMENT_EXECUTION_CANDLES
    from domain.indicators.atr import calculate_atr
    instrument = instrument_name(symbol)
    metadata = next((item for item in request('GET', '/instruments', params={'instruments': instrument})['instruments']
                     if item['name'] == instrument), None)
    if not metadata:
        raise ValueError('Instrument metadata unavailable')
    quote = request('GET', '/pricing', params={'instruments': instrument})['prices'][0]
    if quote.get('instrument') != instrument or quote.get('status') != 'tradeable':
        raise ValueError('Managed instrument is not tradeable')
    require_fresh_quote(quote)
    result = {'instrument': instrument, 'metadata': metadata,
              'bid': finite_positive(quote['bids'][0]['price']), 'ask': finite_positive(quote['asks'][0]['price'])}
    if mode:
        interval, duration = MANAGEMENT_EXECUTION_CANDLES[mode]
        candles = request('GET', f'/instruments/{instrument}/candles',
                          params={'granularity': interval, 'price': 'M', 'count': INDICATOR_ATR_PERIOD + 2})['candles']
        candles = [item for item in candles if item.get('complete')]
        if len(candles) < INDICATOR_ATR_PERIOD + 1:
            raise ValueError('Completed execution candles unavailable for trailing')
        stamp = datetime.fromisoformat(candles[-1]['time'].replace('Z', '+00:00'))
        age = (datetime.now(timezone.utc) - stamp).total_seconds()
        if not duration <= age <= duration * 2:
            raise ValueError('Completed execution candles are stale')
        result.update(atr=finite_positive(calculate_atr(*[[float(item['mid'][key]) for item in candles] for key in ('h', 'l', 'c')])),
                      candle_close=finite_positive(candles[-1]['mid']['c']))
    return result


def trade_status(trade_id: str) -> dict:
    if not trade_id.isdigit():
        raise ValueError('Invalid broker trade identifier')
    trade = request('GET', f'/trades/{trade_id}')['trade']
    if str(trade.get('id')) != trade_id or trade.get('state') not in ('OPEN', 'CLOSED', 'CLOSE_WHEN_TRADEABLE'):
        raise ValueError('Broker trade identity or state is invalid')
    stop = trade.get('stopLossOrder') or trade.get('guaranteedStopLossOrder')
    trailing = trade.get('trailingStopLossOrder')
    target = trade.get('takeProfitOrder')
    return BrokerTradeStatus(**{**{key: trade.get(key) for key in ('id', 'state', 'instrument', 'price', 'initialUnits', 'currentUnits',
                                             'unrealizedPL', 'realizedPL', 'financing', 'dividendAdjustment', 'openTime', 'closeTime')},
            'has_protective_stop': bool((stop and stop.get('state') == 'PENDING') or (trailing and trailing.get('state') == 'PENDING')),
            'stop_loss': stop.get('price') if stop and stop.get('state') == 'PENDING' else None,
            'stop_order_state': stop.get('state') if stop else None,
            'take_profit': target.get('price') if target and target.get('state') == 'PENDING' else None,
            'take_profit_state': target.get('state') if target else None,
            'trailing_stop_distance': trailing.get('distance') if trailing and trailing.get('state') == 'PENDING' else None,
            'refreshed_at': datetime.now(timezone.utc).isoformat()}).model_dump(mode='json')
