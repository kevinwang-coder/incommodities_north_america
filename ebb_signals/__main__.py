from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from ebb_signals.ingest import sabine, tetco
from ebb_signals.pipeline import process_notice


def cmd_run(args: argparse.Namespace) -> int:
    db = Path(args.db) if args.db else None
    out_lines: list[str] = []

    if "tetco" in args.sources:
        for lt in args.tetco_types.split(","):
            lt = lt.strip()
            html = tetco.fetch_tetco_index(lt)
            notices = tetco.index_to_raw_notices(html, lt)[: args.max_per_source]
            for n in notices:
                detail = tetco.fetch_tetco_detail(n.source_url)
                n2 = tetco.hydrate_detail(n, detail)
                env = process_notice(n2, db_path=db, skip_cache=args.skip_cache)
                out_lines.append(json.dumps(env, ensure_ascii=False))

    if "sabine" in args.sources:
        for nt in args.sabine_types.split(","):
            typ = int(nt.strip())
            html = sabine.fetch_sabine_index(typ)
            notices = sabine.index_to_raw_notices(html, typ)[: args.max_per_source]
            for n in notices:
                detail = sabine.fetch_sabine_detail(n.source_url)
                n2 = sabine.hydrate_detail(n, detail)
                env = process_notice(n2, db_path=db, skip_cache=args.skip_cache)
                out_lines.append(json.dumps(env, ensure_ascii=False))

    text = "\n".join(out_lines)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


def cmd_calibrate(args: argparse.Namespace) -> int:
    from ebb_signals.calibration import run_calibration

    return run_calibration(
        Path(args.ground_truth),
        Path(args.out),
        db_path=Path(args.db) if args.db else None,
    )


def main() -> int:
    p = argparse.ArgumentParser(description="EBB trading signal pipeline")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="Fetch notices and emit JSONL")
    r.add_argument("--sources", default="tetco,sabine", help="Comma: tetco,sabine")
    r.add_argument("--tetco-types", default="GEC,RTE,CPR", help="LINK notice list types")
    r.add_argument("--sabine-types", default="1,2", help="GasNom notice.cfm type ids")
    r.add_argument("--max-per-source", type=int, default=8)
    r.add_argument("--db", default="", help="SQLite path for dedupe cache")
    r.add_argument("--out", default="", help="Output JSONL file")
    r.add_argument("--skip-cache", action="store_true")
    r.set_defaults(func=cmd_run)

    c = sub.add_parser("calibrate", help="Run labeled calibration set")
    c.add_argument("--ground-truth", required=True)
    c.add_argument("--out", required=True, help="Write metrics JSON")
    c.add_argument("--db", default="")
    c.set_defaults(func=cmd_calibrate)

    args = p.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
