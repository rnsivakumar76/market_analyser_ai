import uuid
import os
from datetime import datetime, timezone, timedelta
from math import ceil
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException

from domain.constants import (RESEARCH_TIMEFRAMES as ANALYSIS_TIMEFRAMES, RESEARCH_FAST_VERSION, REPLAY_SIMULATION_VERSION, REPLAY_MAX_CHECKS, REPLAY_MAX_DAYS,
                              REPLAY_MIN_CONTEXT_BARS, REPLAY_VERSION, EXEC_LEVEL_POLICY_VERSION,
                              REPLAY_INTERVAL_DAYS, REPLAY_HISTORY_BUFFER_BARS)
from domain.trading.practice import entry_reference_diagnostics
from domain.trading.practice import inside_session
from . import config_loader, execution_config, execution_diagnostics as diagnostics
from .models import (ReplayRequest, ReplayResponse, ReplayParameters, ReplaySession,
                     ReplayPoint, ReplayCheck, ReplayApplyRequest, StrategySettings, CandleAnalysis, Signal,
                     ReplaySessionCoverage)
from .practice_access import get_practice_owner, trading_environment

router = APIRouter(prefix='/api/research', tags=['Read-only strategy research'],
                   dependencies=[Depends(trading_environment)])

LIMITATIONS = [
    'Price-signal reconstruction only, not the recorded worker decision or an executable backtest.',
    'Historical news, economic events, benchmark context, profile/drift, psychological guardrails and broker/account state are unknown.',
    'Missing context is omitted from conditional signal scoring, not verified absent. Scores can differ from historical live analysis.',
    'Completed candles only; one check at the next recorded candle opening, not every worker minute or intrabar price.',
    'The next provider opening proves candle completion; final unconfirmed bars are excluded. Data/session gaps conservatively delay availability until the next recorded opening.',
    'Provider candles are not historical executable bid/offer quotes. Optional OHLC trade simulations use explicit assumptions, not verified fills or profitability.',
    'No holdout validation. More permissive parameters may create additional losing trades.',
    'Plan authorization, creation/expiry and policy history are not reconstructed; this is a hypothetical rule snapshot replay.',
]


def candle_ends(index, interval):
    import pandas as pd
    return index[1:].append(pd.DatetimeIndex([pd.NaT], tz=index.tz))


def prepare_data(data):
    import pandas as pd
    from .analyzers.backtest_engine import dataset_identity
    frame = data.copy()
    if not isinstance(frame.index, pd.DatetimeIndex):
        raise ValueError('Provider did not return timestamped candles')
    frame.index = frame.index.tz_localize('UTC') if frame.index.tz is None else frame.index.tz_convert('UTC')
    identity = dataset_identity(frame)
    if frame.empty or (frame[['Open', 'High', 'Low', 'Close']] <= 0).any().any():
        raise ValueError('Positive historical candles are required')
    if ((frame['High'] < frame[['Open', 'Close', 'Low']].max(axis=1)) |
            (frame['Low'] > frame[['Open', 'Close', 'High']].min(axis=1))).any():
        raise ValueError('Historical OHLC ranges are inconsistent')
    return frame, identity


def price_signal(windows, params, settings, mode, symbol):
    from .analyzers import (analyze_monthly_trend, analyze_weekly_pullback, analyze_daily_strength,
                           detect_candle_patterns, analyze_technical_indicators, analyze_volatility_and_risk,
                           analyze_pullback_warning, analyze_blowoff_top, build_trade_plan,
                           analyze_market_regime, analyze_trade_quality)
    from .signal_generator import generate_trade_signal, finalize_trade_decision
    from .analyzers.trade_plan_builder import reference_entry

    macro, pull, execution = (windows[key] for key in ('macro', 'pullback', 'execution'))
    price = float(execution['Close'].iloc[-1])
    from .analyzers.trend_analyzer import strategy_trend
    from domain.constants import INTRADAY_MOMENTUM_VERSION
    momentum = mode in (INTRADAY_MOMENTUM_VERSION, RESEARCH_FAST_VERSION)
    trend = (strategy_trend(macro, pull, params.get('monthly', {}), INTRADAY_MOMENTUM_VERSION,
                            **({'tactical_label': '15m', 'context_label': '1h'} if mode == RESEARCH_FAST_VERSION else {}))
             if momentum else analyze_monthly_trend(macro, params.get('monthly', {})))
    pullback = analyze_weekly_pullback(pull, price, params.get('weekly', {}))
    strength = analyze_daily_strength(execution, params.get('daily', {}))
    candle = CandleAnalysis(**detect_candle_patterns(execution))
    tech = analyze_technical_indicators(execution)
    warning = analyze_pullback_warning(execution, trend.direction)
    levels = dict(atr_multiplier_sl=settings.atr_multiplier_sl, atr_multiplier_tp=settings.atr_multiplier_tp,
                  adaptive_multipliers=False)

    def volatility(direction):
        return analyze_volatility_and_risk(execution, price, direction,
                                           entry_price=reference_entry(direction, price, tech), **levels)

    vol = volatility(trend.direction.value)
    blowoff = analyze_blowoff_top(symbol=symbol, df=execution, technical_indicators=tech, volatility=vol)
    signal = generate_trade_signal(trend, pullback, strength, candle, settings=settings, current_price=price,
                                   tech_indicators=tech, volatility=vol, blowoff_top=blowoff,
                                   pullback_warning=warning, strategy_mode=mode,
                                   benchmark_direction=Signal.NEUTRAL)
    if momentum:
        signal.reasons.insert(0, f'{mode} experimental; {trend.description}; tactical input {pull.index[-1]}; execution input {execution.index[-1]}')
    vol = volatility(signal.recommendation.value)
    plan = build_trade_plan(signal.recommendation.value, price, vol, tech, signal.trade_worthy)
    signal = finalize_trade_decision(signal, plan)
    regime = analyze_market_regime(adx=strength.adx, direction=strength.signal.value,
                                   atr_regime=vol.atr_regime, atr_percentile=vol.atr_percentile_rank,
                                   data_sufficient=True)
    quality = analyze_trade_quality(direction=signal.recommendation.value, trade_worthy=signal.trade_worthy,
                                    signal_score=signal.score, adx=strength.adx, rsi=strength.rsi,
                                    atr_regime=vol.atr_regime, atr_percentile=vol.atr_percentile_rank,
                                    regime=regime.regime, pullback_warning=bool(warning and warning.is_warning),
                                    is_outperforming=False, data_sufficient=True,
                                    **({'model_version': INTRADAY_MOMENTUM_VERSION, 'momentum_direction': strength.signal.value} if momentum else {}))
    return signal, plan, strength, quality


def replay_points(data, frames, request, settings, session, params):
    import pandas as pd
    from .signal_generator import effective_conviction_threshold
    ends = {key: candle_ends(frame.index, frames[key][0]) for key, frame in data.items()}
    times = ends['execution'][(ends['execution'] >= pd.Timestamp(request.start)) &
                              (ends['execution'] <= pd.Timestamp(request.end))]
    if request.exclude_start:
        times = times[times > pd.Timestamp(request.start)]
    if len(times) == 0:
        if request.allow_empty:
            return []
        raise ValueError('No completed execution candles cover the selected interval')
    if len(times) > REPLAY_MAX_CHECKS:
        raise ValueError(f'Select a shorter interval: at most {REPLAY_MAX_CHECKS} candle checks per replay')
    points = []
    labels = {'Monthly': frames['pullback'][0] if request.mode in ('intraday_momentum_v1', RESEARCH_FAST_VERSION) else frames['macro'][0], 'Weekly': frames['pullback'][0], 'Daily': frames['execution'][0]}
    for stamp in times:
        diagnostics.request_timeout(1)
        windows = {key: frame.loc[ends[key] <= stamp] for key, frame in data.items()}
        if any(len(window) < REPLAY_MIN_CONTEXT_BARS for window in windows.values()):
            raise ValueError('Insufficient earlier completed candles for indicator warmup; choose a supported interval')
        local = stamp.to_pydatetime().astimezone(ZoneInfo(session.timezone))
        active = inside_session(local, session.weekdays, session.start_time, session.end_time)
        signal, plan, strength, quality = price_signal(windows, params, settings, request.mode, request.symbol)
        effective_threshold = getattr(signal, 'effective_conviction_threshold', None)
        if effective_threshold is None:
            effective_threshold = effective_conviction_threshold(settings.conviction_threshold, strength.adx,
                                                                 settings.aggressiveness_mode)
        direction = plan.direction if plan else 'neutral'
        blockers = list(getattr(signal, 'entry_blockers', []))
        reasons = list(signal.reasons)
        for legacy, actual in labels.items():
            reasons = [reason.replace(legacy, actual) for reason in reasons]
            blockers = [reason.replace(legacy, actual) for reason in blockers]
        entry_detail = 'No canonical plan'
        tolerance, distance = None, None
        if plan:
            distance, tolerance, proximity = entry_reference_diagnostics(plan.entry, float(windows['execution']['Close'].iloc[-1]))
            entry_detail = (f'Price proximity {"passed" if proximity else "blocked"}: distance {distance:.4f}, tolerance {tolerance:.4f}. '
                            f'Overall actionability {plan.is_actionable}. ' + '; '.join(blockers + plan.validation_errors))
        quality_available = getattr(quality, 'confidence', None) != 'INSUFFICIENT'
        quality_score = quality.quality_score if quality_available else None
        quality_factors = '; '.join(getattr(quality, 'factors', []))
        quality_detail = (f'{quality_score} / minimum {session.minimum_quality}' if quality_available else 'Quality unavailable; insufficient data or abnormal regime')
        if quality_factors:
            quality_detail += '; ' + quality_factors
        quality_detail += '; conditional on missing historical context'
        checks = [
            ReplayCheck(name='Session', status='passed' if active else 'blocked', detail=f'{session.start_time}–{session.end_time} {session.timezone}'),
            ReplayCheck(name='Price signal', status='passed' if signal.trade_worthy else 'blocked', detail=f'Score {signal.score}; effective conviction threshold {effective_threshold}; state {signal.execution_state}'),
            ReplayCheck(name='Setup quality', status='unknown' if quality_score is None else 'passed' if quality_score >= session.minimum_quality else 'blocked', detail=quality_detail),
            ReplayCheck(name='Direction', status='passed' if session.direction == 'either' or session.direction == direction else 'blocked', detail=f'{direction}; allowed {session.direction}'),
            ReplayCheck(name='Canonical entry', status='passed' if plan and plan.is_actionable else 'blocked', detail=entry_detail),
            ReplayCheck(name='Historical context & execution', status='unknown', detail='News, benchmark, guardrails, broker quote, sizing, exposure, authorization and fills not reconstructed'),
        ]
        points.append(ReplayPoint(checked_at=stamp.isoformat(), price=float(windows['execution']['Close'].iloc[-1]),
                                  score=signal.score, adx=strength.adx, quality=quality_score, direction=direction,
                                  result='blocked' if any(check.status == 'blocked' for check in checks) else 'incomplete',
                                  checks=checks, reasons=reasons, trade_plan=plan, entry_blockers=blockers,
                                  entry_distance=distance, entry_tolerance=tolerance,
                                  effective_conviction_threshold=effective_threshold))
    for point in points:
        future = data['execution'].loc[(data['execution'].index >= pd.Timestamp(point.checked_at)) &
                                       (ends['execution'] <= pd.Timestamp(request.end))]
        if point.trade_plan and not future.empty:
            point.reference_reached_later = bool(((future.Low <= point.trade_plan.entry) & (future.High >= point.trade_plan.entry)).any())
    return points


def simulate_replay(body, points, data, interval, settings, session, params, source, version, key):
    import hashlib
    import json
    import pandas as pd
    from domain.trading.replay import simulate_positions
    if body.simulation is None:
        if body.simulation_states:
            raise ValueError('Simulation settings are required with continuation state')
        return None
    binding = hashlib.sha256(json.dumps([REPLAY_SIMULATION_VERSION, body.symbol, body.mode, settings.model_dump(),
                             session.model_dump(), params, source, version, body.simulation.model_dump()], sort_keys=True).encode()).hexdigest()
    previous = body.simulation_states.get(key)
    if previous and (previous.binding != binding or previous.through != body.start or not body.exclude_start):
        raise ValueError('Simulation continuation does not match the frozen source, assumptions or interval')
    signals = [dict(checked_at=point.checked_at, plan=point.trade_plan.model_dump()) for point in points
               if point.trade_plan and point.trade_plan.is_actionable and not any(check.status == 'blocked' for check in point.checks)
               and point.quality is not None]
    ends = candle_ends(data.index, interval)
    selected = data.loc[(ends > pd.Timestamp(body.start)) & (ends <= pd.Timestamp(body.end))]
    bars = [dict(time=stamp.isoformat(), end=ends[data.index.get_loc(stamp)].isoformat(), open=float(row.Open),
                 high=float(row.High), low=float(row.Low), close=float(row.Close)) for stamp, row in selected.iterrows()]
    output = simulate_positions(bars, signals, body.simulation.model_dump(), previous.model_dump(mode='json') if previous else None)
    output['state'].update(binding=binding, through=body.end)
    return dict(**output, methodology=REPLAY_SIMULATION_VERSION, settings=body.simulation,
                limitations=['Hypothetical research only: passing price rules is not historical broker/account eligibility.',
                             'Client-held continuation is research input, not an authenticated execution or performance ledger.',
                             'One position per symbol/variant; no pyramiding or partial exits. Hold until original stop or final canonical target; no forced session close.',
                             'Enter only at the next bar opening with a completed next bar; final unmatched signals remain unfilled.',
                             'Stop-first if stop and target touch in one bar; stop gaps fill at the worse opening. Exit time is the candle completion bound, not an exact intrabar time.',
                             'Spread/slippage are fixed price-unit assumptions; commission is per unit per side. Stops/targets use mid-price OHLC, not bid/offer triggers.',
                             'Capital and quote currency are assumed identical. Contract multiplier and unit step are user assumptions; margin, conversion, financing and historical broker minimums are not reconstructed.',
                             'Missing bars may hide paths and exits. Review all chunk coverage before interpreting P/L; no independent holdout validation.'])


def session_coverage(request, points, session):
    import pandas as pd
    zone = ZoneInfo(session.timezone)
    checked = pd.DatetimeIndex([pd.Timestamp(point.checked_at) for point in points], tz='UTC')
    local_dates = sorted(set(checked.tz_convert(zone).strftime('%Y-%m-%d')))
    requested_dates = pd.date_range(request.start.astimezone(zone).date(), request.end.astimezone(zone).date(), freq='D')
    missing_dates = sorted(set(requested_dates.strftime('%Y-%m-%d')) - set(local_dates))
    inside = sum(next(check for check in point.checks if check.name == 'Session').status == 'passed' for point in points)
    return ReplaySessionCoverage(total_checks=len(points), inside_session=inside,
                                 outside_session=len(points) - inside,
                                 requested_start_local=request.start.astimezone(zone).isoformat(),
                                 requested_end_local=request.end.astimezone(zone).isoformat(),
                                 local_dates_with_checks=local_dates,
                                 local_dates_without_checks=missing_dates)


def run_replay(body, user_id, snapshot_override=None):
    from .data_fetcher import fetch_historical_data
    from .automation import load_plan
    now = datetime.now(timezone.utc)
    if not body.start < body.end <= now or (body.end - body.start).total_seconds() > REPLAY_MAX_DAYS * 86400:
        raise ValueError(f'Select a past interval of at most {REPLAY_MAX_DAYS} days')
    if body.comparison_mode == body.mode:
        raise ValueError('Choose a different strategy mode for the separately labelled comparison')
    cfg = config_loader.load_config(user_id=user_id)
    if body.symbol not in [item['symbol'] for item in cfg.get('instruments', [])]:
        raise ValueError('Select a watched instrument')
    settings = StrategySettings(**config_loader.get_strategy_config(cfg))
    source, version, session = 'Current saved Strategy', None, body.session
    if body.plan_id:
        saved = load_plan(user_id, body.plan_id)
        if saved.get('level_policy_version') != EXEC_LEVEL_POLICY_VERSION:
            raise ValueError('Saved plan calculation policy is not supported by this replay. Select current Strategy defaults for a separately labelled research copy.')
        if saved['symbol'] != body.symbol or saved['mode'] != body.mode:
            raise ValueError('Instrument and mode must match the selected saved plan')
        settings = StrategySettings(**saved['strategy_settings'])
        session = ReplaySession(**{key: saved[key] for key in ReplaySession.model_fields})
        source, version = saved['name'], saved['version']
    if snapshot_override is not None:
        settings, session, source, version = snapshot_override[:4]
        source = f'{source} — different-strategy research copy ({body.mode}); not the saved plan'
    frames = ANALYSIS_TIMEFRAMES[body.mode]
    data, identities, coverage, warnings = {}, {}, {}, []
    for key, (interval, days) in frames.items():
        import pandas as pd
        diagnostics.request_timeout(1)
        period_days = REPLAY_INTERVAL_DAYS[interval]
        fetch_end = min(now, body.end + timedelta(days=period_days * REPLAY_HISTORY_BUFFER_BARS))
        history_days = ceil(max(days, period_days * (REPLAY_MIN_CONTEXT_BARS + REPLAY_HISTORY_BUFFER_BARS)) +
                            (fetch_end - body.start).total_seconds() / timedelta(days=1).total_seconds())
        frame = fetch_historical_data(body.symbol, days=history_days, interval=interval, end_date=fetch_end,
                                      start_date=fetch_end - timedelta(days=history_days))
        data[key], identities[key] = prepare_data(frame)
        frame = data[key]
        ends = candle_ends(frame.index, interval)
        evaluated = ends[(ends >= pd.Timestamp(body.start)) & (ends <= pd.Timestamp(body.end))]
        gaps = frame.index.to_series().diff().dt.total_seconds()
        largest_gap = gaps.max()
        has_gap = pd.notna(largest_gap) and largest_gap > timedelta(days=period_days).total_seconds()
        coverage[key] = dict(timeframe=interval, first_candle=frame.index[0].isoformat(), last_candle=frame.index[-1].isoformat(),
                             completed_warmup_bars=int((ends < pd.Timestamp(body.start)).sum()), evaluation_bars=len(evaluated),
                             largest_opening_gap_seconds=None if gaps.dropna().empty else float(largest_gap),
                             gap_assessment=('unverified — provider market calendar unavailable; scheduled closure versus missing candles is unknown'
                                             if has_gap else 'none observed'))
        if has_gap:
            warnings.append(f'{key} ({interval}) has opening gaps. Provider history does not verify whether these are scheduled market closures or missing candles; no closure is assumed.')
        if key == 'execution':
            if len(evaluated) == 0 or evaluated[0] - pd.Timestamp(body.start) > pd.Timedelta(days=period_days) or pd.Timestamp(body.end) - evaluated[-1] > pd.Timedelta(days=period_days):
                warnings.append('PARTIAL COVERAGE: execution checks do not span the requested interval. Do not infer decisions in missing periods.')
            missing_days = sorted(set(pd.date_range(body.start.date(), body.end.date(), freq='D').strftime('%Y-%m-%d')) - set(evaluated.strftime('%Y-%m-%d')))
            if missing_days:
                warnings.append('UTC dates without evaluated checks; market closure versus missing provider data is unverified: ' + ', '.join(missing_days))
    params = snapshot_override[4] if snapshot_override is not None else config_loader.get_analysis_params(cfg)
    baseline = ReplayParameters(**{key: getattr(settings, key) for key in ReplayParameters.model_fields})
    baseline_points = replay_points(data, frames, body, settings, session, params)
    session_summary = session_coverage(body, baseline_points, session)
    if session_summary.outside_session:
        warnings.insert(0, f'SESSION COVERAGE: {session_summary.inside_session} of {session_summary.total_checks} evaluated checks were inside {session.start_time}–{session.end_time} {session.timezone}. Do not infer in-session behavior from blocked checks.')
    if session_summary.local_dates_without_checks:
        warnings.append('Plan-local dates without evaluated checks; market closure versus missing provider data is unverified: ' + ', '.join(session_summary.local_dates_without_checks))
    candidate_points = []
    if body.candidate:
        candidate_settings = settings.model_copy(update=body.candidate.model_dump())
        candidate_points = replay_points(data, frames, body, candidate_settings, session, params)
    comparison = []
    if candidate_points:
        changed = sum(a.result != b.result or a.score != b.score for a, b in zip(baseline_points, candidate_points))
        comparison.append(f'{changed} checks changed score or classification; incomplete checks are not executable entries.')
        comparison.append('No profitability recommendation: costs, trade outcomes and independent validation are unavailable.')
    strategy_comparison = None
    if body.comparison_mode and body.comparison_mode != body.mode:
        other = body.model_copy(update={'mode': body.comparison_mode, 'plan_id': None, 'candidate': None, 'comparison_mode': None,
                                        'simulation_states': {'baseline': body.simulation_states['strategy']} if 'strategy' in body.simulation_states else {}})
        strategy_comparison = run_replay(other, user_id, snapshot_override=(settings, session, source, version, params))
    return ReplayResponse(run_id=uuid.uuid4().hex, methodology=REPLAY_VERSION, source=source, source_version=version,
                          symbol=body.symbol, mode=body.mode, broker=execution_config.broker(), environment=execution_config.environment(),
                          baseline=baseline, candidate=body.candidate, baseline_session=session, dataset_ids=identities,
                          requested_start=body.start, requested_end=body.end, analysis_params=params,
                          provider=os.environ.get('DATA_PROVIDER', 'oanda'), limitations=LIMITATIONS,
                          simulation=simulate_replay(body, baseline_points, data['execution'], frames['execution'][0], settings, session, params, source, version, 'baseline'),
                          candidate_simulation=simulate_replay(body, candidate_points, data['execution'], frames['execution'][0], candidate_settings, session, params, source, version, 'candidate') if body.candidate else None,
                          baseline_points=baseline_points, candidate_points=candidate_points, comparison=comparison,
                          strategy_comparison=strategy_comparison,
                          coverage=coverage, session_coverage=session_summary,
                          coverage_warnings=warnings, timeframes={key:value[0] for key,value in frames.items()},
                          research_findings=[
                              f'{sum(not point.trade_plan.entry_ready for point in baseline_points if point.trade_plan)} checks have distant canonical entry references. No distance safeguard was relaxed.',
                              f'{sum(point.reference_reached_later is True for point in baseline_points)} fixed references were subsequently touched by a completed candle within this run. This is hindsight-only, not fills or permission to enter.',
                              'Compare Short-term versus Intraday as separately labelled strategies using the same preselected interval and session. Neither is recommended without costs and independent validation.',
                              'Trend/momentum conflicts and exact signal blockers are exported per check. Numeric threshold reductions cannot resolve an opposing directional bias.',
                          ])


@router.post('/replay', response_model=ReplayResponse)
def replay(body: ReplayRequest, user_id: str = Depends(get_practice_owner)):
    try:
        with diagnostics.read_only():
            return run_replay(body, user_id)
    except HTTPException:
        raise
    except (ValueError, TimeoutError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except Exception:
        raise HTTPException(status_code=502, detail='Historical replay could not load or evaluate the selected data; no settings or plans changed') from None


@router.post('/apply')
async def apply_candidate(body: ReplayApplyRequest, user_id: str = Depends(get_practice_owner)):
    with diagnostics.read_only():
        cfg = config_loader.load_config(user_id=user_id)
    current = StrategySettings(**config_loader.get_strategy_config(cfg))
    actual = ReplayParameters(**{key: getattr(current, key) for key in ReplayParameters.model_fields})
    if actual != body.expected:
        raise HTTPException(status_code=409, detail='Strategy defaults changed. Reload and review the comparison before saving.')
    updated = current.model_copy(update=body.candidate.model_dump())
    from .main import update_settings
    return await update_settings(updated.model_dump(mode='json'), user_id=user_id)
