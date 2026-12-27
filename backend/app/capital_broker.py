import math
import os
import re
import threading
import time
from datetime import datetime, timezone

import requests

from . import execution_diagnostics as diagnostics

from domain.constants import (CAPITAL_HTTP_TIMEOUT_SECONDS, CAPITAL_SESSION_IDLE_SECONDS,
                              CAPITAL_LOGIN_RETRY_SECONDS, CAPITAL_MARKET_RESULTS_MAX)


DEMO_ORIGIN = 'https://demo-api-capital.backend-capital.com/api/v1'
EPIC_PATTERN = r'^[A-Za-z0-9_-]{1,80}$'
_client = None
_discovery_client = None
_execution_client = None
_client_lock = threading.Lock()

EXECUTION_ID_PATTERN = r'[A-Za-z0-9_-]{1,80}'


class CapitalError(ValueError):
    pass


class SessionExpired(CapitalError):
    pass


def enabled():
    return os.environ.get('CAPITAL_DEMO_ENABLED', '').lower() == 'true'


def execution_enabled():
    return enabled() and os.environ.get('CAPITAL_DEMO_EXECUTION_ENABLED', '').lower() in ('1', 'true', 'yes')


def _config():
    return tuple(os.environ.get(key, '') for key in (
        'CAPITAL_DEMO_API_KEY', 'CAPITAL_DEMO_IDENTIFIER', 'CAPITAL_DEMO_API_PASSWORD', 'CAPITAL_DEMO_ACCOUNT_ID'))


def client(discovery=False):
    global _client, _discovery_client
    if not enabled():
        raise CapitalError('Capital demo read-only connectivity is disabled on the server.')
    config = _config()
    if not all(value.strip() for value in (config[:3] if discovery else config)):
        raise CapitalError('Configure the Capital demo API key, identifier and custom API password for discovery; account-bound reads also require CAPITAL_DEMO_ACCOUNT_ID.')
    with _client_lock:
        if discovery:
            if _discovery_client is None or _discovery_client._config != config:
                _discovery_client = CapitalDemoDiscoveryClient(*config)
            return _discovery_client
        if _client is None or _client._config != config:
            _client = CapitalDemoClient(*config)
        return _client


def execution_client():
    global _execution_client
    if not enabled():
        raise CapitalError('Capital demo connectivity is disabled on the server.')
    config = _config()
    if not all(value.strip() for value in config):
        raise CapitalError('Capital demo execution requires the configured demo API key, identifier, custom API password and account ID.')
    with _client_lock:
        if _execution_client is None or _execution_client._config != config:
            _execution_client = CapitalDemoExecutionClient(*config)
        return _execution_client


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError, OverflowError):
        return None


def market_summary(data):
    return {'epic': data['epic'], 'name': data.get('instrumentName') or data.get('name') or data['epic'],
            'instrument_type': data.get('instrumentType') or data.get('type'), 'market_status': data.get('marketStatus'),
            'bid': number(data.get('bid')), 'offer': number(data.get('offer')), 'lot_size': number(data.get('lotSize')),
            'broker_quote_time': data.get('updateTimeUTC') or data.get('updateTime'), 'delay_time': number(data.get('delayTime'))}


class CapitalDemoClient:
    def __init__(self, api_key, identifier, password, account_id):
        self._config = (api_key, identifier, password, account_id)
        self._tokens = None
        self._last_used = 0
        self._last_login = None
        self._lock = threading.Lock()

    def _permitted(self, method, path):
        return (method, path) == ('POST', '/session') or (method == 'GET' and (
            path in ('/session', '/accounts', '/positions', '/markets') or re.fullmatch(r'/markets/[A-Za-z0-9_-]{1,80}', path)))

    def _send(self, method, path, body=None, params=None):
        diagnostics.require_broker_operation(method, path, capital=True)
        if not self._permitted(method, path):
            raise CapitalError('Capital integration is read-only; this endpoint is not permitted.')
        headers = {'X-CAP-API-KEY': self._config[0], 'Accept': 'application/json'}
        if self._tokens:
            headers.update({'CST': self._tokens[0], 'X-SECURITY-TOKEN': self._tokens[1]})
        try:
            response = requests.request(method, DEMO_ORIGIN + path, headers=headers, json=body, params=params,
                                        timeout=diagnostics.request_timeout(CAPITAL_HTTP_TIMEOUT_SECONDS), allow_redirects=False)
        except requests.RequestException:
            raise CapitalError('Capital demo request failed; no broker response is confirmed.') from None
        if response.status_code == 401:
            if method == 'GET':
                raise SessionExpired('Capital demo session expired; refresh after the authentication cooldown.')
            raise CapitalError('Capital demo authentication failed; check the API key, identifier and custom API password.')
        if response.status_code == 429:
            raise CapitalError('Capital demo rate limit reached. Wait before refreshing.')
        if response.status_code != 200:
            raise CapitalError(f'Capital demo returned HTTP {response.status_code}; no trading action was attempted.')
        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError()
        except ValueError:
            raise CapitalError('Capital demo returned an invalid response.') from None
        return data, response.headers

    def _authenticate(self):
        now = time.monotonic()
        if self._last_login is not None and now - self._last_login < CAPITAL_LOGIN_RETRY_SECONDS:
            raise CapitalError('Capital demo authentication cooldown is active. Wait before refreshing.')
        self._last_login = now
        self._tokens = None
        data, headers = self._send('POST', '/session', {
            'identifier': self._config[1], 'password': self._config[2], 'encryptedPassword': False})
        tokens = (headers.get('CST'), headers.get('X-SECURITY-TOKEN'))
        if not all(tokens):
            raise CapitalError('Capital demo did not return the required session tokens.')
        return data, tokens

    def _login(self):
        data, tokens = self._authenticate()
        if str(data.get('currentAccountId', '')) != self._config[3]:
            raise CapitalError('Capital active demo account does not match CAPITAL_DEMO_ACCOUNT_ID. Use Discover demo accounts to verify the API account ID; this app will not switch accounts.')
        if data.get('currencyIsoCode') != 'USD' or data.get('accountType') != 'CFD':
            raise CapitalError('This initial Capital integration requires a USD demo CFD account.')
        self._tokens = tokens
        self._last_used = time.monotonic()

    def _verify_session(self, expected_account=None):
        data, _ = self._send('GET', '/session')
        if str(data.get('accountId', '')) != (self._config[3] if expected_account is None else expected_account):
            self._tokens = None
            raise CapitalError('Capital session account changed. No account data can be trusted until configuration is reviewed.')

    def _read_permitted(self, path):
        return path in ('/accounts', '/positions', '/markets') or re.fullmatch(r'/markets/[A-Za-z0-9_-]{1,80}', path)

    def read(self, path, search=None, params=None):
        if not self._read_permitted(path):
            raise CapitalError('Capital integration is read-only; this endpoint is not permitted.')
        merged = dict(params or {})
        if search is not None:
            merged['searchTerm'] = search
        return self._request('GET', path, params=merged or None)

    def _request(self, method, path, body=None, params=None):
        with self._lock:
            for attempt in range(2):
                try:
                    if not self._tokens or time.monotonic() - self._last_used >= CAPITAL_SESSION_IDLE_SECONDS:
                        self._login()
                    self._verify_session()
                    accounts, _ = self._send('GET', '/accounts')
                    matches = [row for row in accounts.get('accounts', []) if str(row.get('accountId', '')) == self._config[3]]
                    if len(matches) != 1 or matches[0].get('currency') != 'USD' or matches[0].get('accountType') != 'CFD' or matches[0].get('status') != 'ENABLED':
                        self._tokens = None
                        raise CapitalError('Configured Capital USD demo CFD account is unavailable or its account details changed.')
                    if method == 'GET' and path == '/accounts':
                        result = matches[0]
                    else:
                        result, _ = self._send(method, path, body=body, params=params)
                    self._verify_session()
                    self._last_used = time.monotonic()
                    return result
                except SessionExpired:
                    self._tokens = None
                    if attempt:
                        raise CapitalError('Capital demo session could not be renewed. Review credentials and refresh later.') from None

    def context(self):
        return {'account_id': self._config[3], 'currency': 'USD', 'checked_at': datetime.now(timezone.utc).isoformat()}

    def account(self):
        account = self.read('/accounts')
        balance = account.get('balance') or {}
        return {**self.context(), 'enabled': True, 'connected': True, 'account_type': account.get('accountType'),
                'account_status': account.get('status'), **{key: number(balance.get(source)) for key, source in (
                    ('balance', 'balance'), ('deposit', 'deposit'), ('profit_loss', 'profitLoss'), ('available', 'available'))}}

    def markets(self, search):
        data = self.read('/markets', search=search)
        rows = data.get('markets')
        if not isinstance(rows, list):
            raise CapitalError('Capital demo market list is unavailable; no mappings were inferred.')
        return {**self.context(), 'markets': [market_summary(row) for row in rows[:CAPITAL_MARKET_RESULTS_MAX]],
                'truncated': len(rows) > CAPITAL_MARKET_RESULTS_MAX}

    def market(self, epic):
        if not re.fullmatch(EPIC_PATTERN, epic):
            raise CapitalError('Invalid Capital market EPIC.')
        data = self.read(f'/markets/{epic}')
        instrument, snapshot, rules = data.get('instrument') or {}, data.get('snapshot') or {}, data.get('dealingRules') or {}
        if instrument.get('epic') != epic:
            raise CapitalError('Capital demo market response does not match the requested EPIC.')
        def rule(key):
            value = rules.get(key) or {}
            return {'unit': value.get('unit'), 'value': number(value.get('value'))}
        return {**self.context(), 'market': market_summary({**instrument, **snapshot}),
                'instrument_currency': instrument.get('currency'), 'margin_factor': number(instrument.get('marginFactor')),
                'margin_factor_unit': instrument.get('marginFactorUnit'), 'opening_hours': instrument.get('openingHours') or {},
                **{key: rule(source) for key, source in (('min_deal_size', 'minDealSize'), ('max_deal_size', 'maxDealSize'),
                    ('min_size_increment', 'minSizeIncrement'), ('min_stop_or_profit_distance', 'minStopOrProfitDistance'))}}

    def positions(self):
        data = self.read('/positions')
        rows = data.get('positions')
        if not isinstance(rows, list):
            raise CapitalError('Capital demo position list is unavailable; absence of positions is not confirmed.')
        positions = []
        for row in rows:
            position, market = row.get('position') or {}, row.get('market') or {}
            positions.append({'deal_id': position['dealId'], 'epic': market['epic'], 'name': market.get('instrumentName') or market['epic'],
                              'direction': position['direction'], 'currency': position.get('currency'),
                              'market_status': market.get('marketStatus'), 'broker_quote_time': market.get('updateTimeUTC') or market.get('updateTime'),
                              **{key: number(position.get(source)) for key, source in (('size', 'size'), ('entry_price', 'level'),
                                  ('stop_loss', 'stopLevel'), ('take_profit', 'profitLevel'), ('unrealized_pl', 'upl'))}})
        return {**self.context(), 'positions': positions}


class CapitalDemoDiscoveryClient(CapitalDemoClient):
    def _send(self, method, path, body=None, params=None):
        if (method, path) not in (('POST', '/session'), ('GET', '/session'), ('GET', '/accounts')):
            raise CapitalError('Capital account discovery permits session and account metadata only.')
        return super()._send(method, path, body=body, params=params)

    def discover(self):
        with self._lock:
            try:
                data, tokens = self._authenticate()
                active = data.get('currentAccountId')
                if not isinstance(active, str) or not active.strip():
                    raise CapitalError('Capital demo did not identify its active account.')
                self._tokens = tokens
                self._verify_session(active)
                data, _ = self._send('GET', '/accounts')
                rows = data.get('accounts')
                if not isinstance(rows, list) or not rows:
                    raise CapitalError('Capital demo account catalogue is unavailable.')
                accounts = [{'account_id': row['accountId'], 'name': row.get('accountName'), 'currency': row['currency'],
                             'account_type': row['accountType'], 'status': row['status'], 'preferred': row.get('preferred', False),
                             'active': row['accountId'] == active} for row in rows]
                ids = [row['account_id'] for row in accounts]
                if len(ids) != len(set(ids)) or ids.count(active) != 1:
                    raise CapitalError('Capital demo account catalogue is inconsistent with the active session.')
                self._verify_session(active)
                return {'checked_at': datetime.now(timezone.utc).isoformat(), 'configured_account_id': self._config[3] or None,
                        'active_account_id': active, 'accounts': accounts}
            finally:
                self._tokens = None


class CapitalDemoExecutionClient(CapitalDemoClient):
    """Demo client that additionally permits account-bound demo order writes.

    All write paths remain gated by CAPITAL_DEMO_EXECUTION_ENABLED; the
    default read-only client is untouched.
    """
    def _read_permitted(self, path):
        return super()._read_permitted(path) or path in ('/workingorders', '/history/transactions', '/history/activity') \
            or re.fullmatch(rf'/(confirms|positions)/{EXECUTION_ID_PATTERN}', path)

    def _permitted(self, method, path):
        if super()._permitted(method, path) or (method == 'GET' and self._read_permitted(path)):
            return True
        if (method, path) == ('POST', '/positions') or \
                (method == 'DELETE' and re.fullmatch(rf'/positions/{EXECUTION_ID_PATTERN}', path)):
            if not execution_enabled():
                raise CapitalError('Capital demo execution is disabled on the server; only read-only calls are permitted.')
            return True
        return False

    def write(self, method, path, body=None):
        if (method, path) != ('POST', '/positions') and not \
                (method == 'DELETE' and re.fullmatch(rf'/positions/{EXECUTION_ID_PATTERN}', path)):
            raise CapitalError('Capital demo execution permits market position open/close only.')
        return self._request(method, path, body=body)
