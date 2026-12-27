import ast
import asyncio
import inspect
from unittest.mock import AsyncMock, Mock

import pytest

from app import main
from app.analyzers import volatility_analyzer as analyzer


@pytest.mark.parametrize('direction,stop,target', [('bullish', 5970, 6060), ('bearish', 6030, 5940)])
def test_explicit_saved_defaults_are_not_overridden_by_extreme_regime(monkeypatch, direction, stop, target):
    monkeypatch.setattr(analyzer, 'calculate_atr', lambda *args, **kwargs: 20)
    monkeypatch.setattr(analyzer, '_calc_volatility_regime', lambda *args: (95, 'EXTREME', 0, 50, 'Extreme'))
    result = analyzer.analyze_volatility_and_risk(None, 6000, direction, 1.5, 3, adaptive_multipliers=False)
    assert result.stop_loss == stop
    assert result.take_profit == target


def test_both_main_analysis_passes_receive_saved_atr_settings():
    tree = ast.parse(inspect.getsource(main.analyze_instrument_lazy))
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == 'analyze_volatility_and_risk']
    assert len(calls) == 2
    assert all(any(keyword.arg is None and isinstance(keyword.value, ast.Name) and keyword.value.id == 'level_settings'
                   for keyword in call.keywords) for call in calls)
    assignment = next(node for node in ast.walk(tree) if isinstance(node, ast.Assign)
                      and any(isinstance(target, ast.Name) and target.id == 'level_settings' for target in node.targets))
    values = dict(zip([key.value for key in assignment.value.body.keys], assignment.value.body.values))
    assert isinstance(values['atr_multiplier_sl'], ast.Attribute) and values['atr_multiplier_sl'].attr == 'atr_multiplier_sl'
    assert isinstance(values['atr_multiplier_tp'], ast.Attribute) and values['atr_multiplier_tp'].attr == 'atr_multiplier_tp'
    assert values['adaptive_multipliers'].value is False


@pytest.fixture
def saved_strategy(monkeypatch):
    from app import config_loader
    from app.models import StrategySettings
    rules = StrategySettings(conviction_threshold=60, adx_threshold=25, atr_multiplier_tp=2,
                             atr_multiplier_sl=1, portfolio_value=2000, risk_per_trade_percent=5,
                             aggressiveness_mode='aggressive')
    monkeypatch.setattr(config_loader, 'load_config', lambda **kwargs: {'strategy': rules.model_dump()})
    return rules


@pytest.mark.parametrize('field,value', [('conviction_threshold', 70), ('aggressiveness_mode', 'conservative'),
                                       ('atr_multiplier_sl', 1.5), ('atr_multiplier_tp', 3),
                                       ('portfolio_value', 10000), ('risk_per_trade_percent', 1), ('adx_threshold', 30)])
def test_analysis_cache_requires_the_current_saved_strategy(saved_strategy, field, value):
    from domain.constants import EXEC_LEVEL_POLICY_VERSION
    snapshot = saved_strategy.model_dump()
    cached = {'instruments': [{'level_policy_version': EXEC_LEVEL_POLICY_VERSION, 'strategy_settings': snapshot}]}
    assert main._current_analysis_cache(cached, saved_strategy)
    cached['instruments'][0]['strategy_settings'] = {**snapshot, field: value}
    assert not main._current_analysis_cache(cached, saved_strategy)
    cached['instruments'][0].pop('strategy_settings')
    assert not main._current_analysis_cache(cached, saved_strategy)


def test_forced_analysis_refresh_is_forwarded_to_the_inner_scan(monkeypatch, saved_strategy):
    monkeypatch.setattr(main.nexus_db, 'is_dynamo_enabled', lambda: False)
    scan = AsyncMock(return_value=([], None, None, None, []))
    monkeypatch.setattr(main, 'run_scheduled_analysis', scan)
    asyncio.run(main.analyze_all(mode='short_term', refresh=True, user_id='settings-user'))
    assert scan.call_args.kwargs['refresh'] is True


@pytest.mark.parametrize('user_id', ['settings-user', 'global_default'])
def test_forced_scan_does_not_read_either_inner_cache(monkeypatch, saved_strategy, user_id):
    from app import config_loader
    cache = Mock(side_effect=AssertionError('Forced refresh read the inner cache'))
    monkeypatch.setattr(main.nexus_db, 'is_dynamo_enabled', lambda: True)
    monkeypatch.setattr(main.nexus_db, 'get_latest_analysis_results', cache)
    monkeypatch.setattr(config_loader, 'get_instruments', Mock(side_effect=ValueError('Fresh scan reached')))
    with pytest.raises(ValueError, match='Fresh scan reached'):
        asyncio.run(main.run_scheduled_analysis(user_id=user_id, refresh=True))
    cache.assert_not_called()


def test_no_fallback_can_serve_analysis_with_different_strategy_rules(monkeypatch, saved_strategy):
    from domain.constants import EXEC_LEVEL_POLICY_VERSION
    cached = {'instruments': [{'level_policy_version': EXEC_LEVEL_POLICY_VERSION,
                              'strategy_settings': {**saved_strategy.model_dump(), 'conviction_threshold': 70}}]}
    monkeypatch.setattr(main.nexus_db, 'is_dynamo_enabled', lambda: True)
    monkeypatch.setattr(main.nexus_db, 'get_latest_analysis_results', lambda *args, **kwargs: cached)
    monkeypatch.setattr(main, 'run_scheduled_analysis', AsyncMock(side_effect=RuntimeError('Provider unavailable')))
    with pytest.raises(main.HTTPException) as exc:
        asyncio.run(main.analyze_all(mode='short_term', user_id='settings-user'))
    assert exc.value.status_code == 503
