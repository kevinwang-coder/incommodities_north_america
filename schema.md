# Output Contract — `TradingSignalEnvelope` (JSON)

Downstream systems consume **one JSON object per processing outcome**, always including metadata and validity flags—even when no trading signal is emitted.

## Design principles

1. **Required metadata always present** so consumers can branch without null-pointer logic.
2. **Optional extraction fields** when `signal_decision=="no_signal"`—but keys remain present as `null` for stable parsing.
3. **Forward compatibility**
   - Unknown top-level keys **must be ignored** by consumers (JSON tolerance).
   - New enum values may appear in `event_type`, `geo_relevance_tier`, `guardrail_codes`; consumers should treat unknown values as **unknown** and log, not crash.
   - Versioning: `metadata.schema_version` semver; breaking changes bump MAJOR.

---

## JSON Schema (draft 2020-12)

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://incommodities.example/schemas/trading-signal-envelope/1-0-0",
  "title": "TradingSignalEnvelope",
  "type": "object",
  "additionalProperties": true,
  "required": [
    "metadata",
    "validity",
    "review_status",
    "signal_decision",
    "guardrail_codes"
  ],
  "properties": {
    "metadata": {
      "type": "object",
      "additionalProperties": true,
      "required": [
        "schema_version",
        "notice_id",
        "source_system",
        "source_url",
        "extraction_timestamp",
        "model",
        "prompt_id",
        "processing_path",
        "content_fingerprint"
      ],
      "properties": {
        "schema_version": { "type": "string", "pattern": "^1\\.(0|[1-9]\\d*)\\.(0|[1-9]\\d*)$" },
        "notice_id": { "type": "string", "minLength": 1 },
        "source_system": {
          "type": "string",
          "enum": ["tetco_enbridge", "sabine_gasnom", "other"]
        },
        "source_url": { "type": "string", "format": "uri" },
        "extraction_timestamp": { "type": "string", "format": "date-time" },
        "model": { "type": "string" },
        "prompt_id": { "type": "string" },
        "processing_path": {
          "type": "string",
          "enum": [
            "llm_primary",
            "cached_duplicate",
            "degraded_rule_based",
            "rejected_before_emit"
          ]
        },
        "content_fingerprint": { "type": "string", "pattern": "^[a-f0-9]{64}$" },
        "posted_at": { "type": ["string", "null"], "format": "date-time" },
        "effective_at": { "type": ["string", "null"], "format": "date-time" },
        "ends_at": { "type": ["string", "null"], "format": "date-time" }
      }
    },
    "validity": {
      "type": "object",
      "required": ["is_valid", "errors"],
      "properties": {
        "is_valid": { "type": "boolean" },
        "errors": {
          "type": "array",
          "items": { "type": "string" }
        }
      }
    },
    "review_status": {
      "type": "string",
      "enum": ["cleared", "needs_review", "rejected"]
    },
    "signal_decision": {
      "type": "string",
      "enum": ["signal", "no_signal"]
    },
    "guardrail_codes": {
      "type": "array",
      "items": { "type": "string" }
    },
    "suppression_reason": { "type": ["string", "null"] },
    "signal": {
      "type": ["object", "null"],
      "additionalProperties": false,
      "required": [
        "pipeline_common_name",
        "event_type",
        "trading_relevance_score",
        "geo_relevance_tier",
        "summary",
        "evidence_spans"
      ],
      "properties": {
        "pipeline_common_name": { "type": "string" },
        "segment_text": { "type": ["string", "null"] },
        "location_text": { "type": ["string", "null"] },
        "event_type": {
          "type": "string",
          "enum": [
            "force_majeure",
            "operational_flow_order",
            "curtailment",
            "planned_outage",
            "capacity_restriction",
            "weather_advisory",
            "tariff_filing",
            "open_season",
            "administrative",
            "other"
          ]
        },
        "event_start": { "type": ["string", "null"], "format": "date-time" },
        "event_end": { "type": ["string", "null"], "format": "date-time" },
        "duration_text": { "type": ["string", "null"] },
        "volume_mmbtu_per_day": { "type": ["number", "null"], "minimum": 0 },
        "volume_raw_text": { "type": ["string", "null"] },
        "geo_relevance_tier": {
          "type": "string",
          "enum": ["la_gulf_hh_lng", "texas_gulf", "other_us", "non_us", "unknown"]
        },
        "trading_relevance_score": { "type": "number", "minimum": 0, "maximum": 1 },
        "summary": { "type": "string", "maxLength": 512 },
        "supersedes_notice_id": { "type": ["string", "null"] },
        "evidence_spans": {
          "type": "array",
          "items": {
            "type": "object",
            "required": ["field", "quote"],
            "properties": {
              "field": { "type": "string" },
              "quote": { "type": "string", "maxLength": 400 }
            }
          }
        }
      }
    }
  }
}
```

---

## Required vs optional (reasoning)

| Field group | Required always? | Reasoning |
|-------------|------------------|-----------|
| `metadata.*` (listed) | **Yes** | Traceability for compliance and model upgrades; consumers must join alerts to source URLs. |
| `validity`, `review_status`, `signal_decision`, `guardrail_codes` | **Yes** | Uniform control-plane surface even for rejects. |
| `signal` object | **No** (nullable) | Absent when `signal_decision=="no_signal"` after guardrails. |
| `volume_*`, dates, `segment_text` | **Optional even for signals** | Real notices often omit quantified volumes—forcing numbers invites hallucinations; `volume_raw_text` preferred when numeric not explicit. |

---

## Metadata semantics

| Field | Meaning |
|-------|---------|
| `model` | Model identifier string (e.g. `gpt-4.1-mini`) or `heuristic_v1` in degraded mode. |
| `prompt_id` | Prompt file version git hash or semver. |
| `processing_path` | Explains whether LLM ran, cache hit, or degraded. |
| `content_fingerprint` | SHA-256 of normalized canonical text used for dedupe. |

---

## Consumer guidance (forward compatibility)

- Treat `signal.event_type == "other"` as **manual review suggested** if `trading_relevance_score` is high.
- Never key only on `summary`—always display `metadata.source_url`.
- If `review_status != "cleared"`, UI should default to **non-actionable** styling.

The canonical machine-readable schema file shipped with code is `ebb_signals/schemas/trading_signal_envelope.json` (kept in sync with this document).
