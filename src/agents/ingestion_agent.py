"""Ingestion Agent.

Resolves the user's input into a structured ``incident_metadata`` dict that
the rest of the workflow can consume. Two input shapes are supported:

1. **OpenRCA case id** — a string like ``case:Bank/3`` selects row index 3 of
   ``Bank/query.csv`` and seeds metadata from ``record.csv``.
2. **Free-form text** — anything else is treated as an unstructured incident
   description; we extract a few hints with regex and fall back to defaults.

The agent is deliberately deterministic (no LLM call) so the demo flow runs
identically whether or not Anthropic / Bedrock credentials are present.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from src.datasources import get_datasource
from src.datasources.openrca import OpenRCADataSource

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_TIME_RE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}(?::\d{2})?)(?:Z|\+\d{2}:?\d{2})?\b"
)


def _parse_iso(value: str) -> datetime | None:
    if not value:
        return None
    s = value.strip()
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M",
    ):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def extract_metadata_from_text(text: str) -> dict[str, Any]:
    """Best-effort regex extraction of timestamps and component name."""
    metadata: dict[str, Any] = {}
    times: list[datetime] = []
    for date, hms in _TIME_RE.findall(text):
        suffix = hms if hms.count(":") == 2 else f"{hms}:00"
        ts = _parse_iso(f"{date} {suffix}")
        if ts:
            times.append(ts)
    if times:
        metadata["alarm_start_time"] = min(times).strftime("%Y-%m-%dT%H:%M:%SZ")
        metadata["alarm_end_time"] = max(times).strftime("%Y-%m-%dT%H:%M:%SZ")

    component_match = re.search(
        r"\b(?:component|service|cmdb_id)[:=]\s*([A-Za-z0-9_\-]+)", text
    )
    if component_match:
        metadata["component"] = component_match.group(1)
    return metadata


def _from_openrca_case(case: str) -> dict[str, Any]:
    """Resolve ``case:System/index`` against the configured dataset."""
    try:
        _, ref = case.split(":", 1)
        system, idx = ref.rsplit("/", 1)
        index = int(idx)
    except ValueError as exc:
        raise ValueError(
            f"Bad OpenRCA case id {case!r}; expected case:<System>/<row-index>"
        ) from exc

    ds = get_datasource()
    if not isinstance(ds, OpenRCADataSource):
        raise RuntimeError("DATASOURCE is not openrca; cannot resolve case ids.")

    if system != ds.system:
        os.environ["OPENRCA_SYSTEM"] = system
        from src.datasources.factory import reset_datasource

        reset_datasource()
        ds = get_datasource()

    queries = ds.load_queries()
    if not queries:
        raise RuntimeError(f"No query.csv rows found under {ds.system_root}")
    if index >= len(queries):
        raise IndexError(
            f"Case index {index} out of range for {system}; have {len(queries)} rows."
        )
    row = queries[index]
    summary = (
        row.get("instruction")
        or row.get("question")
        or row.get("task")
        or row.get("description")
        or ""
    )
    # Use the *symptom* component from query.csv, never the answer from
    # record.csv — leaking the ground truth into the planner prompt would
    # make any benchmark number meaningless. The `record` object stays out
    # of `incident_metadata`; only the offline evaluator gets to see it.
    symptom_component = row.get("component") or "unknown"
    start = _parse_iso(row.get("start_time", ""))
    if start is None:
        start = datetime.now(timezone.utc)
    end = _parse_iso(row.get("end_time", "")) or (start + timedelta(minutes=30))

    return {
        "system": system,
        "service": symptom_component,
        "component": symptom_component,
        "alarm_start_time": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "alarm_end_time": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": summary,
        "case_id": f"{system}/{index}",
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def ingest(input_text: str) -> tuple[str, dict[str, Any]]:
    """Resolve the user's input into ``(content, metadata)``."""
    if input_text.startswith("case:"):
        metadata = _from_openrca_case(input_text)
        return metadata.get("summary", input_text), metadata

    metadata = extract_metadata_from_text(input_text)
    metadata.setdefault("summary", input_text)
    metadata.setdefault("system", os.getenv("OPENRCA_SYSTEM", "Bank"))
    return input_text, metadata


# ---------------------------------------------------------------------------
# Graph node adapter
# ---------------------------------------------------------------------------


async def ingestion_agent_node(state: dict[str, Any]) -> dict[str, Any]:
    payload = state.get("ticket_url") or state.get("query") or ""
    if not payload:
        raise ValueError("State has no `ticket_url` or `query` to ingest.")
    content, metadata = ingest(payload)
    return {
        "ticket_info": {"input": payload, "content": content},
        "incident_metadata": metadata,
    }


__all__ = [
    "extract_metadata_from_text",
    "ingest",
    "ingestion_agent_node",
]
