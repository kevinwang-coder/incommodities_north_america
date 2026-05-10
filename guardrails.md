# Guardrails — Trust Policy for EBB Trading Signals

This document lists **guardrails** enforced **after** the LLM returns a candidate object (and, where noted, **before** calling the LLM). Each guardrail is designed to fail **closed** on trading actions: a false signal is worse than no signal.

---

## Guardrail A — Source-text anchoring (anti-hallucination on facts)

**Category.** Hallucination detection + field-level validation.

**Trigger condition.**

- The model returns any of: `volume_mmbtu_per_day`, `location_text`, `segment_text`, `event_start`, `event_end`, OR `supersedes_notice_id` as non-null **AND**
- `evidence_spans` is missing **OR** any claimed span fails verification against the **normalized notice body** (substring match after Unicode NFKC + whitespace collapse **OR** exact line match for table-derived fields).

**Action taken.**

- **Reject structured fields**: null out ungrounded volatile fields; if any required field for `signal_decision=="signal"` becomes ungrounded, set `signal_decision` to `"no_signal"` **or** set `review_status` to `"needs_review"` when disruption language is present but ungrounded (borderline path—see rationale).

**Rationale (why this, not alternatives).**

- **Alternative: “model confidence threshold only.”** Cheap, but confidence is miscalibrated across model versions and does not localize errors—unacceptable when a volume figure can move risk.
- **Alternative: full RAG over historical notices.** Higher recall on patterns, but adds infra and retrieval hallucinations; not justified before v1 ships.
- **Cost / latency.** O(n) substring checks over one notice body (n ≤ 12k) is negligible vs. LLM cost.
- **Failure mode prevented.** Invented volumes, invented locations, invented supersede links.
- **What it costs.** False negatives when the fact is true but phrased with unicode dashes/split lines that normalization does not bridge—mitigated by conservative normalization and review routing for “high impact keywords without anchors.”

---

## Guardrail B — JSON Schema + business invariants (schema validation gate)

**Category.** Schema validation + cross-field consistency.

**Trigger condition.**

- Parsed JSON fails JSON Schema validation **OR** any invariant fails:
  - `event_end` < `event_start` when both present
  - `signal_decision=="signal"` but `event_type` is in a blocked non-trading set (`tariff_filing`, `open_season`, `administrative`, `rate_case`) **unless** `human_override_hint` present (always false in automated v1)
  - `trading_relevance_score` outside [0,1]

**Action taken.**

- **Reject emission**: set `validity.is_valid=false`, `review_status="rejected"`, append `guardrail_codes` including `SCHEMA_OR_INVARIANT_FAILED`.
- Do **not** pass partial JSON downstream—emit a **suppressed** envelope with `suppression_reason`.

**Rationale.**

- **Alternative: auto-repair JSON with a second model call.** Increases cost and can “paper over” misunderstandings; violates auditability.
- **Alternative: permissive schema in v1.** Minimizes friction but externalizes ambiguity to traders—explicitly against the product goal.
- **Failure mode prevented.** Silent structural garbage and contradictory timelines reaching consumers.
- **Cost.** Zero marginal latency if validation is local; rare second attempts only when using a repair loop (explicitly **not** in v1).

---

## Guardrail C — Idempotency + supersession deduplication (stateful)

**Category.** Idempotency / deduplication.

**Trigger condition.**

- A stored record exists for `(source_system, notice_id)` with the same `content_fingerprint` **OR**
- The notice text contains explicit supersede language (“supersedes posting 12345”, “replaces notice …”) **and** the referenced prior notice already emitted for the same `pipeline_common_name`.

**Action taken.**

- **Skip LLM** on identical fingerprint: re-emit prior envelope with `metadata.processing_path="cached_duplicate"`.
- On supersession chain detected: mark new notice `signal_decision` as **no_signal** if it is purely administrative correction **else** emit with `relationship="supersedes"` when grounded (optional field); **never** emit two active signals for the same `incident_cluster_id` when clustering is enabled (v1: optional—implementation uses `dedupe_key` = normalized subject stem + overlapping window).

**Rationale.**

- **Alternative: time-window dedupe only.** Catches repeats but misses semantic supersede.
- **Alternative: always re-run LLM.** Burns budget and risks label drift on unchanged text.
- **Failure mode prevented.** Duplicate trading pushes for one physical event.
- **Cost.** Small SQLite writes; avoids redundant LLM.

---

## Guardrail D — Rate, cost, and circuit breaking (operational)

**Category.** Cost and rate controls + upstream failure behavior.

**Trigger condition.**

- Rolling 1-hour **LLM call count** > configured cap **OR** provider 429/5xx after **2** exponential backoff retries **OR** daily token budget exceeded.

**Action taken.**

- **Pause LLM**, emit `processing_path="degraded_rule_based"` outcomes: still classify obvious high-signal keywords from deterministic rules, but **force** `review_status="needs_review"` for any would-be `signal` **or** downgrade to `no_signal` if heuristics insufficient (config flag `STRICT_DEGRADATION=true` default).

**Rationale.**

- **Alternative: unbounded retry.** Risk of spend storm and ban.
- **Alternative: drop on error.** Traders never learn the system missed data—worse than a labeled degradation.
- **Failure mode prevented.** Runaway cost; false confidence during outages.

---

## Guardrail E — Human-in-the-loop routing for borderline relevance

**Category.** Confidence scoring + HITL.

**Trigger condition.**

- `trading_relevance_score` in **[0.35, 0.65]** (border band) **OR** `geo_relevance_tier` is `other_us` **and** `event_type` ∈ {`force_majeure`,`operational_flow_order`,`curtailment`} **OR** notice is **non-critical index** but model claims `signal`.

**Action taken.**

- Set `review_status="needs_review"`; **do not** mark consumer `emitted_signal` unless external reviewer sets `human_clear` (out of band in v1—represented as manual JSON edit in calibration harness only).

**Rationale.**

- **Alternative: hard cut at 0.5.** Maximizes automation but increases false positives on novel phrasing.
- **Alternative: always automate Sabine critical index.** Treats operator “critical” label as trading truth—**we reject that**: operators’ criticality ≠ trader relevance (weather advisories can be critical but non-price-moving).

**Failure mode prevented.** Automated trades on ambiguous operational language.

---

## Summary table

| ID | Trigger (short) | Action | Primary failure mode prevented |
|----|------------------|--------|----------------------------------|
| A | Ungrounded volatile fields | Null fields / no_signal / review | Hallucinated facts |
| B | Schema / invariant violation | Reject emission | Garbage JSON / impossible timelines |
| C | Same fingerprint / supersede | Skip LLM / chain handling | Duplicate signals |
| D | Rate/cost/provider outage | Degrade + review / strict suppress | Cost storm / silent outage |
| E | Borderline score / geo / index mismatch | needs_review | False positive relevance |

**Minimum challenge count.** Guardrails **A, B, C** are the three load-bearing choices; **D** and **E** extend production realism and map to requested categories (cost controls, HITL).
