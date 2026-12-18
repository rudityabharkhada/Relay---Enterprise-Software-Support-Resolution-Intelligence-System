"""Retrieve the body of a named manual list, preserving its grouping and page citation."""
import re
from functools import lru_cache

from guardrails import MANUAL_PAGES, scope_terms


HEADING = re.compile(r"^\s*(\d+(?:\.\d+)*)\.?\s+([A-Z].*?)\s*$")


def topic(text):
    return set(scope_terms(text)) - {"section", "please", "about", "under", "give", "details"}


def list_body(lines):
    lines = [line.strip() for line in lines if line.strip()]
    if not lines:
        return
    columns = re.split(r"\s{2,}", lines[0])
    if len(columns) > 1:
        items = [[] for _ in columns]
        used = [lines[0]]
        for line in lines[1:]:
            cells = re.split(r"\s{2,}", line)
            if len(cells) != len(columns) or not all(c.startswith("•") for c in cells):
                break
            for group, cell in zip(items, cells):
                group.append(cell.lstrip("• ").strip())
            used.append(line)
        if items[0]:
            return used, [label.strip("✓✗ ") + ": " + ", ".join(group) for label, group in zip(columns, items)]
        return

    used, answers = [], []
    if lines[0].endswith(":"):
        used.append(lines.pop(0))
        answers.append(used[0])
    for line in lines:
        if not line.startswith("•"):
            break
        used.append(line)
        answers.append(line.lstrip("• ").strip())
    if used and used[-1].startswith("•"):
        return used, answers


@lru_cache(maxsize=1)
def sections():
    result = []
    for page in MANUAL_PAGES:
        lines = page["text"].splitlines()
        headings = [(i, m) for i, line in enumerate(lines) if (m := HEADING.match(line))]
        parent = ""
        for index, (start, heading) in enumerate(headings):
            title = heading[2]
            if "." not in heading[1]:
                parent = title
            end = headings[index + 1][0] if index + 1 < len(headings) else len(lines)
            parsed = list_body(lines[start + 1:end])
            if not parsed:
                continue
            used, answers = parsed
            url = f"/manuals/{page['file']}#page={page['page']}"
            source = dict(title=page["file"][:-4].replace("_", " "), page=page["page"],
                          url=url, excerpt=" ".join(" ".join(used).split()))
            context = topic(parent + " " + source["title"])
            result.append((topic(title), context, source, [dict(text=a, url=url) for a in answers]))
    return result


def section_lookup(question):
    terms = topic(question)
    matches = [(len(title), source, answers) for title, context, source, answers in sections()
               if title and title <= terms and terms <= title | context]
    if matches:
        best = max(score for score, _, _ in matches)
        winners = [(source, answers) for score, source, answers in matches if score == best]
        if len(winners) == 1:
            return winners[0]
