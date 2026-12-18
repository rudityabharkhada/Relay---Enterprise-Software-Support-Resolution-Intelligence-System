"""Resolve ERIS dependency questions against the installation guide's matrix."""
import re

from guardrails import MANUAL_PAGES


def read_matrix():
    for page in MANUAL_PAGES:
        if page["file"] != "Product_Installation_Setup_Guide.pdf":
            continue
        lines = iter(page["text"].splitlines())
        for line in lines:
            columns = re.split(r"\s{2,}", line.strip())
            if columns[0] != "ERIS Version":
                continue
            rows = {}
            for line in lines:
                if not line.strip():
                    continue
                cells = re.split(r"\s{2,}", line.strip())
                if len(cells) != len(columns) or not re.fullmatch(r"\d+\.\d+\.x", cells[0]):
                    break
                rows[cells[0]] = dict(zip(columns, cells))
            return page, rows
    return None, {}


PAGE, ROWS = read_matrix()


def matrix_lookup(query):
    versions = set(re.findall(r"\b\d+\.\d+\.x\b", query.lower()))
    if len(versions) != 1 or not re.search(r"\b(?:eris|compatibility matrix)\b", query, re.I):
        return
    version = versions.pop()
    row = ROWS.get(version)
    if not row:
        return
    columns = [name for name in row if name != "ERIS Version" and
               re.search(r"\b" + re.escape(name) + r"\b", query, re.I)]
    if len(columns) != 1:
        return
    name = columns[0]
    excerpt = " ".join(row.values())
    source = dict(title=PAGE["file"][:-4].replace("_", " "), page=PAGE["page"],
                  url=f"/manuals/{PAGE['file']}#page={PAGE['page']}", excerpt=excerpt)
    values = row[name].replace(", ", " or ")
    return source, dict(text=f"ERIS {version} supports {name} {values}.", url=source["url"])
