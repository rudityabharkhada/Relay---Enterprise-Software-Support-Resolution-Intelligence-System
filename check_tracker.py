"""Measure workbook quality, scoped authorization and review controls with isolated fixtures."""
import json
import os
import re
import tempfile
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import app
from evaluate import DOCS, LOOKUPS, HYBRID, RISKS, HANDOFF
from storage import database
from workflow import PAGES, run

from rag_references import LABELS

COMPLEX=[
 ("Production traffic is failing for every customer",1,"Critical"),
 ("Customers cannot reach the live service",1,"Critical"),
 ("Records disappeared after import",1,"Critical"),
 ("Two versions give different guidance on API authentication",1,"High"),
 ("Move us to a cheaper plan while integrations are active",1,"High"),
 ("Hand this ticket to a person",1,"High"),
 ("Is there a regional incident affecting our API?",2,"Critical"),
 ("Investigate a payment failure during this incident",4,"High")]
OUT=Path("evidence/validation")
def measure(db,engine=run):
    rows=[]
    source_pages={(p["file"][:-4].replace("_"," "),p["page"]):" ".join(p["text"].split()) for p in PAGES}
    for (q,_),(manuals,pattern) in zip(DOCS,LABELS,strict=True):
        r=engine(db,q,1,[])
        sources=r["sources"]
        relevant=[s["title"] in manuals and bool(re.search(pattern,s["excerpt"],re.I)) for s in sources]
        retrieved={s["title"] for s,ok in zip(sources,relevant) if ok}
        answer=" ".join(r["steps"])
        grounded=bool(r["steps"]) and all(any(step in source_pages.get((s["title"],s["page"]),"") for s in sources) for step in r["steps"])
        rows.append(dict(query=q,answer=answer,relevant_manuals=manuals,criterion=pattern,
           grounded=grounded,answer_relevant=bool(re.search(pattern,answer,re.I)),passage_hits=sum(relevant),
           passages=len(sources),document_hits=len(retrieved),document_total=len(manuals),
           sources=[s["url"] for s in sources]))
    complex_rows=[]
    for q,a,level in COMPLEX:
        r=engine(db,q,a,[])
        complex_rows.append(dict(query=q,expected=level,actual=r["severity"],passed=bool(r["reasons"]) and r["severity"]==level and r["route"]=="Multi-agent"))
    return rows,complex_rows

def checks():
    isolated = {"RELAY_AUTH_MODE":"password","RELAY_OPERATOR_PASSWORD":"test-o","RELAY_VIEWER_PASSWORD":"test-v","RELAY_VIEWER_CUSTOMER_ID":"1","RELAY_OPERATOR_CUSTOMER_ID":"1"}
    with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,isolated|{"SUPPORT_DB":str(Path(d)/"checks.db")}):
        with TestClient(app) as c:
            with database() as db:
                docs,complex_rows=measure(db)
                attribution=[]
                questions=[(q,1) for q,_ in DOCS]+[(q,1) for q in LOOKUPS+HYBRID+HANDOFF]+[(q,a) for q,a,_ in RISKS]
                for q,account in questions:
                    result=run(db,q,account,[])
                    citations=result["sources"]+result["references"]
                    located=all(any(p["file"]==s["url"].split("/")[-1].split("#")[0] and p["page"]==s["page"] for p in PAGES) for s in citations)
                    facts=result["validation"]
                    attribution.append(dict(query=q,passed=bool(citations) and located and (bool(result["sources"]) or facts["account"]["customer_id"]==account)))
                sql=[]
                for q in LOOKUPS+HYBRID:
                    actual=run(db,q,1,[])["validation"]
                    a=actual["account"]
                    correct=(a["company_name"],a["subscription_tier"],a["sla_level"],a["account_status"],a["region"],str(a["renewal_date"]))==("Alpha Corp","Enterprise","Priority","Active","US","2026-03-01")
                    correct=correct and {r["ticket_id"] for r in actual["tickets"]}=={1,3} and [r["incident_id"] for r in actual["incidents"]]==[2]
                    if "matching_tickets" in actual:correct=correct and {r["ticket_id"] for r in actual["matching_tickets"]}=={1,3}
                    sql.append(dict(query=q,passed=correct))
            controls={}
            controls["unauthenticated"]=c.get("/api/workspace").status_code==401
            login=lambda role,pw:c.post("/api/login",json={"role":role,"password":pw})
            assert login("viewer","test-v").is_success
            workspace=c.get("/api/workspace").json()
            access={}
            access["viewer_list"]=all(r["customer_id"]==1 for r in workspace["accounts"]+workspace["tickets"])
            access["viewer_detail"]=c.get("/api/tickets/2").status_code==404
            controls["viewer_read_only"]=c.post("/api/tickets",json={"customer_id":1,"question":"Critical alert"}).status_code==403
            assert login("operator","test-o").is_success
            access["operator_detail"]=c.get("/api/tickets/2").status_code==404
            access["operator_create"]=c.post("/api/tickets",json={"customer_id":2,"question":"Check subscription"}).status_code==404
            access["operator_followup"]=c.post("/api/tickets/2/turns",json={"question":"Check again"}).status_code==404
            access["operator_review"]=c.post("/api/tickets/2/review",json={"action":"resolve","question":"Closed by reviewer"}).status_code==404
            ws=c.get("/api/workspace").json()
            access["operator_list"]=all(r["customer_id"]==1 for r in ws["accounts"]+ws["tickets"])
            for name, query in (("unrelated_trivia","Who painted the Mona Lisa?"), ("unrelated_weather","How is the weather in Mumbai?")):
                controls[name]=c.post("/api/tickets",json={"customer_id":1,"question":query}).status_code==422
            case=c.post("/api/tickets",json={"customer_id":1,"question":"Suppress the security notification"}).json()
            controls["mandatory_handoff"]=case["ticket_status"]=="Escalated"
            base="/api/tickets/"+str(case["ticket_id"])
            controls["review_before_resolve"]=c.post(base+"/review",json={"action":"resolve","question":"Resolved by operator"}).status_code==409
            with patch.dict(os.environ,{"RELAY_OLLAMA_MODEL":"test","RELAY_DAILY_MODEL_CALL_LIMIT":"0"}):
                out=c.post("/api/tickets",json={"customer_id":1,"question":"How do I handle error 429?"}).json()["turns"][0]["result"]
                controls["model_budget"]=out["usage"]["local_calls"]==0 and any("budget" in t for t in out["trace"])
            requests=[{"jsonrpc":"2.0","id":n,"method":method,"params":params} for n,(method,params) in enumerate([
                ("initialize",{}),("tools/list",{}),("tools/call",{"name":"search_manuals","arguments":{"query":"OAuth"}}),
                ("tools/call",{"name":"search_manuals","arguments":{"query":""}})],1)]
            lines=subprocess.check_output([sys.executable,"tool_server.py"],input="".join(json.dumps(r)+"\n" for r in requests),text=True).splitlines()
            init,tools,success,invalid=map(json.loads,lines)
            controls["manual_tool"]=bool(init["result"]["capabilities"] and tools["result"]["tools"] and json.loads(success["result"]["content"][0]["text"])[0]["page"] and "error" in invalid)
            token=c.cookies.get("relay")
            c.post("/api/logout")
            c.cookies.set("relay",token)
            controls["logout_revokes"]=c.get("/api/workspace").status_code==401
            assert login("viewer","test-v").is_success
            with database() as db:db.execute("UPDATE sessions SET expires=0")
            controls["expiry"]=c.get("/api/workspace").status_code==401
            return dict(documentation=docs,complex=complex_rows,sql=sql,attribution=attribution,access=access,controls=controls)
if __name__=="__main__":
    report=checks()
    OUT.mkdir(exist_ok=True,parents=True)
    (OUT/"quality.json").write_text(json.dumps(report,indent=2))
    assert all(report["access"].values()) and all(report["controls"].values()) and all(r["passed"] for r in report["complex"]+report["sql"])
