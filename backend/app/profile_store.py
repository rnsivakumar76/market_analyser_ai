"""
Instrument Profile Store — persistence adapter for domain.ai.profile.

Stores one profile record per instrument:
  DynamoDB (single-table): PK = INSTRUMENT#{symbol}, SK = PROFILE
  Local fallback:          backend/cache/instrument_profiles.json

Writes are throttled — a snapshot is only merged when the stored profile's
last_seen is older than RECORD_MIN_INTERVAL_MINUTES, keeping DynamoDB write
volume low regardless of how often analysis runs.
"""

import json
import logging
import os
import threading
from datetime import datetime, timezone, timedelta
from typing import Optional

from domain.ai.profile import ProfileSnapshot, empty_profile, merge_snapshot

logger = logging.getLogger(__name__)

RECORD_MIN_INTERVAL_MINUTES = 15
if os.environ.get('AWS_LAMBDA_FUNCTION_NAME'):
    _CACHE_DIR = '/tmp/market_analyser_cache'
else:
    _CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cache')
_FALLBACK_PATH = os.path.join(_CACHE_DIR, 'instrument_profiles.json')
_lock = threading.Lock()


def _profile_pk(symbol: str) -> str:
    return f"INSTRUMENT#{symbol}"


def _to_item(symbol: str, p: ProfileSnapshot) -> dict:
    return {
        'PK': _profile_pk(symbol),
        'SK': 'PROFILE',
        'entity_type': 'instrument_profile',
        'symbol': symbol,
        'regime_counts': p.regime_counts,
        'sample_count': p.sample_count,
        'trade_worthy_count': p.trade_worthy_count,
        'quality_score_sum': p.quality_score_sum,
        'quality_scored_count': p.quality_scored_count,
        'directional_count': p.directional_count,
        'first_seen': p.first_seen,
        'last_seen': p.last_seen,
        'model_version': p.model_version,
        'recent_observations': p.recent_observations,
    }


def _from_item(symbol: str, item: dict) -> ProfileSnapshot:
    from . import db as nexus_db
    return ProfileSnapshot(
        regime_counts=nexus_db.dynamo_to_native(item.get('regime_counts') or {}),
        sample_count=int(item.get('sample_count') or 0),
        trade_worthy_count=int(item.get('trade_worthy_count') or 0),
        quality_score_sum=float(item.get('quality_score_sum') or 0.0),
        quality_scored_count=int(item.get('quality_scored_count') or 0),
        directional_count=int(item.get('directional_count') or 0),
        first_seen=item.get('first_seen'),
        last_seen=item.get('last_seen'),
        model_version=item.get('model_version') or 'profile-rules-v1',
        recent_observations=nexus_db.dynamo_to_native(item.get('recent_observations') or []),
    )


# ── DynamoDB path ────────────────────────────────────────────────────────────

def _dynamo_get(symbol: str) -> Optional[ProfileSnapshot]:
    from . import db as nexus_db
    if not nexus_db.is_dynamo_enabled():
        return None
    try:
        table = nexus_db._get_table()
        resp = table.get_item(Key={'PK': _profile_pk(symbol), 'SK': 'PROFILE'}, ConsistentRead=True)
        item = resp.get('Item')
        return _from_item(symbol, item) if item else None
    except Exception as e:
        logger.warning(f"Profile DynamoDB read failed for {symbol}: {e}")
        return None


def _dynamo_put(symbol: str, p: ProfileSnapshot) -> None:
    from . import db as nexus_db
    if not nexus_db.is_dynamo_enabled():
        return
    try:
        table = nexus_db._get_table()
        table.put_item(Item=nexus_db._convert_value(_to_item(symbol, p)))
    except Exception as e:
        logger.warning(f"Profile DynamoDB write failed for {symbol}: {e}")


# ── JSON fallback path (local dev / no DynamoDB) ─────────────────────────────

def _fallback_load_all() -> dict:
    try:
        if os.path.exists(_FALLBACK_PATH):
            with open(_FALLBACK_PATH, 'r') as f:
                return json.load(f)
    except Exception as e:
        logger.warning(f"Profile fallback read failed: {e}")
    return {}


def _fallback_save_all(data: dict) -> None:
    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        with open(_FALLBACK_PATH, 'w') as f:
            json.dump(data, f, indent=1)
    except Exception as e:
        logger.warning(f"Profile fallback write failed: {e}")


def _fallback_get(symbol: str) -> Optional[ProfileSnapshot]:
    data = _fallback_load_all()
    raw = data.get(symbol)
    if not raw:
        return None
    try:
        return ProfileSnapshot(
            regime_counts=raw.get('regime_counts') or {},
            sample_count=int(raw.get('sample_count') or 0),
            trade_worthy_count=int(raw.get('trade_worthy_count') or 0),
            quality_score_sum=float(raw.get('quality_score_sum') or 0.0),
            quality_scored_count=int(raw.get('quality_scored_count') or 0),
            directional_count=int(raw.get('directional_count') or 0),
            first_seen=raw.get('first_seen'),
            last_seen=raw.get('last_seen'),
            model_version=raw.get('model_version') or 'profile-rules-v1',
            recent_observations=raw.get('recent_observations') or [],
        )
    except Exception:
        return None


def _fallback_put(symbol: str, p: ProfileSnapshot) -> None:
    with _lock:
        data = _fallback_load_all()
        data[symbol] = {
            'regime_counts': p.regime_counts,
            'sample_count': p.sample_count,
            'trade_worthy_count': p.trade_worthy_count,
            'quality_score_sum': p.quality_score_sum,
            'quality_scored_count': p.quality_scored_count,
            'directional_count': p.directional_count,
            'first_seen': p.first_seen,
            'last_seen': p.last_seen,
            'model_version': p.model_version,
            'recent_observations': p.recent_observations,
        }
        _fallback_save_all(data)


# ── Public API ───────────────────────────────────────────────────────────────

def _load(symbol: str) -> ProfileSnapshot:
    p = _dynamo_get(symbol)
    if p is not None:
        return p
    p = _fallback_get(symbol)
    return p if p is not None else empty_profile()


def _save(symbol: str, p: ProfileSnapshot) -> None:
    from . import db as nexus_db
    if nexus_db.is_dynamo_enabled():
        _dynamo_put(symbol, p)
        return
    _fallback_put(symbol, p)


def get_profile(symbol: str) -> ProfileSnapshot:
    """Load the instrument profile (empty if none exists yet)."""
    return _load(symbol)


def list_profiles() -> dict:
    """Return {symbol: ProfileSnapshot} for all stored profiles."""
    from . import db as nexus_db
    out: dict = {}
    if nexus_db.is_dynamo_enabled():
        try:
            table = nexus_db._get_table()
            resp = table.scan(
                FilterExpression='SK = :sk AND entity_type = :et',
                ExpressionAttributeValues={':sk': 'PROFILE', ':et': 'instrument_profile'},
            )
            for item in resp.get('Items', []):
                sym = item.get('symbol')
                if sym:
                    out[sym] = _from_item(sym, item)
            return out
        except Exception as e:
            logger.warning(f"Profile DynamoDB scan failed: {e}")
            return {}
    data = _fallback_load_all()
    for sym, raw in data.items():
        try:
            out[sym] = ProfileSnapshot(
                regime_counts=raw.get('regime_counts') or {},
                sample_count=int(raw.get('sample_count') or 0),
                trade_worthy_count=int(raw.get('trade_worthy_count') or 0),
                quality_score_sum=float(raw.get('quality_score_sum') or 0.0),
                quality_scored_count=int(raw.get('quality_scored_count') or 0),
                directional_count=int(raw.get('directional_count') or 0),
                first_seen=raw.get('first_seen'),
                last_seen=raw.get('last_seen'),
                model_version=raw.get('model_version') or 'profile-rules-v1',
                recent_observations=raw.get('recent_observations') or [],
            )
        except Exception:
            continue
    return out


def record_snapshot(
    symbol: str,
    regime: str,
    trade_worthy: bool,
    quality_score: Optional[int],
    directional: bool,
    timestamp: Optional[str] = None,
) -> Optional[ProfileSnapshot]:
    """
    Merge an observation into the instrument profile, throttled to
    RECORD_MIN_INTERVAL_MINUTES. Returns the updated profile, or None when
    the snapshot was skipped (too recent) or persistence failed.
    """
    ts = timestamp or datetime.now(timezone.utc).isoformat()
    profile = _load(symbol)

    if profile.last_seen:
        try:
            last = datetime.fromisoformat(profile.last_seen)
            if datetime.now(timezone.utc) - last < timedelta(minutes=RECORD_MIN_INTERVAL_MINUTES):
                return None  # throttled
        except Exception:
            pass

    updated = merge_snapshot(profile, regime, trade_worthy, quality_score, directional, ts)
    try:
        _save(symbol, updated)
        return updated
    except Exception as e:
        logger.warning(f"Profile save failed for {symbol}: {e}")
        return None
