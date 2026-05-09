"""
RAG Retriever - Query historical tickets using FAISS.

Optional feature; only imported when ENABLE_RAG=true. The heavy deps
(``langchain_aws`` for Bedrock embeddings, ``langchain_community`` /
``faiss-cpu`` for the vector store) are imported lazily so the rest of
the project still works without them installed.
"""

import os
import re
from pathlib import Path

_vectorstore = None
_embeddings = None


def _get_vectorstore():
    """Lazy load FAISS index (optional dependency)."""
    global _vectorstore, _embeddings
    if _vectorstore is not None:
        return _vectorstore

    index_path = Path(os.getenv(
        "RAG_INDEX_PATH",
        str(Path(__file__).resolve().parents[2] / "data" / "rag" / "index" / "faiss_index"),
    ))
    if not index_path.exists():
        print(f"[RAG] index not found at {index_path}; RAG disabled")
        return None

    try:
        from langchain_aws import BedrockEmbeddings
        from langchain_community.vectorstores import FAISS
    except ImportError as exc:
        print(f"[RAG] optional deps missing ({exc}); RAG disabled")
        return None

    _embeddings = BedrockEmbeddings(
        model_id=os.getenv("EMBEDDING_MODEL_ID", "amazon.titan-embed-text-v2:0"),
        region_name=os.getenv("AWS_REGION", "us-west-2"),
    )
    _vectorstore = FAISS.load_local(
        str(index_path),
        _embeddings,
        allow_dangerous_deserialization=True,
    )
    print(f"[RAG] loaded FAISS index from {index_path}")
    return _vectorstore


def _extract_historical_root_causes(content: str) -> list[dict[str, str]]:
    """
    Extract root causes from ticket content.

    Customize this function based on your ticket format.
    This example looks for a table format with root cause information.
    """
    root_causes = []

    # Example: Find a table section with root cause information
    # Customize the regex pattern based on your ticket format
    table_match = re.search(
        r'### Similar tickets.*?TICKETS \| LAST RESOLVED.*?\n(.*?)(?:\n\n|######)',
        content, re.DOTALL
    )

    if not table_match:
        return root_causes

    table_content = table_match.group(1)

    # Parse each row - customize based on your table format
    for line in table_content.strip().split('\n'):
        if line.startswith('---') or not line.strip():
            continue

        parts = [p.strip() for p in line.split('|')]
        if len(parts) >= 5:
            # Extract ticket title from markdown link
            title_match = re.search(r'\[([^\]]+)\]', parts[0])
            title = title_match.group(1) if title_match else parts[0]

            root_cause = parts[3].strip() if len(parts) > 3 else ""
            details = parts[5].strip() if len(parts) > 5 else ""

            if root_cause and root_cause not in ['ROOT CAUSE', '-------------']:
                root_causes.append({
                    "ticket_title": title,
                    "root_cause": root_cause,
                    "details": details
                })

    return root_causes


async def query_similar_tickets(
    service: str,
    region: str,
    summary: str,
    top_k: int = None,
    similarity_threshold: float = None
) -> list[dict]:
    """
    Query similar historical tickets.

    Args:
        service: Service name
        region: Region code
        summary: Ticket summary/description
        top_k: Number of results to return (default from config)
        similarity_threshold: Max distance (default from config)

    Returns:
        List of similar tickets with metadata
    """
    from src.config import WORKFLOW_CONFIG

    # Use config defaults if not provided
    if top_k is None:
        top_k = WORKFLOW_CONFIG.get("rag_top_k", 3)
    if similarity_threshold is None:
        similarity_threshold = WORKFLOW_CONFIG.get("rag_similarity_threshold", 1.5)

    vectorstore = _get_vectorstore()

    if vectorstore is None:
        return []

    # Build query
    query = f"{service} {region} {summary}"

    # Search
    results = vectorstore.similarity_search_with_score(query, k=top_k)

    # Filter by threshold and extract root causes
    filtered = []
    for doc, score in results:
        if score <= similarity_threshold:
            # Extract historical root causes from content
            historical_root_causes = _extract_historical_root_causes(doc.page_content)

            filtered.append({
                "ticket_id": doc.metadata.get("ticket_id", "Unknown"),
                "title": doc.metadata.get("title", ""),
                "service": doc.metadata.get("service", ""),
                "region": doc.metadata.get("region", ""),
                "stage": doc.metadata.get("stage", ""),
                "status": doc.metadata.get("status", ""),
                "historical_root_causes": historical_root_causes,
                "similarity_score": score
            })

    print(f"[RAG] Found {len(filtered)} similar tickets (threshold={similarity_threshold})")
    return filtered


def format_historical_context(similar_tickets: list[dict]) -> str:
    """
    Format similar tickets into prompt context with historical root causes.

    Args:
        similar_tickets: List of similar ticket dicts with historical_root_causes

    Returns:
        Formatted string for LLM prompt with investigation guidance
    """
    if not similar_tickets:
        return ""

    # Collect all historical root causes
    all_root_causes = []
    for ticket in similar_tickets:
        for rc in ticket.get("historical_root_causes", []):
            if rc["root_cause"] not in [r["root_cause"] for r in all_root_causes]:
                all_root_causes.append(rc)

    # Count root cause frequency
    cause_counts = {}
    for ticket in similar_tickets:
        for rc in ticket.get("historical_root_causes", []):
            cause = rc["root_cause"]
            cause_counts[cause] = cause_counts.get(cause, 0) + 1

    # Sort by frequency
    sorted_causes = sorted(cause_counts.items(), key=lambda x: -x[1])

    context = "=== HISTORICAL ROOT CAUSE PATTERNS ===\n\n"

    if sorted_causes:
        context += "**Most Common Root Causes (from similar past incidents):**\n"
        for cause, count in sorted_causes[:5]:
            context += f"  - {cause} ({count} occurrences)\n"
            # Add details if available
            for rc in all_root_causes:
                if rc["root_cause"] == cause and rc.get("details"):
                    context += f"    Details: {rc['details']}\n"
                    break
        context += "\n"

    context += "**Similar Tickets:**\n"
    for i, ticket in enumerate(similar_tickets, 1):
        context += f"{i}. {ticket['ticket_id']} - {ticket['title']}\n"
        context += f"   Service: {ticket['service']}, Region: {ticket['region']}, Stage: {ticket['stage']}\n"
        if ticket.get("historical_root_causes"):
            causes = [rc["root_cause"] for rc in ticket["historical_root_causes"][:3]]
            context += f"   Past root causes: {', '.join(causes)}\n"
        context += "\n"

    context += """**INVESTIGATION GUIDANCE:**
Based on historical patterns, your investigation should:
1. VERIFY if current issue matches one of the common root causes above
2. Look for SPECIFIC evidence (stack traces, error messages) that confirms or rules out each pattern
3. Check for timeout exceptions, connection errors if network-related
4. Look for NullPointerException, logic errors in stack traces if code-related
5. Dig deeper if root cause category is unclear

"""
    context += "=" * 60 + "\n\n"

    return context
