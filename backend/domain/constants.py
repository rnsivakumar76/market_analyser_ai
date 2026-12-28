"""
Domain constants — every magic number lives here.

Grouping convention:
  INDICATOR_*   — technical indicator parameters
  SIGNAL_*      — scoring weights and thresholds
  FILTER_*      — hard-filter thresholds
  VOLATILITY_*  — ATR / HV regime boundaries
  FIB_*         — Fibonacci ratios
  POSITION_*    — position-sizing parameters
  RVOL_*        — relative volume thresholds
  PULLBACK_*    — pullback detection parameters
  MACD_*        — MACD calculation spans
  BB_*          — Bollinger Bands parameters
  WARNING_*     — pullback warning scoring
"""

ENTRY_ANCHOR_MAX_DEVIATION_PCT: float = 0.05
REPLAY_MAX_CHECKS: int = 64
REPLAY_MAX_DAYS: int = 14
REPLAY_MIN_CONTEXT_BARS: int = 50
REPLAY_VERSION: str = 'price-signal-replay-v2'
RESEARCH_FAST_VERSION = 'intraday_fast_v1'
REPLAY_SIMULATION_VERSION = 'ohlc-next-open-v1'
REPLAY_SIMULATION_CAPITAL = 10000.0
REPLAY_SIMULATION_ALLOCATION = 1000.0
REPLAY_SIMULATION_STEP = 0.01
REPLAY_SIMULATION_SPREAD = 1.0
REPLAY_SIMULATION_SLIPPAGE = 0.25
REPLAY_INTERVAL_DAYS = {'5min': 1 / 288, '15min': 1 / 96, '1h': 1 / 24, '4h': 1 / 6, '1day': 1, '1week': 7, '1month': 31}
INTRADAY_MOMENTUM_VERSION = 'intraday_momentum_v1'
AUTOMATION_EVALUATION_LIMIT = 50
REPLAY_HISTORY_BUFFER_BARS: int = 2
REPLAY_PROVIDER_MAX_BARS: int = 5000
REPLAY_CONVICTION_MIN: int = 20
REPLAY_CONVICTION_MAX: int = 95
REPLAY_ADX_MIN: int = 10
REPLAY_ADX_MAX: int = 50
REPLAY_ATR_MULTIPLIER_MAX: float = 10.0

BACKTEST_MODEL_VERSION: str = 'historical-proxy-v2'
BACKTEST_MIN_BARS: int = 150
BACKTEST_WARMUP_BARS: int = 100
BACKTEST_EVALUATION_BARS_MAX: int = 400
BACKTEST_TRAILING_ENTRY_BARS: int = 10

CAPITAL_HTTP_TIMEOUT_SECONDS: int = 15
CAPITAL_SESSION_IDLE_SECONDS: int = 540
CAPITAL_LOGIN_RETRY_SECONDS: int = 15
CAPITAL_MARKET_RESULTS_MAX: int = 50

# Capital demo execution: explicit internal-symbol → demo EPIC allowlist.
# Market-search suggestions are NOT an execution mapping; a symbol can only be
# traded on the demo account when it is reviewed and listed here. The owner must
# verify each EPIC on the demo account (instrument currency must be USD).
CAPITAL_DEMO_EPIC_MAP: dict = {
    'XAU': 'GOLD',
    'XAG': 'SILVER',
    'WTI': 'OIL_CRUDE',
    'BTC': 'BTCUSD',
}

# ── Technical Indicators ────────────────────────────────────────────────────
INDICATOR_RSI_PERIOD: int = 14
INDICATOR_RSI_OVERSOLD: float = 30.0
INDICATOR_RSI_OVERBOUGHT: float = 70.0
INDICATOR_RSI_BULLISH_THRESHOLD: float = 55.0
INDICATOR_RSI_BEARISH_THRESHOLD: float = 45.0

INDICATOR_ATR_PERIOD: int = 14
INDICATOR_ADX_PERIOD: int = 14
INDICATOR_ADX_STRONG_TREND: float = 30.0
INDICATOR_ADX_DEVELOPING_TREND: float = 20.0

INDICATOR_FAST_MA_PERIOD: int = 20
INDICATOR_SLOW_MA_PERIOD: int = 50
INDICATOR_VWAP_PERIOD: int = 20
INDICATOR_VWAP_OVEREXTENDED_PCT: float = 1.5

INDICATOR_LRL_PERIOD: int = 20          # Linear regression lookback for line of least resistance
INDICATOR_LRL_SLOPE_THRESHOLD: float = 0.001  # Normalised slope (0.1% per bar)

# ── MACD ────────────────────────────────────────────────────────────────────
MACD_FAST_SPAN: int = 12
MACD_SLOW_SPAN: int = 26
MACD_SIGNAL_SPAN: int = 9

# ── Bollinger Bands ─────────────────────────────────────────────────────────
BB_PERIOD: int = 20
BB_STD_DEV: int = 2

# ── Fibonacci Ratios ────────────────────────────────────────────────────────
FIB_RET_236: float = 0.236
FIB_RET_382: float = 0.382
FIB_RET_500: float = 0.500
FIB_RET_618: float = 0.618
FIB_EXT_1272: float = 1.272
FIB_EXT_1618: float = 1.618
FIB_LOOKBACK_BARS: int = 60            # How far back to find swing high/low

# ── Signal Scoring Weights ──────────────────────────────────────────────────
SIGNAL_WEIGHT_TREND: int = 40          # Monthly trend contribution (max ±40)
SIGNAL_WEIGHT_PULLBACK: int = 30       # Weekly pullback contribution (max ±30)
SIGNAL_WEIGHT_STRENGTH: int = 30       # Daily strength contribution (max ±30)

SIGNAL_PULLBACK_FULL_SCORE: int = 30   # Near support in uptrend
SIGNAL_PULLBACK_HALF_SCORE: int = 15   # Pullback detected, not yet at support
SIGNAL_PULLBACK_NO_PULLBACK: int = 5   # Extended from support

SIGNAL_STRENGTH_ALIGNED: int = 30      # Daily signal matches trend
SIGNAL_STRENGTH_COUNTER: int = 10      # Daily signal fights trend
SIGNAL_BEARISH_CONT: int = 20          # Downtrend continuation
SIGNAL_BEARISH_BOUNCE: int = 10        # Bounce in downtrend

# ── Neutral-Trend Tactical Bias ──────────────────────────────────────────────
# When the monthly trend is NEUTRAL the trend factor is 0 and the standard
# pullback factor also returns 0 — wasting the largest weight in the RANGING
# regime (pullback=45). In that case daily momentum becomes the *tactical* bias:
# it earns the full strength weight (it is not "counter" to any trend) plus a
# fraction of the otherwise-wasted pullback weight when price sits at a
# mean-reversion location. The result is dampened to reflect lower conviction
# (no long-term trend backing) and can never reach full trade-worthy conviction
# on its own.
SIGNAL_NEUTRAL_TREND_TACTICAL_DAMPEN: float = 0.7   # Conviction haircut, no trend backing
SIGNAL_NEUTRAL_TREND_PB_SUPPORT_FRACTION: float = 0.5   # Pullback weight used when at support
SIGNAL_NEUTRAL_TREND_PB_DETECTED_FRACTION: float = 0.25  # Pullback weight used when pulling back

# ── Signal Thresholds ───────────────────────────────────────────────────────
SIGNAL_CONVICTION_THRESHOLD: int = 70  # Minimum score for trade-worthy
SIGNAL_DEVELOPING_THRESHOLD: int = 20  # Below this = truly neutral
SIGNAL_TACTICAL_THRESHOLD: int = 50    # Minimum score for a tactical reduced-size entry

# ── ADX Regime Boundaries (for adaptive scoring) ─────────────────────────────
SIGNAL_ADX_RANGING: float = 20.0   # ADX < 20  → no clear trend (mean-reversion valid)
SIGNAL_ADX_TRENDING: float = 30.0  # ADX >= 30 → trending (momentum valid)
SIGNAL_ADX_STRONG: float = 45.0    # ADX >= 45 → strong trend

# ── Regime-Adaptive Weight Table ──────────────────────────────────────────────
# Total always = 100 so the SIGNAL_CONVICTION_THRESHOLD (70) needs no change.
# In RANGING markets pullback-to-support is more reliable than raw trend direction.
# In TRENDING markets, the prevailing trend dominates and mean-reversion weight drops.
SIGNAL_ADX_REGIME_WEIGHTS: dict = {
    "RANGING":  {"trend": 25, "pullback": 45, "strength": 30},  # ADX < 20
    "NORMAL":   {"trend": 40, "pullback": 30, "strength": 30},  # 20 <= ADX < 30
    "TRENDING": {"trend": 50, "pullback": 20, "strength": 30},  # 30 <= ADX < 45
    "STRONG":   {"trend": 55, "pullback": 15, "strength": 30},  # ADX >= 45
}

# ── Hard Filters ────────────────────────────────────────────────────────────
FILTER_ADX_THRESHOLD: float = 20.0     # ADX must exceed this for trade-worthy
FILTER_MACRO_SCORE_PENALTY: int = 20   # Score reduction when macro shield active

# ── Volatility Regimes ──────────────────────────────────────────────────────
VOLATILITY_LOW_PERCENTILE: float = 25.0
VOLATILITY_NORMAL_PERCENTILE: float = 60.0
VOLATILITY_ELEVATED_PERCENTILE: float = 80.0

VOLATILITY_ATR_COMPRESSION_RATIO: float = 0.8   # ATR < 80% of avg = compressed
VOLATILITY_HV_ANNUALISE_FACTOR: float = 252.0

# ── ATR Multipliers (Stop Loss / Take Profit) ───────────────────────────────
VOLATILITY_ATR_SL_MULTIPLIER: float = 1.5
VOLATILITY_ATR_TP1_MULTIPLIER: float = 1.0
VOLATILITY_ATR_TP2_MULTIPLIER: float = 2.0
VOLATILITY_ATR_TP3_MULTIPLIER: float = 3.0

# ── Regime-Adaptive ATR Multiplier Table ─────────────────────────────────────
# Multipliers are widened in ELEVATED/EXTREME regimes (fast markets need room)
# and tightened in COMPRESSED/LOW regimes (range contraction → precision entries).
# Keys match the regime strings returned by _calc_volatility_regime().
# R/R maintained at 2:1 across all regimes (tp3 / sl = 2.0).
VOLATILITY_REGIME_ATR_MULTIPLIERS: dict = {
    "LOW":      {"sl": 1.0, "tp1": 0.75, "tp2": 1.5, "tp3": 2.0},
    "NORMAL":   {"sl": 1.5, "tp1": 1.0,  "tp2": 2.0, "tp3": 3.0},
    "ELEVATED": {"sl": 2.0, "tp1": 1.25, "tp2": 2.5, "tp3": 4.0},
    "EXTREME":  {"sl": 2.5, "tp1": 1.5,  "tp2": 3.0, "tp3": 5.0},
}

# ── Breakout Detection ──────────────────────────────────────────────────────
BREAKOUT_DONCHIAN_PERIOD: int = 20      # Donchian channel lookback
BREAKOUT_MIN_BARS_REQUIRED: int = 21
# Volume confidence (min(vol_ratio/2, 1)) required before a breakout adds score.
# 0.75 == ~1.5x average volume — filters out thin-volume fakeouts.
BREAKOUT_MIN_VOLUME_CONFIDENCE: float = 0.75

# ── Pullback Detection ──────────────────────────────────────────────────────
PULLBACK_THRESHOLD_PCT: float = 0.03   # 3% from recent high = pullback
PULLBACK_SUPPORT_TOLERANCE_PCT: float = 0.02  # Within 2% of support = near support

# ── Pullback Warning Scoring ─────────────────────────────────────────────────
WARNING_RSI_DIVERGENCE_WEIGHT: int = 2
WARNING_MACD_WEAKENING_WEIGHT: int = 1
WARNING_ATR_COMPRESSION_WEIGHT: int = 1
WARNING_BB_REENTRY_WEIGHT: int = 1
WARNING_STRUCTURE_BREAK_WEIGHT: int = 3
WARNING_TRIGGER_SCORE: int = 3         # Score >= this = warning active
WARNING_LOOKBACK_BARS: int = 20

# ── Position Sizing ─────────────────────────────────────────────────────────
POSITION_CORRELATION_FLOOR: float = 0.3     # Below this = no penalty
POSITION_CORRELATION_MAX_PENALTY: float = 0.6  # Max 60% size reduction
POSITION_CORRELATION_PENALTY_SLOPE: float = 1.0
POSITION_FALLBACK_SL_MULTIPLIER: float = 1.5  # When SL ≈ entry, use ATR * this

# ── Relative Volume (RVOL) ───────────────────────────────────────────────────
RVOL_LOOKBACK_DAYS: int = 5
RVOL_HIGH_INTENT: float = 1.8
RVOL_MODERATE: float = 1.5
RVOL_HIGH: float = 2.0

# ── Commodity-Specific Thresholds ──────────────────────────────────────────
COMMODITY_DXY_RISE_THRESHOLD: float = 0.2
COMMODITY_YIELD_RISE_THRESHOLD: float = 0.1
COMMODITY_DXY_FALL_THRESHOLD: float = -0.2
COMMODITY_YIELD_FALL_THRESHOLD: float = -0.1
COMMODITY_BTC_DXY_SPIKE: float = 0.3

# ── Signal Conflict Detection ───────────────────────────────────────────────
CONFLICT_STRONG_ADX: float = 35.0      # ADX >= this triggers ADX/direction mismatch check

# ── AI Market Regime Classification (SRS V0.2 AI-FR-02, rule-based baseline) ──
REGIME_ADX_TRENDING: float = 30.0      # ADX >= this + direction = trending regime
REGIME_ADX_RANGING: float = 20.0       # ADX < this (or neutral bias) = ranging regime
REGIME_VOLATILITY_BLOCKING: tuple = ("EXTREME",)  # ATR regimes that suppress new entries

# ── AI Trade Quality Scoring (SRS V0.2 AI-FR-03, rule-based baseline) ────────
TQ_BASE_SCORE: int = 50
TQ_REGIME_ALIGNED_BONUS: int = 20       # regime trend direction matches signal
TQ_REGIME_MISALIGNED_PENALTY: int = 20  # regime trend opposes signal
TQ_REGIME_RANGING_PENALTY: int = 10     # trend signal inside a range
TQ_REGIME_VOL_PENALTY: int = 25         # ELEVATED_VOL regime
TQ_ADX_STRONG_BONUS: int = 10           # ADX >= REGIME_ADX_TRENDING
TQ_ADX_WEAK_PENALTY: int = 10           # ADX < REGIME_ADX_RANGING
TQ_RSI_EXTREME_PENALTY: int = 10        # RSI overbought/oversold vs signal
TQ_ATR_LOW_BONUS: int = 5               # compressed volatility = tighter stops
TQ_ATR_ELEVATED_PENALTY: int = 10
TQ_ATR_EXTREME_PENALTY: int = 20
TQ_WORTHY_BONUS: int = 10               # composite signal already trade-worthy
TQ_PULLBACK_WARNING_PENALTY: int = 15
TQ_OUTPERFORM_BONUS: int = 8            # relative strength vs benchmark
TQ_PROB_BASE: float = 0.35              # win-probability mapping: base + score% * range
TQ_PROB_RANGE: float = 0.35             # → probability band 35%–70%
TQ_AVG_WIN_R: float = 1.5               # assumed average win in R (research baseline)
TQ_COST_R: float = 0.1                  # modeled round-trip cost in R

# ── AI Drift Detection (SRS V0.2 AI-FR-11) ───────────────────────────────────
PROFILE_WINDOW_SIZE: int = 20           # rolling recent-observation window per instrument
DRIFT_MIN_RECENT: int = 5                # minimum recent samples before assessing
DRIFT_REGIME_SHARE_DELTA: float = 0.25   # |recent share − overall share| triggering drift
DRIFT_QUALITY_DROP: float = 15.0         # avg-quality decline (points) triggering drift
DRIFT_WORTHY_DROP: float = 0.20          # trade-worthy-rate decline triggering drift

# ── AI Strategy Selection (SRS V0.2 AI-FR-07) ────────────────────────────────
SEL_MIN_PROFILE_SAMPLES: int = 10        # profile samples needed for agreement boost
SEL_DRIFT_PENALTY: float = 0.15           # confidence penalty on WARNING drift
SEL_PROFILE_AGREEMENT_BONUS: float = 0.1  # confidence bonus when profile agrees

# ── Execution Risk Gateway (SRS V0.2 P4 — hard limits, AI can never widen) ────
EXEC_MAX_RISK_PCT_TRADE: float = 0.25      # % of equity risked per trade
EXEC_MAX_RISK_PCT_AGGREGATE: float = 1.0   # % of equity risked across all open trades
EXEC_MAX_DAILY_LOSS_PCT: float = 2.0       # daily loss limit (% of equity)
EXEC_MAX_OPEN_POSITIONS: int = 3           # concurrent open positions
EXEC_MAX_ANALYSIS_AGE_SECONDS: int = 600
EXEC_MAX_QUOTE_AGE_SECONDS: int = 30
EXEC_READINESS_TIMEOUT_SECONDS: int = 20
EXEC_MAX_ENTRY_DEVIATION_PCT: float = 0.10
EXEC_ACCOUNT_LOCK_SECONDS: int = 180
MANAGEMENT_POLICY_VERSION = 'managed-campaign-v1'
MANAGEMENT_BREAK_EVEN_R = 1.0
MANAGEMENT_TRAIL_START_R = 2.0
MANAGEMENT_TRAIL_ATR = 1.5
MANAGEMENT_EXIT_WEIGHTS = (0.5, 0.25, 0.25)
MANAGEMENT_STAGE_WEIGHTS = (0.5, 0.3, 0.2)
MANAGEMENT_STAGE_R = (0.0, 1.0, 2.0)
MANAGEMENT_CAMPAIGN_RISK_PCT = 0.25
MANAGEMENT_EXECUTION_CANDLES = {'long_term': ('D', 86400), 'short_term': ('H1', 3600), 'intraday': ('M15', 900), INTRADAY_MOMENTUM_VERSION: ('M15', 900)}
EXEC_MAX_AUTOMATION_PLANS: int = 10
EXEC_MAX_AUTOMATION_DAYS: int = 7
EXEC_DEFAULT_MIN_QUALITY: int = 60
EXEC_DEFAULT_AUTOMATION_HOURS: int = 24
EXEC_MAX_UNITS_PRECISION: int = 8
EXEC_LIVE_ALLOCATION_MAX: float = 1000.0
EXEC_LIVE_CURRENCY: str = 'SGD'
EXEC_LEVEL_POLICY_VERSION: str = 'consolidated-decision-v3'

SIGNAL_DXY_BENCHMARK_PERIOD = 20
SIGNAL_DXY_BENCHMARK_BAND = 0.005
SIGNAL_CRYPTO_SYMBOL_TOKENS = ('BTC', 'ETH', 'CRYPTO', 'BITCOIN')
SIGNAL_COMMODITY_SYMBOL_TOKENS = ('WTI', 'XAU', 'XAG', 'GOLD', 'SILVER', 'OIL')
ANALYSIS_TIMEFRAMES = {
    'long_term': {'macro': ('1month', 1000), 'pullback': ('1week', 250), 'execution': ('1day', 500)},
    'short_term': {'macro': ('1day', 500), 'pullback': ('4h', 120), 'execution': ('1h', 60)},
    'intraday': {'macro': ('4h', 30), 'pullback': ('1h', 14), 'execution': ('15min', 10)},
    INTRADAY_MOMENTUM_VERSION: {'macro': ('4h', 30), 'pullback': ('1h', 14), 'execution': ('15min', 10)},
}
RESEARCH_TIMEFRAMES = {**ANALYSIS_TIMEFRAMES, RESEARCH_FAST_VERSION: {
    'macro': ('1h', 14), 'pullback': ('15min', 10), 'execution': ('5min', 5)}}
EXIT_DRAWDOWN_ATR_MULTIPLIER = 2.0
ORB_OPENING_BARS = 2
ORB_BAR_MINUTES = 15


# ── Std-Dev Bands ────────────────────────────────────────────────────────────
STDBAND_PERIOD: int = 20
