"""
LLM provider factory.

Exposes a single create_llm() entry point that returns a LangChain ChatModel.
Provider is chosen via the LLM_PROVIDER env var:

    LLM_PROVIDER=anthropic  -> langchain-anthropic ChatAnthropic (default)
    LLM_PROVIDER=bedrock    -> langchain-aws ChatBedrockConverse
    LLM_PROVIDER=openai     -> langchain-openai ChatOpenAI
    LLM_PROVIDER=mock       -> deterministic stub for tests / offline demo

Per-provider model id resolves from env (ANTHROPIC_MODEL / BEDROCK_MODEL_ID /
OPENAI_MODEL) and falls back to a sensible default.
"""

from .factory import create_llm, get_provider_name

__all__ = ["create_llm", "get_provider_name"]
