import ast
import inspect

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
