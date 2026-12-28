import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { timeout } from 'rxjs/operators';
import { environment } from '../../environments/environment';

export interface CapitalContext {
  broker: 'capital';
  environment: 'practice';
  read_only: true;
  execution_enabled: false;
  account_id?: string | null;
  currency?: string | null;
  checked_at: string;
}

export interface CapitalDiscoveredAccount {
  account_id: string;
  name?: string | null;
  currency: string;
  account_type: string;
  status: string;
  preferred: boolean;
  active: boolean;
}

export interface CapitalAccountDiscovery extends Omit<CapitalContext, 'account_id' | 'currency'> {
  configured_account_id?: string | null;
  active_account_id: string;
  accounts: CapitalDiscoveredAccount[];
}

export interface CapitalAccount extends CapitalContext {
  enabled: boolean;
  connected: boolean;
  account_type?: string | null;
  account_status?: string | null;
  balance?: number | null;
  deposit?: number | null;
  profit_loss?: number | null;
  available?: number | null;
  error?: string | null;
}

export interface CapitalMarket {
  epic: string;
  name: string;
  instrument_type?: string | null;
  market_status?: string | null;
  bid?: number | null;
  offer?: number | null;
  broker_quote_time?: string | null;
  delay_time?: number | null;
  lot_size?: number | null;
}

export interface CapitalMarkets extends CapitalContext {
  markets: CapitalMarket[];
  truncated: boolean;
}

export interface CapitalRule { unit?: string | null; value?: number | null; }

export interface CapitalMarketDetails extends CapitalContext {
  market: CapitalMarket;
  instrument_currency?: string | null;
  margin_factor?: number | null;
  margin_factor_unit?: string | null;
  min_deal_size: CapitalRule;
  max_deal_size: CapitalRule;
  min_size_increment: CapitalRule;
  min_stop_or_profit_distance: CapitalRule;
  opening_hours: Record<string, string | string[]>;
}

export interface CapitalPosition {
  deal_id: string;
  epic: string;
  name: string;
  direction: string;
  currency?: string | null;
  size?: number | null;
  entry_price?: number | null;
  stop_loss?: number | null;
  take_profit?: number | null;
  unrealized_pl?: number | null;
  market_status?: string | null;
  broker_quote_time?: string | null;
}

export interface CapitalPositions extends CapitalContext { positions: CapitalPosition[]; }

export interface IntradaySignal {
  signal_id: string;
  symbol: string;
  name: string;
  timeframe: string;        // '15m' | '1H' | '4H'
  signal_type: string;      // 'LONG' | 'SHORT'
  trigger: string;          // 'EMA_CROSS' | 'MACD_CROSS' | 'EMA_MACD_CONFLUENCE'
  entry_price: number;
  stop_loss: number;
  take_profit_1: number;
  take_profit_2: number;
  risk_reward: number;
  mtf_bias: string;
  confidence: number;
  generated_at: string;
  bar_time: string;
  expires_at: string;
  status: string;           // 'ACTIVE' | 'EXPIRED' | 'HIT_TP1' | 'HIT_TP2' | 'HIT_SL'
  notes: string;
}

export interface GeopoliticalEvent {
  title: string;
  description: string;
  source: string;
  published: string;
  sentiment_score: number;
  affected_regions: string[];
  affected_sectors: string[];
  conflict_keywords: string[];
}

export interface TradingRecommendation {
  asset: string;
  action: string;
  reason: string;
  confidence: number;
  time_horizon: string;
  volatility_expectation: string;
}

export interface GeopoliticalData {
  timestamp: string;
  overall_sentiment: {
    overall_score: number;
    trend: string;
    volatility_risk: number;
    event_count: number;
    critical_count: number;
  };
  critical_events: GeopoliticalEvent[];
  high_impact_events: GeopoliticalEvent[];
  trading_recommendations: {
    energy_markets: TradingRecommendation[];
    commodities: TradingRecommendation[];
    equities: any[];
    currencies: any[];
  };
  affected_sectors: Record<string, number>;
  risk_assessment: {
    overall_risk_level: string;
    critical_event_count: number;
    high_impact_count: number;
    volatility_expectation: string;
    recommended_position_sizing: string;
  };
}

export interface TrendAnalysis {
  direction: 'bullish' | 'bearish' | 'neutral';
  fast_ma: number;
  slow_ma: number;
  price_above_fast_ma: boolean;
  price_above_slow_ma: boolean;
  description: string;
}

export interface PullbackAnalysis {
  detected: boolean;
  pullback_percent: number;
  near_support: boolean;
  support_level: number | null;
  description: string;
}

export interface StrengthAnalysis {
  signal: 'bullish' | 'bearish' | 'neutral';
  rsi: number;
  volume_ratio: number;
  adx: number;
  vwap?: number;
  vwap_dist_pct?: number;
  price_change_percent: number;
  description: string;
}

export interface PhaseAnalysis {
  phase: 'accumulation' | 'markup' | 'distribution' | 'markdown' | 'liquidation' | 'consolidation';
  score: number;
  description: string;
}

export interface PivotPoints {
  pivot: number;
  r1: number;
  r2: number;
  r3: number;
  s1: number;
  s2: number;
  s3: number;
}

export interface FibonacciLevels {
  trend: 'up' | 'down' | 'flat';
  swing_high: number;
  swing_low: number;
  ret_382: number;
  ret_500: number;
  ret_618: number;
  ext_1272: number;
  ext_1618: number;
}

export interface TechnicalAnalysis {
  pivot_points: PivotPoints;
  fibonacci: FibonacciLevels;
  least_resistance_line: 'up' | 'down' | 'flat';
  trend_breakout: 'bullish_breakout' | 'bearish_breakout' | 'none';
  breakout_confidence: number;
  rsi_divergence: 'bullish' | 'bearish' | null;
  std_dev_1?: number;
  std_dev_2?: number;
  description: string;
}

export interface SessionContext {
  pdh: number;
  pdl: number;
  london_open?: number;
  current_session_range_pct: number;
  description: string;
}

export interface IntermarketContext {
  dxy_direction: 'up' | 'down' | 'flat';
  dxy_change_pct: number;
  us10y_direction: 'up' | 'down' | 'flat';
  us10y_change_pct: number;
  gold_implication: 'bullish' | 'bearish' | 'neutral';
  description: string;
}

export interface OVXRegime {
  current_value: number;
  regime: string;
  regime_label: string;
  trading_implication: string;
  size_multiplier: number;
}

export interface EIAInventoryReport {
  report_date: string;
  change_mbbl: number | null;
  prior_change_mbbl: number | null;
  direction: string;
  description: string;
  next_report_date: string | null;
  days_to_next: number | null;
}

export interface OpecWindow {
  next_meeting_date: string;
  days_until: number;
  is_active_window: boolean;
  caution_message: string;
}

export interface OilMarketContext {
  ovx: OVXRegime | null;
  eia_inventory: EIAInventoryReport | null;
  opec_window: OpecWindow | null;
  overall_regime: string;
  regime_summary: string;
  size_guidance: number;
  warnings: string[];
}

export interface DecisionReading {
  source: string;
  value: string;
  impact: 'supports' | 'opposes' | 'context';
  detail: string;
}

export interface TradeSignal {
  entry_blockers?: string[];
  evidence?: DecisionReading[];
  recommendation: 'bullish' | 'bearish' | 'neutral';
  score: number;
  reasons: string[];
  trade_worthy: boolean;
  execution_state: 'ready' | 'conditional' | 'stand_aside';
  opportunity_grade: 'A' | 'B' | 'C' | 'D';
  suggested_size_text: string;
  action_plan: string;
  action_plan_details: string;
  psychological_guard: string;
  pyramiding_plan: string;
  scaling_plan: string;
  executive_summary: string;
  signal_conflict?: SignalConflict;
  trade_verdict?: TradeVerdict;
  trade_quality?: TradeQuality;
}

export interface TradeQuality {
  quality_score: number;
  win_probability?: number | null;
  expected_r?: number | null;
  confidence: 'HIGH' | 'MEDIUM' | 'LOW' | 'INSUFFICIENT' | string;
  factors: string[];
  model_version: string;
}

export interface TradeVerdict {
  verdict: 'TRADE_LONG' | 'TRADE_SHORT' | 'WAIT' | 'STAND_ASIDE';
  headline: string;
  detail: string;
  color: 'green' | 'red' | 'amber' | 'slate';
}

export interface ScanDiagnostic {
  symbol: string;
  bias_4h: string;
  bias_1h: string;
  skip_reasons: string[];
}

export interface SignalScanResult {
  scanned: number;
  new_signals: number;
  signals: IntradaySignal[];
  diagnostics?: ScanDiagnostic[];
}

export interface SignalConflict {
  conflict_type: 'adx_direction_mismatch' | 'mtf_disagreement' | 'none';
  severity: 'high' | 'medium' | 'none';
  headline: string;
  guidance: string;
  trigger_price_up?: number;
  trigger_price_down?: number;
}

export interface InstrumentCorrelations {
  vs_dxy?: number;
  vs_spx?: number;
  vs_btc?: number;
  period_days: number;
  interpretation: string;
}

export interface VolatilityAnalysis {
  atr: number;
  stop_loss: number;
  take_profit: number;
  take_profit_level1?: number;
  take_profit_level2?: number;
  entry_price?: number;
  risk_reward_ratio: number;
  description: string;
  atr_percentile_rank: number;
  atr_regime: 'LOW' | 'NORMAL' | 'ELEVATED' | 'EXTREME';
  historical_volatility_14: number;
  hv_percentile: number;
  volatility_regime_label: string;
}

export interface EventEntry {
  event: string;
  time_utc?: string;
  impact: string;
}

export interface FundamentalsAnalysis {
  has_high_impact_events: boolean;
  events: string[];
  description: string;
  event_timestamps: EventEntry[];
  risk_reduction_active: boolean;
  recommended_position_multiplier: number;
  pre_event_caution: boolean;
  minutes_to_next_event?: number;
}

export interface BacktestAnalysis {
  win_rate: number;
  total_trades: number;
  profit_factor: number;
  avg_win: number;
  avg_loss: number;
  description: string;
  sharpe_ratio: number;
  max_drawdown_pct: number;
  max_consecutive_losses: number;
  max_adverse_excursion_pct: number;
  sample_size: number;
  expectancy: number;
}

export interface StrategySettings {
  conviction_threshold: number;
  adx_threshold: number;
  atr_multiplier_tp: number;
  atr_multiplier_sl: number;
  portfolio_value: number;
  risk_per_trade_percent: number;
  aggressiveness_mode: 'conservative' | 'balanced' | 'aggressive';
}

export interface CandleAnalysis {
  pattern: string;
  description: string;
  is_bullish: boolean | null;
}

export interface PositionSizing {
  suggested_units: number;
  risk_amount: number;
  entry_price: number;
  stop_loss: number;
  take_profit: number;
  correlation_penalty: number;
  final_risk_percent: number;
  description: string;
}

export interface NewsItem {
  title: string;
  source: string;
  url: string;
  sentiment_score: number;
  sentiment_label: string;
  published_at?: string;
}

export interface NewsSentiment {
  score: number;
  label: string;
  sentiment_summary: string;
  news_items: NewsItem[];
}

export interface GeoIndicatorCheck {
  name: string;
  value: number;
  status: 'confirming' | 'neutral' | 'diverging';
  description: string;
}

export interface GeopoliticalRisk {
  detected: boolean;
  risk_score: number;
  risk_level: 'NONE' | 'LOW' | 'MODERATE' | 'HIGH' | 'CRITICAL';
  keywords_found: string[];
  event_categories: string[];
  expected_impact: string;
  impact_confidence: 'HIGH' | 'MEDIUM' | 'LOW';
  indicator_confirmation: 'CONFIRMED' | 'EARLY' | 'DIVERGING' | 'NONE';
  indicators: GeoIndicatorCheck[];
  ai_narrative: string;
  action_bias: string;
}

export interface BlowOffTopSignals {
  vertical_move: boolean;
  range_expansion: boolean;
  rsi_bearish_divergence: boolean;
  failed_breakout: boolean;
  structure_break: boolean;
}

export interface BlowOffTopAnalysis {
  applicable: boolean;
  detected: boolean;
  blowoff_score: number;
  phase: 'normal' | 'acceleration' | 'blowoff' | 'confirmed_breakdown';
  entry_state: 'wait' | 'armed' | 'triggered';
  trigger_level?: number;
  invalidation_level?: number;
  recent_peak?: number;
  structural_low?: number;
  signals: BlowOffTopSignals;
  narrative: string;
}

export interface ChartData {
  time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface PullbackWarningAnalysis {
  warning_score: number;
  is_warning: boolean;
  reasons: string[];
  description: string;
}

export interface RelativeStrengthAnalysis {
  is_outperforming: boolean | null;
  symbol_return: number;
  benchmark_return: number;
  alpha: number;
  label: string;
  description: string;
}

export interface ExpertTradePlan {
  battle_plan: string;
  rvol: number;
  is_high_intent: boolean;
  or_high: number;
  or_low: number;
  or_broken: 'bullish' | 'bearish' | 'none';
}

export type StrategyMode = 'long_term' | 'short_term' | 'intraday' | 'intraday_momentum_v1';

export interface PositionExitAnalysis {
  position_confirmed?: boolean;
  should_exit: boolean;
  exit_urgency: 'IMMEDIATE' | 'HIGH' | 'MODERATE' | 'LOW' | 'NONE';
  exit_reason: string;
  position_health: 'CRITICAL' | 'DAMAGED' | 'WEAKENING' | 'HEALTHY' | 'STRONG';
  divergence_detected: boolean;
  divergence_type: 'trend_reversal' | 'momentum_shift' | 'support_break' | 'none';
  current_drawdown_pct: number;
  max_acceptable_drawdown_pct: number;
  time_in_position_bars: number;
  recommended_action: string;
  stop_loss_level?: number;
  recovery_probability: number;
  factors: string[];
}

export interface TradePlan {
  direction: string;
  entry: number;
  stop_loss: number;
  take_profit_1: number;
  take_profit_2: number;
  take_profit_3: number;
  risk_reward: number;
  is_actionable: boolean;
  entry_basis: string;
  stop_basis: string;
  target_basis: string;
  invalidation?: number | null;
  narrative: string;
  validation_errors?: string[];
  entry_ready?: boolean;
}

export interface InstrumentAnalysis {
  trade_plan?: TradePlan | null;
  strategy_settings?: StrategySettings | null;
  symbol: string;
  name: string;
  current_price: number;
  analysis_date: string;
  last_updated: string;
  monthly_trend: TrendAnalysis;
  weekly_pullback: PullbackAnalysis;
  daily_strength: StrengthAnalysis;
  market_phase: PhaseAnalysis;
  volatility_risk: VolatilityAnalysis;
  fundamentals: FundamentalsAnalysis;
  backtest_results: BacktestAnalysis;
  candle_patterns: CandleAnalysis;
  benchmark_direction: 'bullish' | 'bearish' | 'neutral';
  trade_signal: TradeSignal;
  technical_indicators?: TechnicalAnalysis;
  position_sizing?: PositionSizing;
  news_sentiment?: NewsSentiment;
  pullback_warning?: PullbackWarningAnalysis;
  relative_strength?: RelativeStrengthAnalysis;
  expert_trade_plan?: ExpertTradePlan;
  strategy_mode: StrategyMode;
  intermarket_context?: IntermarketContext;
  session_context?: SessionContext;
  instrument_correlations?: InstrumentCorrelations;
  volume_profile?: VolumeProfile;
  session_vwap?: SessionVWAP;
  liquidity_map?: LiquidityMap;
  block_flow?: BlockFlowDetection;
  geopolitical_risk?: GeopoliticalRisk;
  blowoff_top?: BlowOffTopAnalysis;
  oil_market_context?: OilMarketContext;
  position_exit?: PositionExitAnalysis;
  intraday_signals?: IntradaySignal[];
  market_regime?: MarketRegime;
  instrument_profile?: InstrumentProfile;
  shadow_evals?: ShadowEvaluation[];
  strategy_selection?: StrategySelection;
}

export interface ManagementPolicy {
  enabled: boolean;
  break_even: boolean;
  trailing: boolean;
  partial_exits: boolean;
  pyramiding: boolean;
}

export interface ManagedAction {
  action_id: string;
  request_id: string;
  trade_id: string;
  account_id: string;
  environment: 'practice' | 'live';
  kind: string;
  state: string;
  created_at: string;
  reason?: string;
  transaction_id?: string;
}

export interface TradingOverviewRecords {
  broker: 'oanda' | 'capital';
  environment: 'practice' | 'live';
  account_id: string;
  retrieved_at: string;
  plans: AutomationPlan[];
  decisions: ExecutionDecision[];
}

export interface PracticeAccount {
  unrealized_pl?: number;
  broker?: 'oanda' | 'capital';
  level_policy_version?: string;
  management_enabled?: boolean;
  campaign_enabled?: boolean;
  owner_authorized?: boolean;
  authenticated_user_id?: string;
  allocation_eligible?: boolean;
  limits?: { risk_pct_max: number; aggregate_risk_pct_max: number; daily_loss_pct_max: number;
    open_positions_max: number; entry_deviation_pct_max: number; minimum_quality_default: number;
    expiry_hours_default: number; expiry_hours_max: number; live_allocation_max?: number; live_currency?: string };
  connected: boolean;
  environment: string;
  execution_enabled: boolean;
  storage_ready?: boolean;
  account_id?: string;
  currency?: string;
  balance?: number;
  equity?: number;
  margin_available?: number;
  error?: string;
}

export interface AutomationPlanInput {
  management?: ManagementPolicy;
  broker?: 'oanda' | 'capital';
  environment?: 'live' | 'practice';
  allocation_currency?: string;
  name: string;
  symbol: string;
  mode: StrategyMode;
  direction: 'long' | 'short' | 'either';
  allocation: number;
  risk_pct: number;
  minimum_quality: number;
  timezone: string;
  weekdays: number[];
  start_time: string;
  end_time: string;
  expires_hours: number;
}

export interface AutomationEvaluation {
  evaluation_id: string; plan_id: string; plan_version: number; checked_at: string;
  broker: 'oanda' | 'capital'; environment: 'practice' | 'live'; mode: string; stage: string; request_id?: string;
  checks: {name:string; status:'passed'|'blocked'|'unknown'; detail:string}[];
}

export interface AutomationPlan extends AutomationPlanInput {
  version?: number;
  deleted_at?: string | null;
  management_policy_version?: string | null;
  management_authorized?: boolean;
  campaign_stage?: number;
  level_policy_version?: string | null;
  plan_id: string;
  account_id: string;
  currency: string;
  state: string;
  run_status: string;
  reason: string;
  request_id?: string;
  expires_at?: string;
  last_checked_at?: string;
  strategy_settings: StrategySettings;
  updated_at: string;
}

export interface AutomationReadiness {
  diagnostic_id: string;
  checked_at: string;
  broker: 'oanda' | 'capital';
  environment: 'practice' | 'live';
  plan_id: string;
  plan_version: number;
  prerequisites_passed: boolean;
  read_only: true;
  activation_authorized: false;
  order_submitted: false;
  checks: { stage: string; label: string; status: 'passed' | 'failed' | 'not_checked'; duration_ms: number; error_code?: string | null; message: string }[];
}

export interface OptionalFeatures {
  scanner: boolean;
  policies: boolean;
  alerts: boolean;
  journal: boolean;
}

export interface BrokerTradeStatus {
  id?: string;
  state: string;
  instrument?: string | null;
  price?: string | null;
  initialUnits?: string | null;
  currentUnits?: string | null;
  unrealizedPL?: string | null;
  realizedPL?: string | null;
  financing?: string | null;
  dividendAdjustment?: string | null;
  openTime?: string | null;
  closeTime?: string | null;
  has_protective_stop?: boolean;
  stop_loss?: string | null;
  stop_order_state?: string | null;
  take_profit?: string | null;
  take_profit_state?: string | null;
  trailing_stop_distance?: string | null;
  refreshed_at?: string | null;
}

export interface ExecutionDecision {
  broker?: 'oanda' | 'capital';
  management_warning?: string | null;
  management_checked_at?: string | null;
  environment?: 'practice' | 'live';
  account_id?: string;
  management?: ManagementPolicy;
  management_authorized?: boolean;
  management_policy_version?: string;
  campaign_stage?: number;
  exit_units?: number[];
  plan_id?: string | null;
  canonical_plan?: TradePlan | null;
  execution_reward_risk?: number | null;
  request_id?: string;
  client_order_id?: string;
  status?: string;
  status_warning?: string;
  currency?: string;
  trade_id?: string;
  broker_trade?: BrokerTradeStatus | null;
  symbol: string;
  evaluated_at: string;
  account_state_source?: string;
  equity?: number;
  advisory_gate_reasons?: string[];
  approved: boolean;
  gateway_reasons?: string[];
  intent?: {
    direction: string;
    entry_price: number;
    stop_loss: number;
    take_profit?: number | null;
    units: number;
    risk_amount: number;
    risk_pct?: number;
  } | null;
  order_placed: boolean;
  execution_blocked?: string;
  order_response?: any;
}

export interface StrategySelection {
  recommended_mode: 'long_term' | 'short_term' | 'intraday' | 'stand_aside' | string;
  action: 'TRADE' | 'CAUTION' | 'STAND_ASIDE' | string;
  confidence: number;
  reasons: string[];
  model_version: string;
}

export interface ShadowEvaluation {
  challenger_id: string;
  challenger_name: string;
  agreement: 'AGREE' | 'PARTIAL' | 'DIVERGE' | 'CHALLENGER_ONLY' | 'CHAMPION_ONLY' | string;
  challenger_recommendation: string;
  challenger_trade_worthy: boolean;
  challenger_score?: number | null;
  notes: string;
}

export interface ChallengerDefinition {
  challenger_id: string;
  name: string;
  description: string;
  status: 'SHADOW' | 'PROMOTED' | 'RETIRED' | string;
  overrides: Record<string, unknown>;
  created_at?: string | null;
  updated_at?: string | null;
  model_version: string;
  stats?: {
    total_decisions: number;
    agreement_rate?: number | null;
    divergence_rate?: number | null;
    agree_count: number;
    partial_count: number;
    diverge_count: number;
    challenger_only_count: number;
    champion_only_count: number;
  };
}

export interface InstrumentProfile {
  symbol: string;
  sample_count: number;
  regime_counts: Record<string, number>;
  trade_worthy_count: number;
  trade_worthy_rate?: number | null;
  avg_quality_score?: number | null;
  preferred_regime?: string | null;
  directional_count: number;
  first_seen?: string | null;
  last_seen?: string | null;
  model_version: string;
  drift_status?: 'OK' | 'WARNING' | 'DRIFT' | 'INSUFFICIENT_DATA' | string;
  drift_signals?: string[];
}

export interface WeeklyReport {
  report_id: string;
  week_key: string;
  generated_at: string;
  source: 'bedrock' | 'template' | string;
  model_id?: string | null;
  model_version: string;
  instrument_count: number;
  markdown: string;
}

export interface MarketRegime {
  regime: 'TRENDING_BULL' | 'TRENDING_BEAR' | 'RANGING' | 'ELEVATED_VOL' | 'ABNORMAL' | 'UNKNOWN' | string;
  confidence: number;
  label: string;
  reasons: string[];
  model_version: string;
}

export interface VolumeProfileBucket {
  price_low: number;
  price_high: number;
  volume: number;
  pct_of_max: number;
  is_poc: boolean;
}

export interface VolumeProfile {
  poc: number;
  vah: number;
  val: number;
  num_buckets: number;
  buckets: VolumeProfileBucket[];
  interpretation: string;
}

export interface SessionVWAP {
  vwap: number;
  upper_band: number;
  lower_band: number;
  distance_pct: number;
  position: string;
  bar_count: number;
  interpretation: string;
}

export interface LiquidityLevel {
  price: number;
  distance_pct: number;
  level_type: string;
  strength: string;
  touches: number;
}

export interface LiquidityMap {
  resistance_levels: LiquidityLevel[];
  support_levels: LiquidityLevel[];
  interpretation: string;
}

export interface BlockFlowEvent {
  bar_index: number;
  timestamp: string;
  price: number;
  volume_ratio: number;
  direction: string;
  body_ratio: number;
}

export interface BlockFlowDetection {
  detected: boolean;
  events: BlockFlowEvent[];
  net_direction: string;
  bull_blocks: number;
  bear_blocks: number;
  interpretation: string;
}

export interface WeeklyPerformance {
  total_pnl_percent: number;
  total_trades: number;
  win_rate: number;
  best_trade_symbol: string;
  best_trade_pnl: number;
  worst_trade_symbol: string;
  worst_trade_pnl: number;
  description: string;
}

export interface CorrelationData {
  labels: string[];
  matrix: number[][];
}

export interface PsychologicalGuardrail {
  status: 'active' | 'restricted';
  daily_pnl: number;
  daily_loss_limit: number;
  consecutive_losses: number;
  max_consecutive_losses: number;
  lockdown_reason: string;
  message: string;
}

export interface AnalysisFailure {
  symbol: string;
  reason: string;
}

export interface AnalysisResponse {
  analysis_timestamp: string;
  instruments: InstrumentAnalysis[];
  weekly_performance: WeeklyPerformance;
  correlation_data: CorrelationData;
  psychological_guardrail: PsychologicalGuardrail;
  is_stale: boolean;
  served_from_cache: boolean;
  data_age_minutes: number | null;
  analysis_failures?: AnalysisFailure[];
}

export interface NotificationPrefs {
  enabled: boolean;
  trade_worthy_alerts: boolean;
  pullback_warnings: boolean;
  score_threshold: number;
}

export interface UserPreferences {
  theme: 'dark' | 'light';
  view_mode: 'heatmap' | 'list';
  strategy_mode: StrategyMode;
  auto_refresh: boolean;
  refresh_interval: number;
  show_news: boolean;
  show_copilot: boolean;
  notifications: NotificationPrefs;
  strategy: StrategySettings;
}

export interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
}

export interface ChatUsage {
  inputTokens: number;
  outputTokens: number;
  estimatedCostUsd: number;
}

export interface ChatSafety {
  adviceType: 'educational';
  containsFinancialGuarantee: boolean;
}

export interface ChatRequest {
  sessionId: string;
  intent: 'signal_explainer' | 'risk_coach' | 'setup_monitor' | 'general';
  symbol?: string;
  question: string;
  strategyMode: StrategyMode;
  analysisContext: Record<string, unknown>;
  history: ChatMessage[];
}

export interface ChatResponse {
  answer: string;
  modelUsed: string;
  escalated: boolean;
  citations: string[];
  usage: ChatUsage;
  safety: ChatSafety;
}

@Injectable({
  providedIn: 'root'
})
export class MarketAnalyzerService {
  private http = inject(HttpClient);
  private apiUrl = environment.apiUrl;

  analyzeAll(mode: StrategyMode = 'long_term', refresh: boolean = false): Observable<AnalysisResponse> {
    const refreshParam = refresh ? '&refresh=true' : '';
    return this.http.get<AnalysisResponse>(`${this.apiUrl}/analyze?mode=${mode}${refreshParam}`)
      .pipe(timeout(28000));
  }

  analyzeSingle(symbol: string, mode: StrategyMode = 'long_term'): Observable<InstrumentAnalysis> {
    return this.http.get<InstrumentAnalysis>(`${this.apiUrl}/analyze/${symbol}?mode=${mode}`);
  }

  getInstrumentProfile(symbol: string): Observable<InstrumentProfile> {
    return this.http.get<InstrumentProfile>(`${this.apiUrl}/instruments/${symbol}/profile`);
  }

  // ─── Weekly AI Analyst ────────────────────────────────

  getWeeklyReport(): Observable<WeeklyReport> {
    return this.http.get<WeeklyReport>(`${this.apiUrl}/analyst/weekly`);
  }

  generateWeeklyReport(): Observable<WeeklyReport> {
    return this.http.post<WeeklyReport>(`${this.apiUrl}/analyst/weekly`, {});
  }

  // ─── Champion–Challenger ──────────────────────────────

  getChallengers(): Observable<{ challengers: ChallengerDefinition[] }> {
    return this.http.get<{ challengers: ChallengerDefinition[] }>(`${this.apiUrl}/challengers`);
  }

  createChallenger(body: { name: string; description?: string; overrides: Record<string, unknown> }): Observable<ChallengerDefinition> {
    return this.http.post<ChallengerDefinition>(`${this.apiUrl}/challengers`, body);
  }

  setChallengerStatus(challengerId: string, status: string): Observable<ChallengerDefinition> {
    return this.http.post<ChallengerDefinition>(`${this.apiUrl}/challengers/${challengerId}/status`, { status });
  }

  // ─── Parameter Optimiser ──────────────────────────────

  runOptimization(body: { symbol: string; n_trials?: number; seed?: number; create_challenger?: boolean }): Observable<any> {
    return this.http.post<any>(`${this.apiUrl}/optimizer/run`, body);
  }

  getOptimizerRuns(symbol?: string): Observable<{ runs: any[] }> {
    const q = symbol ? `?symbol=${encodeURIComponent(symbol)}` : '';
    return this.http.get<{ runs: any[] }>(`${this.apiUrl}/optimizer/runs${q}`);
  }

  // ─── Execution (practice-only) ────────────────────────

  discoverCapitalAccounts(): Observable<CapitalAccountDiscovery> {
    return this.http.get<CapitalAccountDiscovery>(`${this.apiUrl}/capital/accounts/discovery`);
  }

  getCapitalAccount(): Observable<CapitalAccount> {
    return this.http.get<CapitalAccount>(`${this.apiUrl}/capital/account`);
  }

  getCapitalPositions(): Observable<CapitalPositions> {
    return this.http.get<CapitalPositions>(`${this.apiUrl}/capital/positions`);
  }

  searchCapitalMarkets(search: string): Observable<CapitalMarkets> {
    return this.http.get<CapitalMarkets>(`${this.apiUrl}/capital/markets`, { params: { search } });
  }

  getCapitalMarket(epic: string): Observable<CapitalMarketDetails> {
    return this.http.get<CapitalMarketDetails>(`${this.apiUrl}/capital/markets/${encodeURIComponent(epic)}`);
  }

  private tradingQuery(environment?: string, broker?: string): string {
    const params = new URLSearchParams();
    if (environment) params.set('environment', environment);
    if (broker && broker !== 'oanda') params.set('broker', broker);
    const query = params.toString();
    return query ? `?${query}` : '';
  }

  getPracticeAccount(environment?: string, broker?: string): Observable<PracticeAccount> {
    return this.http.get<PracticeAccount>(`${this.apiUrl}/automation/account${this.tradingQuery(environment, broker)}`);
  }

  getTradingOverview(environment: string, broker: string): Observable<TradingOverviewRecords> {
    return this.http.get<TradingOverviewRecords>(`${this.apiUrl}/automation/overview${this.tradingQuery(environment, broker)}`);
  }

  getAutomationPlans(environment?: string, broker?: string): Observable<{ plans: AutomationPlan[] }> {
    return this.http.get<{ plans: AutomationPlan[] }>(`${this.apiUrl}/automation/plans${this.tradingQuery(environment, broker)}`);
  }

  getAutomationEvaluations(plan: AutomationPlan) {
    return this.http.get<{evaluations:AutomationEvaluation[];limit:number;complete_history:false}>(`${this.apiUrl}/automation/plans/${encodeURIComponent(plan.plan_id)}/evaluations${this.tradingQuery(plan.environment, plan.broker)}`);
  }

  deleteUnusedAutomationPlan(plan: AutomationPlan, confirmName: string): Observable<AutomationPlan> {
    return this.http.post<AutomationPlan>(`${this.apiUrl}/automation/plans/${encodeURIComponent(plan.plan_id)}/delete${this.tradingQuery(plan.environment, plan.broker)}`, {
      confirm: true, account_id: plan.account_id, confirm_name: confirmName, version: plan.version,
    });
  }

  createAutomationPlan(plan: AutomationPlanInput): Observable<AutomationPlan> {
    return this.http.post<AutomationPlan>(`${this.apiUrl}/automation/plans${this.tradingQuery(plan.environment, plan.broker)}`, plan);
  }

  changeAutomationPlan(id: string, action: 'arm' | 'pause' | 'archive', context?: { environment?: string; broker?: string; account_id: string; confirm_management?: boolean }): Observable<AutomationPlan> {
    const live = context?.environment === 'live';
    return this.http.post<AutomationPlan>(`${this.apiUrl}/automation/plans/${encodeURIComponent(id)}/${action}${this.tradingQuery(context?.environment, context?.broker)}`, {
      confirm_practice: action === 'arm' && !live, confirm_live: action === 'arm' && live, account_id: context?.account_id,
      confirm_management: action === 'arm' && context?.confirm_management === true,
    });
  }

  checkAutomationReadiness(id: string, environment?: string, broker?: string): Observable<AutomationReadiness> {
    return this.http.get<AutomationReadiness>(`${this.apiUrl}/automation/plans/${encodeURIComponent(id)}/readiness${this.tradingQuery(environment, broker)}`);
  }

  getManagedActions(environment?: string, broker?: string): Observable<{ actions: ManagedAction[] }> {
    return this.http.get<{ actions: ManagedAction[] }>(`${this.apiUrl}/automation/management/actions${this.tradingQuery(environment, broker)}`);
  }

  closeManagedTrade(id: string, actionId: string, accountId: string, live: boolean, broker?: string): Observable<ManagedAction> {
    return this.http.post<ManagedAction>(`${this.apiUrl}/automation/activity/${encodeURIComponent(id)}/close${this.tradingQuery(live ? 'live' : 'practice', broker)}`, {
      action_id: actionId, account_id: accountId, confirm: true, confirm_live: live,
    });
  }

  reconcileManagedAction(id: string, environment?: string, broker?: string): Observable<ManagedAction> {
    return this.http.post<ManagedAction>(`${this.apiUrl}/automation/management/actions/${encodeURIComponent(id)}/reconcile${this.tradingQuery(environment, broker)}`, {});
  }

  getAutomationActivity(environment?: string, broker?: string): Observable<{ decisions: ExecutionDecision[] }> {
    return this.http.get<{ decisions: ExecutionDecision[] }>(`${this.apiUrl}/automation/activity${this.tradingQuery(environment, broker)}`);
  }

  reconcileAutomationAttempt(id: string, environment?: string, broker?: string): Observable<ExecutionDecision> {
    return this.http.post<ExecutionDecision>(`${this.apiUrl}/automation/activity/${encodeURIComponent(id)}/reconcile${this.tradingQuery(environment, broker)}`, {});
  }

  evaluateExecution(symbol: string, mode: string = 'long_term', environment?: string): Observable<ExecutionDecision> {
    return this.http.post<ExecutionDecision>(`${this.apiUrl}/execution/evaluate${this.tradingQuery(environment)}`, { symbol, mode });
  }

  executeTrade(symbol: string, mode: string = 'long_term', confirm: boolean = false, environment?: string): Observable<ExecutionDecision> {
    return this.http.post<ExecutionDecision>(`${this.apiUrl}/execution/execute${this.tradingQuery(environment)}`, { symbol, mode, confirm, request_id: crypto.randomUUID() });
  }

  getExecutionDecisions(symbol?: string, environment?: string): Observable<{ decisions: ExecutionDecision[] }> {
    const params: Record<string, string> = {};
    if (symbol) params['symbol'] = symbol;
    if (environment) params['environment'] = environment;
    return this.http.get<{ decisions: ExecutionDecision[] }>(`${this.apiUrl}/execution/decisions`, { params });
  }

  getInstruments(): Observable<{ instruments: { symbol: string; name: string }[] }> {
    return this.http.get<{ instruments: { symbol: string; name: string }[] }>(`${this.apiUrl}/instruments`);
  }

  getChartData(symbol: string): Observable<ChartData[]> {
    return this.http.get<ChartData[]>(`${this.apiUrl}/chart/${symbol}`);
  }

  addInstrument(symbol: string, name: string): Observable<any> {
    return this.http.post(`${this.apiUrl}/instruments`, { symbol, name });
  }

  deleteInstrument(symbol: string): Observable<any> {
    return this.http.delete(`${this.apiUrl}/instruments/${symbol}`);
  }

  getSettings(): Observable<StrategySettings> {
    return this.http.get<StrategySettings>(`${this.apiUrl}/settings`);
  }

  updateSettings(settings: StrategySettings): Observable<any> {
    return this.http.post(`${this.apiUrl}/settings`, settings);
  }

  // ─── Preferences API ───────────────────────────────────

  getPreferences(): Observable<UserPreferences> {
    return this.http.get<UserPreferences>(`${this.apiUrl}/preferences`);
  }

  updatePreferences(prefs: Partial<UserPreferences>): Observable<any> {
    return this.http.put(`${this.apiUrl}/preferences`, prefs);
  }

  // ─── Trade Journal ─────────────────────────────────────

  getJournal(): Observable<any[]> {
    return this.http.get<any[]>(`${this.apiUrl}/journal`);
  }

  addTrade(trade: any): Observable<any> {
    return this.http.post(`${this.apiUrl}/journal`, trade);
  }

  deleteTrade(tradeId: string): Observable<any> {
    return this.http.delete(`${this.apiUrl}/journal/${tradeId}`);
  }

  // Geopolitical Analysis Methods
  getGeopoliticalSentiment(): Observable<GeopoliticalData> {
    return this.http.get<GeopoliticalData>(`${this.apiUrl}/geopolitical/sentiment`);
  }

  getCrisisAlerts(): Observable<any> {
    return this.http.get<any>(`${this.apiUrl}/geopolitical/crisis-alerts`);
  }

  getEnergyMarketsAnalysis(): Observable<any> {
    return this.http.get<any>(`${this.apiUrl}/geopolitical/energy-markets`);
  }

  getSafeHavenAnalysis(): Observable<any> {
    return this.http.get<any>(`${this.apiUrl}/geopolitical/safe-haven`);
  }

  getCustomGeopoliticalAnalysis(regions: string[], sectors: string[]): Observable<any> {
    return this.http.post<any>(`${this.apiUrl}/geopolitical/custom-analysis`, {
      regions,
      sectors,
      time_horizon: '24h'
    });
  }

  getHistoricalSentiment(days: number = 7): Observable<any> {
    return this.http.get<any>(`${this.apiUrl}/geopolitical/historical-sentiment?days=${days}`);
  }

  chatWithCopilot(payload: ChatRequest): Observable<ChatResponse> {
    return this.http.post<ChatResponse>(`${this.apiUrl}/chat`, payload).pipe(timeout(25000));
  }

  getSignals(symbol?: string, limit: number = 50): Observable<{ signals: IntradaySignal[]; count: number }> {
    const params: Record<string, string> = { limit: String(limit) };
    if (symbol) params['symbol'] = symbol;
    return this.http.get<{ signals: IntradaySignal[]; count: number }>(`${this.apiUrl}/signals`, { params });
  }

  triggerSignalScan(): Observable<SignalScanResult> {
    return this.http.post<SignalScanResult>(`${this.apiUrl}/signals/scan`, {}).pipe(timeout(60000));
  }

  // ──────────────────────────────────────────────────────────────────────────────
  // Trading Decision Agent
  // ──────────────────────────────────────────────────────────────────────────────

  getTradingPolicies(): Observable<{ policies: any[] }> {
    return this.http.get<{ policies: any[] }>(`${this.apiUrl}/trading-policies`);
  }

  saveTradingPolicy(policy: any): Observable<any> {
    return this.http.post(`${this.apiUrl}/trading-policies`, policy);
  }

  deleteTradingPolicy(symbol: string): Observable<any> {
    return this.http.delete(`${this.apiUrl}/trading-policies/${symbol}`);
  }

  runSignalScan(instruments: any[], useAi: boolean = false, sendTelegram: boolean = false): Observable<{ results: any[]; scanned: number; active_policies: number; ai_enabled: boolean; telegram_enabled: boolean }> {
    return this.http.post<{ results: any[]; scanned: number; active_policies: number; ai_enabled: boolean; telegram_enabled: boolean }>(`${this.apiUrl}/signal-scan`, { instruments, use_ai: useAi, send_telegram: sendTelegram });
  }

  testTelegram(): Observable<{ message: string }> {
    return this.http.post<{ message: string }>(`${this.apiUrl}/telegram-test`, null);
  }
}
