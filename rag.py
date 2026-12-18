"""Build page-cited, extractive answers from Relay's retrieved manual passages."""
import re

from guardrails import MANUAL_PAGES
from manual_sections import section_lookup
from manual_tables import manual_rows, mentioned, overview_lookup, table_lookup
from vector_store import definition_passages, words


def table_citation(query, sources):
    lookup = table_lookup(query)
    if lookup:
        row, citation = lookup
        if any(s["url"] == row["url"] and row["excerpt"] in s["excerpt"] for s in sources):
            return citation


def focused_passage(query, sources):
    """Rank individual source paragraphs for a single factual question."""
    terms = words(query)
    # A generic field (port, default, status) cannot establish which product
    # the question is about. Require its subject in each candidate answer.
    field_request = re.search(r"\b(?:port|default|threshold|status|minimum|maximum)\b", query, re.I)
    subject = terms - set("port default threshold status minimum maximum value used use setting settings "
                          "number software product manual table according running runs run".split())
    headers = {" ".join(row["headers"]) for row in manual_rows()}
    best, best_score = None, (0, 0)
    for source in sources:
        page = next((p for p in MANUAL_PAGES if
                     source["url"] == f"/manuals/{p['file']}#page={p['page']}"), None)
        if not page:
            continue
        for paragraph in re.split(r"\n\s*\n|\s*•\s*", page["text"]):
            normalized = " ".join(paragraph.split())
            for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", normalized):
                if sentence not in source["excerpt"] or not sentence or sentence in headers:
                    continue
                # Section titles are retrieval cues, not factual answers.
                if (re.match(r"^\d+[.\d]*\s+[A-Z]", sentence)
                        or not words(sentence) - terms or len(sentence.split()) < 3):
                    continue
                sentence_terms = words(sentence)
                if field_request and not subject.issubset(sentence_terms):
                    continue
                overlap = len(terms & sentence_terms)
                score = (overlap, overlap / max(1, len(words(sentence))))
                if score > best_score:
                    best_score = score
                    best = {"text": sentence, "url": source["url"]}
    return [best] if best else []


def extract_answer(query, sources):
    overview = [answer for row, answer in overview_lookup(query) if row in sources]
    if overview:
        return overview
    direct = table_citation(query, sources)
    if direct:
        return [direct]
    section = section_lookup(query)
    if section and section[0] in sources:
        return section[1]
    definition = definition_passages(query)
    if definition and definition == sources:
        return [dict(text=s["excerpt"], url=s["url"]) for s in definition]
    # A named table and field require an identifiable row. A passage containing
    # the headings alone cannot establish the requested value.
    if any(row["heading"] and mentioned(query.lower(), row["heading"])
           and any(mentioned(query.lower(), h) for h in row["headers"][1:])
           for row in manual_rows()):
        return []
    if re.match(r"\s*(?:what (?:is|does|port|threshold|value)|which (?:port|version)|where (?:is|can)|when |how (?:many|much|long))",
                query, re.I):
        return focused_passage(query, sources)
    terms = words(query)
    # Instructions often have a specific bullet inside a much larger passage.
    # Prefer it when it covers all the requested concepts.
    if query.lower().startswith("how ") and terms:
        for source in sources:
            for bullet in source["excerpt"].split("•")[1:]:
                text = bullet.strip()
                if text and terms <= words(text):
                    return [dict(text=text, url=source["url"])]
    answer = []
    for source in sources:
        excerpt = source["excerpt"]
        # Keep table headers and rows together. For prose and lists, select the
        # most relevant contiguous span so its citation can be checked verbatim.
        spans = [part.strip() for part in re.split(r"\s+•\s+|(?<=[.!?])\s+(?=[A-Z])", excerpt)]
        candidates = [part for part in spans if len(part.split()) >= 4]
        if not candidates:
            candidates = [excerpt]
        best = max(candidates, key=lambda part: len(terms & words(part)))
        if not terms & words(best):
            continue
        # Lists sometimes put the matching heading before several short items.
        if "•" in excerpt and terms & words(spans[0]) and len(terms & words(spans[0])) >= len(terms & words(best)):
            best = excerpt
        if best and not best.endswith(":") and not any(item["text"] == best for item in answer):
            answer.append({"text": best, "url": source["url"]})
    return answer


def verified_quotes(quotes, sources):
    answer = []
    if isinstance(quotes, list):
        for quote in quotes:
            if not isinstance(quote, str) or len(quote.strip()) < 12:
                continue
            quote = quote.strip()
            source = next((source for source in sources if quote in source["excerpt"]), None)
            if source and not any(item["text"] == quote for item in answer):
                answer.append({"text": quote, "url": source["url"]})
    return answer[:3]
