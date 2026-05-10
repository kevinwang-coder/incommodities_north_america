from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from typing import Any

from ebb_signals.models import RawNotice

NON_TRADING = [
    "negotiated rates",
    "tariff filing",
    "open season",
    "notice of award",
    "technical conference",
    "notice of request for firm service",
    "non-conforming agreement",
    "pcb technical conference",
    "cash out",
    "ebb connectivity",
    "connectivity issues",
    "location off rate",
]
TRADING = [
    "force majeure",
    "operational flow order",
    "ofo",
    "curtailment",
    "capacity restriction",
    "action alert",
    "weather advisory",
    "cold weather",
]


def _tier_from_text(text: str) -> str:
    t = text.lower()
    if any(
        x in t
        for x in (
            "louisiana",
            "henry hub",
            "sabine",
            "cameron",
            "calcasieu",
            "lake charles",
            "jefferson county",
        )
    ):
        return "la_gulf_hh_lng"
    if re.search(r"\bohio\b|\bpennsylvania\b|\bnew york\b|\bmichigan\b|\bindiana\b|\billinois\b", t):
        return "other_us"
    if any(x in t for x in ("texas eastern", "gulf run", "gulf south")):
        return "texas_gulf"
    return "unknown"


def _event_from_text(text: str, types: list[str]) -> str:
    blob = " ".join(types).lower() + " " + text.lower()
    if "action alert" in blob:
        return "operational_flow_order"
    if "force majeure" in blob:
        return "force_majeure"
    if "operational flow order" in blob or " ofo" in blob or "ofo " in blob:
        return "operational_flow_order"
    if "curtailment" in blob:
        return "curtailment"
    if "capacity restriction" in blob or "capacity constraint" in blob:
        return "capacity_restriction"
    if "weather" in blob or "cold weather" in blob:
        return "weather_advisory"
    if "tariff" in blob or "docket rp" in blob:
        return "tariff_filing"
    if "open season" in blob or "firm service" in blob:
        return "open_season"
    if "lifted" in blob and "ofo" in blob:
        return "operational_flow_order"
    return "other"


def _pick_quote(body: str, needle: str) -> str | None:
    nb = body
    idx = nb.lower().find(needle.lower())
    if idx < 0:
        return None
    start = max(0, idx - 20)
    end = min(len(nb), idx + 120)
    q = nb[start:end].strip()
    return q[:400]


def extract_heuristic(notice: RawNotice) -> dict[str, Any]:
    text = f"{notice.subject}\n{notice.body_text}"
    low = text.lower()
    non_hit = any(p in low for p in NON_TRADING)
    trade_hit = any(p in low for p in TRADING)
    if "location off rate" in low:
        trade_hit = False
        non_hit = True

    event_type = _event_from_text(text, notice.notice_types)
    tier = _tier_from_text(text)

    if non_hit and not trade_hit:
        rel = 0.15
        sig = "no_signal"
    elif event_type in ("tariff_filing", "open_season", "administrative"):
        rel = 0.2
        sig = "no_signal"
    elif trade_hit:
        rel = 0.82 if tier == "la_gulf_hh_lng" else 0.70 if tier == "texas_gulf" else 0.55
        if tier == "other_us" and event_type == "force_majeure":
            rel = 0.42
        if event_type == "weather_advisory":
            rel = 0.28
        sig = "signal" if rel >= 0.5 and trade_hit else "no_signal"
    else:
        rel = 0.25
        sig = "no_signal"

    subj = notice.subject.lower()
    if "lifted" in subj and (
        "ofo" in subj or "operational flow" in subj or "flow order" in subj or "action alert" in subj
    ):
        rel = min(rel, 0.18)
        sig = "no_signal"

    quote = _pick_quote(notice.body_text or text, "force majeure") or _pick_quote(
        notice.body_text or text, "operational flow"
    )
    if not quote:
        quote = (notice.body_text or text)[:240]

    spans = [{"field": "rationale", "quote": quote}]

    vol = None
    m = re.search(
        r"(\d{1,3}(?:,\d{3})+|\d+)\s*(?:mmbtu|dth|mmcf)\b",
        low,
        re.I,
    )
    if m and m.group(0) in low:
        raw = m.group(0)
        spans.append({"field": "volume_raw_text", "quote": raw[:200]})

    pipeline = "Texas Eastern" if notice.source_system == "tetco_enbridge" else "Sabine Pipe Line"

    return {
        "pipeline_common_name": pipeline,
        "event_type": event_type,
        "trading_relevance_score": round(rel, 3),
        "geo_relevance_tier": tier,
        "location_text": None,
        "segment_text": None,
        "event_start": notice.effective_at.isoformat() if notice.effective_at else None,
        "event_end": notice.ends_at.isoformat() if notice.ends_at else None,
        "duration_text": None,
        "volume_mmbtu_per_day": vol,
        "volume_raw_text": m.group(0) if m else None,
        "summary": (notice.subject[:480]),
        "signal_decision": sig,
        "evidence_spans": spans,
    }


def extract_with_openai(notice: RawNotice, model: str | None = None) -> dict[str, Any]:
    from openai import OpenAI

    model = model or os.environ.get("OPENAI_MODEL", "gpt-4.1-mini")
    prompt_path = os.path.join(os.path.dirname(__file__), "prompts", "extract_v1.0.0.txt")
    template = open(prompt_path, encoding="utf-8").read()
    body = notice.body_text
    if len(body) > 12000:
        body = body[:12000] + "\n[TRUNCATED]"
    prompt = template.format(
        source=notice.source_system,
        subject=notice.subject,
        types=", ".join(notice.notice_types),
        body=body,
    )
    client = OpenAI()
    resp = client.chat.completions.create(
        model=model,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": "You output only valid JSON."},
            {"role": "user", "content": prompt},
        ],
    )
    content = resp.choices[0].message.content or "{}"
    return json.loads(content)


def extract_notice(notice: RawNotice) -> tuple[dict[str, Any], str]:
    """Returns (payload, processing_path)."""
    if os.environ.get("OPENAI_API_KEY"):
        return extract_with_openai(notice), "llm_primary"
    return extract_heuristic(notice), "degraded_rule_based"
