import yaml
import os
import boto3
from pathlib import Path
from typing import Dict, Any, List
from botocore.exceptions import ClientError
from . import execution_diagnostics as diagnostics


S3_BUCKET = os.environ.get("CONFIG_S3_BUCKET")
CONFIG_FILE_NAME = "instruments.yaml"
LOCAL_CONFIG_DIR = Path(__file__).parent.parent / "config"
DEFAULT_USER_ID = "global_default"

_s3_client = None

def get_s3_client():
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client("s3")
    return _s3_client


def _get_config_key(user_id: str) -> str:
    """Helper to get the storage key for a specific user."""
    return f"users/{user_id}/{CONFIG_FILE_NAME}"


def load_config(user_id: str = DEFAULT_USER_ID, config_path: str = None) -> Dict[str, Any]:
    """Load configuration from S3 or local YAML file for a specific user."""
    if S3_BUCKET:
        key = _get_config_key(user_id)
        try:
            response = get_s3_client().get_object(Bucket=S3_BUCKET, Key=key)
            config = yaml.safe_load(response['Body'].read())
            return config
        except ClientError as e:
            if e.response['Error']['Code'] == 'NoSuchKey':
                if diagnostics.is_read_only():
                    raise ValueError('Saved settings are unavailable; readiness checks never create defaults') from None
                # If file doesn't exist for this user in S3 yet, load global default and save it to S3
                config = _load_local_config(user_id, config_path)
                _save_to_storage(config, user_id, config_path)
                return config
            raise e
    
    return _load_local_config(user_id, config_path)


def _load_local_config(user_id: str = DEFAULT_USER_ID, config_path: str = None) -> Dict[str, Any]:
    """Fallback to local filesystem for config, now user-aware."""
    if config_path is None:
        # Use user-specific filename locally too
        config_path = LOCAL_CONFIG_DIR / f"{user_id}_{CONFIG_FILE_NAME}"
        # If user specific doesn't exist, try global default
        if not config_path.exists():
            config_path = LOCAL_CONFIG_DIR / CONFIG_FILE_NAME
    else:
        config_path = Path(config_path)
    
    try:
        with open(config_path, 'r') as f:
            config = yaml.safe_load(f)
        return config
    except FileNotFoundError:
        # Final fallback if nothing exists
        return {"instruments": [], "strategy": {}, "alerts": {}}


# Core default instruments that are always available
DEFAULT_INSTRUMENTS = [
    {'symbol': 'XAU', 'name': 'Gold'},
    {'symbol': 'XAG', 'name': 'Silver'},
    {'symbol': 'WTI', 'name': 'Crude Oil'},
    {'symbol': 'BTC', 'name': 'Bitcoin'},
]

# Benchmark symbols used internally for analysis (not user instruments)
BENCHMARK_ONLY_SYMBOLS = {'SPX', 'DXY', 'TNX'}

# Legacy ALLOWED_SYMBOLS kept for backward compatibility but no longer enforced
# Instruments are now validated against data provider support instead
ALLOWED_SYMBOLS = {'XAU', 'XAG', 'WTI', 'BTC'}

def get_instruments(config: Dict[str, Any]) -> List[Dict[str, str]]:
    """Extract instruments list from config.

    Returns stored instruments with DEFAULT_INSTRUMENTS backfilled if missing.
    No longer filters by ALLOWED_SYMBOLS - validation happens at add-time.
    """
    stored = config.get('instruments', [])
    # Ensure all stored instruments have proper symbol format
    filtered = []
    seen_symbols = set()
    for inst in stored:
        symbol = inst.get('symbol', '').upper()
        if symbol and symbol not in seen_symbols:
            filtered.append({'symbol': symbol, 'name': inst.get('name', symbol)})
            seen_symbols.add(symbol)
    
    # Backfill any missing default instruments
    for default in DEFAULT_INSTRUMENTS:
        if default['symbol'] not in seen_symbols:
            filtered.append(default)
            seen_symbols.add(default['symbol'])
    
    return filtered


def get_analysis_params(config: Dict[str, Any]) -> Dict[str, Any]:
    """Extract analysis parameters from config."""
    return config.get('analysis', {})


def get_alert_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Extract alert settings from config.

    Env vars take priority over YAML values for sensitive credentials.
    When TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are both set the Telegram
    channel is automatically enabled, even if instruments.yaml still has
    ``enabled: false``.
    """
    alerts = config.get('alerts', {})

    tg_token = os.environ.get('TELEGRAM_BOT_TOKEN')
    tg_chat  = os.environ.get('TELEGRAM_CHAT_ID')

    if tg_token or tg_chat:
        tg = dict(alerts.get('telegram', {}))
        if tg_token:
            tg['bot_token'] = tg_token
        if tg_chat:
            tg['chat_id'] = tg_chat
        if tg_token and tg_chat:
            tg['enabled'] = True
        alerts = dict(alerts)
        alerts['telegram'] = tg

    return alerts


def get_newsapi_key(config: Dict[str, Any]) -> str:
    """Extract NewsAPI key - env var takes priority over YAML config."""
    return os.environ.get('NEWS_API_KEY') or config.get('newsapi', {}).get('api_key', '')


def get_strategy_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Extract strategy settings from config."""
    defaults = {
        "conviction_threshold": 70,
        "adx_threshold": 25,
        "atr_multiplier_tp": 3.0,
        "atr_multiplier_sl": 1.5,
        "portfolio_value": 10000.0,
        "risk_per_trade_percent": 1.0,
        "aggressiveness_mode": "balanced",
    }

    strategy = config.get('strategy', {})
    if not isinstance(strategy, dict):
        return defaults

    merged = dict(defaults)
    merged.update(strategy)
    return merged


def get_price_offset(config: Dict[str, Any], symbol: str) -> float:
    """Get price offset for a specific instrument from config.
    
    This allows users to adjust for local market pricing differences.
    For example, WTI in Singapore market may have a $1 difference from US prices.
    """
    instruments = config.get('instruments', [])
    for inst in instruments:
        if inst.get('symbol', '').upper() == symbol.upper():
            return inst.get('price_offset', 0.0)
    return 0.0


def get_market_region(config: Dict[str, Any]) -> str:
    """Get the configured market region."""
    market = config.get('market', {})
    return market.get('region', 'US')


def get_market_currency(config: Dict[str, Any]) -> str:
    """Get the configured market currency."""
    market = config.get('market', {})
    return market.get('currency', 'USD')


def save_strategy_config(strategy: Dict[str, Any], user_id: str = DEFAULT_USER_ID, config_path: str = None) -> None:
    """Save strategy settings back to S3 or YAML file for a user."""
    config = load_config(user_id, config_path)
    config['strategy'] = strategy
    _save_to_storage(config, user_id, config_path)


def save_instruments(instruments: List[Dict[str, str]], user_id: str = DEFAULT_USER_ID, config_path: str = None) -> None:
    """Save instruments list back to S3 or YAML file for a user."""
    config = load_config(user_id, config_path)
    config['instruments'] = instruments
    _save_to_storage(config, user_id, config_path)


def _save_to_storage(config: Dict[str, Any], user_id: str = DEFAULT_USER_ID, config_path: str = None) -> None:
    """Internal helper to write config to S3 or Local, now user-aware."""
    diagnostics.require_writable()
    if S3_BUCKET:
        key = _get_config_key(user_id)
        content = yaml.dump(config, default_flow_style=False, sort_keys=False)
        get_s3_client().put_object(Bucket=S3_BUCKET, Key=key, Body=content)
    else:
        if config_path is None:
            config_path = LOCAL_CONFIG_DIR / f"{user_id}_{CONFIG_FILE_NAME}"
        else:
            config_path = Path(config_path)
        
        config_path.parent.mkdir(parents=True, exist_ok=True)
        with open(config_path, 'w') as f:
            yaml.dump(config, f, default_flow_style=False, sort_keys=False)
