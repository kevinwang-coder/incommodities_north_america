# EBB Trading Signal Pipeline — System Specification

## 1. Purpose and scope

**Purpose.** Ingest unstructured (HTML) pipeline electronic bulletin board (EBB) notices from multiple operators, normalize them into a canonical **raw notice** record, extract structured fields relevant to physical gas disruptions, score **trading relevance**, and emit **validated trading signals** (or explicit non-signals / review outcomes) for downstream consumers.

**In scope.**

- Scheduled pull of notice index pages plus **detail** pages for new or updated items.
- Deterministic HTML parsing per source (no vision models on raw layout).
- LLM-based structured extraction **constrained by JSON Schema** (see `schema.md`), with mandatory **source-text anchoring** for volatile fields.
- Guardrails that reject, downgrade, or route to human review when trust cannot be established.
- Idempotent processing keyed by operator notice identity and **content version** (posting or effective timestamp).

**Explicitly out of scope (v1).**

- Sub-minute “tick” latency; no WebSocket mirroring of EBBs.
- Automated trading execution, position sizing, orOMS integration.
- Proprietary shipper-specific interpretation (only public notice text).
- Full OCR of scanned PDF attachments (v1 treats PDFs as “attachment present — manual review” if linked).

---

## 2. Opinionated architecture choices (and why)

| Choice | Alternatives considered | Rationale |
|--------|-------------------------|-----------|
| **Pull-based HTTP ingestion** with per-site adapters | Push email/RSS alerts; browser farm only | EBBs are operator-controlled; RSS is inconsistent. A thin HTTP layer is cheap and testable. Sites that are SPA-only (e.g. some Angular infoposts) are documented as requiring a **browser capture adapter** later—not guessed here. |
| **LLM only after HTML → clean text** | Send raw HTML to the model | Raw HTML balloons tokens, invites layout hallucinations, and hides per-field grounding. Stripping boilerplate first is higher precision per dollar. |
| **Structured outputs vs. tool calling** | Freeform JSON in prose | JSON Schema + parser validation gives a hard contract and fails closed when parsing fails. |
| **Single “extraction + classify” call** | Multi-agent debate | Latency and cost multiply; marginal accuracy gain for this domain does not justify operational complexity in v1. |
| **Post-LLM deterministic guardrails** | Prompt-only “be careful” | Prompts drift; deterministic checks are versionable, testable, and auditable. |

---

## 3. High-level architecture and data flow

```text
[EBB Source A] ──► Adapter A ──► RawNotice ──┐
[EBB Source B] ──► Adapter B ──► RawNotice ──┼──► Dedup / Version ──► Textify ──► LLM Extract
                                             │                              │
                                             └── State store ◄─────────────┘
                                                    │
                                                    ▼
                                            Guardrail engine
                                                    │
                         ┌──────────────────────────┼──────────────────────────┐
                         ▼                          ▼                          ▼
                 `emitted_signal`            `suppressed`               `human_review`
                 (JSON Schema)               (reason codes)              (queue payload)
```

**State store (v1).** SQLite file (`./data/pipeline.db`) holding: last seen `(source, notice_id)`, content hash, extraction outputs, guardrail decisions. **Production extension:** Postgres + object storage for raw HTML archives.

---

## 4. Pipeline stages

| Stage | Responsibility | Primary outputs |
|-------|----------------|-----------------|
| **S1 — Ingest** | Fetch index + detail URLs; handle transport errors; store raw HTML/text with fetch timestamp. | `RawNotice` + `source_url` + `http_status` |
| **S2 — Normalize** | Map operator-specific tables into canonical fields: id, subject, notice types, effective/end times, body text. | `NormalizedNotice` |
| **S3 — Dedup / version** | Compute `content_fingerprint` (SHA-256 of canonical text + key timestamps). Skip LLM if unchanged. | `process` / `skip_duplicate` |
| **S4 — Textify** | Strip boilerplate, cap body length (e.g. 12k chars) with sentinel if truncated. | `model_input_text` |
| **S5 — Extract (LLM)** | Produce `TradingSignalCandidate` + `evidence_spans` + `model_confidence`. | JSON matching `schema.md` |
| **S6 — Guardrails** | Enforce trust policy; may override candidate to suppressed or review. | Final envelope (see schema `review_status`, `validity`) |
| **S7 — Emit** | Write JSONL to stdout or `./out/signals.jsonl`; optional webhook (off by default). | Consumer-ready records |

---

## 5. Decision points (criteria)

1. **Re-fetch detail?**  
   - Yes if index row is new OR `(posted_at, effective_at)` changed vs. last stored version OR periodic **max age** refresh (e.g. 24h) for active incidents.

2. **Run LLM?**  
   - Yes if text changed.  
   - No if fingerprint match and prior extraction succeeded—emit prior final envelope (idempotency).

3. **Emit as `emitted_signal`?**  
   - `review_status == "cleared"` AND `validity.is_valid == true` AND `signal_decision == "signal"` AND no blocking guardrail.

4. **Suppress (no downstream signal)?**  
   - Deterministic non-trading categories (e.g. pure tariff filing, open season award) **or** guardrail failure (schema, grounding, geo policy) **or** model low self-confidence with failed grounding.

5. **Human review?**  
   - Borderline relevance score, grounding failure with plausible disruption language, contradictory dates, or attachment-only substance.

---

## 6. Assumptions and constraints

| Dimension | Assumption / constraint |
|-----------|-------------------------|
| **Latency target** | P95 **< 3 minutes** from notice posting to emitted JSON for v1 batch mode (5–15 min poll interval is acceptable). |
| **Throughput** | **≤ 500 new/changed notices/day** across all configured sources; burst **≤ 50/hour**. |
| **Cost ceiling (LLM)** | Default **≤ USD $0.03 per new/changed notice** (gpt-4.1-mini-class pricing) — achieved by: HTML stripped pre-model, dedup skip, 12k char cap, single call. |
| **Availability** | If LLM provider errors after retries, emit **`degraded_rule_based`** outcome (see `guardrails.md`) rather than silent omission. |
| **Geography** | Louisiana / Henry Hub adjacency is **scored**, not hard-filtered in v1—hard filtering caused false negatives in pilot reasoning; instead we **suppress only** when geography is clearly non-US or clearly irrelevant **and** relevance is already low (guardrail text). |

---

## 7. Operations

**Monitoring.**  
- Structured logs: `notice_id`, `source`, `stage`, `latency_ms`, `guardrail_codes`, `token_usage`.  
- Counters: ingest errors, LLM failures, review queue depth, suppressed reasons histogram.

**Prompt versioning.**  
- Prompts live in `ebb_signals/prompts/extract_v{semver}.txt` (git-tracked).  
- Every extraction record stores `prompt_id` + `model` + `schema_version` in metadata.

**Model upgrade path.**  
- Shadow mode (optional flag): run new model on sampled notices, compare JSON diff + guardrail outcomes before flipping `MODEL_NAME` default.

**Continuous quality without reading every notice.**  
- **Stratified sampling** daily (e.g. 20 notices): all `human_review`, random `emitted_signal`, random `suppressed`.  
- Automated checks: JSON Schema pass rate, grounding pass rate, % signals with Louisiana tier, duplicate rate.  
- Weekly **human adjudication** on sample only; metrics feed a dashboard (spec only for v1).

---

## 8. Source configuration (challenge minimum: two)

Implemented adapters (see `README.md`):

1. **Texas Eastern (TETCO)** — Enbridge LINK `noticesList.asp` + `NoticeListDetail.asp` (`type=GEC` primary; `CPR`, `RTE` for negative/control traffic).
2. **Sabine Pipeline** — GasNom `notices.cfm` + `notice_details_new.cfm`.

**SPA-only sources (e.g. some BWP GasQuest pages).** Documented gap: require **Playwright capture** or operator API—out of v1 implementation to avoid a false “working” scraper.

---

## 9. Threat model (brief)

- **Upstream HTML tampering** — out of scope; TLS only.
- **Model hallucination** — mitigated by grounding + schema + suppress/review (see `guardrails.md`).
- **Duplicate / supersede confusion** — mitigated by idempotency + `supersedes_notice_id` when explicitly present in text (optional extraction).

This spec is the contract the implementation in this repository follows.
