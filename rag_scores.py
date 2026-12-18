"""Deterministic trace metrics for Relay's manual-grounded answer steps."""
import re

from manual_sections import section_lookup
from manual_tables import overview_lookup, table_lookup
from rag_references import DOCS, LABELS


def normalized(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


REFERENCES = {normalized(q): label for (q, _), label in zip(DOCS, LABELS, strict=True)}
DESCRIPTIONS = {
    "faithfulness": "Fraction of manual answer steps supported by a cited retrieved excerpt or a verified structured extraction.",
    "context_precision": "Fraction of retrieved passages matching both a labeled manual and the reference content criterion.",
    "context_recall": "Fraction of labeled manuals represented by at least one relevant retrieved passage.",
    "answer_relevance": "Whether the final documentation answer matches the labeled content criterion.",
    "context_utilization": "Fraction of retrieved passages supporting at least one displayed documentation step.",
}


def evaluate_rag(query, sources, steps, citations, *, documentation_only=False):
    reference = REFERENCES.get(normalized(query))
    scores = {}
    structured = overview_lookup(query)
    table = table_lookup(query)
    if table:
        structured = [*structured, table]
    section = section_lookup(query)
    if section:
        structured = [*structured, *((section[0], answer) for answer in section[1])]
    supported = 0
    used = set()
    cited_steps = {c["text"] for c in citations}
    displayed = [step for step in steps if documentation_only or step in cited_steps]
    for step in displayed:
        matches = set()
        for citation in citations:
            if citation["text"] != step or not step:
                continue
            for i, source in enumerate(sources):
                if source["url"] == citation["url"] and (step in source["excerpt"] or (source, citation) in structured):
                    matches.add(i)
        if matches:
            supported += 1
            used.update(matches)
    if displayed:
        scores["faithfulness"] = supported / len(displayed)
    if sources:
        scores["context_utilization"] = len(used) / len(sources)
    if reference:
        manuals, pattern = reference
        relevant = [s for s in sources if s["title"] in manuals and re.search(pattern, s["excerpt"], re.I)]
        scores["context_precision"] = len(relevant) / len(sources) if sources else 0.0
        scores["context_recall"] = len({s["title"] for s in relevant}) / len(set(manuals))
        scores["answer_relevance"] = float(bool(re.search(pattern, " ".join(displayed), re.I)))
    return scores, {"evaluator": "relay-extractive-v1", "reference": "Relay/Documentation quality" if reference else "unlabeled",
                    "retrieved_passages": len(sources), "documentation_steps": len(displayed)}
