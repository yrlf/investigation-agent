"""WebUI backend for the Investigation Agent.

A small FastAPI app that drives the LangGraph workflow in interrupt-based HITL
mode and streams progress to the browser via Server-Sent Events.
"""
from __future__ import annotations

import json
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

# Make ``src`` importable when this file is executed directly.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel

from src.agents import (
    executor_agent_node,
    ingestion_agent_node,
    root_cause_agent_node,
)
from src.state import InvestigationState, create_initial_state

app = FastAPI(title="Investigation Agent UI")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)

checkpointer = MemorySaver()
sessions: dict[str, dict[str, Any]] = {}


class StartRequest(BaseModel):
    query: str
    mode: str = "full"


class ApproveRequest(BaseModel):
    action: str  # empty / "approve" approve, anything else is rejection feedback
    # The frontend caches the pending tool count from the most recent
    # ``pending_tool`` event so we can match HITL middleware's contract
    # of one decision per parallel tool call.
    tool_count: int = 1


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def sse(event_type: str, data: dict[str, Any]) -> str:
    return f"data: {json.dumps({'type': event_type, **data}, default=str)}\n\n"


def _coerce_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        for block in content:
            if isinstance(block, dict):
                chunks.append(block.get("text", ""))
            elif hasattr(block, "text"):
                chunks.append(block.text)
            else:
                chunks.append(str(block))
        return "\n".join(chunks)
    return str(content)


# ---------------------------------------------------------------------------
# Web HITL nodes (interrupt-based)
# ---------------------------------------------------------------------------


def web_todo_review_node(state: InvestigationState) -> InvestigationState:
    todos = state.get("investigation_todos") or []
    if state.get("iteration", 0) > 1 or not todos or state.get("todos_reviewed"):
        return state
    decision = interrupt(
        {"type": "todo_approval", "todos": todos, "iteration": state.get("iteration", 0)}
    )
    if decision.get("decision") == "approve":
        return {"todos_reviewed": True}
    feedback = decision.get("feedback", "")
    return {
        "investigation_todos": [],
        "proposed_action": None,
        "current_task": "",
        "todos_reviewed": False,
        "rejection_history": list(state.get("rejection_history", []))
        + [
            {
                "iteration": state.get("iteration", 0),
                "rejected_action": "investigation_plan",
                "human_feedback": feedback,
            }
        ],
    }


def web_action_approval_node(state: InvestigationState) -> InvestigationState:
    proposed = state.get("proposed_action")
    if not proposed:
        return state
    if proposed.get("task_name") == "conclusion":
        return {
            "current_task": proposed["task_name"],
            "current_task_params": proposed.get("parameters", {}),
            "proposed_action": None,
        }
    decision = interrupt(
        {
            "type": "action_approval",
            "proposed_action": proposed,
            "iteration": state.get("iteration", 0),
        }
    )
    if decision.get("decision") == "approve":
        return {
            "current_task": proposed["task_name"],
            "current_task_params": {
                **proposed.get("parameters", {}),
                "investigation_focus": proposed.get("investigation_focus", ""),
            },
            "proposed_action": None,
        }
    feedback = decision.get("feedback", "")
    return {
        "current_task": "",
        "stage": "investigating",
        "proposed_action": None,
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


def web_result_review_node(state: InvestigationState) -> InvestigationState:
    last = state.get("last_result")
    if not last:
        return state
    decision = interrupt(
        {
            "type": "result_approval",
            "last_result": last,
            "iteration": state.get("iteration", 0),
        }
    )
    if decision.get("decision") == "approve":
        return state
    feedback = decision.get("feedback", "")
    return {
        "last_result": None,
        "rejection_history": list(state.get("rejection_history", []))
        + [
            {
                "iteration": state.get("iteration", 0),
                "rejected_action": "executor_result",
                "human_feedback": feedback,
            }
        ],
    }


# ---------------------------------------------------------------------------
# Web workflow factory
# ---------------------------------------------------------------------------


def create_web_workflow(checkpointer):
    workflow = StateGraph(InvestigationState)
    workflow.add_node("ingestion", ingestion_agent_node)
    workflow.add_node("root_cause", root_cause_agent_node)
    workflow.add_node("todo_review", web_todo_review_node)
    workflow.add_node("action_approval", web_action_approval_node)
    workflow.add_node("executor", executor_agent_node)
    workflow.add_node("result_review", web_result_review_node)

    workflow.set_entry_point("ingestion")
    workflow.add_edge("ingestion", "root_cause")

    def after_root_cause(state: InvestigationState) -> str:
        if state.get("stage") == "complete":
            return "end"
        if state.get("investigation_todos") and not state.get("todos_reviewed"):
            return "todo_review"
        if state.get("proposed_action"):
            return "action_approval"
        return "executor"

    workflow.add_conditional_edges(
        "root_cause",
        after_root_cause,
        {
            "todo_review": "todo_review",
            "action_approval": "action_approval",
            "executor": "executor",
            "end": END,
        },
    )

    def after_todo_review(state: InvestigationState) -> str:
        if not state.get("investigation_todos"):
            return "root_cause"
        if state.get("proposed_action"):
            return "action_approval"
        return "executor"

    workflow.add_conditional_edges(
        "todo_review",
        after_todo_review,
        {
            "root_cause": "root_cause",
            "action_approval": "action_approval",
            "executor": "executor",
        },
    )

    def after_action_approval(state: InvestigationState) -> str:
        if state.get("stage") == "complete":
            return "end"
        if not state.get("current_task"):
            return "root_cause"
        return "executor"

    workflow.add_conditional_edges(
        "action_approval",
        after_action_approval,
        {"executor": "executor", "root_cause": "root_cause", "end": END},
    )

    workflow.add_edge("executor", "result_review")

    def after_result_review(state: InvestigationState) -> str:
        if state.get("stage") == "complete":
            return "end"
        if state.get("last_result") is None:
            return "executor"
        return "root_cause"

    workflow.add_conditional_edges(
        "result_review",
        after_result_review,
        {"executor": "executor", "root_cause": "root_cause", "end": END},
    )

    return workflow.compile(checkpointer=checkpointer)


investigation_workflow = create_web_workflow(checkpointer)


# ---------------------------------------------------------------------------
# Streaming helpers
# ---------------------------------------------------------------------------


def _emit_interrupt(value: dict[str, Any]):
    interrupt_type = value.get("type")
    if interrupt_type == "todo_approval":
        yield sse("todo_approval", {"todos": value.get("todos", [])})
        yield sse("done", {"status": "awaiting_todo_approval"})
    elif interrupt_type == "action_approval":
        yield sse("proposed_action", value.get("proposed_action", {}))
        yield sse("done", {"status": "awaiting_action_approval"})
    elif interrupt_type == "result_approval":
        yield sse(
            "executor_result",
            {"findings": str(value.get("last_result", {}))[:2000]},
        )
        yield sse("done", {"status": "awaiting_result_approval"})
    else:
        # ``HumanInTheLoopMiddleware`` interrupts (executor tool calls)
        reqs = value.get("action_requests", []) or []
        all_tools = [{"tool": r.get("name", ""), "args": r.get("args", {})} for r in reqs]
        first = all_tools[0] if all_tools else {"tool": "", "args": {}}
        yield sse(
            "pending_tool",
            {
                "tool": first.get("tool", ""),
                "args": first.get("args", {}),
                "count": len(reqs),
                "all_tools": all_tools,
            },
        )
        yield sse("done", {"status": "awaiting_tool_approval"})


def _emit_message(payload: Any, *, seen_tool_calls: set, seen_tool_msgs: set):
    """Translate a LangGraph ``messages`` stream chunk into SSE events.

    The chunk shape is ``(message, metadata)``. We surface:
    - ``ai_message`` for full AI messages with text content
    - ``tool_call`` for each unique tool call we haven't echoed yet
    - ``tool_result`` for each completed ToolMessage
    Streaming chunks (AIMessageChunk) are coalesced via ``seen_*`` sets.
    """
    if not isinstance(payload, tuple) or len(payload) != 2:
        return
    msg, metadata = payload
    msg_type = getattr(msg, "type", None)
    agent = (metadata or {}).get("langgraph_node") or "agent"

    if msg_type == "tool":
        mid = getattr(msg, "id", None) or id(msg)
        if mid in seen_tool_msgs:
            return
        seen_tool_msgs.add(mid)
        yield sse(
            "tool_result",
            {
                "tool": getattr(msg, "name", ""),
                "output": _coerce_text(msg.content)[:2000],
            },
        )
        return

    tool_calls = getattr(msg, "tool_calls", None) or []
    for tc in tool_calls:
        tcid = tc.get("id")
        if not tcid or tcid in seen_tool_calls:
            continue
        seen_tool_calls.add(tcid)
        yield sse(
            "tool_call",
            {"tool": tc.get("name", ""), "args": tc.get("args", {})},
        )

    # Only echo final AI messages with text (skip empty token chunks).
    if msg_type == "ai" and not tool_calls and msg.content:
        text = _coerce_text(msg.content)
        if text.strip():
            yield sse("ai_message", {"agent": agent, "content": text[:2000]})


def _emit_node_update(node_name: str, node_output: Any):
    if not isinstance(node_output, dict):
        return
    yield sse("phase", {"phase": node_name})
    if node_name == "ingestion" and node_output.get("incident_metadata"):
        yield sse("ingestion_complete", {"incident_metadata": node_output["incident_metadata"]})
    if node_name == "root_cause" and node_output.get("investigation_todos"):
        yield sse("todos", {"todos": node_output["investigation_todos"]})

    for msg in node_output.get("messages", []) or []:
        if getattr(msg, "type", None) == "ai" and msg.content:
            text = _coerce_text(msg.content)
            if text.strip():
                yield sse("ai_message", {"agent": node_name, "content": text[:2000]})
        if getattr(msg, "tool_calls", None):
            for tc in msg.tool_calls:
                yield sse(
                    "tool_call",
                    {"tool": tc.get("name", ""), "args": tc.get("args", {})},
                )
        if getattr(msg, "type", None) == "tool":
            if getattr(msg, "status", None) != "error":
                yield sse(
                    "tool_result",
                    {
                        "tool": getattr(msg, "name", ""),
                        "output": _coerce_text(msg.content)[:2000],
                    },
                )

    if node_output.get("stage") == "complete" and node_output.get("final_report"):
        yield sse("conclusion", {"conclusion": node_output["final_report"]})


# ---------------------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------------------


@app.post("/api/session/start")
async def start_session(req: StartRequest):
    session_id = str(uuid.uuid4())[:8]
    sessions[session_id] = {
        "id": session_id,
        "mode": req.mode,
        "query": req.query,
        "created_at": datetime.utcnow().isoformat() + "Z",
    }
    return {"session_id": session_id, "mode": req.mode}


@app.get("/api/sessions")
async def list_sessions():
    return [
        {"id": s["id"], "query": s.get("query", ""), "created_at": s["created_at"]}
        for s in sorted(sessions.values(), key=lambda x: x["created_at"], reverse=True)
    ]


@app.get("/api/health")
async def health():
    from src.datasources import get_datasource

    return {
        "ok": True,
        "datasource": get_datasource().describe(),
    }


@app.post("/api/session/{session_id}/run/stream")
async def run_stream(session_id: str):
    if session_id not in sessions:
        raise HTTPException(404, "Session not found")

    session = sessions[session_id]
    config = {"configurable": {"thread_id": session_id}}

    async def generate():
        seen_tc: set = set()
        seen_tm: set = set()
        try:
            graph_state = investigation_workflow.get_state(config)
            if not getattr(graph_state, "values", None):
                input_data = create_initial_state(session["query"], hitl_enabled=True)
                yield sse("status", {"message": "Starting investigation..."})
            else:
                input_data = None
                yield sse("status", {"message": "Continuing investigation..."})

            async for event in investigation_workflow.astream(
                input_data,
                config=config,
                stream_mode=["updates", "messages"],
                subgraphs=True,
            ):
                # ``subgraphs=True`` adds a leading ``namespace`` tuple:
                # (namespace, mode, payload). Strip it.
                if not isinstance(event, tuple):
                    continue
                if len(event) == 3:
                    _, mode, payload = event
                elif len(event) == 2:
                    mode, payload = event
                else:
                    continue
                if mode == "messages":
                    for line in _emit_message(payload, seen_tool_calls=seen_tc, seen_tool_msgs=seen_tm):
                        yield line
                    continue
                if mode != "updates" or not isinstance(payload, dict):
                    continue
                for node_name, node_output in payload.items():
                    if node_name == "__interrupt__":
                        for line in _emit_interrupt(node_output[0].value):
                            yield line
                        return
                    for line in _emit_node_update(node_name, node_output):
                        yield line
            yield sse("done", {"status": "complete"})
        except Exception as exc:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            yield sse("error", {"message": str(exc)})

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.post("/api/session/{session_id}/approve/stream")
async def approve_stream(session_id: str, req: ApproveRequest):
    if session_id not in sessions:
        raise HTTPException(404)

    config = {"configurable": {"thread_id": session_id}}
    user_action = req.action.strip().lower()
    is_approve = user_action in ("", "a", "approve", "yes", "y")

    async def generate():
        try:
            # Inspect the pending interrupt so we can choose the right
            # resume schema (workflow node vs HITL middleware).
            graph_state = investigation_workflow.get_state(config)
            interrupt_type: str | None = None
            backend_tool_count = 0
            for task in getattr(graph_state, "tasks", []) or []:
                interrupts = getattr(task, "interrupts", None)
                if not interrupts:
                    continue
                value = interrupts[0].value
                if isinstance(value, dict):
                    interrupt_type = value.get("type")
                    reqs = value.get("action_requests") or value.get("tool_calls") or []
                    backend_tool_count = len(reqs)
                elif isinstance(value, list):
                    backend_tool_count = len(value)
                break

            # The frontend caches the count from the matching pending_tool
            # event; trust whichever is larger so a stale graph_state never
            # under-counts.
            tool_count = max(1, req.tool_count, backend_tool_count)

            if interrupt_type in ("todo_approval", "action_approval", "result_approval"):
                resume = (
                    {"decision": "approve"}
                    if is_approve
                    else {"decision": "reject", "feedback": req.action}
                )
            else:
                decision = (
                    {"type": "approve"}
                    if is_approve
                    else {"type": "reject", "message": req.action}
                )
                resume = {"decisions": [decision for _ in range(tool_count)]}

            seen_tc: set = set()
            seen_tm: set = set()
            async for event in investigation_workflow.astream(
                Command(resume=resume),
                config=config,
                stream_mode=["updates", "messages"],
                subgraphs=True,
            ):
                if not isinstance(event, tuple):
                    continue
                if len(event) == 3:
                    _, mode, payload = event
                elif len(event) == 2:
                    mode, payload = event
                else:
                    continue
                if mode == "messages":
                    for line in _emit_message(payload, seen_tool_calls=seen_tc, seen_tool_msgs=seen_tm):
                        yield line
                    continue
                if mode != "updates" or not isinstance(payload, dict):
                    continue
                for node_name, node_output in payload.items():
                    if node_name == "__interrupt__":
                        for line in _emit_interrupt(node_output[0].value):
                            yield line
                        return
                    for line in _emit_node_update(node_name, node_output):
                        yield line
            yield sse("done", {"status": "complete"})
        except Exception as exc:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            yield sse("error", {"message": str(exc)})

    return StreamingResponse(generate(), media_type="text/event-stream")


# ---------------------------------------------------------------------------
# Static frontend
# ---------------------------------------------------------------------------


frontend_dir = Path(__file__).resolve().parent.parent / "frontend"


@app.get("/")
async def index():
    return FileResponse(frontend_dir / "index.html")


@app.get("/app.js")
async def app_js():
    return FileResponse(frontend_dir / "app.js")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
