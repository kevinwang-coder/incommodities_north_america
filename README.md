# InCommodities — EBB Trading Signal POC

Specification-driven pipeline that ingests **Texas Eastern (Enbridge LINK)** and **Sabine (GasNom)** notices, extracts structured disruption fields, applies **guardrails**, and emits JSON validated against `schema.md`.

## Repository map

| Path                            | Role                                                |
| ------------------------------- | --------------------------------------------------- |
| `spec.md`                       | Architecture, stages, decisions, ops                |
| `guardrails.md`                 | Trust policy (anchoring, schema, dedupe, cost/HITL) |
| `schema.md`                     | Consumer JSON contract + forward-compat notes       |
| `eval.md`                       | Evaluation methodology + calibration summary        |
| `ebb_signals/`                  | Python implementation                               |
| `calibration/ground_truth.json` | Hand labels for ≥15 notices                         |
| `calibration/report.json`       | Latest metrics output                               |
| `calibration/REPORT.md`         | Narrative failure analysis                          |

## Quickstart

```bash
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

### Run the pipeline (live fetch)

Writes JSONL to stdout (or `--out`):

```bash
$env:STRICT_DEGRADATION="false"   # allow heuristic path to clear when review not required
python -m ebb_signals run --sources tetco,sabine --tetco-types GEC,RTE,CPR --sabine-types 1,2 --max-per-source 6 --out out\signals.jsonl
```

Optional SQLite dedupe cache:

```bash
python -m ebb_signals run --db data\pipeline.db --out out\signals.jsonl
```

### LLM mode

With `OPENAI_API_KEY` set, extraction uses OpenAI JSON mode (`extract_v1.0.0` prompt). Guardrails remain deterministic post-processing.

**Where to put the key (pick one):**

1. **Environment variable (good default)** — no file in the repo:
   - **PowerShell (session):** `$env:OPENAI_API_KEY="sk-..."`
   - **Windows:** Settings → System → For developers → Environment variables → User `OPENAI_API_KEY`

2. **`.env` in the project root (optional)** — copy `.env.example` to `.env`, add your key. The package loads `.env` on import via `python-dotenv`. **`.env` is gitignored**; never commit it or paste keys into tracked files.

```bash
$env:OPENAI_API_KEY="..."
$env:OPENAI_MODEL="gpt-4.1-mini"
$env:STRICT_DEGRADATION="false"
python -m ebb_signals run --max-per-source 3
```

`STRICT_DEGRADATION=true` (default) forces **`needs_review`** and clears consumer signals when the model path is unavailable — this is intentional fail-closed behavior from `guardrails.md`.

### Calibration

```bash
$env:STRICT_DEGRADATION="false"
python -m ebb_signals calibrate --ground-truth calibration/ground_truth.json --out calibration/report.json
```

## Design note

The heuristic path exists to keep CI/calibration reproducible without secrets. **Production intent** is `llm_primary` + the same guardrail envelope.
