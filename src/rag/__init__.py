"""RAG module for historical ticket retrieval."""

from .retriever import format_historical_context, query_similar_tickets

__all__ = ["query_similar_tickets", "format_historical_context"]
