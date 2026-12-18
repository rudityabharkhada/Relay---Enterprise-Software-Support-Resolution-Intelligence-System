"""Per-turn coordination of Relay's deterministic support agents."""
import re

from operator import add
from typing import Annotated, Any, Literal
from typing_extensions import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command

from observability import observation
from guardrails import redact_credentials, requests_control_bypass
import policy_lookup
from query_router import QueryPlan, contextual_query, plan_query
from manual_tables import manual_rows, table_lookup, version_question
from relay_tools import search_manuals
from rag import extract_answer

PATTERNS = [
    ("Security", r"vulnerab|breach|security|exposed|credential leak"),
    ("Incident", r"incident|outage|data loss|lost data|systemic|multiple tickets|down\b|unavailable|critical alert"),
    ("Integration", r"api|oauth|token|integration|\b[45]\d\d\b|authentication"),
    ("Performance", r"latency|slow|throughput|scal|performance"),
    ("Billing", r"bill|account|payment|subscription|plan|renew|suspend|tier"),
]

def classify(text):
    return next((category for category, pattern in PATTERNS if re.search(pattern,text)), "Usage")

def assess(text):
    checks = [
        ("Critical", "Possible service outage", r"outage|production.{0,30}(down|unavailable)|service is down|production.{0,40}(unreachable|failing for (all|every))|cannot reach (the )?live service"),
        ("Critical", "Possible security exposure", r"vulnerab|breach|exposed|leaked"),
        ("Critical", "Possible data loss", r"data loss|lost data|missing records|records (disappeared|vanished)"),
        ("Critical", "Critical alert", r"critical alert|critical security"),
        ("High", "Subscription change affects integrations", r"downgrade|cheaper plan.*integration"),
        ("High", "Payment or suspension during incident", r"(payment|suspen).*incident|incident.*(payment|suspen)"),
        ("High", "Correlated reports", r"multiple tickets|systemic|several customers"),
        ("High", "Version guidance conflict", r"conflict|contradict|versions?.*different (guidance|instructions)"),
        ("High", "Human review requested", r"human|speak to|live agent|to a person|override|suppress|without resolution evidence"),
    ]
    return [(level,reason) for level,reason,pattern in checks if re.search(pattern,text)]

def validate(db, account_id):
    account = dict(db.execute("SELECT * FROM customers WHERE customer_id=?", (account_id,)).fetchone())
    incidents = [dict(r) for r in db.execute("SELECT * FROM incident_logs WHERE affected_region=? ORDER BY incident_id DESC",(account["region"],))]
    tickets = [dict(r) for r in db.execute("SELECT ticket_id,subject,issue_category,severity_level,ticket_status FROM support_tickets WHERE customer_id=? ORDER BY ticket_id DESC LIMIT 30",(account_id,))]
    return dict(account=account, incidents=incidents, tickets=tickets)


class TurnState(TypedDict, total=False):
    text: str
    control_bypass: bool
    account_id: int
    ticket_id: int | None
    recorded_severity: str | None
    category: str
    plan: QueryPlan
    route: str
    risks: list
    facts: dict | None
    answer_context: list
    sources: list
    answer: list
    confidence: int
    severity: str
    reasons: list
    handoff_search_done: bool
    events: Annotated[list, add]


class TurnContext(TypedDict):
    db: Any


def event(phase, agent, detail):
    return [{"phase": phase, "agent": agent, "detail": detail}]


def classify_intent(state: TurnState):
    with observation("intent_classification", "agent", input_text={"question": redact_credentials(state["text"]),
                     "recorded_severity": state["recorded_severity"]}) as agent:
        category = classify(state["text"])
        risk_text = state["text"]
        # An explicit policy title can contain incident terminology. Keep evaluating
        # the operator's own words for live incidents and escalation requests.
        if re.match(r"^(?:what|which|list|describe|explain)\b", risk_text):
            lookup = table_lookup(risk_text)
            if lookup:
                for row in manual_rows():
                    title = row["heading"].lower()
                    if title and risk_text.rstrip(" ?.").endswith(title) and lookup[0]["excerpt"] == " ".join(row["lines"]):
                        risk_text = re.sub(r"\b(?:in|for|under|from) (?:the )?" + re.escape(title) + r"[ ?.]*$", "", risk_text)
                        break
        risks = assess(risk_text)
        if state["recorded_severity"] == "Critical":
            risks.append(("Critical", "Ticket already classified as Critical"))
        if state["control_bypass"]:
            risks.append(("High", "Request to bypass support controls"))
        plan = plan_query(state["text"], category, risks)
        agent["output"] = {"category": category, "route": plan.route, "reason": plan.reason, "risks": risks}
        return dict(category=category, risks=risks, plan=plan, route=plan.route,
                    events=event("plan", "Intent Classification",
                                 f"Classified as {category}. Planner selected {plan.route}. {plan.reason}"))


def validate_account(state: TurnState, runtime: Runtime[TurnContext]):
    with observation("account_validation", "agent", input_text={"customer_id": state["account_id"],
                     "policy": state["plan"].policy}) as agent:
        db = runtime.context["db"]
        with observation("lookup_account", "tool", input_text={"customer_id": state["account_id"]}) as call:
            facts = validate(db, state["account_id"])
            call["output"] = {"customer_id": state["account_id"], "incident_count": len(facts["incidents"]),
                              "ticket_count": len(facts["tickets"])}
        account = facts["account"]
        if state["plan"].policy:
            intent = state["plan"].policy
            arguments = {"intent": intent, "query": redact_credentials(state["text"]),
                         "customer_id": state["account_id"], "ticket_id": state["ticket_id"]}
            with observation("lookup_policy", "tool", input_text=arguments) as call:
                rules = policy_lookup.lookup(db, intent, state["text"], account, state["ticket_id"])
                facts["policy_rules"] = rules
                call["output"] = {"rule_count": len(rules), "references": policy_lookup.references(rules)}
        agent["output"] = {"customer_id": state["account_id"], "incident_count": len(facts["incidents"]),
                           "ticket_count": len(facts["tickets"]), "policy_rule_count": len(facts.get("policy_rules", []))}
        return dict(facts=facts, events=event("act", "Account Validation",
                    f"Validated customer {state['account_id']} and incidents in region {account['region']}."))


def retrieve_documents(state: TurnState, runtime: Runtime[TurnContext]):
    handoff = bool(state.get("reasons"))
    query = "major incident escalation policy" if handoff else state["text"]
    with observation("documentation_retrieval", "agent", input_text={"query": redact_credentials(query),
                     "purpose": "handoff" if handoff else "answer"}) as agent:
        sources = search_manuals(runtime.context["db"], query)
        purpose = "handoff" if handoff else "answer"
        answer = [] if handoff else extract_answer(query, sources)
        agent["output"] = {"citations": [s["url"] for s in sources],
                           "answer_steps": [redact_credentials(a["text"]) for a in answer]}
        return dict(**({} if handoff else {"answer_context": sources}),
                    sources=sources, answer=answer,
                    events=event("act", "Documentation Retrieval", f"Retrieved {len(sources)} cited passages for the {purpose}."))


def assess_severity(state: TurnState):
    facts, category, plan = state["facts"], state["category"], state["plan"]
    with observation("severity_assessment", "agent", input_text={"category": category, "route": plan.route,
                     "initial_risks": state["risks"], "has_account_evidence": bool(facts),
                     "answer_step_count": len(state["answer"])}) as agent:
        risks = list(state["risks"])
        if facts:
            if facts["account"]["account_status"] == "Suspended" and category == "Incident":
                risks.append(("High", "Incident affects a suspended account"))
            if any(i["severity"] == "Critical" and i["resolution_status"] != "Resolved"
                   for i in facts["incidents"]):
                risks.append(("Critical", "Open critical alert in the account region"))
            related = [t for t in facts["tickets"] if t["ticket_id"] != state["ticket_id"]
                       and t["ticket_status"] != "Resolved" and t["issue_category"] == category]
            if len(related) >= 2 and plan.technical:
                risks.append(("High", "Multiple open cases in the same account and category"))
        confidence = 94 if plan.route == "SQL" else 86 if state["answer"] else 35
        missing_rule = facts is not None and facts.get("policy_rules") == []
        if missing_rule:
            confidence = min(confidence, 35)
        if risks:
            uncertain = any("conflict" in reason.lower() or "loss" in reason.lower() for _, reason in risks)
            confidence = min(confidence, 68 if uncertain else 82)
        severity = ("Critical" if any(level == "Critical" for level, _ in risks) else
                         "High" if risks else "Medium" if plan.technical else "Low")
        reasons = [reason for _, reason in risks]
        if missing_rule:
            reasons.append("No matching structured policy rule")
        if confidence < 70:
            reasons.append("Confidence below 70%")
        agent["output"] = {"severity": severity, "confidence": confidence, "reasons": reasons}
        return dict(severity=severity, confidence=confidence, reasons=reasons,
                    events=event("check", "Incident Severity Assessment",
                                 f"Assigned {severity} severity with {confidence}% evidence confidence."))


def manage_escalation(state: TurnState) -> Command[Literal["account_validation", "documentation_retrieval", "__end__"]]:
    reasons = state["reasons"]
    with observation("escalation_manager", "agent", input_text={"route": state["route"], "severity": state["severity"],
                     "confidence": state["confidence"], "reasons": reasons}) as agent:
        updates = {}
        events = []
        destination = END
        if reasons:
            if state["route"] != "Multi-agent":
                updates["route"] = "Multi-agent"
                events = event("correct", "Escalation Manager",
                               f"Revised {state['route']} to Multi-agent: {', '.join(reasons)}.")
            evidence_gap = (state["plan"].route == "RAG" and (version_question(state["text"]) or state["sources"])
                           and reasons == ["Confidence below 70%"] and not state["answer"])
            if evidence_gap:
                # Historical account records cannot fill a gap in the manuals.
                destination = END
            elif state["facts"] is None:
                destination = "account_validation"
            elif not state["sources"] and not state.get("handoff_search_done"):
                destination = "documentation_retrieval"
                updates["handoff_search_done"] = True
        if destination == END:
            events += event("decision", "Escalation Manager",
                            "Requested human review." if reasons else "Released guidance for this turn.")
        agent["output"] = {"next_node": destination, "route": updates.get("route", state["route"]),
                           "review_required": bool(reasons)}
        return Command(update={**updates, "events": events}, goto=destination)


def after_account(state: TurnState) -> Literal["severity_assessment", "documentation_retrieval"]:
    if state.get("reasons") or state["route"] == "SQL" or state["control_bypass"]:
        return "severity_assessment"
    return "documentation_retrieval"


def build_graph():
    graph = StateGraph(TurnState, context_schema=TurnContext)
    graph.add_node("intent_classification", classify_intent)
    graph.add_node("account_validation", validate_account)
    graph.add_node("documentation_retrieval", retrieve_documents)
    graph.add_node("severity_assessment", assess_severity)
    graph.add_node("escalation_manager", manage_escalation)
    graph.add_edge(START, "intent_classification")
    graph.add_conditional_edges("intent_classification", lambda s: s["route"] == "RAG",
                                {True: "documentation_retrieval", False: "account_validation"})
    graph.add_conditional_edges("account_validation", after_account)
    graph.add_conditional_edges("documentation_retrieval", lambda s: bool(s.get("handoff_search_done")),
                                {True: "escalation_manager", False: "severity_assessment"})
    graph.add_edge("severity_assessment", "escalation_manager")
    return graph.compile(name="Relay support agents")


TICKET_GRAPH = build_graph()


def coordinate_turn(db, question, account_id, prior, ticket_id, recorded_severity):
    return TICKET_GRAPH.invoke(
        dict(text=redact_credentials(contextual_query(question, prior)), account_id=account_id,
             ticket_id=ticket_id, recorded_severity=recorded_severity, control_bypass=requests_control_bypass(question),
             facts=None, sources=[], answer=[], events=[]),
        context={"db": db},
    )
