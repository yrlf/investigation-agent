"""
Prompts Module

Utilities for loading and formatting prompt templates from markdown files.
"""

from functools import lru_cache
from pathlib import Path
from typing import Any

PROMPTS_DIR = Path(__file__).parent


@lru_cache(maxsize=32)
def load_prompt(prompt_name: str) -> str:
    """Load a prompt from a markdown file."""
    prompt_path = PROMPTS_DIR / f"{prompt_name}.md"
    if not prompt_path.exists():
        raise FileNotFoundError(f"Prompt file not found: {prompt_path}")
    with open(prompt_path, encoding="utf-8") as f:
        return f.read()


def format_prompt(prompt_name: str, **kwargs: Any) -> str:
    """Load and format a prompt with variables."""
    template = load_prompt(prompt_name)
    return template.format(**kwargs)


def get_available_prompts() -> list[str]:
    """Get list of available prompt names."""
    return [f.stem for f in PROMPTS_DIR.glob("*.md") if f.is_file()]
