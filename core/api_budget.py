"""v8.12 API budget — Gemini free limit bachana (PC).

Phone wali hi kahani: ek kaam par ladder ke saare model ek-ek karke
try hote the, 429 aane par bhi agla model try hota tha — ek sawaal,
kai request. Ab:
  - har asal request gini jati hai (data/api_counts.json, tareekh ke saath)
  - 429 aaye to wahi ruk jao, kuch der API band, offline kaam chale
  - sasta model (flash-lite) pehle
Pure logic hai, test ho sakti hai.
"""
from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path

_BASE = Path(__file__).resolve().parent.parent
_COUNT_FILE = _BASE / "data" / "api_counts.json"

QUOTA_COOLDOWN_SECONDS = 3600  # 1 ghanta API band
QUOTA_MESSAGE = (
    "Gemini free limit khatm hai, Sir. Offline kaam chalega. "
    "Limit aam taur par agle din reset hoti hai."
)

_quota_until = 0.0


def _today() -> str:
    return date.today().isoformat()


def parse_counts(stored, today=None):
    today = today or _today()
    if not isinstance(stored, dict) or stored.get("date") != today:
        return {}
    counts = stored.get("counts") or {}
    return {str(k): int(v) for k, v in counts.items()
            if isinstance(v, (int, float)) and v > 0}


def bump_counts(stored, category, today=None):
    today = today or _today()
    counts = parse_counts(stored, today)
    counts[category] = counts.get(category, 0) + 1
    return {"date": today, "counts": counts}


def summary(stored=None, today=None):
    if stored is None:
        try:
            stored = json.loads(_COUNT_FILE.read_text(encoding="utf-8"))
        except Exception:
            stored = {}
    counts = parse_counts(stored, today)
    total = sum(counts.values())
    if total == 0:
        return "Aaj API request: 0. Sab offline hua, limit bachi hai."
    parts = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    return f"Aaj API request: {total} ({parts})."


def count_request(category="jawab"):
    try:
        try:
            stored = json.loads(_COUNT_FILE.read_text(encoding="utf-8"))
        except Exception:
            stored = {}
        _COUNT_FILE.parent.mkdir(parents=True, exist_ok=True)
        _COUNT_FILE.write_text(
            json.dumps(bump_counts(stored, category)), encoding="utf-8")
    except Exception:
        pass


def mark_quota(now=None):
    global _quota_until
    _quota_until = (now if now is not None else time.monotonic()) \
        + QUOTA_COOLDOWN_SECONDS
    return _quota_until


def quota_blocked(now=None):
    return _quota_until > (now if now is not None else time.monotonic())


def is_quota_error(message):
    msg = str(message or "")
    return "429" in msg or "RESOURCE_EXHAUSTED" in msg
