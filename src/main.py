"""CLI entry point.

Usage::

    python -m src.main --query "case:Bank/0"
    python -m src.main --query "Latency spike on order-service at 2024-03-15 10:00" --hitl
"""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from src.state import create_initial_state
from src.utils.colors import Colors
from src.workflow import create_workflow


async def run_investigation(query: str, hitl_enabled: bool = False) -> dict[str, Any]:
    print(f"Starting investigation: {query}")
    if hitl_enabled:
        print(f"{Colors.INFO}HITL mode ENABLED{Colors.RESET}")
    print("=" * 80)

    state = create_initial_state(query, hitl_enabled=hitl_enabled)
    app = create_workflow()
    final_state = await app.ainvoke(state)

    print("=" * 80)
    print(f"Final stage: {final_state.get('stage')}")
    print(f"Iterations: {final_state.get('iteration')}")
    rejections = final_state.get("rejection_history", [])
    if rejections:
        print(f"{Colors.WARNING}Rejections: {len(rejections)}{Colors.RESET}")
    return final_state


def _save_report(result: dict[str, Any], output_dir: str) -> None:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    metadata = result.get("incident_metadata") or {}
    case_id = metadata.get("case_id") or "ad-hoc"
    safe = case_id.replace("/", "_")
    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    json_path = out / f"{safe}_{ts}.json"
    md_path = out / f"{safe}_{ts}.md"

    json_path.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    md_lines = [f"# Investigation Report — {case_id}", "", "## Metadata"]
    for k, v in metadata.items():
        md_lines.append(f"- **{k}**: {v}")
    md_lines.append("\n## Final report\n")
    md_lines.append(result.get("final_report") or "_(no final report generated)_")
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    print(f"{Colors.SUCCESS}Saved: {json_path} | {md_path}{Colors.RESET}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run an investigation")
    parser.add_argument(
        "--query",
        required=True,
        help="Free-form description or OpenRCA case id (e.g. case:Bank/0)",
    )
    parser.add_argument(
        "--hitl",
        action="store_true",
        help="Enable human-in-the-loop approval at each step",
    )
    parser.add_argument(
        "--output-dir",
        default="investigation_reports",
        help="Where to drop JSON / Markdown reports",
    )
    args = parser.parse_args()

    result = asyncio.run(run_investigation(args.query, hitl_enabled=args.hitl))

    print()
    print(f"{Colors.FINAL_REPORT}{'FINAL REPORT':^80}{Colors.RESET}")
    print(result.get("final_report") or "(none)")
    _save_report(result, args.output_dir)


if __name__ == "__main__":
    main()
