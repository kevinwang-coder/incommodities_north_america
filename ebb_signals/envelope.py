from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from ebb_signals.models import RawNotice

SCHEMA_PATH = Path(__file__).parent / "schemas" / "trading_signal_envelope.json"


def content_fingerprint(notice: RawNotice) -> str:
    h = hashlib.sha256()
    h.update(notice.canonical_text().encode("utf-8"))
    return h.hexdigest()


def _load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def build_envelope(
    notice: RawNotice,
    extracted: dict[str, Any],
    processing_path: str,
    model: str,
    prompt_id: str,
    guardrail_codes: list[str],
    review_status: str,
    validity: dict[str, Any],
    signal: dict[str, Any] | None,
    signal_decision: str,
    suppression_reason: str | None = None,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "metadata": {
            "schema_version": "1.0.0",
            "notice_id": notice.notice_id,
            "source_system": notice.source_system,
            "source_url": notice.source_url,
            "extraction_timestamp": now,
            "model": model,
            "prompt_id": prompt_id,
            "processing_path": processing_path,
            "content_fingerprint": content_fingerprint(notice),
            "posted_at": notice.posted_at.isoformat() if notice.posted_at else None,
            "effective_at": notice.effective_at.isoformat() if notice.effective_at else None,
            "ends_at": notice.ends_at.isoformat() if notice.ends_at else None,
        },
        "validity": validity,
        "review_status": review_status,
        "signal_decision": signal_decision,
        "guardrail_codes": guardrail_codes,
        "suppression_reason": suppression_reason,
        "signal": signal,
    }


def validate_envelope(env: dict[str, Any]) -> tuple[bool, list[str]]:
    schema = _load_schema()
    v = Draft202012Validator(schema)
    errors = [f"{e.json_path}: {e.message}" for e in v.iter_errors(env)]
    return (len(errors) == 0, errors)
