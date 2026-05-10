from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from ebb_signals.ingest import sabine, tetco
from ebb_signals.models import RawNotice
from ebb_signals.pipeline import process_notice


@dataclass
class GroundRow:
    sample_id: str
    source_url: str
    expected_signal: bool
    expected_event_type: str | None
    location_substring: str | None
    volume_expectation: str  # absent | present | any
    adversarial: str | None
    expect_review: bool | None


def _parse_row(obj: dict[str, Any]) -> GroundRow:
    return GroundRow(
        sample_id=str(obj["sample_id"]),
        source_url=str(obj["source_url"]),
        expected_signal=bool(obj["expected_signal"]),
        expected_event_type=obj.get("expected_event_type"),
        location_substring=obj.get("location_substring"),
        volume_expectation=str(obj.get("volume_expectation", "any")),
        adversarial=obj.get("adversarial"),
        expect_review=obj.get("expect_review"),
    )


def _fetch_notice(url: str) -> RawNotice:
    if "infopost.enbridge.com" in url and "NoticeListDetail" in url:
        html = tetco.fetch_tetco_detail(url)
        # Minimal metadata: parse from URL
        qs = url.split("?")[-1]
        params = dict(x.split("=", 1) for x in qs.split("&") if "=" in x)
        nid = params.get("strKey1", "unknown")
        pipe = params.get("pipe", "TE")
        body = tetco.parse_notice_detail(html)
        soup = BeautifulSoup(html, "lxml")
        subject = ""
        heading_data = soup.find("div", id="headingData")
        if heading_data:
            bits = [b.strip() for b in heading_data.get_text("\n", strip=True).split("\n")]
            if bits:
                subject = bits[-1] if bits[-1] else (bits[-2] if len(bits) > 1 else "")
        return RawNotice(
            notice_id=nid,
            source_system="tetco_enbridge",
            source_url=url,
            subject=subject or "Notice",
            body_text=body,
            notice_types=[],
        )
    if "gasnom.com" in url and "notice_details" in url:
        html = sabine.fetch_sabine_detail(url)
        body = sabine.parse_notice_detail(html)
        qs = url.split("?")[-1]
        params = dict(x.split("=", 1) for x in qs.split("&") if "=" in x)
        nid = params.get("id", "unknown")
        typ = int(params.get("type", "1"))
        subject = "Sabine notice"
        soup = BeautifulSoup(html, "lxml")
        for tr in soup.find_all("tr"):
            tds = tr.find_all("td", class_="data")
            if len(tds) >= 2 and "subject" in tds[0].get_text(" ", strip=True).lower():
                subject = tds[1].get_text(" ", strip=True)
                break
        return RawNotice(
            notice_id=nid,
            source_system="sabine_gasnom",
            source_url=url,
            subject=subject,
            body_text=body,
            notice_types=[],
        )
    raise ValueError(f"Unsupported URL pattern: {url}")


def _field_scores(row: GroundRow, env: dict[str, Any]) -> dict[str, bool]:
    sig = env.get("signal")
    pred_signal = bool(sig)
    et_ok = True
    if row.expected_signal and row.expected_event_type:
        et_ok = bool(sig) and sig.get("event_type") == row.expected_event_type
    loc_ok = True
    if row.location_substring and sig:
        loc = ((sig.get("location_text") or "") + (sig.get("summary") or "")).lower()
        loc_ok = row.location_substring.lower() in loc
    vol_ok = True
    if row.volume_expectation == "absent" and sig:
        vol_ok = (sig.get("volume_mmbtu_per_day") is None) and not (sig.get("volume_raw_text"))
    sig_ok = pred_signal == row.expected_signal
    return {
        "signal_ok": sig_ok,
        "event_type_ok": et_ok,
        "location_ok": loc_ok,
        "volume_ok": vol_ok,
    }


def run_calibration(gt_path: Path, out_path: Path, db_path: Path | None) -> int:
    prev = os.environ.get("STRICT_DEGRADATION")
    os.environ["STRICT_DEGRADATION"] = "false"
    data = json.loads(gt_path.read_text(encoding="utf-8"))
    rows = [_parse_row(x) for x in data["samples"]]

    per: list[dict[str, Any]] = []
    totals = {k: 0 for k in ("signal_ok", "event_type_ok", "location_ok", "volume_ok")}
    for row in rows:
        notice = _fetch_notice(row.source_url)
        env = process_notice(notice, db_path=db_path, skip_cache=True)
        fs = _field_scores(row, env)
        for k in totals:
            totals[k] += int(fs[k])
        review = env.get("review_status")
        review_ok = True
        if row.expect_review is not None:
            review_ok = (review == "needs_review") == row.expect_review
        per.append(
            {
                "sample_id": row.sample_id,
                "scores": fs,
                "review_status": review,
                "review_expectation_ok": review_ok,
                "guardrail_codes": env.get("guardrail_codes"),
                "adversarial": row.adversarial,
            }
        )

    n = len(rows) or 1
    report = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "samples": len(rows),
        "accuracy": {k: totals[k] / n for k in totals},
        "per_sample": per,
    }
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    md = Path(str(out_path).replace(".json", "")).with_name("REPORT_AUTOGEN.md")
    lines = [
        "# Calibration summary",
        "",
        f"Samples: {len(rows)}",
        "",
        "| Metric | Accuracy |",
        "|--------|----------|",
    ]
    for k, v in report["accuracy"].items():
        lines.append(f"| {k} | {v:.2%} |")
    lines += ["", "## Per sample", ""]
    for p in per:
        lines.append(f"- **{p['sample_id']}**: {p['scores']} review={p['review_status']} codes={p['guardrail_codes']}")
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    if prev is None:
        os.environ.pop("STRICT_DEGRADATION", None)
    else:
        os.environ["STRICT_DEGRADATION"] = prev
    return 0
