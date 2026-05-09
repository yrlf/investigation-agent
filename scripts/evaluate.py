"""Run the agent over a slice of an OpenRCA system and emit a prediction file.

Usage::

    # against the bundled sample (no API key needed if LLM_PROVIDER=mock)
    python scripts/evaluate.py --system Bank --max-cases 2

    # against the full OpenRCA dataset
    OPENRCA_DATA_ROOT=/path/to/openrca python scripts/evaluate.py --system Bank

The output file is a CSV that follows the OpenRCA submission format: one row
per case, with a JSON ``prediction`` column that names the root-cause
component, the inferred datetime, and a short reason.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.datasources import get_datasource  # noqa: E402
from src.datasources.factory import reset_datasource  # noqa: E402
from src.datasources.openrca import OpenRCADataSource  # noqa: E402
from src.main import run_investigation  # noqa: E402

_COMPONENT_RE = re.compile(r"\b([a-z0-9][a-z0-9_-]+(?:-service|-svc|-db|-api|-job))\b", re.IGNORECASE)


def _extract_component(text: str, fallback: str) -> str:
    if not text:
        return fallback
    suspects: list[str] = []
    for line in text.splitlines():
        for m in _COMPONENT_RE.findall(line):
            suspects.append(m)
    if suspects:
        # Most-frequent wins.
        return max(set(suspects), key=suspects.count)
    return fallback


def _build_prediction(result: dict[str, Any]) -> dict[str, Any]:
    metadata = result.get("incident_metadata") or {}
    final_report = result.get("final_report") or ""
    last = result.get("last_result") or {}
    suspects = last.get("suspect_components") or []

    component = (
        suspects[0]
        if suspects
        else _extract_component(final_report, metadata.get("component", "unknown"))
    )
    return {
        "1": {
            "root cause occurrence datetime": metadata.get(
                "alarm_start_time", ""
            ).replace("T", " ").rstrip("Z"),
            "root cause component": component,
            "root cause reason": (final_report or last.get("findings", ""))[:500],
        }
    }


def _set_system(system: str, data_root: str | None) -> None:
    if data_root:
        os.environ["OPENRCA_DATA_ROOT"] = data_root
    os.environ["OPENRCA_SYSTEM"] = system
    os.environ.setdefault("DATASOURCE", "openrca")
    reset_datasource()


def _load_cases(system: str, max_cases: int | None) -> list[dict[str, Any]]:
    ds = get_datasource()
    if not isinstance(ds, OpenRCADataSource):
        raise RuntimeError("DATASOURCE is not openrca; nothing to evaluate.")
    cases = ds.load_queries()
    if max_cases:
        cases = cases[:max_cases]
    return cases


async def _run_one(system: str, idx: int, hitl: bool) -> dict[str, Any]:
    case_id = f"case:{system}/{idx}"
    started = time.time()
    try:
        result = await run_investigation(case_id, hitl_enabled=hitl)
        prediction = _build_prediction(result)
        return {
            "index": idx,
            "case_id": case_id,
            "elapsed_s": round(time.time() - started, 2),
            "prediction": json.dumps(prediction),
            "metadata": json.dumps(result.get("incident_metadata") or {}),
            "final_report": (result.get("final_report") or "")[:1000],
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "index": idx,
            "case_id": case_id,
            "elapsed_s": round(time.time() - started, 2),
            "prediction": json.dumps({"1": {"root cause component": "", "root cause reason": f"ERROR: {exc}"}}),
            "metadata": "{}",
            "final_report": f"ERROR: {exc}",
        }


def _score(predictions: list[dict[str, Any]], records: list[dict[str, Any]]) -> dict[str, Any]:
    correct = 0
    for pred in predictions:
        record = records[pred["index"]] if pred["index"] < len(records) else {}
        gt_component = (record.get("root cause component") or "").lower()
        decoded = json.loads(pred["prediction"])
        guessed = (decoded.get("1", {}).get("root cause component") or "").lower()
        if gt_component and gt_component in guessed:
            correct += 1
    return {
        "total": len(predictions),
        "component_accuracy": round(correct / len(predictions), 3) if predictions else 0.0,
    }


async def main_async(args: argparse.Namespace) -> int:
    _set_system(args.system, args.data_root)
    cases = _load_cases(args.system, args.max_cases)
    if not cases:
        print(f"No cases found under system {args.system!r}.", file=sys.stderr)
        return 1

    print(f"Running {len(cases)} case(s) on system {args.system}...")
    predictions: list[dict[str, Any]] = []
    for idx, _ in enumerate(cases):
        print(f"  - case {idx}: starting")
        result = await _run_one(args.system, idx, hitl=False)
        predictions.append(result)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["index", "case_id", "elapsed_s", "prediction", "metadata", "final_report"],
        )
        writer.writeheader()
        writer.writerows(predictions)
    print(f"Wrote predictions to {out_path}")

    ds = get_datasource()
    if isinstance(ds, OpenRCADataSource):
        records = ds.load_records()
        score = _score(predictions, records)
        print(f"Component accuracy: {score['component_accuracy']:.1%} ({score['total']} cases)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system", default=os.getenv("OPENRCA_SYSTEM", "Bank"))
    parser.add_argument(
        "--data-root",
        default=os.getenv("OPENRCA_DATA_ROOT"),
        help="Root containing {system}/query.csv. Defaults to data/openrca_sample.",
    )
    parser.add_argument("--max-cases", type=int, default=None)
    parser.add_argument("--output", default="evaluation_reports/predictions.csv")
    args = parser.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    sys.exit(main())
