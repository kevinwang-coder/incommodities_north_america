from __future__ import annotations

from datetime import datetime
from typing import Any

from ebb_signals.envelope import build_envelope
from ebb_signals.models import RawNotice
from ebb_signals.textify import verify_quote_in_body

BLOCKED_EVENT_NO_SIGNAL = {"tariff_filing", "open_season", "administrative"}


def _null_ungrounded_fields(
    notice: RawNotice, extracted: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    codes: list[str] = []
    body = f"{notice.subject}\n{notice.body_text}"
    spans = extracted.get("evidence_spans") or []
    new_spans: list[dict[str, str]] = []
    for sp in spans:
        q = sp.get("quote", "")
        if verify_quote_in_body(q, body):
            new_spans.append({"field": sp.get("field", "unknown"), "quote": q})
        else:
            codes.append("GROUNDING_FAILED_PARTIAL")

    extracted = dict(extracted)
    extracted["evidence_spans"] = new_spans

    if extracted.get("volume_mmbtu_per_day") is not None:
        raw = str(extracted.get("volume_raw_text") or extracted["volume_mmbtu_per_day"])
        if raw.lower() not in body.lower():
            extracted["volume_mmbtu_per_day"] = None
            codes.append("GROUNDING_VOLUME_CLEARED")

    for fld in ("location_text", "segment_text"):
        val = extracted.get(fld)
        if val and len(str(val)) > 3 and str(val).lower() not in body.lower():
            extracted[fld] = None
            codes.append("GROUNDING_FIELD_CLEARED")

    return extracted, codes


def _schema_invariants(extracted: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    es = extracted.get("event_start")
    ee = extracted.get("event_end")
    if es and ee:
        try:
            if datetime.fromisoformat(str(ee).replace("Z", "+00:00")) < datetime.fromisoformat(
                str(es).replace("Z", "+00:00")
            ):
                errs.append("event_end_before_start")
        except Exception:
            errs.append("bad_datetime")
    try:
        score = float(extracted.get("trading_relevance_score") or 0)
    except Exception:
        score = -1
    if score < 0 or score > 1:
        errs.append("score_range")
    sig = extracted.get("signal_decision")
    et = extracted.get("event_type")
    if sig == "signal" and et in BLOCKED_EVENT_NO_SIGNAL:
        errs.append("signal_with_blocked_event")
    return errs


def apply_guardrails(
    notice: RawNotice,
    extracted: dict[str, Any],
    *,
    processing_path: str,
    model: str,
) -> tuple[dict[str, Any], bool]:
    codes: list[str] = []
    extracted, gcodes = _null_ungrounded_fields(notice, extracted)
    codes.extend(gcodes)

    inv_errs = _schema_invariants(extracted)
    if inv_errs:
        codes.append("SCHEMA_OR_INVARIANT_FAILED")

    review = "cleared"
    if "GROUNDING_FAILED_PARTIAL" in codes and extracted.get("signal_decision") == "signal":
        review = "needs_review"

    score = float(extracted.get("trading_relevance_score") or 0)
    if 0.35 <= score <= 0.65:
        review = "needs_review"
        codes.append("BORDERLINE_RELEVANCE")

    if extracted.get("geo_relevance_tier") == "other_us" and extracted.get("event_type") in (
        "force_majeure",
        "operational_flow_order",
        "curtailment",
    ):
        review = "needs_review"
        codes.append("GEO_OTHER_US_HIGH_IMPACT")

    signal_decision = extracted.get("signal_decision", "no_signal")
    if inv_errs:
        signal_decision = "no_signal"

    signal_obj: dict[str, Any] | None = None
    if signal_decision == "signal" and not inv_errs and review == "cleared":
        signal_obj = {
            "pipeline_common_name": extracted.get("pipeline_common_name") or "Unknown",
            "segment_text": extracted.get("segment_text"),
            "location_text": extracted.get("location_text"),
            "event_type": extracted.get("event_type", "other"),
            "event_start": extracted.get("event_start"),
            "event_end": extracted.get("event_end"),
            "duration_text": extracted.get("duration_text"),
            "volume_mmbtu_per_day": extracted.get("volume_mmbtu_per_day"),
            "volume_raw_text": extracted.get("volume_raw_text"),
            "geo_relevance_tier": extracted.get("geo_relevance_tier", "unknown"),
            "trading_relevance_score": float(extracted.get("trading_relevance_score") or 0),
            "summary": extracted.get("summary") or notice.subject[:480],
            "supersedes_notice_id": extracted.get("supersedes_notice_id"),
            "evidence_spans": extracted.get("evidence_spans") or [],
        }

    if review != "cleared":
        signal_decision = "no_signal"
        signal_obj = None

    validity_ok = len(inv_errs) == 0 and review == "cleared"
    validity = {"is_valid": validity_ok, "errors": inv_errs}

    envelope = build_envelope(
        notice,
        extracted,
        processing_path=processing_path,
        model=model,
        prompt_id="extract_v1.0.0",
        guardrail_codes=sorted(set(codes)),
        review_status=review,
        validity=validity,
        signal=signal_obj,
        signal_decision="signal" if signal_obj else "no_signal",
        suppression_reason=None if signal_obj else "guardrails_or_review",
    )

    if processing_path == "degraded_rule_based" and _strict_degraded():
        envelope["signal"] = None
        envelope["signal_decision"] = "no_signal"
        envelope["review_status"] = "needs_review"
        envelope["guardrail_codes"] = sorted(
            set(envelope.get("guardrail_codes", []) + ["DEGRADED_STRICT"])
        )
        envelope["validity"] = {"is_valid": False, "errors": ["degraded_strict_mode"]}

    return envelope, validity_ok


def _strict_degraded() -> bool:
    import os

    return os.environ.get("STRICT_DEGRADATION", "true").lower() in ("1", "true", "yes")
