"""LangGraph workflow definition.

Flow:

    ingestion --> root_cause --> [human_review?] --> executor
                       ^                                |
                       └────────────────────────────────┘

When ``hitl_enabled`` is true the ``root_cause`` node emits a ``proposed_action``
and we hop through ``human_review`` (CLI prompt or, in the WebUI, an
interrupt-based approval). The WebUI overrides ``human_review_node`` with its
own ``interrupt()`` flavour — see ``webui/backend/app.py``.
"""
from __future__ import annotations

from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from src.agents import (
    executor_agent_node,
    ingestion_agent_node,
    root_cause_agent_node,
)
from src.config import WORKFLOW_CONFIG
from src.state import InvestigationState
from src.state.execution_record import create_record
from src.utils.colors import Colors
from src.utils.human_review import get_human_decision_cli

# ---------------------------------------------------------------------------
# Human review (CLI variant — WebUI defines its own interrupt-based version)
# ---------------------------------------------------------------------------


def human_review_node(state: InvestigationState) -> dict[str, Any]:
    if not state.get("hitl_enabled", False):
        return {}

    proposed = state.get("proposed_action")
    if not proposed:
        return {}

    if proposed.get("task_name") == "conclusion":
        return {
            "current_task": proposed["task_name"],
            "current_task_params": proposed.get("parameters", {}),
            "proposed_action": None,
        }

    print(f"\n{Colors.WARNING}{'=' * 60}\nHuman review required\n{'=' * 60}{Colors.RESET}")
    decision = get_human_decision_cli(
        proposed,
        {
            "iteration": state.get("iteration", 0),
            "investigation_history": state.get("investigation_history", []),
        },
    )
    log = list(state.get("execution_log", []))

    if decision["decision"] == "approve":
        log.append(
            create_record(
                agent="human",
                action="review",
                task=proposed["task_name"],
                params=proposed.get("parameters"),
                human_decision={"decision": "approve"},
                status="success",
            )
        )
        return {
            "current_task": proposed["task_name"],
            "current_task_params": {
                **proposed.get("parameters", {}),
                "investigation_focus": proposed.get("investigation_focus", ""),
            },
            "proposed_action": None,
            "execution_log": log,
        }

    feedback = decision.get("feedback", "")
    log.append(
        create_record(
            agent="human",
            action="review",
            task=proposed["task_name"],
            human_decision={"decision": "reject", "feedback": feedback},
            status="rejected",
        )
    )
    return {
        "current_task": "",
        "proposed_action": None,
        "stage": "investigating",
        "execution_log": log,
        "rejection_history": list(state.get("rejection_history", []))
        + [
            {
                "iteration": state.get("iteration", 0),
                "rejected_action": proposed.get("task_name"),
                "rejected_params": proposed.get("parameters", {}),
                "human_feedback": feedback,
            }
        ],
    }


# ---------------------------------------------------------------------------
# Graph factory
# ---------------------------------------------------------------------------


def _after_root_cause(state: InvestigationState) -> str:
    if state.get("stage") == "complete":
        return "end"
    if state.get("iteration", 0) >= WORKFLOW_CONFIG["max_investigation_iterations"]:
        return "end"
    if state.get("hitl_enabled") and state.get("proposed_action"):
        return "human_review"
    return "executor"


def _after_human_review(state: InvestigationState) -> str:
    if state.get("stage") == "complete":
        return "end"
    if not state.get("current_task"):
        return "root_cause"
    return "executor"


def create_workflow(use_checkpointer: bool = False):
    workflow = StateGraph(InvestigationState)
    workflow.add_node("ingestion", ingestion_agent_node)
    workflow.add_node("root_cause", root_cause_agent_node)
    workflow.add_node("human_review", human_review_node)
    workflow.add_node("executor", executor_agent_node)

    workflow.set_entry_point("ingestion")
    workflow.add_edge("ingestion", "root_cause")
    workflow.add_conditional_edges(
        "root_cause",
        _after_root_cause,
        {"human_review": "human_review", "executor": "executor", "end": END},
    )
    workflow.add_conditional_edges(
        "human_review",
        _after_human_review,
        {"executor": "executor", "root_cause": "root_cause", "end": END},
    )
    workflow.add_edge("executor", "root_cause")

    if use_checkpointer:
        return workflow.compile(checkpointer=MemorySaver())
    return workflow.compile()
