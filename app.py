import hashlib
import hmac
import json
import math
import os
import secrets
import sqlite3
import logging
import time
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlsplit
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from psycopg import OperationalError as PostgresOperationalError
from authlib.integrations.base_client.errors import OAuthError
from joserfc.errors import JoseError
from httpx2 import HTTPError
from manual_sections import section_lookup
from manual_tables import table_lookup
from query_router import plan_query
from relay_auth0 import configure
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from storage import ROOT, batch, begin_write, close_pools, database, initialize
from workflow import PAGES, run
from observability import observation, flush_traces, record_rag_scores
from local_model import synthesize
from guardrails import outside_support_scope, redact_credentials

@asynccontextmanager
async def lifespan(app):
    initialize()
    try:
        yield
    finally:
        close_pools()
        flush_traces()

app = FastAPI(title="Relay Support Operations", lifespan=lifespan)
app.state.auth0 = configure(app)
app.mount("/assets", StaticFiles(directory=ROOT/"static"), name="assets")

AUTH_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}

@app.exception_handler(PostgresOperationalError)
@app.exception_handler(sqlite3.OperationalError)
async def storage_error(request,exc):
    logging.getLogger("relay").error("Storage operation failed on %s (%s)",request.url.path,type(exc).__name__)
    if request.url.path == "/auth/callback":
        # The authorization code has already been exchanged. Never retry the callback.
        return HTMLResponse(
            '<!doctype html><title>Relay sign-in</title><h1>Sign-in interrupted</h1>'
            '<p>Relay could not reach its database. Wait a moment, then '
            '<a href="/auth/login">start a new sign-in</a>.</p>',
            status_code=503, headers=AUTH_HEADERS,
        )
    return JSONResponse({"detail":"Storage temporarily unavailable. Please retry."},status_code=503,headers={"Retry-After":"2"})

class Login(BaseModel):
    role: Literal["operator","viewer"] = "operator"
    password: str = Field(default="", max_length=250)

class Message(BaseModel):
    question: str = Field(min_length=3,max_length=3000)
    @field_validator("question")
    @classmethod
    def clean(cls,value):
        if len(value.strip()) < 3:
            raise ValueError("Describe the issue in at least three characters")
        return redact_credentials(value.strip())

class NewTicket(Message):
    customer_id: int = Field(gt=0)

class Review(Message):
    action: Literal["claim", "resolve", "escalate", "transfer"]
    team: Literal["Engineering", "Security", "Support Management"] | None = None

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def role(request: Request):
    if not request.cookies.get("relay"):
        raise HTTPException(401,"Sign in to continue")
    with database() as db:
        mode = auth_mode(request)
        params = (digest(request.cookies.get("relay", "")), time.time(), mode)
        if mode == "auth0":
            rows = db.execute("""SELECT i.role, i.customer_id, g.customer_id AS extra_id FROM sessions s
                JOIN relay_identities i ON s.issuer=i.issuer AND s.subject=i.subject
                LEFT JOIN relay_customer_grants g ON i.issuer=g.issuer AND i.subject=g.subject
                WHERE s.token=? AND s.expires>? AND s.auth_mode=? AND i.issuer=?""",
                (*params, request.app.state.auth0.issuer)).fetchall()
            row = rows[0] if rows else None
            scope = {r["extra_id"] for r in rows if r["extra_id"] is not None}
            if row:
                scope.add(row["customer_id"])
        else:
            row = db.execute("SELECT role,customer_id FROM sessions WHERE token=? AND expires>? AND auth_mode=?", params).fetchone()
            scope = {row["customer_id"]} if row and row["customer_id"] is not None else None
    if not row:
        raise HTTPException(401,"Sign in to continue")
    request.state.customer_ids = scope
    return row["role"]

def operator(current=Depends(role)):
    if current!="operator":
        raise HTTPException(403,"Operator access required")
    return current

def auth_mode(request):
    if request.app.state.auth0:
        return "auth0"
    local = (request.client and request.client.host in ("127.0.0.1","::1","testclient")
             and request.url.hostname in ("127.0.0.1","localhost","::1","testserver"))
    passwords = os.getenv("RELAY_OPERATOR_PASSWORD") or os.getenv("RELAY_VIEWER_PASSWORD")
    if local and not passwords and os.getenv("RELAY_AUTH_MODE", "").strip().lower() != "password":
        return "demo"
    return "password"

def auth0_origin_redirect(request: Request, path: Literal["/", "/auth/login"]):
    # The browser sends the OIDC cookie only to the host that started login.
    # Switch hosts before setting it, using only the configured callback origin.
    provider = request.app.state.auth0
    if provider:
        callback = urlsplit(provider.callback_url)
        if request.url.netloc.lower() != callback.netloc.lower():
            return RedirectResponse(callback._replace(path=path).geturl(), status_code=303, headers=AUTH_HEADERS)
    return None


@app.get("/")
def index(request: Request):
    redirect = auth0_origin_redirect(request, "/")
    if redirect:
        return redirect
    return FileResponse(ROOT/"static/index.html", headers={"Cache-Control": "no-store"})

@app.get("/api/config")
def config(request:Request):
    mode=auth_mode(request)
    return {"demo":mode=="demo","auth_mode":mode}

@app.post("/api/login")
def login(body:Login,request:Request,response:Response):
    mode=auth_mode(request)
    if mode == "auth0":
        raise HTTPException(403, "Use Sign in with Auth0")
    secret = os.getenv(f"RELAY_{body.role.upper()}_PASSWORD")
    if mode!="demo" and (not secret or not hmac.compare_digest(body.password.encode(),secret.encode())):
        raise HTTPException(401,"Invalid credentials")
    scope = os.getenv("RELAY_OPERATOR_CUSTOMER_ID") if body.role=="operator" else os.getenv("RELAY_VIEWER_CUSTOMER_ID","1")
    if scope is not None:
        if not scope.isdecimal():
            raise HTTPException(503,"Invalid customer scope")
        scope=int(scope)
    with database() as db:
        if scope is not None and not db.execute("SELECT 1 FROM customers WHERE customer_id=?", (scope,)).fetchone():
            raise HTTPException(503,"Invalid customer scope")
        issue_session(db, request, response, body.role, scope, mode)
    return {"role": body.role}


def issue_session(db, request, response, role_name, scope, mode, issuer=None, subject=None):
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
    db.execute("DELETE FROM sessions WHERE token=?", (digest(request.cookies.get("relay","")),))
    db.execute("""INSERT INTO sessions(token,role,expires,customer_id,auth_mode,issuer,subject)
        VALUES (?,?,?,?,?,?,?)""", (digest(token),role_name,int(time.time())+28800,scope,mode,issuer,subject))
    secure = (request.app.state.auth0.callback_url.startswith("https://") if mode == "auth0"
              else request.url.scheme == "https")
    response.set_cookie("relay", token, httponly=True, samesite="strict", secure=secure, max_age=28800)


@app.get("/auth/login")
async def auth0_login(request: Request):
    provider = request.app.state.auth0
    if not provider:
        raise HTTPException(404)
    redirect = auth0_origin_redirect(request, "/auth/login")
    if redirect:
        return redirect
    try:
        response = await provider.client.authorize_redirect(request, provider.callback_url, nonce=secrets.token_urlsafe(32))
        response.headers.update(AUTH_HEADERS)
        return response
    except HTTPError:
        raise HTTPException(503, "Identity provider unavailable. Try again.") from None


@app.get("/auth/callback")
async def auth0_callback(request: Request):
    provider = request.app.state.auth0
    if not provider:
        raise HTTPException(404)
    try:
        token = await provider.client.authorize_access_token(request)
    except (OAuthError, JoseError, ValueError):
        # Authlib consumes the matching state except on provider errors. An old
        # callback must never clear a newer sign-in started in another tab.
        if request.query_params.get("error") and request.query_params.get("state"):
            await provider.client.framework.clear_state_data(request.session, request.query_params["state"])
        if "text/html" in request.headers.get("accept", ""):
            return HTMLResponse(
                '<!doctype html><html lang="en"><meta name="viewport" content="width=device-width, initial-scale=1">'
                '<title>Relay sign-in</title><main><h1>Sign-in interrupted</h1>'
                '<p>Relay could not verify this sign-in. If you opened another tab, finish signing in there.</p>'
                '<p><a href="/auth/login">Start a new sign-in</a> or <a href="/">return to Relay</a>.</p></main></html>',
                status_code=401, headers=AUTH_HEADERS,
            )
        raise HTTPException(401, "Sign-in could not be verified. Start sign-in again.", headers=AUTH_HEADERS) from None
    except HTTPError:
        raise HTTPException(503, "Identity provider unavailable. Start sign-in again.", headers=AUTH_HEADERS) from None
    claims = token.get("userinfo") or {}
    if claims.get("iss") != provider.issuer or not claims.get("sub") or not token.get("id_token"):
        raise HTTPException(401, "Invalid sign-in identity")
    response = RedirectResponse("/", status_code=303, headers=AUTH_HEADERS)
    with database() as db:
        identity = db.execute("SELECT role,customer_id FROM relay_identities WHERE issuer=? AND subject=?",
                              (provider.issuer, claims["sub"])).fetchone()
        if not identity:
            raise HTTPException(403, "Ask your Relay administrator to assign a role and customer account.")
        issue_session(db, request, response, identity["role"], identity["customer_id"], "auth0",
                      provider.issuer, claims["sub"])
    return response

@app.post("/api/logout")
def logout(request:Request,response:Response):
    with database() as db:
        db.execute("DELETE FROM sessions WHERE token=?",(digest(request.cookies.get("relay","")),))
    response.delete_cookie("relay")
    if request.app.state.auth0:
        return {"ok": True, "logout_url": request.app.state.auth0.logout_url}
    return {"ok":True}

@app.get("/manuals/{filename}")
def manual(filename:str,current=Depends(role)):
    if filename not in {p["file"] for p in PAGES}:
        raise HTTPException(404)
    return FileResponse(ROOT/"Documents"/filename,media_type="application/pdf")

def ticket(db,id):
    row = db.execute("SELECT t.*,c.company_name FROM support_tickets t JOIN customers c USING(customer_id) WHERE ticket_id=?",(id,)).fetchone()
    if not row:
        raise HTTPException(404,"Ticket not found")
    return dict(row)

def detail(db,id,item=None):
    item = item if item is not None else ticket(db,id)
    with batch(db):
        turns = db.execute("SELECT * FROM turns WHERE ticket=? ORDER BY id",(id,))
        audit = db.execute("SELECT * FROM audit WHERE ticket=? ORDER BY id",(id,))
        if item["escalation_flag"]:
            account = db.execute("SELECT * FROM customers WHERE customer_id=?", (item["customer_id"],))
            incidents = db.execute("""SELECT i.* FROM incident_logs i JOIN customers c ON c.region=i.affected_region
                                      WHERE c.customer_id=? ORDER BY incident_id DESC""", (item["customer_id"],))
    item["turns"] = [dict(r) | {"result":json.loads(r["result"])} for r in turns]
    # Resolve historical documentation answers against the current manual when displaying them.
    for turn in item["turns"]:
        result = turn["result"]
        old = result.get("answer_citations", [])
        if result.get("route") not in {"RAG", "SQL"} or result.get("reasons"):
            continue
        context = result.get("context", turn["question"]).lower()
        lookup = table_lookup(context)
        section = section_lookup(context) if not lookup else None
        if not lookup and not section:
            continue
        source, citations = (lookup[0], [lookup[1]]) if lookup else section
        if old == citations:
            continue
        if result["route"] == "SQL":
            if plan_query(context, result["category"], []).route != "RAG":
                continue
            # The saved trace records the original lookup. Refresh only the
            # displayed answer and its evidence for a formerly misrouted turn.
            result["steps"] = []
            result["references"] = []
        else:
            previous = [c["text"] for c in old]
            if not previous or result["steps"][-len(previous):] != previous:
                continue
            del result["steps"][-len(previous):]
        result["steps"].extend(c["text"] for c in citations)
        result["answer_citations"] = citations
        result["sources"] = [source]
    item["audit"] = [dict(r) for r in audit]
    if item["escalation_flag"]:
        item["escalation"] = {
            "team": item["assigned_team"], "status": item["ticket_status"],
            "account": dict(account.fetchone()), "regional_incidents": [dict(r) for r in incidents],
            "turn_ids": [turn["id"] for turn in item["turns"]],
        }
    return item

@app.get("/api/workspace")
def workspace(request:Request,current=Depends(role)):
    scope = request.state.customer_ids
    params = tuple(sorted(scope)) if scope is not None else ()
    predicate = "TRUE" if scope is None else "customer_id IN (" + ",".join("?" for _ in params) + ")"
    with database() as db:
        postgres = getattr(db, "postgres", False)
        usage = "CAST(result::jsonb #>> '{usage,local_calls}' AS INTEGER)" if postgres else "json_extract(result,'$.usage.local_calls')"
        cost = ("CAST(result::jsonb #>> '{usage,estimated_local_cost_usd}' AS DOUBLE PRECISION)"
                if postgres else "json_extract(result,'$.usage.estimated_local_cost_usd')")
        with batch(db):
            tickets = db.execute(f"SELECT t.*,c.company_name FROM support_tickets t JOIN customers c USING(customer_id) WHERE {predicate} ORDER BY ticket_id DESC",params)
            customers = db.execute(f"SELECT * FROM customers WHERE {predicate} ORDER BY customer_id",params)
            stats = db.execute(f"""SELECT count(*) AS turns,
                coalesce(sum(CASE WHEN date(turns.created_at)=CURRENT_DATE THEN {usage} END),0) AS calls,
                coalesce(sum(CASE WHEN date(turns.created_at)=CURRENT_DATE THEN {cost} END),0) AS estimated_cost,
                count(CASE WHEN date(turns.created_at)=CURRENT_DATE AND {usage}>0 AND {cost} IS NULL THEN 1 END) AS unmetered_calls
                {', percentile_disc(0.95) WITHIN GROUP (ORDER BY elapsed_ms) AS p95' if postgres else ''}
                FROM turns JOIN support_tickets ON ticket=ticket_id WHERE {predicate}""",params)
        cases = [dict(r) for r in tickets]
        accounts = [dict(r) for r in customers]
        counts = stats.fetchone()
        if postgres:
            p95 = counts["p95"]
        else:
            timings = [r["elapsed_ms"] for r in db.execute(f"SELECT elapsed_ms FROM turns JOIN support_tickets ON ticket=ticket_id WHERE {predicate} ORDER BY elapsed_ms",params)]
            p95 = timings[math.ceil(.95*len(timings))-1] if timings else None
    report_path = ROOT / "evidence/validation/workbook-slo.json"
    workbook_slo = json.loads(report_path.read_text()) if report_path.is_file() else None
    return dict(role=current,tickets=cases,accounts=accounts,workbook_slo=workbook_slo,manuals=[dict(name=f[:-4].replace("_"," "),file=f,pages=sum(p["file"]==f for p in PAGES)) for f in sorted({p["file"] for p in PAGES})],metrics=dict(estimated_cost_today_usd=counts["estimated_cost"],unmetered_calls_today=counts["unmetered_calls"],model_calls_today=counts["calls"],daily_limit=int(os.getenv("RELAY_DAILY_MODEL_CALL_LIMIT","100")),turns=counts["turns"],p95=round(p95,2) if p95 is not None else None))

def check_scope(scope,customer_id):
    if scope is not None and customer_id not in scope:
        raise HTTPException(404,"Record not found")

def read_ticket_scope(db,id,request):
    item = ticket(db,id)
    check_scope(request.state.customer_ids,item["customer_id"])
    return item

@app.get("/api/tickets/{id}")
def read(id:int,request:Request,current=Depends(role)):
    with database() as db:
        item = read_ticket_scope(db,id,request)
        return detail(db,id,item)

@app.delete("/api/tickets/{id}", status_code=204)
def delete_ticket(id: int, request: Request, current=Depends(operator)):
    with database() as db:
        begin_write(db, id)
        read_ticket_scope(db, id, request)
        db.execute("DELETE FROM turns WHERE ticket=?", (id,))
        db.execute("DELETE FROM audit WHERE ticket=?", (id,))
        db.execute("DELETE FROM support_tickets WHERE ticket_id=?", (id,))
    return Response(status_code=204)


def process(db,id,question,before,prior):
    with observation("relay.support_turn", "chain", input_text=redact_credentials(question)) as trace:
        if before["ticket_status"]=="Resolved":
            trace["output"] = "This ticket is resolved"
            raise HTTPException(409, trace["output"])
        if outside_support_scope(question, bool(prior)) and not section_lookup(question):
            trace["metadata"]["outcome"] = "out_of_scope"
            trace["output"] = "This question is outside Relay’s software support scope. Describe a product, account, integration, or incident you need help with."
            raise HTTPException(422, trace["output"])
        start = time.perf_counter()
        retrieval = {}
        result = run(db,question,before["customer_id"],prior,id, recorded_severity=before["severity_level"], retrieval=retrieval)
        synthesize(db,question,result, under_review=bool(before["escalation_flag"]))
        escalated = bool(before["escalation_flag"] or result["reasons"])
        status = "Escalated" if escalated and before["ticket_status"]!="In review" else before["ticket_status"]
        levels = ["Low","Medium","High","Critical"]
        severity = max(result["severity"],before["severity_level"],key=levels.index) if escalated else result["severity"]
        if result["handoff"]:
            team = result["handoff"]["team"]
            if before["escalation_flag"] and before["assigned_team"] and team != "Security":
                team = before["assigned_team"]
            if team != before["assigned_team"] and status == "In review":
                status = "Escalated"
            result["handoff"]["team"] = team
            result["handoff"]["severity"] = severity
        elif escalated:
            team = before["assigned_team"] or "Engineering"
        else:
            team = "Security" if result["category"] == "Security" else "L1"
        with batch(db):
            db.execute("UPDATE support_tickets SET issue_category=?,severity_level=?,ticket_status=?,assigned_team=?,escalation_flag=? WHERE ticket_id=?",(result["category"],severity,status,team,escalated,id))
            db.execute("INSERT INTO turns(ticket,question,result,elapsed_ms) VALUES(?,?,?,?)",(id,question,json.dumps(result, default=str),(time.perf_counter()-start)*1000))
            db.execute("INSERT INTO audit(ticket,actor,event,note) VALUES(?,?,?,?)",(id,"Workflow",status,", ".join(result["reasons"]) or result["route"]))
        trace["metadata"].update(route=result["route"], severity=severity, escalated=escalated,
                     confidence=result["confidence"], source_count=len(result["sources"]),
                     local_model_calls=result["usage"]["local_calls"],
                     estimated_local_cost_usd=result["usage"]["estimated_local_cost_usd"])
        if result["usage"]["local_calls"]:
            trace["metadata"].update(model=result["usage"]["model"], prompt_version=result["usage"]["prompt_version"],
                         model_outcome=result["usage"]["outcome"])
        ticket_detail = detail(db,id)
        displayed = ticket_detail["turns"][-1]["result"]
        record_rag_scores(trace, retrieval, displayed)
        steps = displayed["steps"]
        trace["output"] = redact_credentials("\n".join(steps))
        return ticket_detail

@app.post("/api/tickets",status_code=201)
def create(body:NewTicket,request:Request,current=Depends(operator)):
    with database() as db:
        begin_write(db)
        check_scope(request.state.customer_ids,body.customer_id)
        if not db.execute("SELECT 1 FROM customers WHERE customer_id=?",(body.customer_id,)).fetchone():
            raise HTTPException(422,"Unknown account")
        created = db.execute("INSERT INTO support_tickets(customer_id,subject,ticket_status,severity_level,created_at) VALUES(?,?,'Open','Low',CURRENT_TIMESTAMP) RETURNING *",(body.customer_id,body.question[:120])).fetchone()
        return process(db,created["ticket_id"],body.question,created,[])

@app.post("/api/tickets/{id}/turns")
def reply(id:int,body:Message,request:Request,current=Depends(operator)):
    with database() as db:
        begin_write(db, id)
        item = read_ticket_scope(db,id,request)
        prior = [dict(r) | {"result":json.loads(r["result"])} for r in db.execute("SELECT id,question,result FROM turns WHERE ticket=? ORDER BY id",(id,))]
        return process(db,id,body.question,item,prior)

@app.post("/api/tickets/{id}/review")
def review(id:int,body:Review,request:Request,current=Depends(operator)):
    with database() as db:
        begin_write(db, id)
        case = read_ticket_scope(db,id,request)
        if case["ticket_status"] == "Resolved":
            raise HTTPException(409, "This ticket is resolved")
        if body.action in ("escalate", "transfer"):
            if not body.team:
                raise HTTPException(422, "Select the receiving team")
            if body.action == "escalate" and case["escalation_flag"]:
                raise HTTPException(409, "Ticket is already escalated")
            if body.action == "transfer" and (not case["escalation_flag"] or body.team == case["assigned_team"]):
                raise HTTPException(409, "Transfer requires an escalation and a different team")
            db.execute("""UPDATE support_tickets SET ticket_status='Escalated', assigned_team=?,
                          escalation_flag=TRUE WHERE ticket_id=?""", (body.team, id))
            event = "Transferred" if body.action == "transfer" else "Escalated"
            note = f"{case['assigned_team'] or 'Unassigned'} → {body.team}. {body.question}"
        else:
            if body.team:
                raise HTTPException(422, "Team applies only to escalation and transfer")
            if body.action == "claim" and (not case["escalation_flag"] or case["ticket_status"] == "In review"):
                raise HTTPException(409, "Action unavailable for this ticket")
            if body.action == "resolve" and case["escalation_flag"] and case["ticket_status"] != "In review":
                raise HTTPException(409, "Claim the escalation before resolving it")
            event = "In review" if body.action == "claim" else "Resolved"
            note = body.question
            db.execute("""UPDATE support_tickets SET ticket_status=?,
                          resolved_at=CASE WHEN ?='Resolved' THEN CURRENT_TIMESTAMP END WHERE ticket_id=?""",
                       (event, event, id))
        db.execute("INSERT INTO audit(ticket,actor,event,note) VALUES(?,?,?,?)", (id, current, event, note))
        return detail(db,id)
