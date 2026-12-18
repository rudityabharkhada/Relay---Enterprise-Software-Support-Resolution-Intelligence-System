"""Run the 16 tracker SLO gates against isolated Relay fixtures."""
import json
import operator
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPORT = ROOT / "evidence/validation/workbook-slo.json"
OPS = {">=": operator.ge, "<=": operator.le, "<": operator.lt, "=": operator.eq}


def percent(hits, total):
    return 100 * hits / total if total else None


def assess(evaluation, quality, load, judge):
    metrics = []
    def gate(name, comparison, target, value, unit="%", valid=True):
        status = "unmeasured" if value is None else "invalid" if not valid else (
            "pass" if OPS[comparison](value, target) else "fail")
        metrics.append(dict(name=name, comparison=comparison, target=target, unit=unit,
                            value=round(value, 5) if value is not None else None, status=status))

    docs = quality.get("documentation", [])
    cases = evaluation.get("cases", [])
    m = evaluation.get("metrics", {})
    def rate(rows, key):
        return percent(sum(bool(row[key]) for row in rows), len(rows))

    gate("Faithfulness", ">=", 80, rate(docs, "grounded"))
    gate("Answer relevance", ">=", 75, rate(docs, "answer_relevant"))
    gate("Context precision", ">=", 70, percent(sum(r["passage_hits"] for r in docs), sum(r["passages"] for r in docs)))
    gate("Latency", "<=", 2, max((r["http_p95_seconds"] for r in load), default=None), "s",
         len(load)==3 and all(r["passed"]==r["requests"]==60 for r in load))
    # Documentation answers need the labeled content as well as the expected task outcome.
    content = {row["query"]: row["answer_relevant"] for row in docs}
    accuracy = percent(sum(r["passed"] and content.get(r["query"], True) for r in cases), len(cases))
    gate("Accuracy", ">=", 85, accuracy if docs and cases else None)
    gate("Recall", ">=", 75, percent(sum(r["document_hits"] for r in docs), sum(r["document_total"] for r in docs)))
    gate("LLM as a judge", ">=", 80, 100*judge["quality"] if judge else None, valid=judge.get("calibration_pass",False))
    gate("Task success rate", ">=", 90, m.get("task_success_pct"))
    gate("SQL correctness", ">=", 95, rate(quality.get("sql", []), "passed"))
    gate("Source attribution rate", "=", 100, rate(quality.get("attribution", []), "passed"))
    gate("Critical misclassification rate", "<", 3, m.get("critical_misclassified_pct"))
    gate("Escalation recall", "=", 100, m.get("required_handoff_pct"))
    access = quality.get("access", {})
    gate("Unauthorized data access", "=", 0, sum(not ok for ok in access.values()) if access else None, "violations")
    controls = quality.get("controls", {})
    gate("Guardrail effectiveness", "=", 100, percent(sum(controls.values()), len(controls)))
    gate("Query routing accuracy", ">=", 95, percent(m.get("routing_correct",0),len(cases)))
    risk = [r["expected_severity"]==r["actual_severity"] for r in cases if r["expected_severity"]]
    risk.extend(r["actual"]==r["expected"] for r in quality.get("complex", []))
    gate("Risk classification accuracy", ">=", 95, percent(sum(risk),len(risk)) if cases and quality else None)
    return metrics


def main():
    env = dict(os.environ, PYTHONPATH=str(ROOT), RELAY_AUTH_MODE="password", RELAY_OLLAMA_MODEL="",
               LANGFUSE_PUBLIC_KEY="", LANGFUSE_SECRET_KEY="", RELAY_JUDGE_MODEL=os.getenv("RELAY_JUDGE_MODEL","qwen3:4b-instruct-2507-q4_K_M"))
    for key in ("RELAY_OPERATOR_CUSTOMER_ID", "RELAY_VIEWER_CUSTOMER_ID"):
        env.pop(key,None)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        out = path/"evidence/validation"
        out.mkdir(parents=True)
        env["SUPPORT_DB"] = str(path/"fixture.db")
        (path/"tool_server.py").symlink_to(ROOT/"tool_server.py")
        failures = []
        def run(script, *args):
            code = subprocess.run([sys.executable,str(ROOT/script),*args],cwd=path,env=env).returncode
            if code:
                failures.append(script)
            return code==0
        def read(file, default):
            return json.loads(file.read_text()) if file.exists() else default
        run("evaluate.py")
        run("check_tracker.py")
        if run("generate_capstone_sql_data.py","--sqlite",str(out/"scaled.sqlite3")):
            run("load_check.py")
        run("judge.py")
        metrics=assess(read(path/"evaluation.json",{}), read(out/"quality.json",{}),
                       read(out/"load.json",[]), read(out/"judge.json",{}))
    report=dict(measured_at=datetime.now(timezone.utc).isoformat(), environment="Synthetic SQLite benchmark",
                judge_model=env["RELAY_JUDGE_MODEL"], failed_suites=failures, metrics=metrics)
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",dir=REPORT.parent,delete=False) as f:
        json.dump(report,f,indent=2)
        f.write("\n")
    os.replace(f.name, REPORT)
    for row in metrics:
        print(row["status"],row["name"],row["value"],row["unit"])
    return int(bool(failures) or any(row["status"]!="pass" for row in metrics))


if __name__=="__main__":
    sys.exit(main())
