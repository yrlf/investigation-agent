"""Tests for the LLM provider factory."""
from __future__ import annotations

import pytest

from src.llm import create_llm, get_provider_name
from src.llm.mock import MockChatModel


def test_default_provider_is_mock_in_test_env() -> None:
    assert get_provider_name() == "mock"
    llm = create_llm()
    assert isinstance(llm, MockChatModel)


def test_unknown_provider_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "nope")
    with pytest.raises(ValueError):
        create_llm()


def test_anthropic_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        create_llm()


def test_mock_invoke_returns_canned_response() -> None:
    llm = create_llm()
    msg = llm.invoke("plan_next_action please")
    assert getattr(msg, "tool_calls", None)
    assert msg.tool_calls[0]["name"] == "plan_next_action"
