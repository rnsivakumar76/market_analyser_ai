"""
Challenger Store — persistence adapter for champion–challenger scaffolding
(SRS V0.2 AI-FR-08/09).

DynamoDB single-table layout:
  PK = CHALLENGER#{challenger_id}  SK = REGISTRY            → definition
  PK = CHALLENGER#{challenger_id}  SK = DECISION#{isots}    → shadow decision log
  PK = CHALLENGER#{challenger_id}  SK = LATEST#{symbol}     → throttle pointer

Local fallback: backend/cache/challengers.json

Challengers are SHADOW-ONLY: they evaluate signals, never produce orders.
Promotion to champion is a manual owner action recorded via set_status.
"""

import json
import logging
import os
import threading
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional

from domain.ai.challenger import ALLOWED_OVERRIDE_FIELDS, CHALLENGER_MODEL_VERSION

logger = logging.getLogger(__name__)

SHADOW_MIN_INTERVAL_MINUTES = 15   # min gap between logged decisions per (challenger, symbol)
MAX_FALLBACK_DECISIONS = 500       # per challenger in JSON fallback

if os.environ.get('AWS_LAMBDA_FUNCTION_NAME'):
    _CACHE_DIR = '/tmp/market_analyser_cache'
else:
    _CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cache')
_FALLBACK_PATH = os.path.join(_CACHE_DIR, 'challengers.json')
_lock = threading.Lock()

VALID_STATUSES = {"SHADOW", "PROMOTED", "RETIRED"}


# ── Item helpers ─────────────────────────────────────────────────────────────

def _pk(cid: str) -> str:
    return f"CHALLENGER#{cid}"


def _clean_overrides(overrides: dict) -> dict:
    """Keep only allowed StrategySettings fields; coerce numerics."""
    out = {}
    for k, v in (overrides or {}).items():
        if k not in ALLOWED_OVERRIDE_FIELDS:
            continue
        if k == "aggressiveness_mode":
            if v in ("conservative", "balanced", "aggressive"):
                out[k] = v
        else:
            try:
                out[k] = float(v) if "." in str(v) else int(v)
            except (TypeError, ValueError):
                continue
    return out


def _registry_item(c: dict) -> dict:
    return {
        'PK': _pk(c['challenger_id']),
        'SK': 'REGISTRY',
        'entity_type': 'challenger',
        'challenger_id': c['challenger_id'],
        'name': c['name'],
        'description': c.get('description', ''),
        'status': c['status'],
        'overrides': c['overrides'],
        'created_at': c['created_at'],
        'updated_at': c.get('updated_at'),
        'model_version': c.get('model_version', CHALLENGER_MODEL_VERSION),
    }


def _from_registry(item: dict) -> dict:
    from . import db as nexus_db
    return {
        'challenger_id': item.get('challenger_id'),
        'name': item.get('name'),
        'description': item.get('description', ''),
        'status': item.get('status', 'SHADOW'),
        'overrides': nexus_db.dynamo_to_native(item.get('overrides') or {}),
        'created_at': item.get('created_at'),
        'updated_at': item.get('updated_at'),
        'model_version': item.get('model_version', CHALLENGER_MODEL_VERSION),
    }


# ── DynamoDB path ────────────────────────────────────────────────────────────

def _dynamo_enabled() -> bool:
    try:
        from . import db as nexus_db
        return nexus_db.is_dynamo_enabled()
    except Exception:
        return False


def _dynamo_table():
    from . import db as nexus_db
    return nexus_db._get_table()


# ── JSON fallback ────────────────────────────────────────────────────────────

def _fallback_load() -> dict:
    try:
        if os.path.exists(_FALLBACK_PATH):
            with open(_FALLBACK_PATH, 'r') as f:
                return json.load(f)
    except Exception as e:
        logger.warning(f"Challenger fallback read failed: {e}")
    return {'challengers': {}, 'decisions': {}, 'latest': {}}


def _fallback_save(data: dict) -> None:
    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        with open(_FALLBACK_PATH, 'w') as f:
            json.dump(data, f, indent=1)
    except Exception as e:
        logger.warning(f"Challenger fallback write failed: {e}")


# ── Public API ───────────────────────────────────────────────────────────────

def create_challenger(name: str, overrides: dict, description: str = "") -> dict:
    """Register a new SHADOW challenger. Returns the definition."""
    cid = f"chl-{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc).isoformat()
    c = {
        'challenger_id': cid,
        'name': name,
        'description': description,
        'status': 'SHADOW',
        'overrides': _clean_overrides(overrides),
        'created_at': now,
        'updated_at': now,
        'model_version': CHALLENGER_MODEL_VERSION,
    }
    if _dynamo_enabled():
        try:
            from . import db as nexus_db
            _dynamo_table().put_item(Item=nexus_db._convert_value(_registry_item(c)))
            return c
        except Exception as e:
            logger.warning(f"Challenger create (Dynamo) failed: {e}")
    with _lock:
        data = _fallback_load()
        data['challengers'][cid] = c
        data['decisions'].setdefault(cid, [])
        _fallback_save(data)
    return c


def list_challengers() -> list:
    """All challenger definitions (any status)."""
    if _dynamo_enabled():
        try:
            table = _dynamo_table()
            resp = table.scan(
                FilterExpression='entity_type = :et',
                ExpressionAttributeValues={':et': 'challenger'},
            )
            return [_from_registry(i) for i in resp.get('Items', [])
                    if i.get('SK') == 'REGISTRY']
        except Exception as e:
            logger.warning(f"Challenger list (Dynamo) failed: {e}")
            return []
    data = _fallback_load()
    return list(data['challengers'].values())


def get_challenger(cid: str) -> Optional[dict]:
    for c in list_challengers():
        if c['challenger_id'] == cid:
            return c
    return None


def set_status(cid: str, status: str) -> Optional[dict]:
    """Set challenger lifecycle status (SHADOW | PROMOTED | RETIRED)."""
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid challenger status: {status}")
    c = get_challenger(cid)
    if not c:
        return None
    c['status'] = status
    c['updated_at'] = datetime.now(timezone.utc).isoformat()
    if _dynamo_enabled():
        try:
            from . import db as nexus_db
            _dynamo_table().put_item(Item=nexus_db._convert_value(_registry_item(c)))
            return c
        except Exception as e:
            logger.warning(f"Challenger status update (Dynamo) failed: {e}")
    with _lock:
        data = _fallback_load()
        if cid in data['challengers']:
            data['challengers'][cid] = c
            _fallback_save(data)
    return c


def active_challengers() -> list:
    return [c for c in list_challengers() if c.get('status') == 'SHADOW']


def _latest_key(cid: str, symbol: str) -> str:
    return f"LATEST#{symbol}"


def should_log_decision(cid: str, symbol: str, agreement: str,
                        min_interval_minutes: int = SHADOW_MIN_INTERVAL_MINUTES) -> bool:
    """
    Throttle decision logging: skip if we logged the same agreement for this
    (challenger, symbol) within min_interval_minutes.
    """
    now = datetime.now(timezone.utc)
    if _dynamo_enabled():
        try:
            item = _dynamo_table().get_item(
                Key={'PK': _pk(cid), 'SK': _latest_key(cid, symbol)},
                ConsistentRead=True,
            ).get('Item')
        except Exception:
            item = None
        if item and item.get('agreement') == agreement and item.get('logged_at'):
            try:
                last = datetime.fromisoformat(item['logged_at'])
                if now - last < timedelta(minutes=min_interval_minutes):
                    return False
            except Exception:
                pass
        return True

    data = _fallback_load()
    latest = (data.get('latest') or {}).get(f"{cid}|{symbol}")
    if latest and latest.get('agreement') == agreement and latest.get('logged_at'):
        try:
            last = datetime.fromisoformat(latest['logged_at'])
            if now - last < timedelta(minutes=min_interval_minutes):
                return False
        except Exception:
            pass
    return True


def record_decision(cid: str, symbol: str, decision: dict) -> None:
    """Append a shadow decision + update the throttle pointer."""
    now = datetime.now(timezone.utc).isoformat()
    row = {'symbol': symbol, 'logged_at': now, **decision}
    if _dynamo_enabled():
        try:
            table = _dynamo_table()
            from . import db as nexus_db
            safe_row = nexus_db._convert_value(row)
            table.put_item(Item={
                'PK': _pk(cid),
                'SK': f"DECISION#{now}#{symbol}",
                'entity_type': 'challenger_decision',
                **safe_row,
            })
            table.put_item(Item={
                'PK': _pk(cid),
                'SK': _latest_key(cid, symbol),
                'entity_type': 'challenger_latest',
                **safe_row,
            })
            return
        except Exception as e:
            logger.warning(f"Challenger decision write (Dynamo) failed: {e}")
    with _lock:
        data = _fallback_load()
        cid_decisions = data['decisions'].setdefault(cid, [])
        cid_decisions.append(row)
        if len(cid_decisions) > MAX_FALLBACK_DECISIONS:
            del cid_decisions[:-MAX_FALLBACK_DECISIONS]
        data.setdefault('latest', {})[f"{cid}|{symbol}"] = row
        _fallback_save(data)


def query_decisions(cid: str, limit: int = 100) -> list:
    """Most recent shadow decisions for a challenger (newest first)."""
    if _dynamo_enabled():
        try:
            resp = _dynamo_table().query(
                KeyConditionExpression='PK = :pk AND begins_with(SK, :sk)',
                FilterExpression='entity_type = :et',
                ExpressionAttributeValues={
                    ':pk': _pk(cid), ':sk': 'DECISION#', ':et': 'challenger_decision',
                },
                ScanIndexForward=False,
                Limit=limit,
            )
            from . import db as nexus_db
            return [nexus_db.dynamo_to_native({k: v for k, v in i.items() if k not in ('PK', 'SK')})
                    for i in resp.get('Items', [])]
        except Exception as e:
            logger.warning(f"Challenger decisions query (Dynamo) failed: {e}")
            return []
    data = _fallback_load()
    rows = list(data['decisions'].get(cid, []))
    rows.sort(key=lambda r: r.get('logged_at', ''), reverse=True)
    return rows[:limit]


def challenger_stats(cid: str, limit: int = 200) -> dict:
    """Agreement statistics for a challenger from its decision log."""
    from domain.ai.challenger import summarize_decisions
    return summarize_decisions(query_decisions(cid, limit=limit))
