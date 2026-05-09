"""Root-cause planner agent.

Given an incident snapshot and the previous executor result, decide which
investigation step to take next (or terminate with a conclusion).
"""
from __future__ import annotations

from typing import Any

from langchain.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel, Field

from src.config import WORKFLOW_CONFIG
from src.llm import create_llm
from src.utils.colors import agent_print

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


VALID_TASKS = ("query_service_logs", "query_app_logs", "query_metrics", "query_traces", "conclusion")


class PlannedAction(BaseModel):
    task_name: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    investigation_focus: str = ""
    reasoning: str = ""


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are the Root-Cause Planner in a multi-agent RCA system.

You receive:
- INCIDENT context (system, component, alarm window, summary)
- LAST RESULT from the executor (logs / metrics / trace findings)
- (optional) historical patterns from RAG
- (optional) human rejection feedback

You produce ONE next step by calling `plan_next_action(...)`.

## Available task_name values
- query_service_logs   — request log evidence
- query_app_logs       — request app-tier log evidence
- query_metrics        — request metric (CPU/memory/latency) evidence
- query_traces         — request distributed-trace evidence
- conclusion           — finish; the executor returns a final answer

## Rules
1. `investigation_focus` must be specific (component name + what to look for).
2. Never repeat a rejected action without addressing the feedback.
3. Conclude only when you have enough evidence to name a root-cause component.
4. Use `write_todos` to maintain a short plan; update it as findings come in.
"""


# ---------------------------------------------------------------------------
# Plan tool
# ---------------------------------------------------------------------------

_planned_action: PlannedAction | None = None


@tool
def plan_next_action(
    task_name: str,
    investigation_focus: str = "",
    reasoning: str = "",
    parameters: dict[str, Any] | None = None,
) -> str:
    """Pick the next investigation step. Must be called exactly once per turn."""
    global _planned_action

    if task_name not in VALID_TASKS:
        return f"Invalid task_name {task_name!r}. Must be one of {list(VALID_TASKS)}."
    _planned_action = PlannedAction(
        task_name=task_name,
        parameters=parameters or {},
        investigation_focus=investigation_focus,
        reasoning=reasoning,
    )
    return f"Planned: {task_name}"


# ---------------------------------------------------------------------------
# Agent singleton
# ---------------------------------------------------------------------------

_agent = None
_checkpointer: MemorySaver | None = None
_agent_hitl_mode: bool | None = None


def _build_agent(model, hitl_enabled: bool):
    """Build the deepagents-based planner if available, otherwise fall back to a tool-only agent."""
    try:
        from deepagents import create_deep_agent

        return create_deep_agent(
            model=model,
            tools=[plan_next_action],
            system_prompt=SYSTEM_PROMPT,
            interrupt_on=None,
            checkpointer=_checkpointer,
        )
    except Exception:  # noqa: BLE001 - deepagents missing or incompatible
        from langchain.agents import create_agent

        return create_agent(
            model=model,
            tools=[plan_next_action],
            system_prompt=SYSTEM_PROMPT,
            checkpointer=_checkpointer,
        )


def get_agent(hitl_enabled: bool = False):
    global _agent, _checkpointer, _agent_hitl_mode
    if _agent is None or _agent_hitl_mode != hitl_enabled:
        _checkpointer = MemorySaver()
        _agent_hitl_mode = hitl_enabled
        _agent = _build_agent(create_llm(), hitl_enabled)
    return _agent


def reset_agent() -> None:
    global _agent, _checkpointer, _agent_hitl_mode
    _agent = None
    _checkpointer = None
    _agent_hitl_mode = None


# ---------------------------------------------------------------------------
# RAG glue (optional)
# ---------------------------------------------------------------------------


async def _get_rag_context(metadata: dict[str, Any]) -> str:
    if not WORKFLOW_CONFIG.get("enable_rag", False):
        return ""
    try:
        from src.rag.retriever import format_historical_context, query_similar_tickets

        similar = await query_similar_tickets(
            service=metadata.get("service", ""),
            region=metadata.get("region", ""),
            summary=metadata.get("summary", ""),
        )
        return format_historical_context(similar) if similar else ""
    except Exception as exc:  # noqa: BLE001
        agent_print("root_cause", f"RAG disabled: {exc}", style="warning")
        return ""


def _build_context(
    metadata: dict[str, Any],
    last_result: dict[str, Any] | None,
    rag_context: str,
    iteration: int,
    rejection_feedback: str | None,
) -> str:
    parts = [
        "[INCIDENT]",
        f"System: {metadata.get('system', '?')}",
        f"Service / Component: {metadata.get('service', '?')} ({metadata.get('component', '?')})",
        f"Alarm window: {metadata.get('alarm_start_time', '?')} → {metadata.get('alarm_end_time', '?')}",
        f"Summary: {metadata.get('summary', '?')}",
    ]
    if rag_context:
        parts.append("\n" + rag_context)
    if last_result:
        parts.append("\n[LAST RESULT]")
        parts.append(str(last_result.get("findings", ""))[:1000])
    if rejection_feedback:
        parts.append("\n[HUMAN REJECTED YOUR PROPOSAL]")
        parts.append(f"Feedback: {rejection_feedback}")
        parts.append("Adjust your plan and propose a different action.")
    parts.append("\n[INSTRUCTIONS]")
    if iteration == 0:
        parts.append("Create a TODO plan with `write_todos`, then call `plan_next_action`.")
    else:
        parts.append("Refine the plan and call `plan_next_action` for the next step.")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def decide_next_action(
    incident_metadata: dict[str, Any],
    investigation_history: list | None = None,
    last_result: dict[str, Any] | None = None,
    thread_id: str = "default",
    iteration: int = 0,
    hitl_enabled: bool = False,
    rejection_feedback: str | None = None,
) -> tuple[PlannedAction, list[dict[str, Any]]]:
    global _planned_action
    _planned_action = None

    if iteration == 0:
        reset_agent()

    agent = get_agent(hitl_enabled)
    rag_context = await _get_rag_context(incident_metadata) if iteration == 0 else ""
    context = _build_context(
        incident_metadata, last_result, rag_context, iteration, rejection_feedback
    )

    config = {"configurable": {"thread_id": thread_id}}
    result = await agent.ainvoke(
        {"messages": [{"role": "user", "content": context}]}, config
    )

    todos = result.get("todos", []) if isinstance(result, dict) else []

    for msg in reversed(result.get("messages", [])):
        if hasattr(msg, "tool_calls") and msg.tool_calls:
            for tc in msg.tool_calls:
                if tc.get("name") == "plan_next_action":
                    args = tc.get("args", {}) or {}
                    _planned_action = PlannedAction(
                        task_name=args.get("task_name", "query_service_logs"),
                        parameters=args.get("parameters", {}) or {},
                        investigation_focus=args.get("investigation_focus", ""),
                        reasoning=args.get("reasoning", ""),
                    )
                    break
        if _planned_action is not None:
            break

    if _planned_action is None:
        agent_print(
            "root_cause",
            "plan_next_action not emitted; defaulting to query_service_logs",
            style="warning",
        )
        _planned_action = PlannedAction(
            task_name="query_service_logs",
            investigation_focus="Look for error spikes in the alarm window.",
            reasoning="Default action.",
        )

    return _planned_action, todos


# ---------------------------------------------------------------------------
# Graph node adapter
# ---------------------------------------------------------------------------


async def root_cause_agent_node(state: dict[str, Any]) -> dict[str, Any]:
    thread_id = state.get("ticket_url", "default") or state.get("query", "default")
    iteration = state.get("iteration", 0)

    rejection_feedback: str | None = None
    rejection_history = state.get("rejection_history", [])
    if rejection_history:
        latest = rejection_history[-1]
        if (
            latest.get("rejected_action") == "investigation_plan"
            or latest.get("iteration") == iteration
        ):
            rejection_feedback = latest.get("human_feedback", "")

    action, todos = await decide_next_action(
        incident_metadata=state.get("incident_metadata", {}) or {},
        investigation_history=state.get("investigation_history", []),
        last_result=state.get("last_result"),
        thread_id=thread_id,
        iteration=iteration,
        hitl_enabled=state.get("hitl_enabled", False),
        rejection_feedback=rejection_feedback,
    )

    history = state.get("investigation_history", [])
    update: dict[str, Any] = {
        "current_task": action.task_name,
        "current_task_params": {
            **action.parameters,
            "investigation_focus": action.investigation_focus,
        },
        "investigation_history": history
        + [
            {
                "iteration": iteration,
                "action": action.task_name,
                "reasoning": action.reasoning,
            }
        ],
        "investigation_todos": todos,
        "stage": "complete" if action.task_name == "conclusion" else "investigating",
        "iteration": iteration + 1,
    }

    if state.get("hitl_enabled") and action.task_name != "conclusion":
        update["proposed_action"] = {
            "task_name": action.task_name,
            "parameters": action.parameters,
            "investigation_focus": action.investigation_focus,
            "reasoning": action.reasoning,
        }
    return update
