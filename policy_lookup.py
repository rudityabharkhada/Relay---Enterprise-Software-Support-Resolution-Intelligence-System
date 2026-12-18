"""Parameterized lookups for the policy rules used in support answers."""
import re

SEVERITIES = {"critical": "Critical", "p0": "Critical", "high": "High", "p1": "High",
              "medium": "Medium", "p2": "Medium", "low": "Low", "p3": "Low"}


def policy_intent(text):
    if re.search(r"escalation (rules?|triggers?|criteria|thresholds?|policy)|when (?:should|do|must|will) .*escalat", text):
        return "escalation"
    timing = re.search(r"sla|response time|first response|response target|deadline|how (?:long|quickly|soon)|timeline|patch window", text)
    if timing and re.search(r"patch|security|vulnerab", text) and re.search(r"\b(?:critical|high|medium|low|p[0-3])\b|security policy", text):
        return "security"
    if timing and re.search(r"\bsla\b|first response|response time", text):
        if re.search(r"\b(?:critical|high|medium|low|p[0-3]|basic|enhanced|priority|enterprise|my|our|this|account|ticket)\b", text):
            return "support"
    return None


def lookup(db, intent, text, account, ticket_id):
    if intent == "escalation":
        rows = db.execute("""SELECT r.*, d.source_file FROM policy_escalation_rules r
            JOIN policy_documents d USING(policy_id) ORDER BY trigger_code""")
        return [dict(row) for row in rows]

    severities = [SEVERITIES[word] for word in re.findall(r"\b(?:critical|high|medium|low|p[0-3])\b", text)]
    if not severities and ticket_id and re.search(r"\b(?:this|current) (?:ticket|case)\b", text):
        ticket = db.execute("SELECT severity_level FROM support_tickets WHERE ticket_id=? AND customer_id=?",
                            (ticket_id, account["customer_id"])).fetchone()
        if ticket:
            severities = [ticket["severity_level"]]
    params = []
    if intent == "support":
        query = """SELECT r.*, d.source_file FROM policy_sla_response r
            JOIN policy_documents d USING(policy_id) WHERE r.sla_level=?"""
        tier_names = r"(basic|enhanced|priority|enterprise)"
        tier = re.search(r"\b" + tier_names + r"\s+(?:support|tier|sla)\b", text)
        if not tier:
            tier = re.search(r"\b(?:for|on|tier)\s+" + tier_names + r"\b(?!\s+(?:account|subscription|plan))", text)
        params.append(tier[1].title() if tier else account["sla_level"])
    else:
        query = """SELECT r.*, d.source_file FROM policy_security_response r
            JOIN policy_documents d USING(policy_id) WHERE 1=1"""
    if severities:
        query += " AND r.severity_level IN (" + ",".join("?" for _ in severities) + ")"
        params.extend(severities)
    query += " ORDER BY CASE severity_level WHEN 'Critical' THEN 0 WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END"
    return [dict(row) for row in db.execute(query, params)]


def describe(rule):
    if "first_response_minutes" in rule:
        return f"{rule['sla_level']} support, {rule['severity_level']} severity: first response within {rule['first_response_minutes']} minutes."
    if "response_under_minutes" in rule:
        return (f"{rule['severity_level']} security issue: respond in under {rule['response_under_minutes']} minutes. "
                f"Total patch deadline: under {rule['total_patch_under_hours']} hours.")
    condition = rule["trigger_condition"]
    if rule["sla_threshold_percent"] is not None:
        condition += f" ({rule['sla_threshold_percent']}% of SLA)"
    action = rule["required_action"]
    if rule["action_within_minutes"]:
        action += f" within {rule['action_within_minutes']} minutes"
    return f"{condition}: {action}."


def references(rules):
    pages = {}
    for rule in rules:
        filename = rule["source_file"]
        for key in ("source_page", "response_source_page", "patch_source_page"):
            if key in rule:
                page = rule[key]
                url = f"/manuals/{filename}#page={page}"
                pages[url] = dict(title=filename[:-4].replace("_", " "), page=page, url=url)
    return list(pages.values())
