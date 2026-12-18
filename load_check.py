"""Measure actual HTTP completion time against a disposable copy of the scaled database."""
import concurrent.futures
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import httpx

def main():
    out=Path("evidence/validation")
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        db=Path(tmp)/"bench.sqlite3"
        shutil.copyfile(out/"scaled.sqlite3",db)
        sock.bind(("127.0.0.1",0))
        sock.listen()
        port=sock.getsockname()[1]
        env=os.environ|{"RELAY_AUTH_MODE":"password","SUPPORT_DB":str(db),"RELAY_OPERATOR_PASSWORD":"load-fixture"}
        for key in ("RELAY_OLLAMA_MODEL","RELAY_OPERATOR_CUSTOMER_ID"):
            env.pop(key,None)
        with subprocess.Popen([sys.executable,"-m","uvicorn","app:app","--fd",str(sock.fileno()),"--no-access-log","--no-proxy-headers"],env=env,pass_fds=(sock.fileno(),)) as server:
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}",timeout=20,trust_env=False) as c:
                    for _ in range(100):
                        try:
                            if c.get("/api/config",timeout=.3).is_success:break
                        except httpx.HTTPError:time.sleep(.05)
                    c.post("/api/login",json={"password":"load-fixture"}).raise_for_status()
                    def submit(i):
                        cases=[("How do I handle error 429?","RAG",None),("Production outage affecting customers","Multi-agent","Critical"),("Check the active incident","Multi-agent","Critical")]
                        question,route,severity=cases[i%len(cases)]
                        start=time.perf_counter()
                        response=c.post("/api/tickets",json={"customer_id":2,"question":question})
                        elapsed=time.perf_counter()-start
                        if response.status_code!=201:return elapsed,False
                        result=response.json()["turns"][0]["result"]
                        return elapsed,result["route"]==route and (result["severity"]==severity if severity else any("API" in s["title"] for s in result["sources"]))
                    report=[]
                    for workers in (1,4,12):
                        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                            samples=list(pool.map(submit,range(60)))
                        p95=sorted(t for t,_ in samples)[math.ceil(.95*len(samples))-1]
                        report.append(dict(concurrency=workers,requests=len(samples),passed=sum(ok for _,ok in samples),http_p95_seconds=p95,max_seconds=max(t for t,_ in samples)))
                    (out/"load.json").write_text(json.dumps(report,indent=2))
                    print(report)
                    assert all(r["passed"]==r["requests"] and r["http_p95_seconds"]<=2 for r in report)
            finally:
                server.terminate()
if __name__=="__main__":main()
