from datetime import datetime, timezone
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi import FastAPI
import asyncio
from httpx import ASGITransport, AsyncClient


class TestClient:
    __test__ = False

    def __init__(self, app):
        self.app = app

    def post(self, url, **kwargs):
        async def send():
            async with AsyncClient(transport=ASGITransport(app=self.app), base_url='http://test') as client:
                return await client.post(url, **kwargs)
        return asyncio.run(send())

from app import research
from app.models import ReplayRequest, ReplaySession, StrategySettings
from app.practice_access import get_practice_owner


def settings():
    return StrategySettings(conviction_threshold=70, adx_threshold=25, atr_multiplier_tp=3,
                            atr_multiplier_sl=1.5, portfolio_value=10000, risk_per_trade_percent=1)


def candles(n=180, freq='h'):
    return pd.DataFrame({'Open':100.,'High':102.,'Low':98.,'Close':101.,'Volume':1000.},
                        index=pd.date_range('2024-01-01', periods=n, freq=freq, tz='UTC'))


def request():
    return ReplayRequest(symbol='BTC', start='2024-01-05T00:00:00Z', end='2024-01-05T03:00:00Z')


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.include_router(research.router)
    app.dependency_overrides[get_practice_owner] = lambda: 'owner'
    return TestClient(app)


def test_fast_mode_is_research_only_and_simulation_requires_explicit_valid_assumptions():
    from app.models import StrategyMode, AutomationPlanRequest, SimulationSettings
    ReplayRequest(**{**request().model_dump(), 'mode':'intraday_fast_v1'})
    with pytest.raises(ValueError):
        StrategyMode('intraday_fast_v1')
    with pytest.raises(ValueError):
        AutomationPlanRequest(name='Fast',symbol='BTC',allocation=1000,mode='intraday_fast_v1')
    for overrides in ({'acknowledged':False},{'contract_multiplier':0},{'spread':float('nan')},{'unit_step':0}):
        with pytest.raises(ValueError):
            SimulationSettings(**{'acknowledged':True,'contract_multiplier':1,**overrides})


def test_simulated_replay_chunks_preserve_positions_pending_fills_and_frozen_assumptions():
    from app.models import ReplayPoint, ReplayCheck, TradePlan, SimulationSettings, SimulationState
    body=request().model_copy(update={'simulation':SimulationSettings(acknowledged=True,contract_multiplier=1,spread=0,slippage=0)})
    frame=candles()
    plan=TradePlan(direction='long',entry=100,stop_loss=99,take_profit_1=103,take_profit_2=104,take_profit_3=105,
                   risk_reward=1,is_actionable=True,entry_basis='fixture')
    def point(time):
        return ReplayPoint(checked_at=time,price=100,direction='long',quality=80,result='incomplete',trade_plan=plan,
                           checks=[ReplayCheck(name='Execution',status='unknown',detail='Not reconstructed')])
    points=[point(stamp.isoformat()) for stamp in pd.date_range(body.start,body.end,freq='h')]
    whole=research.simulate_replay(body,points,frame,'1h',settings(),body.session,{},'source',1,'baseline')
    split=body.start+pd.Timedelta(minutes=90)
    first_body=body.model_copy(update={'end':split})
    first=research.simulate_replay(first_body,points[:2],frame,'1h',settings(),body.session,{},'source',1,'baseline')
    continuation=body.model_copy(update={'start':split,'exclude_start':True,'simulation_states':{'baseline':SimulationState(**first['state'])}})
    second=research.simulate_replay(continuation,points[2:],frame,'1h',settings(),body.session,{},'source',1,'baseline')
    assert first['trades']+second['trades']==whole['trades']
    assert second['realized_pl']==whole['realized_pl']
    assert all(pd.Timestamp(trade['entry_time']) < pd.Timestamp(body.end) for trade in whole['trades'])
    with pytest.raises(ValueError,match='continuation'):
        research.simulate_replay(continuation,points[2:],frame,'1h',settings(),body.session,{},'changed source',1,'baseline')
    blocked=points[0].model_copy(update={'checks':[ReplayCheck(name='Session',status='blocked',detail='Outside session')]})
    no_entry=research.simulate_replay(body,[blocked],frame,'1h',settings(),body.session,{},'source',1,'baseline')
    assert no_entry['trades']==[]


def test_fast_direction_uses_completed_15m_inputs_with_5m_execution():
    import numpy as np
    windows={key:candles() for key in ('macro','pullback','execution')}
    for key,frame in windows.items():
        values=np.linspace(100,200,len(frame)) if key=='macro' else np.linspace(200,100,len(frame))
        frame['Close']=values;frame['Open']=values+0.1;frame['High']=values+1;frame['Low']=values-1
    signal,plan,strength,quality=research.price_signal(windows,{},settings(),'intraday_fast_v1','BTC')
    assert any('15m tactical direction: Strong downtrend' in reason and '1h context only' in reason for reason in signal.reasons)
    assert quality.model_version=='intraday_momentum_v1'
    assert research.ANALYSIS_TIMEFRAMES['intraday_fast_v1']['execution'][0]=='5min'


def test_replay_requires_owner():
    app = FastAPI()
    app.include_router(research.router)
    response = TestClient(app).post('/api/research/replay', json=request().model_dump(mode='json'))
    assert response.status_code in (401, 403, 503)


def test_completed_candles_only_and_unknown_gates_never_approve(monkeypatch):
    data = {key:candles() for key in ('macro','pullback','execution')}
    frames = {key:('1h',30) for key in data}
    seen = []
    def evaluate(windows, *args):
        seen.append({key:frame.index[-1] for key,frame in windows.items()})
        from app.models import TradePlan
        plan=TradePlan(direction='long',entry=101,stop_loss=99,take_profit_1=103,take_profit_2=104,
                       take_profit_3=105,risk_reward=1,is_actionable=True,entry_basis='fixture')
        return (SimpleNamespace(trade_worthy=True,score=85,execution_state='ready',reasons=['fixture']),
                plan, SimpleNamespace(adx=35.),SimpleNamespace(quality_score=85))
    monkeypatch.setattr(research, 'price_signal', evaluate)
    points = research.replay_points(data,frames,request(),settings(),ReplaySession(start_time='00:00',end_time='23:59'),{})
    assert len(points) == 4
    for point, windows in zip(points,seen):
        assert all(stamp + pd.Timedelta(hours=1) <= pd.Timestamp(point.checked_at) for stamp in windows.values())
        assert point.result == 'incomplete'
        assert any(check.status == 'unknown' for check in point.checks)
    data['execution'].loc[data['execution'].index > pd.Timestamp(request().end),'Close'] = 999
    repeated = research.replay_points(data,frames,request(),settings(),ReplaySession(),{})
    assert [point.price for point in repeated] == [point.price for point in points]


def test_session_block_does_not_hide_other_checks(monkeypatch):
    monkeypatch.setattr(research,'price_signal',lambda *args:(
        SimpleNamespace(trade_worthy=False,score=30,execution_state='wait',reasons=['Not aligned']),
        None, SimpleNamespace(adx=15),SimpleNamespace(quality_score=25)))
    data={key:candles() for key in ('macro','pullback','execution')}
    points=research.replay_points(data,{key:('1h',30) for key in data},request(),settings(),ReplaySession(),{})
    assert len(points[0].checks) == 6
    assert sum(check.status=='blocked' for check in points[0].checks) >= 3


def test_completion_uses_provider_boundaries_not_fixed_calendar_offsets():
    index=pd.DatetimeIndex(['2024-11-01T21:00:00Z','2024-12-01T22:00:00Z','2025-01-01T22:00:00Z'])
    ends=research.candle_ends(index,'1month')
    assert ends[0]==index[1]
    assert ends[1]==index[2]
    assert pd.isna(ends[-1])


def test_invalid_candles_and_duplicate_times_rejected():
    frame=candles()
    with pytest.raises(ValueError): research.prepare_data(pd.concat([frame,frame.iloc[-1:]]))
    frame.iloc[0,frame.columns.get_loc('High')]=90
    with pytest.raises(ValueError,match='OHLC'): research.prepare_data(frame)


def test_request_rejects_risk_override_and_naive_dates(client):
    body=request().model_dump(mode='json')
    body['candidate']={'**':'invalid','risk_per_trade_percent':100}
    assert client.post('/api/research/replay',json=body).status_code == 422
    body=request().model_dump(mode='json'); body['start']='2024-01-05T00:00:00'
    assert client.post('/api/research/replay',json=body).status_code == 422


def test_http_replay_uses_readonly_guard(client, monkeypatch):
    def run(body,user):
        assert research.diagnostics.is_read_only()
        with pytest.raises(ValueError): research.diagnostics.require_writable()
        raise ValueError('No historical coverage')
    monkeypatch.setattr(research,'run_replay',run)
    response=client.post('/api/research/replay?broker=capital&environment=practice',json=request().model_dump(mode='json'))
    assert response.status_code == 422
    assert response.json()['detail']=='No historical coverage'
    assert not research.diagnostics.is_read_only()


def test_apply_preserves_risk_and_requires_current_expected(client,monkeypatch):
    base=settings().model_dump()
    monkeypatch.setattr(research.config_loader,'load_config',lambda **kwargs:{'strategy':base})
    monkeypatch.setattr(research.config_loader,'get_strategy_config',lambda cfg:cfg['strategy'])
    from app import main
    writes=[]
    async def update(value,user_id):
        writes.append((value,user_id));return {'message':'saved'}
    monkeypatch.setattr(main,'update_settings',update)
    expected={key:base[key] for key in research.ReplayParameters.model_fields}
    candidate={**expected,'conviction_threshold':60}
    body={'expected':expected,'candidate':candidate,'confirm':True}
    assert client.post('/api/research/apply',json=body).status_code==200
    assert writes[0][0]['risk_per_trade_percent']==base['risk_per_trade_percent']
    assert writes[0][0]['portfolio_value']==base['portfolio_value']
    assert writes[0][0]['conviction_threshold']==60
    body['expected']['adx_threshold']=20
    assert client.post('/api/research/apply',json=body).status_code==409
    assert len(writes)==1


@pytest.mark.parametrize('direction,support,resistance,fib382,fib618,expected',[
    ('bullish',98,101,99,102,98),('bearish',98,101,99,102,102),
    ('neutral',90,110,91,109,None),('bearish',98,101,99,None,98)])
def test_replay_and_live_share_canonical_reference_entry(direction,support,resistance,fib382,fib618,expected):
    from app.analyzers.trade_plan_builder import reference_entry
    technical=SimpleNamespace(pivot_points=SimpleNamespace(s1=support,r1=resistance),
                              fibonacci=SimpleNamespace(ret_382=fib382,ret_618=fib618))
    assert reference_entry(direction,100,technical)==expected


def test_candidate_price_signal_runs_without_external_context():
    windows={'macro':candles(90,'D'),'pullback':candles(90,'4h'),'execution':candles(90,'h')}
    signal,plan,strength,quality=research.price_signal(windows,{},settings(),'short_term','BTC')
    assert isinstance(signal.score,int)
    assert quality.quality_score >= 0
    assert signal.effective_conviction_threshold is not None


def test_complete_replay_response_is_scoped_and_has_no_writes(client,monkeypatch):
    cfg={'strategy':settings().model_dump(),'instruments':[{'symbol':'BTC'}]}
    monkeypatch.setattr(research.config_loader,'load_config',lambda **kwargs:cfg)
    monkeypatch.setattr(research.config_loader,'get_analysis_params',lambda cfg:{})
    monkeypatch.setattr(research,'ANALYSIS_TIMEFRAMES',{'short_term':{key:('1h',30) for key in ('macro','pullback','execution')}})
    monkeypatch.setattr('app.data_fetcher.fetch_historical_data',lambda *args,**kwargs:candles())
    def forbidden(*args,**kwargs):
        raise AssertionError('Replay must not write or access a broker account')
    monkeypatch.setattr('app.automation_store.put_plan',forbidden)
    monkeypatch.setattr('app.practice_broker.snapshot',forbidden)
    monkeypatch.setattr('app.capital_exec_broker.snapshot',forbidden)
    body=request().model_dump(mode='json')
    body['candidate']={key:getattr(settings(),key) for key in research.ReplayParameters.model_fields}
    body['candidate']['conviction_threshold']=60
    response=client.post('/api/research/replay?broker=capital&environment=practice',json=body)
    assert response.status_code==200,response.text
    result=response.json()
    assert result['broker']=='capital' and result['environment']=='practice'
    assert len(result['baseline_points'])==len(result['candidate_points'])==4
    assert result['read_only'] and not result['order_submitted']
    assert all(len(value)==64 for value in result['dataset_ids'].values())
    assert all(point['result'] in ('blocked','incomplete') for point in result['candidate_points'])
    assert result['coverage']['execution']['completed_warmup_bars'] == 95
    assert result['coverage']['execution']['evaluation_bars'] == 4
    assert result['timeframes']['execution'] == '1h'
    assert result['session_coverage'] == {'total_checks':4,'inside_session':0,'outside_session':4,
        'requested_start_local':'2024-01-05T00:00:00+00:00','requested_end_local':'2024-01-05T03:00:00+00:00',
        'local_dates_with_checks':['2024-01-05'],'local_dates_without_checks':[]}
    assert result['coverage_warnings'][0].startswith('SESSION COVERAGE: 0 of 4')
    assert all(point['effective_conviction_threshold'] is not None for point in result['baseline_points'])
    assert 'effective conviction threshold' in result['baseline_points'][0]['checks'][1]['detail']


def test_saved_snapshot_is_owner_scoped_and_rejects_unsupported_policy(client,monkeypatch):
    monkeypatch.setattr(research.config_loader,'load_config',lambda **kwargs:{'instruments':[{'symbol':'BTC'}]})
    monkeypatch.setattr(research.config_loader,'get_strategy_config',lambda cfg:settings().model_dump())
    lookups=[]
    def lookup(user,plan_id):
        lookups.append((user,plan_id,research.execution_config.broker(),research.execution_config.environment()))
        return {'symbol':'BTC','mode':'short_term','level_policy_version':'unsupported'}
    monkeypatch.setattr('app.automation.load_plan',lookup)
    body=request().model_dump(mode='json');body['plan_id']='source123'
    response=client.post('/api/research/replay?broker=capital&environment=practice',json=body)
    assert response.status_code==422
    assert 'policy' in response.json()['detail']
    assert lookups==[('owner','source123','capital','practice')]


def test_replay_refuses_future_or_oversized_interval(monkeypatch):
    body=request().model_copy(update={'end':datetime(2100,1,1,tzinfo=timezone.utc)})
    with pytest.raises(ValueError,match='past interval'):
        research.run_replay(body,'owner')


def test_history_is_end_anchored_and_partial_interval_is_prominent(client, monkeypatch):
    cfg={'strategy':settings().model_dump(),'instruments':[{'symbol':'BTC'}]}
    monkeypatch.setattr(research.config_loader,'load_config',lambda **kwargs:cfg)
    monkeypatch.setattr(research.config_loader,'get_analysis_params',lambda cfg:{})
    monkeypatch.setattr(research,'ANALYSIS_TIMEFRAMES',{'short_term':{key:('1h',30) for key in ('macro','pullback','execution')}})
    calls=[]
    def fetch(*args,**kwargs):
        calls.append(kwargs)
        return candles(101)
    monkeypatch.setattr('app.data_fetcher.fetch_historical_data',fetch)
    body=request().model_copy(update={'end':datetime(2024,1,7,tzinfo=timezone.utc)})
    result=client.post('/api/research/replay',json=body.model_dump(mode='json'))
    assert result.status_code==200,result.text
    assert all(call['end_date'].year==2024 and call['end_date']>body.end for call in calls)
    assert all(call['days']>=30 for call in calls)
    assert any('PARTIAL COVERAGE' in warning for warning in result.json()['coverage_warnings'])
    assert any('2024-01-06' in warning for warning in result.json()['coverage_warnings'])


def test_momentum_replay_uses_hourly_bias_and_versioned_quality():
    import numpy as np
    from domain.constants import INTRADAY_MOMENTUM_VERSION
    windows={key:candles() for key in ('macro','pullback','execution')}
    for key,frame in windows.items():
        values=np.linspace(100,200,len(frame)) if key=='macro' else np.linspace(200,100,len(frame))
        frame['Close']=values
        frame['Open']=values+0.1
        frame['High']=values+1
        frame['Low']=values-1
    original=research.price_signal(windows,{},settings(),'intraday','BTC')
    candidate=research.price_signal(windows,{},settings(),INTRADAY_MOMENTUM_VERSION,'BTC')
    assert any('uptrend' in reason for reason in original[0].reasons)
    assert any('Hourly tactical direction: Strong downtrend' in reason for reason in candidate[0].reasons)
    assert candidate[3].model_version==INTRADAY_MOMENTUM_VERSION
    assert original[3].model_version=='trade-quality-rules-v1'


def test_strong_conviction_can_have_genuinely_zero_quality():
    from domain.ai.trade_quality import score_trade_quality
    quality=score_trade_quality(direction='bullish',trade_worthy=False,signal_score=87,adx=55,rsi=80,
                                atr_regime='EXTREME',atr_percentile=99,regime='ELEVATED_VOL',pullback_warning=True)
    assert quality.quality_score == 0
    assert quality.confidence.value == 'LOW'
    assert any('Extreme ATR' in factor for factor in quality.factors)
    assert any('Pullback warning' in factor for factor in quality.factors)


@pytest.mark.parametrize('confidence,expected_score,expected_status', [('INSUFFICIENT',None,'unknown'),('LOW',0,'blocked')])
def test_quality_zero_is_distinguished_from_unavailable(monkeypatch,confidence,expected_score,expected_status):
    monkeypatch.setattr(research,'price_signal',lambda *args:(
        SimpleNamespace(trade_worthy=False,score=87,execution_state='conditional',reasons=[],entry_blockers=[]),
        None,SimpleNamespace(adx=55),SimpleNamespace(quality_score=0,confidence=confidence,factors=['Quality factor evidence'])))
    data={key:candles() for key in ('macro','pullback','execution')}
    points=research.replay_points(data,{key:('1h',30) for key in data},request(),settings(),ReplaySession(),{})
    assert points[0].quality == expected_score
    check=next(check for check in points[0].checks if check.name=='Setup quality')
    assert check.status == expected_status
    assert 'Quality factor evidence' in check.detail
    assert all(point.result != 'approved' for point in points)


def test_exact_blockers_distance_and_hindsight_do_not_approve_entries(monkeypatch):
    from app.models import TradePlan
    plan=TradePlan(direction='short',entry=110,stop_loss=112,take_profit_1=108,take_profit_2=106,
                   take_profit_3=104,risk_reward=3,is_actionable=False,entry_basis='pending',entry_ready=False)
    monkeypatch.setattr(research,'price_signal',lambda *args:(
        SimpleNamespace(trade_worthy=False,score=-90,execution_state='conditional',reasons=['Monthly downtrend','Daily momentum'],
                        entry_blockers=['Primary trend and execution momentum disagree']),
        plan,SimpleNamespace(adx=50),SimpleNamespace(quality_score=70)))
    data={key:candles() for key in ('macro','pullback','execution')}
    points=research.replay_points(data,{key:('1h',30) for key in data},request(),settings(),ReplaySession(),{})
    assert points[0].entry_blockers==['Primary trend and execution momentum disagree']
    assert points[0].entry_distance==9
    assert points[0].entry_tolerance>0
    assert points[0].reference_reached_later is False
    assert points[-1].reference_reached_later is None
    assert '1h downtrend' in points[0].reasons
    assert all(point.result=='blocked' for point in points)
    assert 'Price proximity blocked' in next(check.detail for check in points[0].checks if check.name=='Canonical entry')


def test_different_strategy_preserves_saved_snapshot_and_is_not_an_applicable_candidate(client,monkeypatch):
    base=settings().model_copy(update={'conviction_threshold':80})
    cfg={'strategy':settings().model_dump(),'instruments':[{'symbol':'BTC'}]}
    monkeypatch.setattr(research.config_loader,'load_config',lambda **kwargs:cfg)
    monkeypatch.setattr(research.config_loader,'get_analysis_params',lambda cfg:{})
    frames={key:('1h',30) for key in ('macro','pullback','execution')}
    monkeypatch.setattr(research,'ANALYSIS_TIMEFRAMES',{'short_term':frames,'intraday':frames})
    monkeypatch.setattr('app.data_fetcher.fetch_historical_data',lambda *args,**kwargs:candles())
    saved={**ReplaySession(timezone='Asia/Singapore').model_dump(),'strategy_settings':base.model_dump(),
           'symbol':'BTC','mode':'short_term','level_policy_version':research.EXEC_LEVEL_POLICY_VERSION,'name':'Saved BTC','version':3}
    monkeypatch.setattr('app.automation.load_plan',lambda *args:saved)
    body=request().model_dump(mode='json');body.update(plan_id='source123',comparison_mode='intraday')
    response=client.post('/api/research/replay',json=body)
    assert response.status_code==200,response.text
    result=response.json();other=result['strategy_comparison']
    assert other['mode']=='intraday' and result['mode']=='short_term'
    assert other['baseline']==result['baseline']
    assert other['baseline']['conviction_threshold']==80
    assert other['baseline_session']['timezone']=='Asia/Singapore'
    assert other['candidate'] is None and other['strategy_comparison'] is None
    assert 'different-strategy' in other['source']
    assert result['session_coverage']['inside_session'] == 4
    assert result['session_coverage']['requested_start_local'].startswith('2024-01-05T08:00:00')
    assert result['session_coverage']['local_dates_with_checks'] == ['2024-01-05']
    assert not any(warning.startswith('SESSION COVERAGE') for warning in result['coverage_warnings'])
