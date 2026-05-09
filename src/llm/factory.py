"""LLM provider factory implementation."""
from __future__ import annotations

import os
from typing import Any

DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-4-6"
DEFAULT_BEDROCK_MODEL = "us.anthropic.claude-sonnet-4-6-v1:0"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"


def get_provider_name() -> str:
    return os.getenv("LLM_PROVIDER", "anthropic").strip().lower()


def create_llm(model: str | None = None, temperature: float = 0.0, **kwargs: Any):
    """Create a ChatModel for the configured provider.

    Args:
        model: Override the default model id.
        temperature: Sampling temperature (default 0 for determinism).
        kwargs: Extra provider-specific arguments forwarded as-is.
    """
    provider = get_provider_name()

    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set. "
                "Either export the key or switch LLM_PROVIDER (bedrock/openai/mock)."
            )
        return ChatAnthropic(
            model=model or os.getenv("ANTHROPIC_MODEL", DEFAULT_ANTHROPIC_MODEL),
            api_key=api_key,
            temperature=temperature,
            **kwargs,
        )

    if provider == "bedrock":
        from langchain_aws import ChatBedrockConverse

        return ChatBedrockConverse(
            model=model or os.getenv("BEDROCK_MODEL_ID", DEFAULT_BEDROCK_MODEL),
            region_name=os.getenv("AWS_REGION", "us-west-2"),
            temperature=temperature,
            **kwargs,
        )

    if provider == "openai":
        from langchain_openai import ChatOpenAI

        # Accept either OPENAI_* (canonical) or LLM_* env vars so OpenAI-
        # compatible third-party endpoints (MiniMax, DeepSeek, Together,
        # Groq, ...) work without renaming env vars.
        api_key = os.getenv("OPENAI_API_KEY") or os.getenv("LLM_API_KEY")
        if not api_key:
            raise RuntimeError(
                "Set OPENAI_API_KEY or LLM_API_KEY for LLM_PROVIDER=openai."
            )
        base_url = os.getenv("OPENAI_BASE_URL") or os.getenv("LLM_BASE_URL")
        model_id = (
            model
            or os.getenv("OPENAI_MODEL")
            or os.getenv("LLM_MODEL_ID")
            or DEFAULT_OPENAI_MODEL
        )
        try:
            timeout = float(os.getenv("LLM_TIMEOUT", "60"))
        except ValueError:
            timeout = 60.0

        opts: dict[str, Any] = {
            "model": model_id,
            "api_key": api_key,
            "temperature": temperature,
            "timeout": timeout,
        }
        if base_url:
            opts["base_url"] = base_url
        opts.update(kwargs)
        return ChatOpenAI(**opts)

    if provider == "mock":
        from .mock import MockChatModel

        return MockChatModel()

    raise ValueError(
        f"Unknown LLM_PROVIDER={provider!r}. "
        "Expected one of: anthropic, bedrock, openai, mock."
    )
