"""Investigation workflow state.

Shared shape passed between every graph node. Optional fields are documented
inline so unrelated nodes can still type-check.
"""
from __future__ import annotations

from typing import Any, TypedDict

from src.state.execution_record import ExecutionRecord


class InvestigationState(TypedDict, total=False):
    # ---- INPUT ----------------------------------------------------------
    # Either is acceptable; the ingestion node prefers ``query`` if both
    # are set. ``ticket_url`` is kept for backwards compatibility with the
    # WebUI that historically asked for a URL field.
    query: str
    ticket_url: str

    # ---- METADATA -------------------------------------------------------
    incident_metadata: dict[str, Any] | None
    ticket_info: dict[str, Any] | None

    # ---- ACCUMULATED FINDINGS ------------------------------------------
    investigation_history: list[dict[str, Any]]
    investigation_todos: list[dict[str, Any]]
    todos_reviewed: bool
    execution_log: list[ExecutionRecord]

    # ---- CURRENT ITERATION ---------------------------------------------
    current_task: str
    current_task_params: dict[str, Any]
    last_result: dict[str, Any] | None

    # ---- HUMAN-IN-THE-LOOP ---------------------------------------------
    proposed_action: dict[str, Any] | None
    rejection_history: list[dict[str, Any]]
    hitl_enabled: bool

    # ---- CONTROL FLOW ---------------------------------------------------
    stage: str  # init | planning | investigating | complete
    iteration: int
    final_report: str | None


def create_initial_state(
    query: str,
    *,
    hitl_enabled: bool = False,
) -> InvestigationState:
    """Seed an InvestigationState for a new run.

    ``query`` accepts either a free-form description or an OpenRCA case id
    (``case:Bank/3``).
    """
    return InvestigationState(
        query=query,
        ticket_url=query,
        incident_metadata=None,
        ticket_info=None,
        investigation_history=[],
        investigation_todos=[],
        todos_reviewed=False,
        execution_log=[],
        current_task="",
        current_task_params={},
        last_result=None,
        proposed_action=None,
        rejection_history=[],
        hitl_enabled=hitl_enabled,
        stage="init",
        iteration=0,
        final_report=None,
    )
