"""Select requested cells using the column layout preserved in the indexed manuals."""
import re
from difflib import SequenceMatcher
from functools import lru_cache

from compatibility import matrix_lookup
from guardrails import MANUAL_PAGES


# First-column headings distinguish data tables from diagrams laid out with spaces.
ROW_HEADERS = {
    "Software", "Component", "Parameter", "Operating System", "Metric", "Region",
    "Operation", "Header", "Aspect", "Method", "Endpoint", "Tier", "Code",
    "Error", "Error Category", "Stage", "Feature", "Severity", "Trigger", "Phase",
    "Resolution Type",
}
ALIASES = {"versions": ("version",), "version": ("versions",), "minimum": ("min",),
           "purpose": ("used for", "use of"), "cause": ("causes",),
           "target resolution time": ("resolution time", "resolution target", "time to resolve", "how long to resolve"),
           "status updates": ("status update", "update frequency", "how often"),
           "avg latency": ("average latency",),
           "solution": ("fix",), "requests/min": ("requests per minute",)}


def cells(line):
    return list(re.finditer(r"\S(?:.*?\S)?(?= {2,}|$)", line.rstrip()))


@lru_cache(maxsize=1)
def manual_rows():
    rows = []
    previous = None
    heading, headers = "", []
    for page in MANUAL_PAGES:
        if previous != (page["file"], page["page"] - 1):
            heading, headers = "", []
        previous = page["file"], page["page"]
        current = None
        for line in page["text"].splitlines():
            if not line.strip():
                continue
            parts = cells(line)
            values = [p.group() for p in parts]
            if len(parts) == 1 and re.match(r"^\d+\.\d*\s+[A-Z]", values[0]):
                heading = re.sub(r"^[.\d]+\s+", "", values[0])
                headers, current = [], None
                continue
            if len(parts) > 1 and values[0] in ROW_HEADERS and (not headers or values[0] == headers[0]):
                headers, current = values, None
                starts = [p.start() for p in parts]
            elif headers and not current and len(parts) == 1 and values[0].startswith("("):
                continue  # A qualifier beneath a column heading, e.g. Avg Latency (Global).
            elif headers and len(parts) == len(headers) and not (
                current and all(p.start() in starts for p in parts) and
                (re.fullmatch(r"\(P[0-3]\)", values[0]) or
                 (headers[0] == "Stage" and re.match(r"^\d+\.", current["values"][0])
                  and not re.match(r"^\d+\.", values[0])))):
                # Wrapped stage names and severity codes continue the previous row
                # even when the PDF has text in every column on the next line.
                current = dict(page=page, heading=heading, headers=headers,
                               values=values, lines=[" ".join(values)])
                starts = [p.start() for p in parts]
                rows.append(current)
            elif current and all(p.start() in starts for p in parts) and parts:
                for p in parts:
                    i = starts.index(p.start())
                    current["values"][i] += " " + p.group()
                current["lines"].append(" ".join(values))
            else:
                headers, current = [], None
                if re.match(r"^\s*\d+[.\d]*\s+[A-Z]", line):
                    heading = re.sub(r"^\s*[.\d]+\s+", "", line).strip()
    return rows


def mentioned(query, phrase):
    return re.search(r"(?<!\w)" + re.escape(phrase.lower()) + r"(?!\w)", query)


def normalize_product_names(query):
    # Accept word boundaries introduced inside a product name (Cent OS, Node JS).
    text = re.sub(r"\bcent[ -]?os\b", "centos", query.lower())
    text = re.sub(r"\bnode[ .-]?js\b", "node.js", text)
    return re.sub(r"\bred[ -]?hat enterprise linux\b|\brhel\b", "red hat enterprise linux", text)


def version_question(query):
    return bool(re.search(r"\bversions?\b", query, re.I) and not re.search(
        r"\b(?:error|fail\w*|conflict\w*|crash\w*|troubleshoot\w*|upgrade|downgrade|history)\b", query, re.I))


VERSION_WORDS = set(("what which is are the a an version versions of for in on at with from by "
                     "s should be i we use using do does can you tell me please show list "
                     "supported supports support compatible compatibility required requires recommended "
                     "needed need minimum install installation dependencies dependency software table "
                     "guide manual product operating system os eris according to and").split())


def version_terms(text):
    return set(re.findall(r"[a-z0-9]+", normalize_product_names(text))) - VERSION_WORDS


def version_rows():
    for row in manual_rows():
        if not any(h.lower() in {"version", "versions"} for h in row["headers"]):
            continue
        yield row
        # Dependency tables can place several named products inside one version cell.
        if row["headers"] == ["Software", "Version", "Purpose"] and len(row["lines"]) > 1:
            first = row["lines"][0].removeprefix(row["values"][0]).removesuffix(row["values"][2]).strip()
            for entry in [first, *row["lines"][1:]]:
                match = re.fullmatch(r"(.+?)\s+(\d.*)", entry)
                if match:
                    yield dict(row, values=[match[1], match[2], row["values"][2]], lines=[entry])


def resolve_version(query):
    terms = version_terms(query)
    matches = []
    for row in version_rows():
        label = normalize_product_names(row["values"][0])
        if not mentioned(query, label):
            continue
        if terms - version_terms(label + " " + row["heading"] + " " + " ".join(row["headers"])):
            continue
        dependency = row["heading"] == "Software Dependencies"
        if re.search(r"\b(?:dependencies|dependency|minimum|prerequisites?)\b", query) and not dependency:
            continue
        column = next(i for i,h in enumerate(row["headers"]) if h.lower() in {"version", "versions"})
        fields = [column] + [i for i,h in enumerate(row["headers"]) if i not in (0,column)
                             and mentioned(query, h)]
        rank = (bool(row["heading"] and mentioned(query, row["heading"])), not dependency)
        matches.append((rank, row, fields))
    if matches:
        best = max(rank for rank, _, _ in matches)
        selected = [(row, fields) for rank, row, fields in matches if rank == best]
        if len(selected) == 1:
            return cell_answer(*selected[0])


def table_lookup(query):
    matrix = matrix_lookup(query)
    if matrix:
        return matrix
    query = normalize_product_names(query)
    if re.search(r"\beris\s+(?:version\s+)?\d|compatibility matrix", query):
        return
    if version_question(query):
        return resolve_version(query)
    if re.search(r"\bhow (?:do|can|to|should)\b", query) and "table" not in query:
        return
    # Code definitions and component-by-purpose questions use the same table
    # schema even when the operator asks in prose.
    code = re.fullmatch(r"(?:what (?:does|is) |meaning of )(?:http |api |error |code )*(\d{3})(?: mean)?[ ?.]*", query)
    if code:
        for row in manual_rows():
            if row["values"][0] == code[1] and row["headers"][:3] == ["Code", "Error", "Description"]:
                return cell_answer(row, [1, 2])
    role = re.fullmatch(r"(?:which|what) (\w+) is (?:required|needed|used) for installation[ ?.]*", query)
    if role:
        candidates = [row for row in manual_rows() if row["headers"] == ["Software", "Version", "Purpose"]
                      and mentioned(row["values"][2].lower(), role[1])]
        if len(candidates) == 1:
            return cell_answer(candidates[0], [0])
    matches = []
    for row in manual_rows():
        label = row["values"][0]
        # Manuals often identify a row with both a name and a code, e.g. Low (P3).
        priority = re.fullmatch(r"(\w+) \((P[0-3])\)", label, re.I)
        labels = priority.groups() if priority else (re.sub(r"^\d+\.\s*", "", label),)
        matched = any(mentioned(query, name) for name in labels)
        if not matched and row["heading"] and mentioned(query, row["heading"]):
            # Tolerate a mistyped long row name only within the explicitly named table.
            matched = any(len(name) >= 6 and abs(len(token) - len(name)) <= 1 and
                          SequenceMatcher(None, token, name.lower()).ratio() >= 0.9
                          for name in labels for token in re.findall(r"\w+", query))
        if not matched:
            continue
        fields = [i for i, header in enumerate(row["headers"][1:], 1)
                  if any(mentioned(query, term) for term in
                         (header.lower(), *ALIASES.get(header.lower(), ())))]
        if (not fields and row["heading"] == "Response Time Commitments by Severity"
                and re.search(r"\b(?:first response|response time|response commitment)", query)):
            fields = list(range(2, len(row["headers"])))
        if fields:
            matches.append((row, fields))
    if not matches:
        return
    # Docker Compose contains Docker. Keep the more specific label at that position.
    matches = [(r, f) for r, f in matches if not any(
        r["values"][0] != other["values"][0] and
        mentioned(other["values"][0].lower(), r["values"][0]) and
        not mentioned(query.replace(other["values"][0].lower(), ""), r["values"][0])
        for other, _ in matches)]
    named = [(r, f) for r, f in matches if r["heading"] and mentioned(query, r["heading"])]
    matches = named or matches
    if len(matches) != 1:
        return
    return cell_answer(*matches[0])


def cell_answer(row, fields):
    page = row["page"]
    source = dict(title=page["file"][:-4].replace("_", " "), page=page["page"],
                  url=f"/manuals/{page['file']}#page={page['page']}", excerpt=" ".join(row["lines"]))
    value = (row["values"][fields[0]] if len(fields) == 1 else
             ", ".join(f"{row['headers'][i]} {row['values'][i]}" for i in fields))
    return source, dict(text=value, url=source["url"])

# Common ways operators request an overview of a single manual table.
# The field and all values are read from the table, including continuation pages.
OVERVIEWS = {
    "installation prerequisites": ("System Requirements", "Minimum"),
    "environment prerequisites": ("System Requirements", "Minimum"),
    "patch timeline": ("Security Patch & Update Timelines", "Total SLA"),
    "security patch timeline": ("Security Patch & Update Timelines", "Total SLA"),
    "resolution time targets": ("Resolution Time Targets", "Target Resolution Time"),
}


def overview_lookup(query):
    topic = re.sub(r"^(?:please )?(?:explain|describe|list|show(?: me)?|what (?:is|are)) (?:the )?",
                   "", query.lower()).strip(" ?.!")
    selection = OVERVIEWS.get(topic)
    if not selection:
        return []
    heading, field = selection
    results = []
    for row in manual_rows():
        if row["heading"] == heading and field in row["headers"]:
            source, citation = cell_answer(row, [row["headers"].index(field)])
            citation["text"] = f"{row['values'][0]} {citation['text']}"
            results.append((source, citation))
    return results
