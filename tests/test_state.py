"""Tests for state initialisation."""
from __future__ import annotations

from src.state import create_initial_state


def test_create_initial_state_seeds_query_and_ticket_url() -> None:
    state = create_initial_state("case:Bank/0")
    assert state["query"] == "case:Bank/0"
    assert state["ticket_url"] == "case:Bank/0"
    assert state["stage"] == "init"
    assert state["iteration"] == 0
    assert state["hitl_enabled"] is False
    assert state["investigation_history"] == []


def test_create_initial_state_with_hitl() -> None:
    state = create_initial_state("free form text", hitl_enabled=True)
    assert state["hitl_enabled"] is True
    assert state["query"] == "free form text"
