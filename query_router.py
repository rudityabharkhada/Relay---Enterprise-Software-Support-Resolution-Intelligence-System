"""Choose evidence sources before running the ticket workflow."""
import re
from dataclasses import dataclass

from policy_lookup import policy_intent
from manual_sections import section_lookup
from manual_tables import table_lookup


@dataclass(frozen=True)
class QueryPlan:
    route: str
    reason: str
    policy: str | None
    technical: bool


def contextual_query(question, prior):
    text = question.strip().lower()
    if not prior:
        return text
    continuation = re.search(
        r"^(?:and\b|what about\b|how about\b|what next\b|same\b|still\b|is it\b|"
        r"that (?:didn't|did not|failed)|it (?:still|didn't|did not)|try again\b)|"
        r"\b(?:that error|same issue|still active)\b", text)
    if not continuation:
        return text
    previous = prior[-1]["result"].get("context", prior[-1]["question"]).lower()[-2500:]
    severity = r"\b(?:critical|high|medium|low|p[0-3])\b"
    if re.search(severity, text):
        previous = re.sub(severity, "", previous)
    return previous + " " + text


def plan_query(text, category, risks):
    policy = policy_intent(text)
    records = re.search(r"\b(?:accounts?|subscriptions?|tiers?|renewal|tickets?|incidents?|payments?|customer records?|"
                        r"(?:my|our) (?:plan|sla|region)|incident logs?)\b", text)
    scope = re.search(r"\b(?:my|our|this|current|active|open|resolved|unresolved|regional|list|status|"
                      r"show|check|look up|how many|customer record|the account)\b", text)
    guidance = re.search(r"\b(?:how (?:to|do|can)|explain|guide|manual|documentation|definition|procedure|"
                         r"best practices|lifecycle|what is an? |what are )", text)
    technical = category in ("Integration", "Security", "Performance", "Incident") or bool(
        re.search(r"configur|troubleshoot|policy|qualif|setup|installation|latency|throughput|integration|oauth|\bapi\b", text))
    procedure = re.search(r"\b(?:lifecycle|best practices|procedure|troubleshooting guide|definition)\b", text)
    account_specific = re.search(r"\b(?:my|our|this|current)\b", text)
    needs_records = bool(policy or (records and (scope or not guidance) and (not procedure or account_specific)))
    mixed = bool(re.search(r"configur|troubleshoot|qualif|setup|installation|latency|throughput|integration|oauth|"
                           r"\b(?:api|policy|guide|manual|documentation|authentication|limits)\b", text))
    if risks:
        return QueryPlan("Multi-agent", "Risk or handoff request requires account validation and manual evidence.", policy, technical)
    live_scope = re.search(r"\b(?:my|our|current|active|open|unresolved|regional)\b|"
                           r"\bthis (?:account|ticket|case|incident)\b", text)
    if (not live_scope or re.search(r"resolution (?:time|target)|time to resolve", text)) and (table_lookup(text) or section_lookup(text)):
        return QueryPlan("RAG", "The manual identifies the requested row and field.", None, technical)
    if (not live_scope and not policy and re.search(r"\bincidents?\b", text)
            and re.search(r"\b(?:classification|severity|lifecycle|stage|definition|procedure)\b", text)
            and re.search(r"^(?:what|which|how|describe|explain)\b", text)
            and not re.search(r"\b(?:how many|incident #?\d+|incident logs?)\b", text)):
        return QueryPlan("RAG", "The question asks for incident management guidance.", None, technical)
    wants_guidance = re.search(r"\b(?:policy|guide|manual|documentation|explain|troubleshoot)\b", text)
    if needs_records and mixed and (not policy or wants_guidance):
        return QueryPlan("Hybrid", "The request needs both structured records and documentation.", policy, technical)
    if needs_records:
        return QueryPlan("SQL", "The requested facts are available in structured records.", policy, technical)
    return QueryPlan("RAG", "Search the manuals for product or procedural guidance.", policy, technical)
