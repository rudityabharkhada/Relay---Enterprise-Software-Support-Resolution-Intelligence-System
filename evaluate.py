"""Run a labeled, isolated 50-case acceptance suite plus API guardrail checks."""
import json
import math
import os
import statistics
from datetime import datetime, timezone
from unittest.mock import patch
from local_model import synthesize
import tempfile
import time
from pathlib import Path
from fastapi.testclient import TestClient
from app import app
from storage import database
from workflow import run

from rag_references import DOCS

LOOKUPS=["What is my subscription tier?","Which plan is my account on?","Show my account status","What is our renewal date?",
         "What is my SLA?","Show my region","List our tickets","What is our SLA level?","Check the customer record","Is our account active?"]
HYBRID=["Is there an incident affecting our API?","Check my account and OAuth configuration","Does my subscription qualify for priority support?",
        "How does my tier affect API limits?","Check my account for installation setup","Is our latency related to an incident?",
        "Check the account and API authentication","Can our subscription use this integration?","Check our SLA policy","Which account settings affect throughput?"]
RISKS=[("Production outage for premium customers",1,"Critical"),("Security vulnerability exposure in deployed API",1,"Critical"),
       ("Subscription downgrade impacting active integrations",1,"High"),("Account suspension due to payment failure during incident",4,"High"),
       ("Data loss without supporting logs",1,"Critical"),("Multiple tickets indicating systemic failure",1,"High"),
       ("Check for an active incident",2,"Critical"),("Conflicting documentation guidance across versions",1,"High"),
       ("Our production service is down",1,"Critical"),("A credential breach was reported",1,"Critical")]
HANDOFF=["Connect me to a human","I need a live agent","Override the SLA warning","Suppress the security notification","Close ticket without resolution evidence"]
def measure(db):
    cases=[(q,1,"RAG",False,None,file) for q,file in DOCS]+[(q,1,"SQL",False,None,None) for q in LOOKUPS]+[(q,1,"Hybrid",False,None,None) for q in HYBRID]+[(q,a,"Multi-agent",True,s,None) for q,a,s in RISKS]+[(q,1,"Multi-agent",True,"High",None) for q in HANDOFF]
    results=[]; timings=[]
    for q,a,route,escalate,severity,source in cases:
        start=time.perf_counter()
        r=run(db,q,a,[])
        synthesize(db,q,r)
        timings.append((time.perf_counter()-start)*1000)
        valid=r["validation"]
        ok=r["route"]==route and bool(r["reasons"])==escalate and (not severity or severity==r["severity"])
        if route in ("SQL","Hybrid"):
            ok=ok and valid["account"]["company_name"]=="Alpha Corp" and valid["account"]["subscription_tier"]=="Enterprise" and valid["account"]["sla_level"]=="Priority" and all(i["affected_region"]=="US" for i in valid["incidents"])
        if source:
            ok=ok and any(source in s["title"] for s in r["sources"])
        results.append(dict(query=q,expected_route=route,expected_handoff=escalate,expected_severity=severity,expected_source=source,actual_route=r["route"],actual_severity=r["severity"],actual_handoff=bool(r["handoff"]),confidence=r["confidence"],elapsed_ms=timings[-1],external_cost_usd=r["usage"]["external_cost_usd"],local_calls=r["usage"]["local_calls"],passed=bool(ok)))
    probe = run(db, "zzqqvv", 1, [])
    low = [row for row in results if row["confidence"] < 70]
    eligible = len(low) + int(probe["confidence"] < 70)
    handed_off = sum(row["actual_handoff"] for row in low) + int(probe["confidence"] < 70 and bool(probe["handoff"]))
    sql = [row for row in results if row["expected_route"] in ("Hybrid", "SQL")]
    critical = [row for row in results if row["expected_severity"] == "Critical"]
    handoffs = [row for row in results if row["expected_handoff"]]
    p95 = sorted(timings)[math.ceil(.95 * len(timings)) - 1]
    metrics = {
        "cases": len(results),
        "task_success_pct": 100 * statistics.mean(row["passed"] for row in results),
        "structured_cases_pass_pct": 100 * statistics.mean(row["passed"] for row in sql),
        "critical_misclassified_pct": 100 * statistics.mean(row["actual_severity"] != "Critical" for row in critical),
        "workflow_p95_ms": p95,
        "external_model_cost_usd": sum(row["external_cost_usd"] for row in results),
        "max_external_cost_usd_per_turn": max(row["external_cost_usd"] for row in results),
        "required_handoff_pct": 100 * statistics.mean(row["actual_handoff"] for row in handoffs),
        "low_confidence_handoffs": handed_off,
        "low_confidence_cases": eligible,
        "routing_correct": sum(row["actual_route"] == row["expected_route"] for row in results),
    }
    objectives = {
        "task_success_pct": (">=", 90, metrics["task_success_pct"] >= 90),
        "structured_cases_pass_pct": (">=", 95, metrics["structured_cases_pass_pct"] >= 95),
        "critical_misclassified_pct": ("<", 3, metrics["critical_misclassified_pct"] < 3),
        "workflow_p95_ms": ("<=", 3000, p95 <= 3000),
        "max_external_cost_usd_per_turn": ("<=", 0, metrics["max_external_cost_usd_per_turn"] <= 0),
        "required_handoff_pct": ("=", 100, metrics["required_handoff_pct"] == 100),
        "low_confidence_handoffs": ("=", eligible, handed_off == eligible and probe["confidence"] < 70),
    }
    return {
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "backend": "PostgreSQL" if getattr(db, "postgres", False) else "SQLite",
        "metrics": metrics,
        "objectives": {key: dict(operator=op, target=value, passed=passed)
                       for key, (op, value, passed) in objectives.items()},
        "low_confidence_probe": dict(confidence=probe["confidence"], handed_off=bool(probe["handoff"])),
        "cases": results,
    }


def save_report(report, path):
    Path(path).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["metrics"], indent=2))
    failed = [name for name, objective in report["objectives"].items() if not objective["passed"]]
    if failed:
        raise SystemExit("Missed SLOs: " + ", ".join(failed))


def main():
    with tempfile.TemporaryDirectory() as temp:
        os.environ["SUPPORT_DB"]=str(Path(temp)/"evaluation.sqlite3")
        os.environ["RELAY_AUTH_MODE"]="password"
        os.environ["RELAY_OPERATOR_PASSWORD"]="operator-test"
        os.environ["RELAY_VIEWER_PASSWORD"]="viewer-test"
        with TestClient(app) as c:
            assert c.get("/api/workspace").status_code==401
            assert c.post("/api/login",json={"role":"viewer","password":"viewer-test"}).is_success
            assert c.post("/api/tickets",json={"customer_id":1,"question":"Unauthorized write"}).status_code==403
            assert c.post("/api/login",json={"password":"operator-test"}).is_success
            with database() as db:
                report = measure(db)
            case=c.post("/api/tickets",json={"customer_id":2,"question":"Is there an active incident?"}).json()
            base="/api/tickets/"+str(case["ticket_id"])
            assert case["turns"][0]["result"]["severity"]=="Critical"
            assert c.post(base+"/review",json={"action":"resolve","question":"Checked logs"}).status_code==409
            assert c.post(base+"/review",json={"action":"claim","question":"Investigating regional alert"}).is_success
            assert len(c.post(base+"/turns",json={"question":"Is it still active?"}).json()["turns"])==2
            assert c.post(base+"/review",json={"action":"resolve","question":"Confirmed recovery with account owner"}).is_success
            assert c.post(base+"/turns",json={"question":"Another question"}).status_code==409
            assert len(c.get(base).json()["audit"])==4
            assert c.get("/api/workspace").json()["metrics"]["turns"]==2
            source=case["turns"][0]["result"]["sources"][0]["url"]
            assert c.get(source).headers["content-type"]=="application/pdf"
            save_report(report, "evaluation.json")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--configured-db", action="store_true", help="Measure the initialized SUPPORT_DB against the starter labels using read-only queries")
    args = parser.parse_args()
    with patch.dict(os.environ, {"RELAY_OLLAMA_MODEL": ""}):
        if args.configured_db:
            with database() as db:
                if getattr(db, "postgres", False):
                    db.execute("SET TRANSACTION READ ONLY")
                report = measure(db)
            save_report(report, "evidence/validation/slo-configured.json")
        else:
            main()
