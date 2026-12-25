"""
Weekly AI Analyst (SRS V0.2 AI-FR-13).

Generates a read-only weekly market-intelligence report from accumulated
instrument profiles (regimes, trade quality, drift). Uses Amazon Bedrock
when configured; degrades to a deterministic template report when Bedrock
is unavailable — the report is advisory and never touches orders, stops,
or risk limits.

Storage (single-table DynamoDB):
  PK = REPORT, SK = WEEKLY#{ISO-week-key}   e.g. WEEKLY#2026-W52
Local fallback: backend/cache/weekly_reports.json
"""

import json
import logging
import os
import threading
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)

ANALYST_MODEL_VERSION = "analyst-v1"
DEFAULT_BEDROCK_MODEL = "us.anthropic.claude-3-5-haiku-20241022-v1:0"
MAX_REPORTS_KEPT = 26  # ~6 months of weekly reports in fallback file

if os.environ.get('AWS_LAMBDA_FUNCTION_NAME'):
    _CACHE_DIR = '/tmp/market_analyser_cache'
else:
    _CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cache')
_FALLBACK_PATH = os.path.join(_CACHE_DIR, 'weekly_reports.json')
_lock = threading.Lock()


# ── Context collection ───────────────────────────────────────────────────────

def _iso_week_key(dt: Optional[datetime] = None) -> str:
    dt = dt or datetime.now(timezone.utc)
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def collect_context() -> dict:
    """Aggregate instrument profiles into a compact report context."""
    from .profile_store import list_profiles
    from domain.ai.drift import assess_drift

    profiles = list_profiles()
    instruments = []
    for symbol in sorted(profiles):
        p = profiles[symbol]
        drift = assess_drift(
            p.regime_counts, p.sample_count, p.quality_score_sum,
            p.quality_scored_count, p.trade_worthy_count, p.recent_observations,
        )
        instruments.append({
            'symbol': symbol,
            'sample_count': p.sample_count,
            'preferred_regime': p.preferred_regime,
            'regime_counts': p.regime_counts,
            'avg_quality_score': round(p.avg_quality_score, 1) if p.avg_quality_score is not None else None,
            'trade_worthy_rate': round(p.trade_worthy_rate, 3) if p.trade_worthy_rate is not None else None,
            'directional_count': p.directional_count,
            'drift_status': drift.status.value,
            'drift_signals': drift.signals if drift.status.value in ('WARNING', 'DRIFT') else [],
            'last_seen': p.last_seen,
        })
    return {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'week_key': _iso_week_key(),
        'instrument_count': len(instruments),
        'instruments': instruments,
    }


# ── Report generation ────────────────────────────────────────────────────────

def _template_report(ctx: dict) -> str:
    """Deterministic fallback report — used when Bedrock is unavailable."""
    lines = [
        f"# Weekly Market Intelligence Report — {ctx['week_key']}",
        "",
        f"Generated: {ctx['generated_at']}  ",
        f"Source: deterministic template (Bedrock unavailable)  ",
        f"Instruments tracked: {ctx['instrument_count']}",
        "",
        "## Instrument Summary",
        "",
        "| Symbol | Samples | Fav. Regime | Avg Quality | Trade-worthy | Drift |",
        "|---|---|---|---|---|---|",
    ]
    drifted = []
    for i in ctx['instruments']:
        q = f"{i['avg_quality_score']}" if i['avg_quality_score'] is not None else '—'
        w = f"{i['trade_worthy_rate'] * 100:.0f}%" if i['trade_worthy_rate'] is not None else '—'
        pref = (i['preferred_regime'] or '—').replace('_', ' ')
        drift = i['drift_status'] if i['drift_status'] != 'INSUFFICIENT_DATA' else '—'
        lines.append(f"| {i['symbol']} | {i['sample_count']} | {pref} | {q} | {w} | {drift} |")
        if i['drift_status'] in ('WARNING', 'DRIFT'):
            drifted.append(i)

    lines += ["", "## Drift Alerts", ""]
    if drifted:
        for i in drifted:
            lines.append(f"- **{i['symbol']}** ({i['drift_status']}): " + "; ".join(i['drift_signals']))
    else:
        lines.append("No drift alerts this period.")

    lines += [
        "",
        "## Notes",
        "",
        "- Regime and quality figures are produced by deterministic rule-based",
        "  baselines; they are advisory inputs, not trade instructions.",
        "- Drift status compares the recent observation window against each",
        "  instrument's long-run profile baseline.",
        "- This report is read-only and cannot place, size, or modify orders.",
    ]
    return "\n".join(lines)


def _bedrock_prompt(ctx: dict) -> str:
    compact = json.dumps(ctx['instruments'], indent=1)
    return (
        "You are a market-intelligence analyst for a rule-based trading "
        "analysis platform. Using ONLY the instrument profile data below, "
        "write a concise weekly report in Markdown with sections: "
        "'Market Overview', 'Notable Instruments', 'Drift & Risk Warnings', "
        "and 'Suggested Review Actions'. Be factual, cite numbers, and keep "
        "it under 500 words. This is advisory only — never recommend order "
        "placement or sizing.\n\n"
        f"Week: {ctx['week_key']}  Instruments: {ctx['instrument_count']}\n"
        f"Data:\n{compact}"
    )


def _call_bedrock(prompt: str) -> Optional[str]:
    model_id = os.environ.get('BEDROCK_MODEL_ID', DEFAULT_BEDROCK_MODEL)
    region = os.environ.get('BEDROCK_REGION') or os.environ.get('AWS_REGION') or 'us-east-1'
    try:
        import boto3  # noqa: delayed import — optional dependency path
        client = boto3.client('bedrock-runtime', region_name=region)
        body = {
            'anthropic_version': 'bedrock-2023-05-31',
            'max_tokens': 2000,
            'messages': [{'role': 'user', 'content': prompt}],
        }
        resp = client.invoke_model(modelId=model_id, body=json.dumps(body))
        payload = json.loads(resp['body'].read())
        text = payload.get('content', [{}])[0].get('text', '').strip()
        return text or None
    except Exception as e:
        logger.warning(f"Bedrock call failed, falling back to template report: {e}")
        return None


def generate_weekly_report(use_bedrock: bool = True) -> dict:
    """Build context, generate markdown (Bedrock or template), persist, return."""
    ctx = collect_context()
    markdown = None
    source = 'template'
    model_id = None

    if use_bedrock and ctx['instrument_count'] > 0:
        markdown = _call_bedrock(_bedrock_prompt(ctx))
        if markdown:
            source = 'bedrock'
            model_id = os.environ.get('BEDROCK_MODEL_ID', DEFAULT_BEDROCK_MODEL)

    if not markdown:
        markdown = _template_report(ctx)

    report = {
        'report_id': f"weekly-{ctx['week_key']}",
        'week_key': ctx['week_key'],
        'generated_at': ctx['generated_at'],
        'source': source,
        'model_id': model_id,
        'model_version': ANALYST_MODEL_VERSION,
        'instrument_count': ctx['instrument_count'],
        'markdown': markdown,
    }
    store_report(report)
    return report


# ── Persistence ──────────────────────────────────────────────────────────────

def _report_pk() -> str:
    return 'REPORT'


def _report_sk(week_key: str) -> str:
    return f'WEEKLY#{week_key}'


def _to_item(r: dict) -> dict:
    return {
        'PK': _report_pk(),
        'SK': _report_sk(r['week_key']),
        'entity_type': 'weekly_report',
        **{k: v for k, v in r.items() if v is not None},
    }


def _from_item(item: dict) -> dict:
    from . import db as nexus_db
    return {k: nexus_db.dynamo_to_native(v) for k, v in item.items() if k not in ('PK', 'SK')}


def store_report(report: dict) -> None:
    from . import db as nexus_db
    if nexus_db.is_dynamo_enabled():
        try:
            nexus_db._get_table().put_item(Item=nexus_db._convert_value(_to_item(report)))
            return
        except Exception as e:
            logger.warning(f"Report DynamoDB write failed: {e}")
    _fallback_put(report)


def get_latest_report() -> Optional[dict]:
    from . import db as nexus_db
    if nexus_db.is_dynamo_enabled():
        try:
            table = nexus_db._get_table()
            resp = table.query(
                KeyConditionExpression='PK = :pk AND begins_with(SK, :sk)',
                ExpressionAttributeValues={':pk': _report_pk(), ':sk': 'WEEKLY#'},
                ScanIndexForward=False,
                Limit=1,
            )
            items = resp.get('Items', [])
            return _from_item(items[0]) if items else None
        except Exception as e:
            logger.warning(f"Report DynamoDB read failed: {e}")
            return None
    data = _fallback_load_all()
    if not data:
        return None
    latest_key = max(data.keys())
    return data[latest_key]


def list_reports(limit: int = 10) -> list:
    from . import db as nexus_db
    reports = []
    if nexus_db.is_dynamo_enabled():
        try:
            table = nexus_db._get_table()
            resp = table.query(
                KeyConditionExpression='PK = :pk AND begins_with(SK, :sk)',
                ExpressionAttributeValues={':pk': _report_pk(), ':sk': 'WEEKLY#'},
                ScanIndexForward=False,
                Limit=limit,
            )
            reports = [_from_item(i) for i in resp.get('Items', [])]
        except Exception as e:
            logger.warning(f"Report DynamoDB list failed: {e}")
    else:
        data = _fallback_load_all()
        for k in sorted(data.keys(), reverse=True)[:limit]:
            reports.append(data[k])
    # Strip heavy markdown from list view
    return [{k: v for k, v in r.items() if k != 'markdown'} for r in reports]


# ── JSON fallback (local dev) ────────────────────────────────────────────────

def _fallback_load_all() -> dict:
    try:
        if os.path.exists(_FALLBACK_PATH):
            with open(_FALLBACK_PATH, 'r') as f:
                return json.load(f)
    except Exception as e:
        logger.warning(f"Report fallback read failed: {e}")
    return {}


def _fallback_put(report: dict) -> None:
    with _lock:
        data = _fallback_load_all()
        data[report['week_key']] = report
        if len(data) > MAX_REPORTS_KEPT:
            for k in sorted(data.keys())[:-MAX_REPORTS_KEPT]:
                del data[k]
        try:
            os.makedirs(_CACHE_DIR, exist_ok=True)
            with open(_FALLBACK_PATH, 'w') as f:
                json.dump(data, f, indent=1)
        except Exception as e:
            logger.warning(f"Report fallback write failed: {e}")
