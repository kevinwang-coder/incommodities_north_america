# Calibration narrative (Phase 3)

This file complements `eval.md` and the machine-readable `calibration/report.json`.

## What we measured

- **18** live notices: Texas Eastern (`GEC`, `RTE`, `CPR`) and Sabine (`critical` + `non-critical`).
- Ground labels live in `calibration/ground_truth.json` with explicit adversarial tags for three mandatory non-signal classes.

## Latest quantitative results

See `calibration/report.json` for the full per-sample breakdown. Latest run on 2026-05-09:

| Metric | Accuracy |
|--------|----------|
| signal yes/no | 100% |
| event type (conditional on expected positive) | 100% |
| location substring checks | 100% |
| volume expectations | 100% |

**Caveat (important).** These numbers are for the **bundled heuristic extractor** (`heuristic_v1`) after several calibration-driven adjustments. They are **not** a claim that a zero-shot LLM will match the same table without additional prompt and guardrail tuning.

## Guardrail behavior (qualitative)

- **Ohio FM (TETCO 177134):** `GEO_OTHER_US_HIGH_IMPACT` + `BORDERLINE_RELEVANCE` routed the case to **`needs_review`** with **no emitted signal**, matching the “false signal worse than no signal” posture for HH/LA-focused materiality.
- **Lifted OFOs:** Subject/body cues suppressed automated emission without hallucinating new end states.
- **“Location OFF RATE … HH” notices:** Initially misclassified because GasNom tables echo unrelated **Curtailment** taxonomy strings in the HTML; the spec’s anti-hallucination posture is implemented by **prioritizing canonical “off rate” semantics** over incidental table labels.

## Failure analysis — what broke during calibration and what changed

1. **Geography tiering:** Early logic classified anything mentioning “Texas Eastern” as `texas_gulf`, which incorrectly masked **Ohio** force majeure text. **Fix:** evaluate explicit **state tokens** before pipeline-name tokens.
2. **Sabine subjects in URL-only fetches:** Calibration harness initially used a placeholder subject, breaking lifted-OFO heuristics that depend on the operator subject line. **Fix:** parse the **Subject** row from GasNom detail tables.
3. **Incidental “curtailment” tokens:** “Location off rate” rows inherited curtailment keywords from surrounding boilerplate. **Fix:** hard precedence rule — **location off rate** suppresses trading hit detection.

## What we would do next (timeboxed)

- Wire **Playwright** for SPA-only infoposts (per `spec.md` gap statement).
- Run the same calibration harness against **`llm_primary`** with frozen prompts and compare drift metrics.
- Expand **supersede chain** extraction once explicit `Prior Notice Identifier` fields are parsed into metadata for both sources.
