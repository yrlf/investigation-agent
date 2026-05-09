"""Project-wide configuration.

Most knobs are read from environment variables so the same image can run in
demo mode, against the real OpenRCA dataset, or against a custom backend.
"""
from __future__ import annotations

import os

# ---------------------------------------------------------------------------
# Workflow controls
# ---------------------------------------------------------------------------

WORKFLOW_CONFIG: dict[str, object] = {
    "max_investigation_iterations": int(os.getenv("MAX_INVESTIGATION_ITERATIONS", "8")),
    "executor_recursion_limit": int(os.getenv("EXECUTOR_RECURSION_LIMIT", "20")),
    "executor_max_tool_calls": int(os.getenv("EXECUTOR_MAX_TOOL_CALLS", "8")),
    "root_cause_recursion_limit": int(os.getenv("ROOT_CAUSE_RECURSION_LIMIT", "15")),
    "tool_timeout_seconds": int(os.getenv("TOOL_TIMEOUT_SECONDS", "120")),
    "enable_rag": os.getenv("ENABLE_RAG", "false").lower() == "true",
    "rag_top_k": int(os.getenv("RAG_TOP_K", "3")),
    "rag_similarity_threshold": float(os.getenv("RAG_SIMILARITY_THRESHOLD", "1.5")),
}

# ---------------------------------------------------------------------------
# Human-in-the-Loop
# ---------------------------------------------------------------------------

HITL_CONFIG: dict[str, object] = {
    "enabled": os.getenv("HITL_ENABLED", "false").lower() == "true",
    "tools_requiring_approval": [
        "query_logs",
        "query_metrics",
        "query_traces",
    ],
    "allow_edit": True,
}
