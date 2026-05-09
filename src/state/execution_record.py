"""
Execution Record Types

Unified logging for all agent actions, tool calls, and human decisions.
"""

from typing import Any, Literal, TypedDict


class ToolCall(TypedDict, total=False):
    """Record of a single tool invocation."""
    tool_name: str
    command: str | None
    output_preview: str  # First ~1000 chars
    duration_ms: float
    success: bool
    error: str | None
    timestamp: str


class HumanDecision(TypedDict, total=False):
    """Record of a human-in-the-loop decision."""
    decision: Literal["approve", "reject", "edit", "skip", "conclude", "quit"]
    feedback: str | None  # Human's feedback/reason
    original_action: str | None  # What was proposed
    original_params: dict[str, Any] | None
    edited_params: dict[str, Any] | None  # If edited
    timestamp: str


class ExecutionRecord(TypedDict, total=False):
    """
    Unified record for any agent action.

    Covers: ingestion, root_cause decisions, executor runs, human reviews
    """
    id: str  # e.g., "rec-001"
    timestamp: str

    # Who did this
    agent: Literal["ingestion", "root_cause", "executor", "human"]

    # What happened
    action: str  # e.g., "read_ticket", "propose_action", "execute_task", "review"

    # Details (varies by action type)
    task: str | None  # Task name if applicable
    params: dict[str, Any] | None
    reasoning: str | None  # LLM's reasoning

    # Tool calls (for executor)
    tool_calls: list[ToolCall] | None

    # Human decision (for HITL)
    human_decision: HumanDecision | None

    # Result
    result_summary: str | None
    structured_result: dict[str, Any] | None

    # Status
    status: Literal["success", "rejected", "skipped", "error"]
    error: str | None
    duration_ms: float | None


def create_record(
    agent: str,
    action: str,
    **kwargs
) -> ExecutionRecord:
    """Helper to create an ExecutionRecord with timestamp and ID."""
    import uuid
    from datetime import datetime

    return ExecutionRecord(
        id=f"rec-{uuid.uuid4().hex[:8]}",
        timestamp=datetime.utcnow().isoformat() + "Z",
        agent=agent,
        action=action,
        status=kwargs.pop("status", "success"),
        **kwargs
    )
