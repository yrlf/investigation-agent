"""
Human-in-the-Loop Review Module

Handles human approval for proposed actions and records rejections for agent improvement.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from langgraph.types import interrupt

from src.utils.colors import Colors

# Directory to store rejection logs for analysis
REJECTION_LOG_DIR = Path(__file__).parent.parent.parent / "rejection_logs"


def format_proposed_action(proposed: dict[str, Any]) -> str:
    """Format proposed action for human review display."""
    task = proposed.get("task_name", "Unknown")
    params = proposed.get("parameters", {})
    reasoning = proposed.get("reasoning", "No reasoning provided")
    focus = proposed.get("investigation_focus", "")

    output = f"""
{Colors.BOLD}╔══════════════════════════════════════════════════════════════╗
║                    PROPOSED INVESTIGATION STEP                 ║
╚══════════════════════════════════════════════════════════════╝{Colors.RESET}

{Colors.INFO}Task:{Colors.RESET} {task}

{Colors.INFO}Parameters:{Colors.RESET}
{json.dumps(params, indent=2)}

{Colors.INFO}Reasoning:{Colors.RESET}
{reasoning}
"""
    if focus:
        output += f"""
{Colors.INFO}Investigation Focus:{Colors.RESET}
{focus[:500]}{'...' if len(focus) > 500 else ''}
"""
    return output


def request_human_approval(proposed_action: dict[str, Any], state_context: dict[str, Any]) -> dict[str, Any]:
    """Request human approval via LangGraph ``interrupt``.

    The WebUI defines its own interrupt-based review nodes
    (`webui/backend/app.py`); this helper exists for headless / CLI
    workflows that wire the graph manually.
    """
    context_summary = {
        "iteration": state_context.get("iteration", 0),
        "investigation_history_size": len(state_context.get("investigation_history", [])),
        "last_findings": str((state_context.get("last_result") or {}).get("findings", ""))[:200],
    }
    decision = interrupt(
        {
            "type": "action_approval",
            "proposed_action": proposed_action,
            "context": context_summary,
            "message": format_proposed_action(proposed_action),
            "options": ["approve", "reject", "modify", "skip_to_conclusion"],
        }
    )
    return decision


def record_rejection(
    proposed_action: dict[str, Any],
    rejection_reason: str,
    human_suggestion: str | None,
    ticket_url: str,
    iteration: int
) -> dict[str, Any]:
    """
    Record a rejection for later analysis and agent improvement.

    Args:
        proposed_action: The rejected action
        rejection_reason: Why human rejected it
        human_suggestion: What human suggested instead (optional)
        ticket_url: Ticket being investigated
        iteration: Current iteration number

    Returns:
        Rejection record
    """
    record = {
        "timestamp": datetime.utcnow().isoformat(),
        "ticket_url": ticket_url,
        "iteration": iteration,
        "proposed_action": proposed_action,
        "rejection_reason": rejection_reason,
        "human_suggestion": human_suggestion,
    }

    # Ensure log directory exists
    REJECTION_LOG_DIR.mkdir(parents=True, exist_ok=True)

    # Append to daily log file
    log_file = REJECTION_LOG_DIR / f"rejections_{datetime.utcnow().strftime('%Y-%m-%d')}.jsonl"
    with open(log_file, "a") as f:
        f.write(json.dumps(record) + "\n")

    print(f"{Colors.WARNING}Rejection recorded for future analysis{Colors.RESET}")

    return record


def get_human_decision_cli(proposed_action: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """CLI-based human decision interface (for non-interrupt mode)."""
    print(format_proposed_action(proposed_action))

    context = context or {}
    history = context.get("investigation_history") or []
    last_findings = ""
    if context.get("last_result"):
        last_findings = str(context["last_result"].get("findings", ""))[:200]
    print(f"""
{Colors.BOLD}Current Context:{Colors.RESET}
- Iteration: {context.get('iteration', 0)}
- Steps so far: {len(history)}
- Last findings: {last_findings or 'None yet'}
""")

    print(f"""
{Colors.INFO}Options:{Colors.RESET}
  [a] Approve   - Execute this step
  [r] Reject    - Give feedback; planner re-proposes based on your input
  [c] Conclude  - Skip to conclusion with current findings
  [q] Quit      - Stop investigation
""")

    while True:
        choice = input(f"{Colors.BOLD}Your choice [a/r/c/q]: {Colors.RESET}").strip().lower()

        if choice == 'a':
            return {"decision": "approve"}

        elif choice == 'r':
            print(f"{Colors.INFO}Your feedback will guide the LLM's next proposal.{Colors.RESET}")
            feedback = input("Your feedback (e.g., 'query MRCF logs instead'): ").strip()
            return {
                "decision": "reject",
                "feedback": feedback or "No feedback provided",
            }

        elif choice == 'c':
            return {"decision": "skip_to_conclusion"}

        elif choice == 'q':
            return {"decision": "quit"}

        else:
            print("Invalid choice. Please enter a, r, c, or q.")


def analyze_rejections(days: int = 7) -> dict[str, Any]:
    """
    Analyze rejection patterns for agent improvement.

    Args:
        days: Number of days to analyze

    Returns:
        Analysis summary
    """
    if not REJECTION_LOG_DIR.exists():
        return {"total": 0, "patterns": []}

    rejections = []
    for log_file in REJECTION_LOG_DIR.glob("rejections_*.jsonl"):
        with open(log_file) as f:
            for line in f:
                try:
                    rejections.append(json.loads(line))
                except json.JSONDecodeError:
                    continue

    # Basic analysis
    task_rejections = {}
    reasons = []

    for r in rejections:
        task = r.get("proposed_action", {}).get("task_name", "unknown")
        task_rejections[task] = task_rejections.get(task, 0) + 1
        if r.get("rejection_reason"):
            reasons.append(r["rejection_reason"])

    return {
        "total": len(rejections),
        "by_task": task_rejections,
        "recent_reasons": reasons[-10:],  # Last 10 reasons
    }
