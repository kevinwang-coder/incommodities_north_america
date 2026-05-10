from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ebb_signals.envelope import content_fingerprint, validate_envelope
from ebb_signals.extract import extract_notice
from ebb_signals.guardrails import apply_guardrails
from ebb_signals.models import RawNotice


def init_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS notices (
            source_system TEXT NOT NULL,
            notice_id TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            envelope_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (source_system, notice_id)
        )
        """
    )
    con.commit()
    con.close()


def get_cached_envelope(db_path: Path, notice: RawNotice) -> dict | None:
    fp = content_fingerprint(notice)
    con = sqlite3.connect(db_path)
    row = con.execute(
        "SELECT envelope_json, fingerprint FROM notices WHERE source_system=? AND notice_id=?",
        (notice.source_system, notice.notice_id),
    ).fetchone()
    con.close()
    if not row:
        return None
    env_json, old_fp = row
    if old_fp == fp:
        return json.loads(env_json)
    return None


def put_envelope(db_path: Path, notice: RawNotice, envelope: dict) -> None:
    con = sqlite3.connect(db_path)
    con.execute(
        """
        INSERT INTO notices(source_system, notice_id, fingerprint, envelope_json, updated_at)
        VALUES(?,?,?,?,?)
        ON CONFLICT(source_system, notice_id) DO UPDATE SET
            fingerprint=excluded.fingerprint,
            envelope_json=excluded.envelope_json,
            updated_at=excluded.updated_at
        """,
        (
            notice.source_system,
            notice.notice_id,
            content_fingerprint(notice),
            json.dumps(envelope),
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    con.commit()
    con.close()


def process_notice(
    notice: RawNotice,
    *,
    db_path: Path | None = None,
    skip_cache: bool = False,
) -> dict:
    if db_path and not skip_cache:
        init_db(db_path)
        cached = get_cached_envelope(db_path, notice)
        if cached:
            meta = dict(cached["metadata"])
            meta["processing_path"] = "cached_duplicate"
            cached["metadata"] = meta
            gc = list(cached.get("guardrail_codes", []))
            if "CACHED_DEDUP" not in gc:
                gc.append("CACHED_DEDUP")
            cached["guardrail_codes"] = gc
            return cached

    extracted, path = extract_notice(notice)
    model = (
        os.environ.get("OPENAI_MODEL", "gpt-4.1-mini")
        if path == "llm_primary"
        else "heuristic_v1"
    )

    envelope, _validity_ok = apply_guardrails(
        notice, extracted, processing_path=path, model=model
    )

    ok, errs = validate_envelope(envelope)
    if not ok:
        envelope["validity"] = {"is_valid": False, "errors": errs}
        envelope["review_status"] = "rejected"
        envelope["signal_decision"] = "no_signal"
        envelope["signal"] = None
        envelope["guardrail_codes"] = sorted(
            set(envelope.get("guardrail_codes", []) + ["SCHEMA_OR_INVARIANT_FAILED"])
        )
        envelope["metadata"]["processing_path"] = "rejected_before_emit"
        envelope["suppression_reason"] = "schema_validation_failed"

    if db_path:
        init_db(db_path)
        put_envelope(db_path, notice, envelope)

    return envelope
