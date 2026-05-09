"""Deterministic mock ChatModel used by tests and the offline demo.

The mock walks the agent through a single ReAct cycle:

1. First call (no tool result in history yet) — pick an appropriate tool
   based on keywords in the latest user message.
2. Second call (tool result already in the history) — emit a short final
   answer so the agent loop terminates.

The aim is plumbing: it doesn't reason over telemetry, just unblocks the
graph so tests / the WebUI tour run end-to-end without an API key.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterator, Sequence
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult


def _coerce_text(content: Any) -> str:
    if isinstance(content, list):
        return " ".join(
            block.get("text", "") if isinstance(block, dict) else str(block)
            for block in content
        )
    return str(content) if content else ""


def _last_user_text(messages: Sequence[BaseMessage]) -> str:
    for msg in reversed(messages):
        if getattr(msg, "type", None) == "human":
            return _coerce_text(msg.content)
    return ""


def _has_tool_result(messages: Sequence[BaseMessage]) -> bool:
    return any(getattr(m, "type", None) == "tool" for m in messages)


def _tool_call(name: str, args: dict[str, Any]) -> dict[str, Any]:
    # ``type`` is required by langchain 1.x for ToolCall dicts.
    return {
        "id": f"mock-{uuid.uuid4().hex[:8]}",
        "name": name,
        "args": args,
        "type": "tool_call",
    }


def _decide_response(messages: Sequence[BaseMessage]) -> AIMessage:
    # Already saw a tool result — wrap up so the agent exits its ReAct loop.
    if _has_tool_result(messages):
        return AIMessage(
            content=(
                "[mock-llm] Investigation complete. "
                "Plumbing check: tools wired correctly. "
                "Switch LLM_PROVIDER to anthropic / bedrock / openai for real RCA."
            )
        )

    text = _last_user_text(messages).lower()

    if "plan_next_action" in text or "investigation plan" in text:
        return AIMessage(
            content="",
            tool_calls=[_tool_call(
                "plan_next_action",
                {
                    "task_name": "query_service_logs",
                    "investigation_focus": "Look for error spikes in the alarm window.",
                    "reasoning": "Mock provider: triage starts with service logs.",
                    "parameters": {},
                },
            )],
        )

    if "list_components" in text or "what components" in text:
        return AIMessage(
            content="",
            tool_calls=[_tool_call("list_components", {})],
        )

    # Executor entry point: peek at the [CONTEXT] block to populate time
    # arguments deterministically.
    if "[context]" in text or "alarm window" in text:
        start, end = _extract_window(text)
        return AIMessage(
            content="",
            tool_calls=[_tool_call(
                "query_metrics",
                {
                    "start_time": start,
                    "end_time": end,
                    "kpi": "throttle",
                },
            )],
        )

    # Fallback final answer for any other prompt shape.
    return AIMessage(
        content="[mock-llm] No reasoning performed. Set LLM_PROVIDER to a real provider."
    )


def _extract_window(text: str) -> tuple[str, str]:
    """Best-effort pull of an ISO-8601 alarm window from the executor context."""
    import re

    iso = re.findall(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z?", text)
    if len(iso) >= 2:
        return iso[0].rstrip("Z") + "Z", iso[1].rstrip("Z") + "Z"
    # Sane defaults so the call doesn't error.
    return "2024-03-15T09:58:00Z", "2024-03-15T10:08:00Z"


class _StructuredMock:
    """Stand-in for `ChatModel.with_structured_output(Schema)`.

    Returns a default-constructed ``schema`` instance from invoke / ainvoke
    so the executor's ``summarize_execution`` step gets something it can
    introspect (e.g. ``ExecutionSummary``) without calling a real LLM.
    """

    def __init__(self, schema: Any) -> None:
        self._schema = schema

    def _make(self) -> Any:
        # Pydantic v2 model_construct skips validation so default-less
        # required fields are tolerated.
        try:
            return self._schema()
        except Exception:  # noqa: BLE001 - schema may have required fields
            try:
                return self._schema.model_construct()
            except Exception:  # noqa: BLE001
                return None

    def invoke(self, *_: Any, **__: Any) -> Any:
        return self._make()

    async def ainvoke(self, *_: Any, **__: Any) -> Any:
        return self._make()


class MockChatModel(BaseChatModel):
    """A trivial deterministic ChatModel for offline demos and unit tests."""

    @property
    def _llm_type(self) -> str:
        return "mock"

    def bind_tools(self, tools: list[Any], **_: Any) -> MockChatModel:  # noqa: D401
        # Tools are advertised but the mock decides via keyword matching.
        return self

    def with_structured_output(self, schema: Any, **_: Any) -> _StructuredMock:
        return _StructuredMock(schema)

    def bind(self, **_: Any) -> MockChatModel:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **_: Any,
    ) -> ChatResult:
        msg = _decide_response(messages)
        return ChatResult(generations=[ChatGeneration(message=msg)])

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **_: Any,
    ) -> ChatResult:
        return self._generate(messages, stop=stop, run_manager=run_manager)

    def _stream(self, *args: Any, **kwargs: Any) -> Iterator[ChatGeneration]:  # noqa: D401
        result = self._generate(*args, **kwargs)
        yield from result.generations

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> AIMessage:  # type: ignore[override]
        if isinstance(input, list):
            messages = input
        elif isinstance(input, str):
            from langchain_core.messages import HumanMessage

            messages = [HumanMessage(content=input)]
        else:
            messages = list(input.to_messages()) if hasattr(input, "to_messages") else []
        return self._generate(messages).generations[0].message  # type: ignore[return-value]

    async def ainvoke(self, input: Any, config: Any = None, **kwargs: Any) -> AIMessage:  # type: ignore[override]
        return self.invoke(input, config=config, **kwargs)


__all__ = ["MockChatModel"]
