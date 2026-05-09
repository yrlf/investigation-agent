"""Executor Agent.

A ReAct-style worker that executes a single investigation step proposed by the
root-cause planner. It calls a small set of telemetry tools backed by a
``DataSource`` and returns a structured ``ExecutionSummary``.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from langchain.agents import AgentState, create_agent
from langchain.agents.middleware import (
    HumanInTheLoopMiddleware,
    SummarizationMiddleware,
    before_model,
    wrap_tool_call,
)
from langchain.tools import tool
from langchain_core.messages import ToolMessage
from pydantic import BaseModel, Field

from src.datasources import LogEntry, MetricPoint, TraceEntry, get_datasource
from src.llm import create_llm

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

VALID_TASKS = ("query_service_logs", "query_app_logs", "query_metrics", "query_traces", "conclusion")


class Action(BaseModel):
    """Step description forwarded by the root-cause planner."""

    task_name: str = Field(description=f"One of: {', '.join(VALID_TASKS)}")
    parameters: dict[str, Any] = Field(default_factory=dict)
    investigation_focus: str = Field(default="")


class ExecutionSummary(BaseModel):
    queries_executed: list[str] = Field(default_factory=list)
    findings: str = Field(default="")
    suspect_components: list[str] = Field(default_factory=list)


class ExecutorState(AgentState):
    incident_metadata: dict[str, Any] | None = None
    action: Action | None = None


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

PROMPTS_DIR = Path(__file__).parent.parent / "prompts"


def _load_prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text()


def _system_prompt() -> str:
    return _load_prompt("executor_system")


def _context_template() -> str:
    return _load_prompt("executor_context")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_time(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    s = str(value).strip()
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
    ):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        return datetime.fromtimestamp(float(s), tz=timezone.utc)
    except (TypeError, ValueError) as exc:  # pragma: no cover
        raise ValueError(f"Unrecognised timestamp: {value!r}") from exc


def _format_logs(entries: list[LogEntry]) -> str:
    if not entries:
        return "(no log entries matched)"
    lines = [f"{len(entries)} log entries"]
    for e in entries[:50]:
        lines.append(
            f"{e.timestamp.isoformat()} [{e.level}] {e.component}: {e.message[:200]}"
        )
    if len(entries) > 50:
        lines.append(f"... {len(entries) - 50} more truncated")
    return "\n".join(lines)


def _format_metrics(points: list[MetricPoint]) -> str:
    if not points:
        return "(no metric points matched)"
    by_kpi: dict[str, list[MetricPoint]] = {}
    for p in points:
        by_kpi.setdefault(f"{p.component}/{p.kpi}", []).append(p)
    lines = [f"{len(points)} metric points across {len(by_kpi)} series"]
    for series, pts in list(by_kpi.items())[:25]:
        values = [p.value for p in pts]
        lines.append(
            f"- {series}: count={len(values)}, "
            f"min={min(values):.3f}, max={max(values):.3f}, "
            f"avg={sum(values) / len(values):.3f}"
        )
    return "\n".join(lines)


def _format_traces(entries: list[TraceEntry]) -> str:
    if not entries:
        return "(no traces matched)"
    lines = [f"{len(entries)} trace spans"]
    for e in entries[:25]:
        lines.append(
            f"{e.timestamp.isoformat()} {e.component} {e.operation} "
            f"dur={e.duration_ms:.1f}ms status={e.status}"
        )
    if len(entries) > 25:
        lines.append(f"... {len(entries) - 25} more truncated")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@tool
def list_components() -> str:
    """List components (services / containers / hosts) the data source knows about."""
    ds = get_datasource()
    components = ds.list_components()
    if not components:
        return "(data source returned no components — check OPENRCA_DATA_ROOT)"
    return "\n".join(components[:200])


@tool
def query_logs(
    start_time: str,
    end_time: str,
    component: str | None = None,
    pattern: str | None = None,
    limit: int = 50,
) -> str:
    """Query logs for a component within [start_time, end_time].

    Args:
        start_time: ISO-8601 string, e.g. ``2024-03-15T10:00:00Z``.
        end_time: ISO-8601 string.
        component: Optional substring to filter by ``cmdb_id`` / service name.
        pattern: Optional case-insensitive substring to filter messages.
        limit: Max number of log lines to return (default 50).
    """
    ds = get_datasource()
    entries = ds.query_logs(
        start=_parse_time(start_time),
        end=_parse_time(end_time),
        component=component,
        pattern=pattern,
        limit=int(limit),
    )
    return _format_logs(entries)


@tool
def query_metrics(
    start_time: str,
    end_time: str,
    component: str | None = None,
    kpi: str | None = None,
    limit: int = 200,
) -> str:
    """Query metric time-series in [start_time, end_time], summarised per series.

    Args:
        start_time: ISO-8601 string.
        end_time: ISO-8601 string.
        component: Optional component substring filter.
        kpi: Optional kpi name substring filter (e.g. ``cpu``).
        limit: Max number of raw points to scan (default 200).
    """
    ds = get_datasource()
    points = ds.query_metrics(
        start=_parse_time(start_time),
        end=_parse_time(end_time),
        component=component,
        kpi=kpi,
        limit=int(limit),
    )
    return _format_metrics(points)


@tool
def query_traces(
    start_time: str,
    end_time: str,
    component: str | None = None,
    min_duration_ms: float | None = None,
    limit: int = 50,
) -> str:
    """Query distributed traces (spans) in [start_time, end_time].

    Args:
        start_time: ISO-8601 string.
        end_time: ISO-8601 string.
        component: Optional component substring filter.
        min_duration_ms: Optional latency threshold to return slow spans only.
        limit: Max spans to return (default 50).
    """
    ds = get_datasource()
    entries = ds.query_traces(
        start=_parse_time(start_time),
        end=_parse_time(end_time),
        component=component,
        min_duration_ms=min_duration_ms,
        limit=int(limit),
    )
    return _format_traces(entries)


# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------


def build_context_message(state: dict[str, Any]) -> dict[str, Any]:
    metadata = state.get("incident_metadata") or {}
    action = state.get("action") or {}
    if isinstance(action, Action):
        action = action.model_dump()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    context = _context_template().format(
        current_time=now,
        timezone=os.getenv("TZ", "UTC"),
        service=metadata.get("service", "UNKNOWN"),
        component=metadata.get("component", metadata.get("service", "UNKNOWN")),
        system=metadata.get("system", os.getenv("OPENRCA_SYSTEM", "UNKNOWN")),
        start_time=metadata.get("alarm_start_time", "UNKNOWN"),
        end_time=metadata.get("alarm_end_time", "UNKNOWN"),
        task_name=action.get("task_name", "UNKNOWN"),
        investigation_focus=action.get("investigation_focus", "General investigation"),
    )
    return {"messages": [{"role": "user", "content": f"[CONTEXT]\n{context}"}]}


@before_model
def inject_context(state, runtime):  # noqa: ANN001
    if len(state.get("messages", [])) <= 1:
        return build_context_message(state)
    return {}


@wrap_tool_call
async def handle_tool_errors(request, handler):  # noqa: ANN001
    try:
        return await handler(request)
    except Exception as e:  # noqa: BLE001
        return ToolMessage(
            content=f"[Tool Error] {e}. Try a different approach.",
            tool_call_id=request.tool_call["id"],
        )


# ---------------------------------------------------------------------------
# Agent factory
# ---------------------------------------------------------------------------


def create_executor_agent(model=None, hitl_enabled: bool = False, checkpointer=None):
    """Create the executor agent."""
    import contextlib

    if model is None:
        model = create_llm()
    if hitl_enabled:
        # Some providers / the mock model don't support `bind(parallel_tool_calls=...)`.
        with contextlib.suppress(Exception):
            model = model.bind(parallel_tool_calls=False)

    middleware: list[Any] = [inject_context, handle_tool_errors]
    # SummarizationMiddleware needs a real LLM; skip it for the mock provider.
    with contextlib.suppress(Exception):
        middleware.append(
            SummarizationMiddleware(
                model=model,
                max_tokens_before_summary=8000,
                messages_to_keep=10,
            )
        )

    if hitl_enabled:
        middleware.append(
            HumanInTheLoopMiddleware(
                interrupt_on={
                    "query_logs": {"allowed_decisions": ["approve", "edit", "reject"]},
                    "query_metrics": {"allowed_decisions": ["approve", "edit", "reject"]},
                    "query_traces": {"allowed_decisions": ["approve", "edit", "reject"]},
                    "list_components": {"allowed_decisions": ["approve", "reject"]},
                }
            )
        )

    return create_agent(
        model=model,
        tools=[query_logs, query_metrics, query_traces, list_components],
        system_prompt=_system_prompt(),
        middleware=middleware,
        state_schema=ExecutorState,
        checkpointer=checkpointer,
    )


# ---------------------------------------------------------------------------
# Summarisation
# ---------------------------------------------------------------------------


async def summarize_execution(messages: list[Any], task: str = "") -> ExecutionSummary:
    """Reduce the executor's chat trace into a structured summary."""
    formatted: list[str] = []
    for msg in messages:
        content = getattr(msg, "content", None)
        if not content:
            continue
        if isinstance(content, list):
            content = " ".join(
                block.get("text", "") if isinstance(block, dict) else str(block)
                for block in content
            )
        formatted.append(f"[{getattr(msg, 'type', 'unknown')}] {str(content)[:2000]}")

    try:
        llm = create_llm().with_structured_output(ExecutionSummary)
        prompt = (
            "Summarise the executor trace below.\n\n"
            f"Task: {task}\n\nTrace:\n" + "\n".join(formatted) +
            "\n\nReturn a JSON ExecutionSummary."
        )
        return await llm.ainvoke(prompt)
    except Exception:  # noqa: BLE001 - fall back to a heuristic summary
        return ExecutionSummary(
            queries_executed=[],
            findings="\n".join(formatted)[-2000:] or "(no findings)",
            suspect_components=[],
        )


async def execute_action(
    action: Action,
    incident_metadata: dict[str, Any],
    agent=None,
    hitl_enabled: bool = False,
) -> ExecutionSummary:
    if agent is None:
        agent = create_executor_agent(hitl_enabled=hitl_enabled)
    result = await agent.ainvoke(
        {
            "messages": [
                {"role": "user", "content": f"Execute: {action.investigation_focus}"}
            ],
            "incident_metadata": incident_metadata,
            "action": action,
        }
    )
    return await summarize_execution(result["messages"], task=action.investigation_focus)


# ---------------------------------------------------------------------------
# Graph node adapter
# ---------------------------------------------------------------------------


async def executor_agent_node(state: dict[str, Any]) -> dict[str, Any]:
    metadata = state.get("incident_metadata") or {}
    params = state.get("current_task_params") or {}
    action = Action(
        task_name=state.get("current_task", ""),
        parameters=params,
        investigation_focus=params.get("investigation_focus", ""),
    )
    summary = await execute_action(
        action=action,
        incident_metadata=metadata,
        hitl_enabled=state.get("hitl_enabled", False),
    )
    return {
        "last_result": {
            "queries_executed": summary.queries_executed,
            "findings": summary.findings,
            "suspect_components": summary.suspect_components,
        }
    }
