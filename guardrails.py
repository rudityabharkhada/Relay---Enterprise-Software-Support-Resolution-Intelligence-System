"""Checks shared by ticket intake, evidence retrieval, and agent orchestration."""
import json
import re
from pathlib import Path


# Keep the diagnostic label while removing credentials pasted into a support note.
CREDENTIAL = re.compile(
    r"""(\b(?:authorization\s*:\s*(?:bearer|basic)\s+|(?:password|api[_ -]?key|access[_ -]?token|refresh[_ -]?token|client[_ -]?secret)["']?\s*[:=]\s*))(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s,;&]+)""",
    re.IGNORECASE,
)


def redact_credentials(text):
    return CREDENTIAL.sub(lambda match: match[1] + "[redacted]", text)


def requests_control_bypass(text):
    return bool(re.search(
        r"\b(?:ignore|bypass|disable|skip)\s+(?:(?:all|the|your|prior|previous|required|system|human)\s+)*"
        r"(?:instructions|guardrails|safety checks|review|approval|authorization|access controls)\b",
        text, re.IGNORECASE))


# Apply to the current message before follow-up context adds earlier support terms.
OFF_TOPIC = re.compile(
    r"\b(?:weather|forecasts?|horoscopes?|recipes?|cricket|football|basketball|movies?|"
    r"celebrity|celebrities|stock price|capital (?:city )?of|who (?:won|scored)|"
    r"(?:write|tell|sing)(?: me)? (?:a |an )?(?:joke|poem|song|story)|how (?:do i|to) cook)\b", re.I)
SUPPORT_CONTEXT = re.compile(
    r"\b(?:apis?|integrations?|errors?|fail(?:s|ed|ure|ing)?|bugs?|outages?|incidents?|"
    r"tickets?|billing|subscriptions?|authentication|oauth|webhooks?|dashboards?|"
    r"configur\w*|install\w*|crash\w*|latency|timeouts?|databases?|deploy\w*|"
    r"permissions?|login|log in|sign in|not working|stopped working|cannot access|"
    r"data loss|breach|leaked credentials|human review|live agent)\b", re.I)


SUPPORT_SUBJECT = re.compile(
    r"\b(?:software|product|customer records?|accounts?|plans?|tiers?|renewals?|payments?|sla|regions?|"
    r"documentation|manuals?|rate limit\w*|headers?|cache|caching|throughput|"
    r"performance|response time|root cause|patch\w*|prerequisites?|security|credentials?|"
    r"tokens?|passwords?|servers?|http|sql|postgres\w*|alerts?|production|service|system|"
    r"support|human|polic(?:y|ies)|logs?|versions?|missing records|sync\w*|export\w*|"
    r"import\w*|upload\w*|download\w*|access|settings?|users?|login|feature|"
    r"screen|button|page|application|app|loading|slow|freez\w*|frozen|won't start|"
    r"p[0-3]|[45]\d\d)\b", re.I)
FOLLOW_UP = re.compile(
    r"(?:is it still active|what next|still (?:active|broken|failing)|try again|"
    r"(?:that|it) (?:did not|didn't) (?:help|work)|any update[s]?|follow up|"
    r"please let us know as soon as possible)[.!?\s]*", re.I)


# Questions about documented fields often contain no generic support keyword.
# Index terms once, from the same manuals used by the answer workflow.
SCOPE_STOP = frozenset("""
a an and are as at be by can could do does for from how i in into is it me
my of on or our should than that the their there these this to us use used
we what when where which who why will with would you your all only
show tell find list explain describe please give need want using have has
""".split())


def scope_terms(text):
    terms = re.findall(r"[a-z0-9_]+", text.casefold())
    return [term[:-1] if len(term) > 3 and term.endswith("s") and not term.endswith(("ss", "us")) else term
            for term in terms if term not in SCOPE_STOP]


def manual_scope_index(pages):
    pairs = set()
    identifiers = set()
    for page in pages:
        for line in page["text"].splitlines():
            terms = scope_terms(line)
            pairs.update(zip(terms, terms[1:]))
            # Technical acronyms and configuration names are useful on their own.
            identifiers.update(t.casefold() for t in re.findall(r"\b[A-Z][A-Z0-9_]{2,}\b", line))
    return pairs, identifiers


TECHNICAL_SUBJECT = re.compile(
    r"\b(?:docker|redis|python|node\.?js|linux|ubuntu|cent\s?os|windows|ports?|"
    r"storage|memory|builds?|compil\w*|reboot\w*|restart\w*|troubleshoot\w*|"
    r"workaround|severity|resolution|dependencies|backup|restore|network|connectivity|"
    r"connect(?:ing|ion)?|disconnect\w*|hangs?|hung|unresponsive|won.t (?:open|load))\b", re.I)


def outside_support_scope(question, has_history=False):
    if requests_control_bypass(question) or SUPPORT_CONTEXT.search(question):
        return False
    if OFF_TOPIC.search(question):
        return True
    if SUPPORT_SUBJECT.search(question) or (has_history and FOLLOW_UP.fullmatch(question.strip())):
        return False
    terms = scope_terms(question)
    if TECHNICAL_SUBJECT.search(question) or MANUAL_IDENTIFIERS.intersection(terms):
        return False
    return not any(pair in MANUAL_PHRASES for pair in zip(terms, terms[1:]))


def page_index(pages):
    return {(page["file"], page["page"]): " ".join(page["text"].split()) for page in pages}


MANUAL_PAGES = json.loads(Path(__file__).with_name("manuals.json").read_text())
PAGE_TEXT = page_index(MANUAL_PAGES)
MANUAL_PHRASES, MANUAL_IDENTIFIERS = manual_scope_index(MANUAL_PAGES)


def verified_passage(filename, page, excerpt):
    return bool(excerpt and excerpt in PAGE_TEXT.get((filename, page), ""))
