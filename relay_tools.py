"""Manual search used by both ticket agents and the stdio MCP server."""
from guardrails import redact_credentials
from observability import observation
from vector_store import search


def search_manuals(db, query):
    with observation("search_manuals", "tool", input_text={"query": redact_credentials(query)}) as call:
        sources = search(db, query)
        call["output"] = {"passage_count": len(sources),
                          "citations": list(dict.fromkeys(s["url"] for s in sources))}
        return sources
