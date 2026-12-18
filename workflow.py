"""Local plan-act-check workflow. Each turn records the evidence behind its decision."""
from observability import observation
import policy_lookup
import re
from guardrails import MANUAL_PAGES as PAGES, redact_credentials
from manual_tables import version_question
from orchestration import coordinate_turn, assess, classify




def matching_tickets(db, account_id, text, current_ticket):
    clauses = ["customer_id=?", "ticket_id!=?"]
    values = [account_id, current_ticket or -1]
    for severity in ("Critical","High","Medium","Low"):
        if re.search(r"\b"+severity.lower()+r"\b",text):
            clauses.append("severity_level=?")
            values.append(severity)
            break
    if re.search(r"unresolved|open|active",text):
        clauses.append("ticket_status!='Resolved'")
    elif "resolved" in text:
        clauses.append("ticket_status='Resolved'")
    age = re.search(r"(?:beyond|over|older than) (\d{1,4}) hours?",text)
    if age:
        clauses.append("created_at < CURRENT_TIMESTAMP + CAST(? AS INTERVAL)" if getattr(db, "postgres", False)
                       else "created_at < datetime('now', ?)")
        values.append("-"+age.group(1)+" hours")
    query = "SELECT ticket_id,subject,severity_level,ticket_status FROM support_tickets WHERE "
    return [dict(row) for row in db.execute(query+" AND ".join(clauses)+" ORDER BY ticket_id DESC",values)]

def account_answer(account, text):
    fields = [
        (r"renewal|renew", "renewal_date"), (r"\bregion\b", "region"),
        (r"\b(?:plan|tier)\b", "subscription_tier"),
        (r"\bsla\b", "sla_level"),
        (r"account status|account active|account suspended", "account_status"),
    ]
    values = [str(account[key]) for pattern, key in fields if re.search(pattern, text)]
    if values:
        return ", ".join(values)
    return (f"{account['company_name']} has an {account['account_status'].lower()} "
            f"{account['subscription_tier']} subscription with {account['sla_level']} support "
            f"in {account['region']}. Renewal date: {account['renewal_date']}.")


def run(db, question, account_id, prior, ticket_id=None, *, recorded_severity=None, retrieval=None):
    question = redact_credentials(question)
    turn = coordinate_turn(db, question, account_id, prior, ticket_id, recorded_severity)
    if retrieval is not None and "answer_context" in turn:
        retrieval["sources"] = turn["answer_context"]
        retrieval["query"] = turn["text"]
    text, category, plan = turn["text"], turn["category"], turn["plan"]
    route, facts, sources = turn["route"], turn["facts"], turn["sources"]
    confidence, severity, reasons = turn["confidence"], turn["severity"], turn["reasons"]
    policy, trace = plan.policy, [e["detail"] for e in turn["events"]]
    answer = turn["answer"]
    steps = []
    policy_rules = []
    missing_version = plan.route == "RAG" and version_question(text) and not answer
    evidence_gap = plan.route == "RAG" and not answer and not facts
    if reasons and not evidence_gap:
        steps.append("Send the case history and evidence to the assigned team. Record the impact, affected version and time first observed.")
    if facts:
        a = facts["account"]
        if not policy and (route == "Hybrid" or not (reasons or re.search(r"\b(?:incidents?|tickets?)\b", text))):
            steps.append(account_answer(a, text))
        if policy:
            policy_rules = facts["policy_rules"]
            steps.extend(policy_lookup.describe(rule) for rule in policy_rules)
            if not policy_rules:
                steps.append("No matching structured policy rule was found for this request.")
            trace.append(f"SQL policy lookup returned {len(policy_rules)} matching rules.")
        if "incident" in text or reasons:
            active = [i for i in facts["incidents"] if i["resolution_status"]!="Resolved"]
            steps.append("Active regional incidents: " + (", ".join(f"#{i['incident_id']} {i['incident_type']} ({i['severity']})" for i in active) or "none recorded") + ".")
        if "ticket" in text and (not policy or re.search(r"list|show .*tickets|how many", text)):
            arguments = {"customer_id": account_id, "query": redact_credentials(text), "exclude_ticket_id": ticket_id}
            with observation("search_tickets", "tool", input_text=arguments) as call:
                matches = matching_tickets(db, account_id, text, ticket_id)
                call["output"] = {"match_count": len(matches)}
            facts["matching_tickets"] = matches
            steps.append(f"{len(matches)} matching account tickets. " + ("" if "how many" in text else ", ".join(f"#{t['ticket_id']} ({t['ticket_status']})" for t in matches[:6])))
    if answer:
        steps.extend(item["text"] for item in answer)
    elif missing_version:
        steps.append("I couldn’t verify the requested version in the support manuals.")
    elif evidence_gap:
        steps.append("I couldn’t verify that answer in the support manuals.")
    elif route != "SQL" and not policy_rules:
        steps.append("The retrieved manuals did not provide an answer. Collect the exact error and product version for the reviewer.")
    if evidence_gap:
        sources = []
    if plan.route == "RAG" and not reasons and answer:
        cited_urls = {item["url"] for item in answer}
        sources = [source for source in sources if source["url"] in cited_urls]
    references = policy_lookup.references(policy_rules)
    if not sources and not references and not policy and not evidence_gap:
        references = [dict(title="SLA Support Operation Policy",page=1,url="/manuals/SLA_Support_Operation_Policy.pdf#page=1")]
    handoff = None
    if reasons:
        handoff = dict(ticket_id=ticket_id, customer_id=account_id, question=question,
                       previous_turn_ids=[row["id"] for row in prior if "id" in row],
                       team="Security" if category == "Security" else "Engineering",
                       severity=severity, confidence=confidence, reasons=reasons,
                       evidence_urls=list(dict.fromkeys(source["url"] for source in sources + references)))
    return dict(orchestration_engine="langgraph",agent_events=turn["events"],handoff=handoff,planned_route=plan.route,answer_citations=answer,references=references,context=text[-3000:],category=category,route=route,severity=severity,confidence=confidence,reasons=reasons,steps=steps,sources=sources,validation=facts,trace=trace)
