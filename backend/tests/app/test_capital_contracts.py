import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app import capital_exec_broker, execution_diagnostics as diagnostics


@pytest.fixture
def contracts():
    return json.loads((Path(__file__).parents[1] / 'fixtures' / 'capital_markets_official.json').read_text())


def test_official_epics_shape_is_not_the_search_shape(contracts):
    assert 'markets' not in contracts['epics']
    assert 'marketDetails' not in contracts['searchTerm']
    row = contracts['epics']['marketDetails'][0]
    market = capital_exec_broker._execution_market({'marketDetails': [row]}, 'SILVER')
    assert market['epic'] == 'SILVER'
    assert market['bid'] == 24.181
    assert market['offer'] == 24.201
    assert 'updateTimeUTC' not in market
    assert market['updateTime'] == '2022-04-06T13:27:10.153'


def test_official_summary_keeps_utc_and_quote_fields_together(contracts, monkeypatch):
    row = contracts['searchTerm']['markets'][0]
    market = capital_exec_broker._execution_market({'markets': [row]}, 'SILVER', allow_details=False)
    assert market['bid'] == 24.366
    assert market['offer'] == 24.386
    assert market['updateTimeUTC'] == '2022-04-06T13:17:38.477'
    assert market['updateTimeUTC'] != market['updateTime']

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2022, 4, 6, 13, 17, 39, tzinfo=timezone.utc)

    monkeypatch.setattr(capital_exec_broker, 'datetime', Clock)
    capital_exec_broker.require_fresh_quote({'instrument': 'SILVER', 'time': market['updateTimeUTC']})
    with pytest.raises(ValueError):
        capital_exec_broker.require_fresh_quote({'instrument': 'SILVER', 'time': market['updateTime']})


@pytest.mark.parametrize('example', ['searchTerm', 'epics'])
def test_official_multi_market_examples_are_never_auto_selected(contracts, example):
    with pytest.raises(ValueError, match='Exactly one market is required'):
        capital_exec_broker._execution_market(contracts[example], 'SILVER')


def test_contract_drift_is_localized_and_does_not_echo_payload(contracts):
    trace = diagnostics.DiagnosticTrace()
    payload = {'unexpected': contracts['epics'], 'private_field': 'must-not-appear'}
    with trace.scope(), pytest.raises(ValueError) as exc:
        capital_exec_broker._execution_market(payload, 'SILVER')
    assert trace.failure == {'stage': 'quote_format', 'error_code': 'QUOTE_FORMAT_FAILED'}
    assert 'must-not-appear' not in str(exc.value)
    assert 'must-not-appear' not in json.dumps([check.model_dump() for check in trace.checks])


def test_wrong_nested_identity_is_rejected_even_when_other_fields_are_valid(contracts):
    row = copy.deepcopy(contracts['epics']['marketDetails'][0])
    row['instrument']['epic'] = 'NATURALGAS'
    with pytest.raises(ValueError, match='different EPIC'):
        capital_exec_broker._execution_market({'marketDetails': [row]}, 'SILVER')
