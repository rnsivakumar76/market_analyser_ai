from pydantic import BaseModel, Field, AwareDatetime, field_validator, model_validator
from typing import Optional, List, Dict, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from domain.constants import (EXEC_MAX_RISK_PCT_TRADE, EXEC_DEFAULT_MIN_QUALITY, EXEC_MAX_AUTOMATION_DAYS,
                              EXEC_DEFAULT_AUTOMATION_HOURS, EXEC_MAX_RISK_PCT_AGGREGATE,
                              EXEC_MAX_DAILY_LOSS_PCT, EXEC_MAX_OPEN_POSITIONS, EXEC_MAX_ENTRY_DEVIATION_PCT,
                              EXEC_LIVE_ALLOCATION_MAX, EXEC_LIVE_CURRENCY, EXEC_LEVEL_POLICY_VERSION)
from domain.constants import (REPLAY_CONVICTION_MIN, REPLAY_CONVICTION_MAX, REPLAY_ADX_MIN,
                              REPLAY_ADX_MAX, REPLAY_ATR_MULTIPLIER_MAX, REPLAY_SIMULATION_CAPITAL,
                              REPLAY_SIMULATION_ALLOCATION, REPLAY_SIMULATION_STEP, REPLAY_SIMULATION_SPREAD,
                              REPLAY_SIMULATION_SLIPPAGE)
from enum import Enum
from datetime import date
from decimal import Decimal, InvalidOperation
from domain.trading.practice import finite_positive


class Signal(str, Enum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"


class MarketPhase(str, Enum):
    ACCUMULATION = "accumulation"  # Sideways at bottom
    MARKUP = "markup"              # Uptrend
    DISTRIBUTION = "distribution"  # Sideways at top
    MARKDOWN = "markdown"          # Downtrend
    LIQUIDATION = "liquidation"    # Sharp selloff
    CONSOLIDATION = "consolidation" # General sideways


class StrategyMode(str, Enum):
    LONG_TERM = "long_term"   # Monthly -> Weekly -> Daily
    SHORT_TERM = "short_term" # Daily -> 4Hour -> 1Hour
    INTRADAY = "intraday"     # 4Hour -> 1Hour -> 15min (signal generator)
    INTRADAY_MOMENTUM_V1 = 'intraday_momentum_v1'


class SystemStatus(str, Enum):
    ACTIVE = "active"
    RESTRICTED = "restricted"


class PhaseAnalysis(BaseModel):
    phase: MarketPhase
    score: float
    description: str


class CandleAnalysis(BaseModel):
    pattern: str
    description: str
    is_bullish: Optional[bool]


class EventEntry(BaseModel):
    event: str
    time_utc: Optional[str] = None
    impact: str = "HIGH"


class FundamentalsAnalysis(BaseModel):
    has_high_impact_events: bool
    events: List[str]
    description: str
    event_timestamps: List[EventEntry] = []
    risk_reduction_active: bool = False
    recommended_position_multiplier: float = 1.0
    pre_event_caution: bool = False
    minutes_to_next_event: Optional[int] = None


class VolatilityAnalysis(BaseModel):
    atr: float
    stop_loss: float
    take_profit: float  # Final target
    take_profit_level1: Optional[float] = None  # Scale out 1
    take_profit_level2: Optional[float] = None  # Scale out 2
    entry_price: Optional[float] = None  # Anchor used for SL/TP (ideal entry or current price)
    risk_reward_ratio: float
    description: str
    atr_percentile_rank: float = 50.0
    atr_regime: str = "NORMAL"
    historical_volatility_14: float = 0.0
    hv_percentile: float = 50.0
    volatility_regime_label: str = "Normal"


class BacktestEvidence(BaseModel):
    model_version: str
    dataset_id: str
    configuration_id: str
    data_start: Optional[str] = None
    data_end: Optional[str] = None
    data_bars: int
    warmup_bars: int
    evaluation_start: Optional[str] = None
    evaluation_end: Optional[str] = None
    costs_modeled: bool = False
    execution_parity: bool = False
    limitations: List[str] = Field(default_factory=list)


class BacktestAnalysis(BaseModel):
    win_rate: float
    total_trades: int
    profit_factor: float
    avg_win: float
    avg_loss: float
    description: str
    sharpe_ratio: float = 0.0
    max_drawdown_pct: float = 0.0
    max_consecutive_losses: int = 0
    max_adverse_excursion_pct: float = 0.0
    sample_size: int = 0
    expectancy: float = 0.0
    evidence: Optional[BacktestEvidence] = None


class TrendAnalysis(BaseModel):
    direction: Signal
    fast_ma: float
    slow_ma: float
    price_above_fast_ma: bool
    price_above_slow_ma: bool
    description: str


class PullbackAnalysis(BaseModel):
    detected: bool
    pullback_percent: float
    near_support: bool
    support_level: Optional[float]
    description: str


class PullbackWarningAnalysis(BaseModel):
    warning_score: int  # 0 to 6
    is_warning: bool
    reasons: List[str]
    description: str


class StrengthAnalysis(BaseModel):
    signal: Signal
    rsi: float
    volume_ratio: float
    adx: float
    vwap: Optional[float] = None
    vwap_dist_pct: Optional[float] = None
    price_change_percent: float
    description: str


class RelativeStrengthAnalysis(BaseModel):
    is_outperforming: Optional[bool] = None
    symbol_return: float
    benchmark_return: float
    alpha: float
    label: str
    description: str


class PivotPoints(BaseModel):
    pivot: float
    r1: float
    r2: float
    r3: float
    s1: float
    s2: float
    s3: float


class FibonacciLevels(BaseModel):
    trend: str
    swing_high: float
    swing_low: float
    ret_382: float
    ret_500: float
    ret_618: float
    ext_1272: float
    ext_1618: float


class TechnicalAnalysis(BaseModel):
    pivot_points: PivotPoints
    fibonacci: FibonacciLevels
    least_resistance_line: str  # 'up', 'down', 'flat'
    trend_breakout: str  # 'bullish_breakout', 'bearish_breakout', 'none'
    breakout_confidence: float  # 0 to 1
    rsi_divergence: Optional[str] = None  # 'bullish', 'bearish', None
    std_dev_1: Optional[float] = None  # 1 sigma
    std_dev_2: Optional[float] = None  # 2 sigma
    description: str


class SessionContext(BaseModel):
    pdh: float  # Previous Day High
    pdl: float  # Previous Day Low
    london_open: Optional[float] = None
    current_session_range_pct: float
    description: str


class IntermarketContext(BaseModel):
    dxy_direction: str  # 'up', 'down', 'flat'
    dxy_change_pct: float
    us10y_direction: str  # 'up', 'down', 'flat'
    us10y_change_pct: float
    gold_implication: str  # 'bullish', 'bearish', 'neutral'
    description: str


class SignalConflict(BaseModel):
    conflict_type: str  # "adx_direction_mismatch" | "mtf_disagreement" | "none"
    severity: str  # "high" | "medium" | "none"
    headline: str
    guidance: str
    trigger_price_up: Optional[float] = None
    trigger_price_down: Optional[float] = None


class InstrumentCorrelations(BaseModel):
    vs_dxy: Optional[float] = None
    vs_spx: Optional[float] = None
    vs_btc: Optional[float] = None
    period_days: int = 30
    interpretation: str = ""


class TradeVerdict(BaseModel):
    verdict: str        # "TRADE_LONG" | "TRADE_SHORT" | "TACTICAL_LONG" | "TACTICAL_SHORT" | "WAIT" | "STAND_ASIDE"
    headline: str       # short, bold instruction shown as the hero element
    detail: str         # one-line supporting explanation
    color: str          # "green" | "red" | "amber" | "slate"


class TradeQuality(BaseModel):
    """AI trade quality assessment (SRS V0.2 AI-FR-03).

    Advisory annotation on a candidate signal — never an order instruction.
    """
    quality_score: int                 # 0–100
    win_probability: Optional[float] = None
    expected_r: Optional[float] = None
    confidence: str = "MEDIUM"         # HIGH | MEDIUM | LOW | INSUFFICIENT
    factors: List[str] = []
    model_version: str = "trade-quality-rules-v1"


class DecisionReading(BaseModel):
    source: str
    value: str
    impact: Literal['supports', 'opposes', 'context']
    detail: str = ''


class TradeSignal(BaseModel):
    entry_blockers: List[str] = []
    effective_conviction_threshold: Optional[int] = None
    evidence: List[DecisionReading] = []
    recommendation: Signal
    score: int  # -100 to +100
    reasons: List[str]
    trade_worthy: bool
    execution_state: str = "stand_aside"  # "ready" | "conditional" | "stand_aside"
    opportunity_grade: str = "D"          # A/B/C/D quality band
    suggested_size_text: str = "0.0x (no entry)"
    action_plan: str = ""
    action_plan_details: str = ""
    psychological_guard: str = ""
    pyramiding_plan: str = ""
    scaling_plan: str = ""
    executive_summary: str = ""
    signal_conflict: Optional['SignalConflict'] = None
    trade_verdict: Optional['TradeVerdict'] = None
    trade_quality: Optional[TradeQuality] = None


class TradePlan(BaseModel):
    """Single source of truth for trade levels.

    Every UI surface (trade-level card, Strategic Action narrative, Expert Battle
    Plan, scaling plan) must render entry/stop/targets from THIS object so the
    numbers never diverge. Computed once from the final reconciled volatility
    levels plus structural context (pivots / opening range).
    """
    direction: str                       # "long" | "short" | "neutral"
    entry: float
    stop_loss: float
    take_profit_1: float
    take_profit_2: float
    take_profit_3: float
    risk_reward: float
    is_actionable: bool = False          # True = tradeable now; False = pending/conditional
    entry_basis: str = ""                # where the entry comes from (market / pullback / bounce)
    stop_basis: str = ""                 # stop logic + structural invalidation
    target_basis: str = ""               # scale-out ladder description
    invalidation: Optional[float] = None # structural level that voids the plan
    narrative: str = ""
    validation_errors: List[str] = []
    entry_ready: bool = False


class PositionSizing(BaseModel):
    suggested_units: float
    risk_amount: float
    entry_price: float
    stop_loss: float
    take_profit: float
    correlation_penalty: float
    final_risk_percent: float
    description: str


class NewsItem(BaseModel):
    title: str
    source: str
    url: str
    sentiment_score: float # -1 to 1
    sentiment_label: str # Bullish, Bearish, Neutral
    published_at: Optional[str] = None # ISO-8601 or RFC-822 timestamp


class NewsSentiment(BaseModel):
    score: float # -1 to 1
    label: str # Bullish, Bearish, Neutral
    sentiment_summary: str
    news_items: List[NewsItem]


class GeoIndicatorCheck(BaseModel):
    name: str
    value: float
    status: str  # 'confirming' | 'neutral' | 'diverging'
    description: str


class GeopoliticalRisk(BaseModel):
    detected: bool
    risk_score: int  # 0–100
    risk_level: str  # 'NONE' | 'LOW' | 'MODERATE' | 'HIGH' | 'CRITICAL'
    keywords_found: List[str]
    event_categories: List[str]
    expected_impact: str  # 'bullish' | 'bearish' | 'usd_bullish' | 'neutral' | 'mixed'
    impact_confidence: str  # 'HIGH' | 'MEDIUM' | 'LOW'
    indicator_confirmation: str  # 'CONFIRMED' | 'EARLY' | 'DIVERGING' | 'NONE'
    indicators: List[GeoIndicatorCheck]
    ai_narrative: str
    action_bias: str


class BlowOffTopSignals(BaseModel):
    vertical_move: bool = False
    range_expansion: bool = False
    rsi_bearish_divergence: bool = False
    failed_breakout: bool = False
    structure_break: bool = False


class BlowOffTopAnalysis(BaseModel):
    applicable: bool = False
    detected: bool = False
    blowoff_score: int = 0
    phase: str = "normal"  # "normal" | "acceleration" | "blowoff" | "confirmed_breakdown"
    entry_state: str = "wait"  # "wait" | "armed" | "triggered"
    trigger_level: Optional[float] = None
    invalidation_level: Optional[float] = None
    recent_peak: Optional[float] = None
    structural_low: Optional[float] = None
    signals: BlowOffTopSignals = Field(default_factory=BlowOffTopSignals)
    narrative: str = ""


class OVXRegime(BaseModel):
    current_value: float
    regime: str  # "LOW" | "NORMAL" | "ELEVATED" | "EXTREME"
    regime_label: str
    trading_implication: str
    size_multiplier: float  # suggested position size multiplier


class EIAInventoryReport(BaseModel):
    report_date: str
    change_mbbl: Optional[float] = None       # week-on-week change (million barrels)
    prior_change_mbbl: Optional[float] = None
    direction: str = "neutral"                 # "bullish_draw" | "bearish_build" | "neutral"
    description: str = ""
    next_report_date: Optional[str] = None
    days_to_next: Optional[int] = None


class OpecWindow(BaseModel):
    next_meeting_date: str
    days_until: int
    is_active_window: bool   # within ±5 days of a meeting
    caution_message: str


class OilMarketContext(BaseModel):
    ovx: Optional[OVXRegime] = None
    eia_inventory: Optional[EIAInventoryReport] = None
    opec_window: Optional[OpecWindow] = None
    overall_regime: str = "CLEAR"    # "CLEAR" | "CAUTION" | "HIGH_RISK"
    regime_summary: str = ""
    size_guidance: float = 1.0        # final combined position-size multiplier
    warnings: List[str] = []


class VolumeProfileBucket(BaseModel):
    price_low: float
    price_high: float
    volume: float
    pct_of_max: float
    is_poc: bool = False


class VolumeProfile(BaseModel):
    poc: float
    vah: float
    val: float
    num_buckets: int
    buckets: List[VolumeProfileBucket] = []
    interpretation: str = ""


class SessionVWAP(BaseModel):
    vwap: float
    upper_band: float
    lower_band: float
    distance_pct: float
    position: str
    bar_count: int
    interpretation: str = ""


class LiquidityLevel(BaseModel):
    price: float
    distance_pct: float
    level_type: str
    strength: str = "moderate"
    touches: int = 0


class LiquidityMap(BaseModel):
    resistance_levels: List[LiquidityLevel] = []
    support_levels: List[LiquidityLevel] = []
    interpretation: str = ""


class BlockFlowEvent(BaseModel):
    bar_index: int
    timestamp: str
    price: float
    volume_ratio: float
    direction: str
    body_ratio: float


class BlockFlowDetection(BaseModel):
    detected: bool
    events: List[BlockFlowEvent] = []
    net_direction: str = "neutral"
    bull_blocks: int = 0
    bear_blocks: int = 0
    interpretation: str = ""
    signal_quality: str = "price_derived"  # 'price_derived' | 'l2_tape' (future)
    data_caveat: str = ("Price-derived proxy (closed-bar vol × ATR). "
                        "Identifies high-volume moves, not true institutional intent. "
                        "Cross-reference with Level 2 / tape data before acting.")


class IntradaySignal(BaseModel):
    signal_id: str
    symbol: str
    name: str
    timeframe: str            # "15m" | "1H" | "4H"
    signal_type: str          # "LONG" | "SHORT"
    trigger: str              # "EMA_CROSS" | "MACD_CROSS" | "EMA_MACD_CONFLUENCE"
    entry_price: float
    stop_loss: float
    take_profit_1: float      # 1R target
    take_profit_2: float      # 2R target
    risk_reward: float
    mtf_bias: str             # 4H direction backing this signal
    confidence: int           # 0-100
    generated_at: str         # ISO datetime
    bar_time: str             # Bar that triggered the signal
    expires_at: str           # ISO datetime
    status: str = "ACTIVE"    # "ACTIVE" | "EXPIRED" | "HIT_TP1" | "HIT_TP2" | "HIT_SL"
    notes: str = ""


class MarketRegime(BaseModel):
    """AI market regime classification (SRS V0.2 AI-FR-02).

    Advisory only — produced by the rule-based baseline classifier
    (domain.ai.regime). Never gates orders directly; consumers may use it
    for display, strategy selection and risk-policy hints.
    """
    regime: str            # "TRENDING_BULL" | "TRENDING_BEAR" | "RANGING" | "ELEVATED_VOL" | "ABNORMAL" | "UNKNOWN"
    confidence: float      # 0.0–1.0
    label: str             # Human-readable label
    reasons: List[str] = []
    model_version: str = "regime-rules-v1"


class InstrumentProfile(BaseModel):
    """Accumulated instrument intelligence (SRS V0.2 AI-FR-01).

    Evidence profile built from regime/quality observations over time.
    Advisory only.
    """
    symbol: str
    sample_count: int = 0
    regime_counts: Dict[str, int] = {}
    trade_worthy_count: int = 0
    trade_worthy_rate: Optional[float] = None
    avg_quality_score: Optional[float] = None
    preferred_regime: Optional[str] = None
    directional_count: int = 0
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None
    model_version: str = "profile-rules-v1"
    drift_status: str = "INSUFFICIENT_DATA"   # OK | WARNING | DRIFT | INSUFFICIENT_DATA
    drift_signals: List[str] = []


class ChallengerCreate(BaseModel):
    name: str
    description: str = ""
    overrides: Dict[str, Any] = {}


class ChallengerStatusUpdate(BaseModel):
    status: str  # SHADOW | PROMOTED | RETIRED


class ChallengerDefinition(BaseModel):
    challenger_id: str
    name: str
    description: str = ""
    status: str = "SHADOW"
    overrides: Dict[str, Any] = {}
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    model_version: str = "challenger-rules-v1"


class StrategySelectionResult(BaseModel):
    recommended_mode: str      # long_term | short_term | intraday | stand_aside
    action: str                # TRADE | CAUTION | STAND_ASIDE
    confidence: float
    reasons: List[str] = []
    model_version: str = "selection-rules-v1"


class ShadowEvaluation(BaseModel):
    challenger_id: str
    challenger_name: str
    agreement: str          # AGREE | PARTIAL | DIVERGE | CHALLENGER_ONLY | CHAMPION_ONLY
    challenger_recommendation: str
    challenger_trade_worthy: bool = False
    challenger_score: Optional[int] = None
    notes: str = ""


class ManagedStopProposal(BaseModel):
    stop_loss: float = Field(gt=0, allow_inf_nan=False)
    initial_stop_loss: float = Field(gt=0, allow_inf_nan=False)
    previous_broker_stop: float = Field(gt=0, allow_inf_nan=False)
    basis: str


class ManagementPolicy(BaseModel):
    enabled: bool = False
    break_even: bool = False
    trailing: bool = False
    partial_exits: bool = False
    pyramiding: bool = False

    @model_validator(mode='after')
    def explicit_opt_in(self):
        if not self.enabled and any((self.break_even, self.trailing, self.partial_exits, self.pyramiding)):
            raise ValueError('Position management must be explicitly enabled')
        if self.trailing and not self.break_even:
            raise ValueError('Trailing requires the reviewed break-even policy')
        if self.pyramiding and not (self.break_even and self.trailing and self.partial_exits):
            raise ValueError('Pyramiding requires break-even, trailing protection and partial exits')
        return self


class ManagedActionRequest(BaseModel):
    action_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    account_id: str
    confirm: bool = False
    confirm_live: bool = False


class ManagedActionStatus(BaseModel):
    action_id: str
    request_id: str
    trade_id: str
    account_id: str
    environment: Literal['practice', 'live']
    kind: str
    state: str
    created_at: str
    reason: Optional[str] = None
    transaction_id: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)


class ManagedActionsResponse(BaseModel):
    actions: List[ManagedActionStatus]


class AutomationPlanRequest(BaseModel):
    management: ManagementPolicy = Field(default_factory=ManagementPolicy)
    broker: Literal['oanda', 'capital'] = 'oanda'
    environment: Literal['practice', 'live'] = 'practice'
    allocation_currency: Optional[str] = None
    name: str = Field(min_length=1, max_length=80)
    symbol: str = Field(min_length=1, max_length=20, pattern=r'^[A-Za-z0-9_./-]+$')
    mode: StrategyMode = StrategyMode.LONG_TERM
    direction: Literal['long', 'short', 'either'] = 'either'
    allocation: float = Field(gt=0, allow_inf_nan=False)
    risk_pct: float = Field(default=EXEC_MAX_RISK_PCT_TRADE, gt=0, le=EXEC_MAX_RISK_PCT_TRADE, allow_inf_nan=False)
    minimum_quality: int = Field(default=EXEC_DEFAULT_MIN_QUALITY, ge=0, le=100)
    timezone: str = 'UTC'
    weekdays: List[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4], min_length=1, max_length=7)
    start_time: str = Field(default='08:00', pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    end_time: str = Field(default='17:00', pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    expires_hours: int = Field(default=EXEC_DEFAULT_AUTOMATION_HOURS, ge=1, le=EXEC_MAX_AUTOMATION_DAYS * 24)

    @field_validator('timezone')
    @classmethod
    def valid_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError('Unknown IANA timezone')
        return value

    @field_validator('weekdays')
    @classmethod
    def valid_weekdays(cls, value):
        if len(set(value)) != len(value) or any(day < 0 or day > 6 for day in value):
            raise ValueError('Weekdays must be unique values from 0 (Monday) to 6 (Sunday)')
        return value

    @model_validator(mode='after')
    def valid_session(self):
        if self.start_time == self.end_time:
            raise ValueError('Trading session must have different start and end times')
        return self


class AutomationDeleteRequest(BaseModel):
    confirm: bool = False
    account_id: str
    confirm_name: str
    version: int = Field(ge=1)


class AutomationArmRequest(BaseModel):
    confirm_management: bool = False
    confirm_practice: bool = False
    confirm_live: bool = False
    account_id: Optional[str] = None


class ExecutionRequest(BaseModel):
    symbol: str
    mode: StrategyMode = StrategyMode.LONG_TERM
    confirm: bool = False
    request_id: Optional[str] = None


class OptimizerRunRequest(BaseModel):
    symbol: str
    n_trials: int = 12
    seed: int = 42
    create_challenger: bool = False


class WeeklyReportMeta(BaseModel):
    report_id: str
    week_key: str
    generated_at: str
    source: str
    model_id: Optional[str] = None
    model_version: str
    instrument_count: int


class InstrumentAnalysis(BaseModel):
    level_policy_version: Optional[str] = None
    symbol: str
    name: str
    current_price: float
    analysis_date: date
    last_updated: str
    monthly_trend: TrendAnalysis
    weekly_pullback: PullbackAnalysis
    daily_strength: StrengthAnalysis
    market_phase: PhaseAnalysis
    volatility_risk: VolatilityAnalysis
    fundamentals: FundamentalsAnalysis
    backtest_results: BacktestAnalysis
    candle_patterns: CandleAnalysis
    benchmark_direction: Signal
    trade_signal: TradeSignal
    technical_indicators: Optional[TechnicalAnalysis] = None
    position_sizing: Optional[PositionSizing] = None
    news_sentiment: Optional[NewsSentiment] = None
    pullback_warning: Optional[PullbackWarningAnalysis] = None
    relative_strength: Optional[RelativeStrengthAnalysis] = None
    expert_trade_plan: Optional[Dict[str, Any]] = None
    strategy_mode: StrategyMode = StrategyMode.LONG_TERM
    intermarket_context: Optional['IntermarketContext'] = None
    session_context: Optional[SessionContext] = None
    instrument_correlations: Optional[InstrumentCorrelations] = None
    volume_profile: Optional[VolumeProfile] = None
    session_vwap: Optional[SessionVWAP] = None
    liquidity_map: Optional[LiquidityMap] = None
    block_flow: Optional[BlockFlowDetection] = None
    geopolitical_risk: Optional[GeopoliticalRisk] = None
    blowoff_top: Optional[BlowOffTopAnalysis] = None
    oil_market_context: Optional[OilMarketContext] = None
    position_exit: Optional['PositionExitAnalysis'] = None
    intraday_signals: Optional[List[IntradaySignal]] = None
    trade_plan: Optional['TradePlan'] = None
    strategy_settings: Optional['StrategySettings'] = None
    market_regime: Optional[MarketRegime] = None
    instrument_profile: Optional[InstrumentProfile] = None
    shadow_evals: List[ShadowEvaluation] = []
    strategy_selection: Optional[StrategySelectionResult] = None


class PerformanceSummary(BaseModel):
    total_pnl_percent: float
    total_trades: int
    win_rate: float
    best_trade_symbol: str
    best_trade_pnl: float
    worst_trade_symbol: str
    worst_trade_pnl: float
    description: str


class CorrelationData(BaseModel):
    labels: List[str]
    matrix: List[List[float]]


class PsychologicalGuardrail(BaseModel):
    status: SystemStatus
    daily_pnl: float
    daily_loss_limit: float
    consecutive_losses: int
    max_consecutive_losses: int
    lockdown_reason: str
    message: str


class AnalysisFailure(BaseModel):
    symbol: str
    reason: str


class AnalysisResponse(BaseModel):
    analysis_timestamp: str
    instruments: List[InstrumentAnalysis]
    weekly_performance: Optional[PerformanceSummary] = None
    correlation_data: Optional[CorrelationData] = None
    psychological_guardrail: Optional[PsychologicalGuardrail] = None
    is_stale: bool = False
    served_from_cache: bool = False
    data_age_minutes: Optional[int] = None
    analysis_failures: List[AnalysisFailure] = []


class InstrumentConfig(BaseModel):
    symbol: str
    name: str


class StrategySettings(BaseModel):
    conviction_threshold: int
    adx_threshold: int
    atr_multiplier_tp: float
    atr_multiplier_sl: float
    portfolio_value: float
    risk_per_trade_percent: float
    aggressiveness_mode: str = "balanced"  # "conservative" | "balanced" | "aggressive"


class ReplayParameters(BaseModel):
    conviction_threshold: int = Field(ge=REPLAY_CONVICTION_MIN, le=REPLAY_CONVICTION_MAX)
    adx_threshold: int = Field(ge=REPLAY_ADX_MIN, le=REPLAY_ADX_MAX)
    atr_multiplier_tp: float = Field(gt=0, le=REPLAY_ATR_MULTIPLIER_MAX, allow_inf_nan=False)
    atr_multiplier_sl: float = Field(gt=0, le=REPLAY_ATR_MULTIPLIER_MAX, allow_inf_nan=False)
    aggressiveness_mode: Literal['conservative', 'balanced', 'aggressive']

    model_config = {'extra': 'forbid'}


class ReplaySession(BaseModel):
    timezone: str = 'UTC'
    weekdays: List[int] = Field(default_factory=lambda: list(range(7)), min_length=1, max_length=7)
    start_time: str = '08:00'
    end_time: str = '17:00'
    direction: Literal['long', 'short', 'either'] = 'either'
    minimum_quality: int = Field(default=60, ge=0, le=100)

    @field_validator('timezone')
    @classmethod
    def valid_replay_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError('Unknown timezone')
        return value

    @field_validator('weekdays')
    @classmethod
    def valid_replay_days(cls, value):
        if any(day not in range(7) for day in value) or len(set(value)) != len(value):
            raise ValueError('Use unique weekdays from 0 to 6')
        return value

    @field_validator('start_time', 'end_time')
    @classmethod
    def valid_replay_time(cls, value):
        from datetime import datetime
        if len(value) != 5:
            raise ValueError('Use HH:MM')
        datetime.strptime(value, '%H:%M')
        return value


class SimulationSettings(BaseModel):
    acknowledged: Literal[True]
    capital: float = Field(default=REPLAY_SIMULATION_CAPITAL, gt=0)
    allocation: float = Field(default=REPLAY_SIMULATION_ALLOCATION, gt=0)
    risk_pct: float = Field(default=EXEC_MAX_RISK_PCT_TRADE, gt=0, le=EXEC_MAX_RISK_PCT_TRADE)
    currency: str = Field(default='USD', pattern=r'^[A-Z]{3}$')
    contract_multiplier: float = Field(gt=0)
    unit_step: float = Field(default=REPLAY_SIMULATION_STEP, gt=0)
    spread: float = Field(default=REPLAY_SIMULATION_SPREAD, ge=0)
    slippage: float = Field(default=REPLAY_SIMULATION_SLIPPAGE, ge=0)
    commission_per_unit: float = Field(default=0, ge=0)
    model_config = {'extra': 'forbid', 'allow_inf_nan': False}


class SimulatedTrade(BaseModel):
    signal_time: str
    entry_time: str
    direction: Literal['long', 'short']
    reference_entry: float
    raw_entry: float
    entry: float
    units: float
    notional: float
    risk_amount: float
    stop: float
    target: float
    status: Literal['open', 'closed'] = 'open'
    exit_time: Optional[str] = None
    exit: Optional[float] = None
    exit_reason: Optional[str] = None
    ambiguous: bool = False
    gross_pl: Optional[float] = None
    costs: float
    net_pl: Optional[float] = None
    unrealized_pl: Optional[float] = None
    model_config = {'extra': 'forbid', 'allow_inf_nan': False}


class SimulationPending(BaseModel):
    checked_at: str
    plan: TradePlan


class SimulationState(BaseModel):
    binding: str
    through: AwareDatetime
    cash: float
    position: Optional[SimulatedTrade] = None
    pending: Optional[SimulationPending] = None
    closed_trades: int = Field(default=0, ge=0)
    last_bar: Optional[str] = None
    model_config = {'extra': 'forbid', 'allow_inf_nan': False}


class SimulationResult(BaseModel):
    methodology: str
    settings: SimulationSettings
    trades: List[SimulatedTrade]
    realized_pl: float
    unrealized_pl: Optional[float] = None
    skipped: Dict[str, int]
    state: SimulationState
    limitations: List[str]


class ReplayRequest(BaseModel):
    symbol: str = Field(pattern=r'^[A-Z0-9]{2,12}$')
    mode: Literal['long_term', 'short_term', 'intraday', 'intraday_momentum_v1', 'intraday_fast_v1'] = 'short_term'
    start: AwareDatetime
    end: AwareDatetime
    plan_id: Optional[str] = Field(default=None, pattern=r'^[a-zA-Z0-9]+$')
    session: ReplaySession = Field(default_factory=ReplaySession)
    exclude_start: bool = False
    allow_empty: bool = False
    simulation: Optional[SimulationSettings] = None
    simulation_states: Dict[Literal['baseline', 'candidate', 'strategy'], SimulationState] = Field(default_factory=dict)
    candidate: Optional[ReplayParameters] = None
    comparison_mode: Optional[Literal['long_term', 'short_term', 'intraday', 'intraday_momentum_v1', 'intraday_fast_v1']] = None

    model_config = {'extra': 'forbid'}


class ReplayCheck(BaseModel):
    name: str
    status: Literal['passed', 'blocked', 'unknown']
    detail: str


class ReplayPoint(BaseModel):
    checked_at: str
    price: float
    score: Optional[int] = None
    adx: Optional[float] = None
    quality: Optional[int] = None
    direction: str = 'neutral'
    result: Literal['blocked', 'incomplete']
    checks: List[ReplayCheck]
    reasons: List[str] = Field(default_factory=list)
    trade_plan: Optional[TradePlan] = None
    entry_blockers: List[str] = Field(default_factory=list)
    entry_distance: Optional[float] = None
    entry_tolerance: Optional[float] = None
    effective_conviction_threshold: Optional[int] = None
    reference_reached_later: Optional[bool] = None


class AutomationEvaluation(BaseModel):
    evaluation_id: str
    plan_id: str
    plan_version: int
    checked_at: str
    broker: Literal['oanda', 'capital']
    environment: Literal['practice', 'live']
    mode: str
    stage: str
    request_id: Optional[str] = None
    checks: List[ReplayCheck] = Field(default_factory=list)


class AutomationEvaluationsResponse(BaseModel):
    evaluations: List[AutomationEvaluation]
    limit: int
    complete_history: bool = False


class ReplayCoverage(BaseModel):
    timeframe: str
    first_candle: Optional[str] = None
    last_candle: Optional[str] = None
    completed_warmup_bars: int
    evaluation_bars: int
    largest_opening_gap_seconds: Optional[float] = None
    gap_assessment: str = 'none observed'


class ReplaySessionCoverage(BaseModel):
    total_checks: int
    inside_session: int
    outside_session: int
    requested_start_local: str
    requested_end_local: str
    local_dates_with_checks: List[str] = Field(default_factory=list)
    local_dates_without_checks: List[str] = Field(default_factory=list)


class ReplayResponse(BaseModel):
    level_policy_version: str = EXEC_LEVEL_POLICY_VERSION
    run_id: str
    methodology: str
    source: str
    source_version: Optional[int] = None
    symbol: str
    mode: str
    broker: str
    environment: str
    baseline: ReplayParameters
    candidate: Optional[ReplayParameters] = None
    baseline_session: ReplaySession
    dataset_ids: Dict[str, str]
    coverage: Dict[str, ReplayCoverage] = Field(default_factory=dict)
    session_coverage: ReplaySessionCoverage
    coverage_warnings: List[str] = Field(default_factory=list)
    research_findings: List[str] = Field(default_factory=list)
    strategy_comparison: Optional['ReplayResponse'] = None
    timeframes: Dict[str, str] = Field(default_factory=dict)
    requested_start: AwareDatetime
    requested_end: AwareDatetime
    analysis_params: Dict[str, Any]
    provider: str
    limitations: List[str]
    simulation: Optional[SimulationResult] = None
    candidate_simulation: Optional[SimulationResult] = None
    baseline_points: List[ReplayPoint]
    candidate_points: List[ReplayPoint] = Field(default_factory=list)
    comparison: List[str] = Field(default_factory=list)
    read_only: Literal[True] = True
    order_submitted: Literal[False] = False


class ReplayApplyRequest(BaseModel):
    expected: ReplayParameters
    candidate: ReplayParameters
    confirm: Literal[True]

    model_config = {'extra': 'forbid'}


class OptionalFeatures(BaseModel):
    scanner: bool = False
    policies: bool = False
    alerts: bool = False
    journal: bool = False


class PracticeExecutionLimits(BaseModel):
    risk_pct_max: float = EXEC_MAX_RISK_PCT_TRADE
    aggregate_risk_pct_max: float = EXEC_MAX_RISK_PCT_AGGREGATE
    daily_loss_pct_max: float = EXEC_MAX_DAILY_LOSS_PCT
    open_positions_max: int = EXEC_MAX_OPEN_POSITIONS
    entry_deviation_pct_max: float = EXEC_MAX_ENTRY_DEVIATION_PCT
    minimum_quality_default: int = EXEC_DEFAULT_MIN_QUALITY
    expiry_hours_default: int = EXEC_DEFAULT_AUTOMATION_HOURS
    expiry_hours_max: int = EXEC_MAX_AUTOMATION_DAYS * 24
    live_allocation_max: float = EXEC_LIVE_ALLOCATION_MAX
    live_currency: str = EXEC_LIVE_CURRENCY


class SystemConfigurationItem(BaseModel):
    key: str
    label: str
    state: Literal['enabled', 'disabled', 'configured', 'missing', 'not_checked', 'unsupported']
    detail: str
    source: Optional[str] = None


class SystemTradingConfiguration(BaseModel):
    broker: Literal['oanda', 'capital']
    environment: Literal['practice', 'live']
    supported: bool = True
    items: List[SystemConfigurationItem]


class SystemConfigurationResponse(BaseModel):
    checked_at: str
    read_only: Literal[True] = True
    level_policy_version: str = EXEC_LEVEL_POLICY_VERSION
    scopes: List[SystemTradingConfiguration]
    shared: List[SystemConfigurationItem]
    limits: PracticeExecutionLimits = Field(default_factory=PracticeExecutionLimits)


class CapitalContext(BaseModel):
    broker: Literal['capital'] = 'capital'
    environment: Literal['practice'] = 'practice'
    read_only: Literal[True] = True
    execution_enabled: Literal[False] = False
    account_id: Optional[str] = None
    currency: Optional[str] = None
    checked_at: str


class CapitalDiscoveredAccount(BaseModel):
    account_id: str = Field(min_length=1)
    name: Optional[str] = None
    currency: str = Field(min_length=1)
    account_type: str = Field(min_length=1)
    status: str = Field(min_length=1)
    preferred: bool = False
    active: bool


class CapitalAccountDiscovery(BaseModel):
    broker: Literal['capital'] = 'capital'
    environment: Literal['practice'] = 'practice'
    read_only: Literal[True] = True
    execution_enabled: Literal[False] = False
    checked_at: str
    configured_account_id: Optional[str] = None
    active_account_id: str = Field(min_length=1)
    accounts: List[CapitalDiscoveredAccount]


class CapitalAccountStatus(CapitalContext):
    enabled: bool = False
    connected: bool = False
    account_type: Optional[str] = None
    account_status: Optional[str] = None
    balance: Optional[float] = Field(default=None, allow_inf_nan=False)
    deposit: Optional[float] = Field(default=None, allow_inf_nan=False)
    profit_loss: Optional[float] = Field(default=None, allow_inf_nan=False)
    available: Optional[float] = Field(default=None, allow_inf_nan=False)
    error: Optional[str] = None


class CapitalMarket(BaseModel):
    epic: str
    name: str
    instrument_type: Optional[str] = None
    market_status: Optional[str] = None
    bid: Optional[float] = Field(default=None, allow_inf_nan=False)
    offer: Optional[float] = Field(default=None, allow_inf_nan=False)
    broker_quote_time: Optional[str] = None
    delay_time: Optional[float] = Field(default=None, allow_inf_nan=False)
    lot_size: Optional[float] = Field(default=None, allow_inf_nan=False)


class CapitalMarketsResponse(CapitalContext):
    markets: List[CapitalMarket]
    truncated: bool = False


class CapitalDealingRule(BaseModel):
    unit: Optional[str] = None
    value: Optional[float] = Field(default=None, allow_inf_nan=False)


class CapitalMarketDetails(CapitalContext):
    market: CapitalMarket
    instrument_currency: Optional[str] = None
    margin_factor: Optional[float] = Field(default=None, allow_inf_nan=False)
    margin_factor_unit: Optional[str] = None
    min_deal_size: CapitalDealingRule
    max_deal_size: CapitalDealingRule
    min_size_increment: CapitalDealingRule
    min_stop_or_profit_distance: CapitalDealingRule
    opening_hours: Dict[str, Any] = Field(default_factory=dict)


class CapitalPosition(BaseModel):
    deal_id: str
    epic: str
    name: str
    direction: str
    currency: Optional[str] = None
    size: Optional[float] = Field(default=None, allow_inf_nan=False)
    entry_price: Optional[float] = Field(default=None, allow_inf_nan=False)
    stop_loss: Optional[float] = Field(default=None, allow_inf_nan=False)
    take_profit: Optional[float] = Field(default=None, allow_inf_nan=False)
    unrealized_pl: Optional[float] = Field(default=None, allow_inf_nan=False)
    market_status: Optional[str] = None
    broker_quote_time: Optional[str] = None


class CapitalPositionsResponse(CapitalContext):
    positions: List[CapitalPosition]


class PracticeAccountStatus(BaseModel):
    level_policy_version: str = EXEC_LEVEL_POLICY_VERSION
    limits: PracticeExecutionLimits = Field(default_factory=PracticeExecutionLimits)
    connected: bool
    broker: str = 'oanda'
    environment: Literal['practice', 'live'] = 'practice'
    owner_authorized: bool = True
    authenticated_user_id: Optional[str] = None
    allocation_eligible: bool = False
    execution_enabled: bool = False
    storage_ready: bool = False
    management_enabled: bool = False
    campaign_enabled: bool = False
    account_id: Optional[str] = None
    currency: Optional[str] = None
    balance: Optional[float] = None
    equity: Optional[float] = None
    unrealized_pl: Optional[float] = None
    margin_available: Optional[float] = None
    last_transaction_id: Optional[str] = None
    connection_type: Optional[str] = None
    error: Optional[str] = None


class AutomationPlanStatus(AutomationPlanRequest):
    deleted_at: Optional[str] = None
    management_policy_version: Optional[str] = None
    management_authorized: bool = False
    campaign_stage: int = 0
    level_policy_version: Optional[str] = None
    live_authorized: bool = False
    live_authorized_at: Optional[str] = None
    plan_id: str
    account_id: str
    currency: str
    state: str
    run_status: str
    reason: str
    strategy_settings: StrategySettings
    created_at: str
    updated_at: str
    version: int
    expires_at: Optional[str] = None
    last_checked_at: Optional[str] = None
    request_id: Optional[str] = None


class AutomationPlansResponse(BaseModel):
    plans: List[AutomationPlanStatus]


class AutomationDiagnosticError(BaseModel):
    detail: Any
    diagnostic_id: str
    stage: str
    error_code: str


class AutomationReadinessCheck(BaseModel):
    stage: str
    label: str
    status: Literal['passed', 'failed', 'not_checked']
    duration_ms: float = Field(default=0, ge=0)
    error_code: Optional[str] = None
    message: str


class AutomationReadinessResponse(BaseModel):
    diagnostic_id: str
    checked_at: str
    broker: Literal['oanda', 'capital']
    environment: Literal['practice', 'live']
    plan_id: str
    plan_version: int
    prerequisites_passed: bool
    read_only: Literal[True] = True
    activation_authorized: Literal[False] = False
    order_submitted: Literal[False] = False
    checks: List[AutomationReadinessCheck]


class PracticeExecutionIntent(BaseModel):
    symbol: str
    direction: Literal['long', 'short']
    entry_price: float
    stop_loss: float
    take_profit: float
    units: float
    risk_amount: float
    risk_pct: float
    price_bound: float
    strategy_version: str
    source: str
    signal_score: Optional[int] = None
    model_version: str


class BrokerTradeStatus(BaseModel):
    id: str
    state: str
    instrument: Optional[str] = None
    price: Optional[str] = None
    initialUnits: Optional[str] = None
    currentUnits: Optional[str] = None
    unrealizedPL: Optional[str] = None
    realizedPL: Optional[str] = None
    financing: Optional[str] = None
    dividendAdjustment: Optional[str] = None
    openTime: Optional[str] = None
    closeTime: Optional[str] = None
    has_protective_stop: bool
    stop_loss: Optional[str] = None
    stop_order_state: Optional[str] = None
    take_profit: Optional[str] = None
    take_profit_state: Optional[str] = None
    trailing_stop_distance: Optional[str] = None
    refreshed_at: Optional[str] = None

    @field_validator('price', 'stop_loss', 'take_profit', 'trailing_stop_distance')
    @classmethod
    def positive_broker_price(cls, value):
        if value is not None:
            finite_positive(value)
        return value

    @field_validator('initialUnits', 'currentUnits', 'unrealizedPL', 'realizedPL', 'financing', 'dividendAdjustment')
    @classmethod
    def finite_broker_value(cls, value):
        if value is not None:
            try:
                if not Decimal(value).is_finite():
                    raise ValueError('Broker value must be finite')
            except InvalidOperation:
                raise ValueError('Broker value must be numeric')
        return value


class PracticeExecutionDecision(BaseModel):
    management_warning: Optional[str] = None
    management_checked_at: Optional[str] = None
    management: ManagementPolicy = Field(default_factory=ManagementPolicy)
    management_policy_version: Optional[str] = None
    management_authorized: bool = False
    campaign_stage: Optional[int] = None
    exit_units: Optional[List[float]] = None
    plan_id: Optional[str] = None
    mode: Optional[StrategyMode] = None
    canonical_plan: Optional['TradePlan'] = None
    execution_reward_risk: Optional[float] = None
    broker: Literal['oanda', 'capital'] = 'oanda'
    environment: Literal['practice', 'live'] = 'practice'
    risk_basis: Optional[float] = None
    symbol: str
    evaluated_at: str
    approved: bool
    order_placed: bool
    status: str
    account_state_source: str = 'unavailable'
    advisory_gate_reasons: List[str] = Field(default_factory=list)
    gateway_reasons: List[str] = Field(default_factory=list)
    intent: Optional[PracticeExecutionIntent] = None
    equity: Optional[float] = None
    allocation: Optional[float] = None
    daily_loss_pct: Optional[float] = None
    aggregate_risk_pct: Optional[float] = None
    currency: Optional[str] = None
    account_id: Optional[str] = None
    request_id: Optional[str] = None
    client_order_id: Optional[str] = None
    execution_blocked: Optional[str] = None
    trade_id: Optional[str] = None
    broker_transaction_id: Optional[str] = None
    broker_trade: Optional[BrokerTradeStatus] = None
    status_warning: Optional[str] = None


class PracticeActivityResponse(BaseModel):
    decisions: List[PracticeExecutionDecision]


class TradingOverviewRecords(BaseModel):
    broker: Literal['oanda', 'capital']
    environment: Literal['practice', 'live']
    account_id: str
    retrieved_at: str
    plans: List[AutomationPlanStatus]
    decisions: List[PracticeExecutionDecision]


# ──────────────────────────────────────────────────────────────────────────────
# Trading Decision Agent Models
# ──────────────────────────────────────────────────────────────────────────────

class TradingDirection(str, Enum):
    LONG = "long"
    SHORT = "short"
    BOTH = "both"
    OFF = "off"


class EntryStrategy(str, Enum):
    PULLBACK_UPTREND = "pullback_uptrend"  # Buy pullbacks in established uptrend
    SUPPORT_REBOUND = "support_rebound"  # Buy confirmed support rebounds
    RALLY_RESISTANCE = "rally_resistance"  # Sell rallies into resistance
    BREAKOUT = "breakout"  # Trade breakouts with momentum
    MEAN_REVERSION = "mean_reversion"  # Trade ranges/fades


class TradingPolicy(BaseModel):
    """Per-instrument trading policy configuration."""
    symbol: str
    name: str
    allowed_direction: TradingDirection
    entry_strategy: EntryStrategy
    min_ema_trend: int = 20  # Minimum EMA period for trend confirmation
    max_rsi_entry: float = 70.0  # Don't enter if RSI above this (for longs)
    min_rsi_entry: float = 30.0  # Don't enter if RSI below this (for shorts)
    max_risk_per_trade_percent: float = 0.5  # Override global if needed
    max_position_size: Optional[int] = None  # Max units/lots
    require_atr_filter: bool = True  # Check ATR regime before entry
    require_adx_filter: bool = True  # Check ADX trend strength
    enabled: bool = True
    notes: str = ""


class SignalRecommendation(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"
    WAIT = "WAIT"


class SignalCondition(BaseModel):
    """Individual condition contributing to the signal."""
    name: str
    status: str  # "PASS" | "FAIL" | "NEUTRAL"
    value: float
    threshold: float
    description: str


class SignalScanResult(BaseModel):
    """Result of scanning an instrument against its trading policy."""
    symbol: str
    policy: TradingPolicy
    current_price: float
    timestamp: str
    recommendation: SignalRecommendation
    confidence: float  # 0-100
    conditions: List[SignalCondition]
    trend_status: str  # "bullish" | "bearish" | "neutral"
    rsi_value: float
    atr_value: float
    entry_zone: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    risk_reward_ratio: Optional[float] = None
    reason: str = ""
    violation_reason: str = ""  # If recommendation is WAIT due to policy violation
    ai_explanation: Optional[Dict[str, Any]] = None  # AI-generated explanation


class PositionExitAnalysis(BaseModel):
    """Systematic loss-cutting analysis for existing positions."""
    position_confirmed: bool = False
    should_exit: bool
    exit_urgency: str  # "IMMEDIATE" | "HIGH" | "MODERATE" | "LOW" | "NONE"
    exit_reason: str
    position_health: str  # "CRITICAL" | "DAMAGED" | "WEAKENING" | "HEALTHY" | "STRONG"
    divergence_detected: bool
    divergence_type: str  # "trend_reversal" | "momentum_shift" | "support_break" | "none"
    current_drawdown_pct: float
    max_acceptable_drawdown_pct: float
    time_in_position_bars: int
    recommended_action: str
    stop_loss_level: Optional[float] = None
    recovery_probability: float  # 0 to 1
    factors: List[str] = []


class SwingReversalAnalysis(BaseModel):
    """Swing trade reversal detection using divergence analysis."""
    symbol: str
    reversal_detected: bool
    primary_signal: Optional[Dict[str, Any]] = None
    divergences: Dict[str, Optional[Dict[str, Any]]] = {}
    multi_timeframe: Dict[str, Any] = {}
    position_strategy: Dict[str, Any] = {}
    current_price: Optional[float] = None
    risk_level: str = "LOW"


class PyramidPosition(BaseModel):
    """Active position being managed with pyramid technique."""
    id: str
    user_id: str
    symbol: str
    direction: str  # 'long' or 'short'
    entry_price: float
    initial_lots: int
    current_lots: int
    current_stop_loss: float
    current_price: float
    unrealized_pnl: float
    created_at: str
    updated_at: str
    pyramid_level: int = 1  # Current pyramid level (1-5)
    status: str = "active"  # 'active', 'partial_exit', 'closed', 'history'


class PyramidRecommendation(BaseModel):
    """Recommendation for pyramid position management."""
    position_id: str
    action: str  # 'HOLD', 'ADD_POSITION', 'MOVE_STOP', 'PARTIAL_EXIT', 'CLOSE_ALL'
    current_price: float
    target_add_price: Optional[float] = None
    target_add_lots: Optional[int] = None
    new_stop_loss: Optional[float] = None
    reason: str = ""
    risk_reward: Optional[float] = None
    confidence: float = 0.0
    pyramid_stage: str = ""  # 'BASE', 'BUILD_1', 'BUILD_2', 'BUILD_3', 'PEAK'


class PyramidLevel(BaseModel):
    """Individual pyramid level configuration."""
    level: int
    price_target: float
    lots_to_add: int
    cumulative_lots: int
    stop_loss_adjustment: float
    description: str


class PyramidPlan(BaseModel):
    """Complete pyramid plan for a position."""
    position_id: str
    symbol: str
    direction: str
    current_level: int
    max_levels: int = 5
    levels: List[PyramidLevel] = []
    current_recommendation: PyramidRecommendation
    total_risk: float
    total_reward: float
    overall_risk_reward: float


