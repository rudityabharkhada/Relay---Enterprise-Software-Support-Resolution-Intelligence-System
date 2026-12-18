# Relay support operations

Relay is a local-first, single-workspace support console for an internal service desk. It ships with the four customer accounts, three original tickets, two regional incidents and three article metadata records in the supplied dataset. The searchable index contains 31 pages from seven supplied manuals.

## Start the application

Use Python 3.11 or newer from the extracted project directory. The example starts a local SQLite demo. On first setup, copy the example configuration.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
set -a
source ./.env
set +a
python -m uvicorn app:app --host 127.0.0.1 --port 8765 --no-proxy-headers
```

Open [Relay](http://127.0.0.1:8765/). The local workspace opens as an operator. Set role passwords with `RELAY_OPERATOR_PASSWORD` and `RELAY_VIEWER_PASSWORD` to require sign-in. Remote clients require a configured role password. Sessions expire after eight hours.

Use **New ticket** to select an account and describe an issue. Open any ticket to add a follow-up. A human reviewer must claim an escalated case and enter a note before resolving it. Resolved cases retain their history. For example, submit “Is there an incident affecting our API?” for Beta Systems to see account evidence revise the initial severity decision.

### Restart the configured Neon and Auth0 workspace

Stop the running Relay process with Ctrl+C in its terminal. If startup reports “address already in use”, run `lsof -nP -iTCP:8765 -sTCP:LISTEN` on macOS to identify the listener. From the project root, load the existing private settings and start Relay again.

```sh
.venv/bin/python -m pip install -r requirements.txt
set -a
source ./.env
source ./.env.auth0
set +a
.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8765 --no-proxy-headers
```

In a second terminal, run `curl -fsS http://127.0.0.1:8765/api/config` and check for `"auth_mode":"auth0"`. Reload the home page and sign in. The root page uses versioned dashboard assets and sends `Cache-Control: no-store`.

## Follow a ticket in the dashboard

| Workspace view | How to use it |
|---|---|
| [Live Resolution Pipeline](http://127.0.0.1:8765/?view=pipeline) | Select a stage in the diagram to jump to its tickets. The columns show Active support, Awaiting review, In review and Resolved. The visible board polls every five seconds. |
| [Execution Flow](http://127.0.0.1:8765/?view=execution) | Select a ticket, or choose **View execution flow** from its detail window. Hover over a node or focus it with the keyboard to highlight the path to that step and inspect earlier visits in the same ticket. Click or tap for full details. Older turns use their saved decision trace when agent events are unavailable. |
| Observability | Check workflow P95 and local model call usage for the current workspace. **Tracker SLOs** shows the timestamp and pass/fail status of the most recent synthetic benchmark. |

Overview includes shortcuts to both diagrams. Ticket access follows the signed-in user's customer grants. After a successful submission, the dashboard displays the returned ticket while the workspace refreshes.

## Auth0 sign-in

1. In the Auth0 Dashboard, open **Applications → Applications → Create Application**, name it **Relay**, and choose **Regular Web Applications**. Set **Allowed Callback URLs** to `http://127.0.0.1:8765/auth/callback` and **Allowed Logout URLs** to `http://127.0.0.1:8765/`. Select **Basic** for the token endpoint authentication method and enable the database or enterprise connection you plan to use. Save changes. [Auth0 application settings](https://auth0.com/docs/get-started/applications/application-settings)

2. In the project root, fill in `AUTH0_DOMAIN`, `AUTH0_CLIENT_ID` and `AUTH0_CLIENT_SECRET` in the private `.env.auth0` using the application's settings. Supply the domain as a hostname. On a fresh checkout, copy `.env.auth0.example` to `.env.auth0`, restrict permissions with `chmod 600 .env.auth0`, then set `RELAY_SESSION_SECRET` to the output of `openssl rand -hex 32`. Exclude the populated file from shared project archives.

3. Select or create a user under **User Management → Users**, then copy the full **User ID**, including the provider prefix. Relay assigns roles and customer scope in its own database. [Auth0 user setup](https://auth0.com/docs/manage-users/user-accounts/create-users)

4. Open a terminal in the project directory, install dependencies and initialize the schema:

   ```sh
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   set -a
   source ./.env
   source ./.env.auth0
   set +a
   python -c 'from storage import initialize; initialize()'
   ```

5. Open the SQL editor for the configured PostgreSQL database (for example, the Neon SQL Editor). Run the following with the exact issuer and User ID. The slash at the end of the issuer matters. Use an existing customer ID; the example grants viewer access to Alpha Corp. To enable ticket creation, use `operator` for the intended user.

   ```sql
   SELECT customer_id, company_name FROM customers ORDER BY customer_id;
   INSERT INTO relay_identities (issuer, subject, role, customer_id)
   VALUES ('https://YOUR-AUTH0-DOMAIN/', 'YOUR-FULL-USER-ID', 'viewer', 1)
   ON CONFLICT (issuer, subject) DO UPDATE
   SET role = excluded.role, customer_id = excluded.customer_id;
   ```

6. Stop the previous Relay server on port 8765. Start the new instance from the terminal where both environment files were loaded:

   ```sh
   python -m uvicorn app:app --host 127.0.0.1 --port 8765 --no-proxy-headers
   ```

7. Open **http://127.0.0.1:8765/** and select **Sign in with Auth0**. A successful callback opens the scoped workspace. `/api/config` should show `"auth_mode":"auth0"`. A 403 after login means the verified identity lacks a mapping. A callback mismatch usually means the registered URL differs in hostname, port or path. **Sign out** revokes the local session and takes the browser through Auth0 logout. [Auth0 logout settings](https://auth0.com/docs/authenticate/login/logout/redirect-users-after-logout)

The callback uses the authorization code flow with PKCE, state and nonce. FastAPI validates the ID token and issues an eight-hour HttpOnly Relay session. Changes to an identity's role or customer scope apply on its next authorized request. Production deployments require matching HTTPS callback and logout URLs.

### Grant additional customer access

The Auth0 identity's primary customer is in `relay_identities`. An administrator can grant extra customers in the configured database’s SQL editor using their IDs from `SELECT customer_id, company_name FROM customers ORDER BY customer_id`. The identity's viewer or operator role applies to every granted customer. For example, substitute the actual issuer and User ID to add Beta Systems (customer 2):

```sql
INSERT INTO relay_customer_grants (issuer, subject, customer_id)
VALUES ('https://YOUR-AUTH0-DOMAIN/', 'YOUR-FULL-USER-ID', 2)
ON CONFLICT DO NOTHING;
```

Refresh Relay to see the additional accounts in **New ticket**. To revoke an extra grant, delete its row using all three key values. Access is checked on each API request, including requests made with an existing session.

## Architecture

```mermaid
flowchart LR
    Browser[Operator or viewer] --> API[FastAPI and role checks]
    API --> Workflow[LangGraph support workflow]
    Workflow --> Index[Page and passage index]
    Index --> PDFs[Seven source manuals]
    Workflow --> DB[(PostgreSQL or SQLite)]
    Workflow -. optional .-> Model[Local Ollama]
    DB --> Review[Conversation and human review queue]
    DB --> Metrics[Observability dashboard]
    Workflow -. optional traces .-> Langfuse[Langfuse]
```

```mermaid
flowchart TD
    Q[Question and ticket context] --> I[Classify intent and plan route]
    I --> D[Retrieve documentation]
    I --> A[Validate account and regional incidents]
    D --> S[Assess impact and evidence confidence]
    A --> S
    S -->|New risk discovered| V[Reclassify and collect handoff evidence]
    S -->|Routine| G[Return grounded guidance]
    V --> E[Escalation manager]
    E --> H[Human claim and review]
    H --> C[Record resolution and audit event]
```

Relay uses deterministic LangGraph agents and parameterized SQL. With a PostgreSQL connection, it stores the manuals as pgvector sparse TF-IDF vectors and ranks passages by exact cosine distance. A file path selects the SQLite backend. Each response records the selected route, evidence, reasons and confidence heuristic. SQL evidence is scoped to the selected account and its region. A regional alert warrants review and does not establish the cause of a customer's symptoms.

For documentation questions, Relay retrieves up to two pages using the current question and relevant follow-up context. It selects passages or shorter verbatim spans and records the source URL for each answer in `turns.result.answer_citations`. The ticket view links each excerpt to its PDF page. When retrieval returns no answer, the workflow requests review.

### Local Qwen synthesis

Run Ollama on the Relay host, then download the pinned four-bit instruct model and warm it before a demo:

```sh
ollama pull qwen3:4b-instruct-2507-q4_K_M
curl -fsS http://127.0.0.1:11434/api/generate -d '{"model":"qwen3:4b-instruct-2507-q4_K_M","keep_alive":"30m","options":{"num_ctx":4096}}'
```

Set `RELAY_OLLAMA_MODEL='qwen3:4b-instruct-2507-q4_K_M'` in the private .env, load the environment and restart Relay. Eligible turns send the question and retrieved citation candidates to Ollama on loopback. Qwen ranks them by index. Relay verifies the selected text against its source, and retains the original answer on timeout, empty selection or invalid output. The two-second model timeout and daily call budget apply. The ticket result records the model, prompt version and outcome under `usage`; Langfuse receives the same metadata for attempted calls. A value of `verified` indicates Relay used the selected citations.

## Local PostgreSQL with pgvector

For an existing local PostgreSQL 18 installation with a private pgvector-enabled cluster in `.relay-postgres/`, use the following procedure. Local peer authentication uses your macOS account. The server accepts Unix socket connections in `/tmp` on port 55432. After a reboot, start it from the project directory before launching Relay.

```sh
pg_ctl -D .relay-postgres -l .relay-postgres/server.log start
```

For that local cluster, set `SUPPORT_DB='postgresql:///enterprise_support_db?port=55432'`. Load it using the startup commands above. For Neon, use the project's connection URI as SUPPORT_DB instead. For another PostgreSQL installation, create an empty database with pgvector 0.7 or newer installed on the server. Enable the extension in the database with `CREATE EXTENSION IF NOT EXISTS vector` as an administrator. Grant the application role permission to create tables in its schema. Relay seeds the starter records and builds the manual vectors on first startup.

With the project environment loaded, verify the extension and indexed passage count:

```sh
psql "$SUPPORT_DB" -c "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
psql "$SUPPORT_DB" -c "SELECT count(*) AS indexed_passages FROM vectors"
```

Use `pg_dump -Fc "$SUPPORT_DB" -f relay.dump` for a PostgreSQL backup. To stop the dedicated server, run `pg_ctl -D .relay-postgres stop`.

### Neon response times

Relay reuses PostgreSQL connections through `psycopg-pool`, installed by `requirements.txt`. Each server process opens a pool per database URI with a minimum of one connection and a maximum of eight. Account authorization still runs on each request. Relay batches independent dashboard and ticket-history queries, calculates workspace P95 in PostgreSQL, and batches ticket updates, turn history and audit writes within one transaction.

The 29 November 2026 timing check measured the median of three warm, read-only calls against the configured Neon database.

| Operation | Before | After |
|---|---:|---:|
| Workspace data | 3.58 s | 0.81 s |
| Ticket detail | 4.41 s | 1.23 s |

These timings cover the scoped read handlers. For user-visible latency, inspect the full request in the browser’s Network panel. Ticket submission can also include authentication, a write transaction and local Qwen inference. The tracker HTTP benchmark uses a separate synthetic SQLite workload.

## Data operations

For SQLite, set `SUPPORT_DB` to an absolute database path on persistent storage. The process needs write access to its parent directory. The first start creates the schema and seeds the supplied examples. Stop the process with Ctrl+C. For a consistent online backup, use SQLite's backup API or CLI `.backup` command. To restore, stop the service and point `SUPPORT_DB` to the restored database.

The PDF index is packaged with the application. After replacing source PDFs run `python scripts/index_manuals.py` with Poppler's pdftotext on PATH, then restart. Set `PDFTOTEXT` to select another executable path.

### Delete a ticket

Open the ticket, select **Delete ticket**, and confirm the displayed RLY number. This permanently removes the ticket, conversation turns and audit history from the Relay database in one transaction. Operators can delete tickets within their assigned customer scope. Deletion does not remove traces previously exported to Langfuse.

The API endpoint is `DELETE /api/tickets/{id}`. Success returns HTTP 204 with an empty body. A viewer receives 403, and a missing or out-of-scope ticket returns 404 to an operator.

## Guardrails

New tickets and follow-ups pass through a rule-based scope check before agent routing. “How is the weather in Mumbai?” returns HTTP 422 and creates no ticket or turn. “The weather API integration returns error 401” is a support issue and proceeds to triage. A recognized continuation such as “Is it still active?” is accepted on an existing conversation. If a legitimate question is rejected, include the affected product or account and the symptom.

Ticket intake redacts common labeled passwords, API keys, access and refresh tokens, client secrets, and HTTP Basic or Bearer authorization values before saving new subjects, turns, and review notes. This pattern-based check covers the listed formats. Existing ticket history is retained.

Retrieved excerpts must appear on the named page in the packaged manual corpus before Relay displays them or sends them to optional synthesis. A missing structured policy rule lowers confidence and sends the case for human review. Recognized requests to bypass support controls also trigger review. The decision trace and handoff reasons appear in ticket detail. Model synthesis is disabled for escalated tickets. Session scope, parameterized database access, operator permissions, and the claim-before-resolution check continue to enforce access and workflow decisions independently of ticket text.

## Escalation workflow

Open a ticket and enter a note. Choose **Escalate to a team**, select the receiving team, and submit. Automatically escalated tickets enter the same **Escalations** queue. The handoff shows the assigned team, account and regional incidents. The ticket retains its conversation, page citations, decision traces and audit history.

An operator uses **Claim escalation** to move the case into review. **Transfer escalation** records the reason and receiving team and sends it back to the queue for a fresh claim. A new Security handoff also requires a fresh claim when it changes the team. **Resolve ticket** records the resolution note and closes a claimed case. The queue uses Relay's shared operator role; claims record the role rather than an individual operator identity.

The scoped endpoint `POST /api/tickets/{id}/review` accepts `action` and a `question` containing the note. For `escalate` and `transfer`, supply `team` as `Engineering`, `Security`, or `Support Management`. Each transition updates the ticket and its audit history in one transaction.

## Agent orchestration

Each ticket turn starts a deterministic coordinator. Intent Classification chooses a route. The coordinator delegates account and policy lookups to Account Validation and manual search to Documentation Retrieval as the route requires. Incident Severity Assessment checks the collected evidence. The Escalation Manager can revise the route, request missing evidence, and hand the case to a human. If a manual search has no hits, the coordinator checks the account and reassesses severity before collecting handoff guidance.

The ticket detail API returns `agent_events` in each new turn's result. Each event records the phase, responsible role, and outcome. Escalated turns include a `handoff` with the receiving team, severity, confidence, reasons, prior turn IDs, and evidence links. Reviewers can inspect the associated account and incident records in `validation` and the chronological steps in **Decision trace**.

## Query routing

Each ticket turn stores the initial source choice in `planned_route`, the outcome in `route`, and the reason in `trace`. “Explain the incident lifecycle” searches manuals. “List active incidents in our region” queries SQL. “How does my tier affect API limits?” uses both. A handoff request, critical regional incident found in SQL, or insufficient retrieval evidence can lead to multi-agent review. Follow-ups such as “What about P0?” reuse the previous topic. A new question such as “HTTP 401?” starts a fresh retrieval.

## SQL policy lookups

In a ticket, ask “What is our first response time for P1?” Relay looks up the selected customer's SLA tier and returns the matching first-response target. “What is the critical security patch deadline?” reads the security response and patch targets. “What are the escalation triggers?” returns the documented conditions, thresholds and actions. Each lookup records the rows under `validation.policy_rules` and links to the source policy pages. These queries run on both database backends.

## Evaluation and observability

```sh
python -m pip install -r requirements-test.txt
python -m unittest discover -v
python evaluate.py
```

Run these checks in a fresh shell using the local example settings. The isolated acceptance suite writes per-query outcomes and measured timings to [evaluation.json](evaluation.json). It covers 15 documentation questions, 10 structured lookups, 10 hybrid questions, 10 incident cases and five explicit handoffs. The task-success check evaluates expected routing, handoff, specified severity, and where applicable source manual or account fields. It does not grade every troubleshooting sentence. Additional API checks exercise session enforcement, viewer restrictions, human review sequencing, audit history, source delivery and persistence between requests.

### Inspect a turn in Langfuse

In the private `.env`, set `LANGFUSE_BASE_URL` to the project’s regional host and supply `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`. Restart Relay, submit a support question, then open **Langfuse → Tracing → relay.support_turn**. Expand the trace for agent timings. Open **Metadata** for the route, severity, confidence, escalation flag, evidence count and model usage. For new turns, **Input** shows the operator’s question and **Output** shows the answer steps in display order. Relay applies its credential redaction to both fields. Earlier traces can have empty previews. The child generation `relay.ollama.rank_citations` reports Ollama's input and output token counts and estimated USD cost. The example rates are $0.10 per million input tokens and $0.30 per million output tokens. Override them with `RELAY_OLLAMA_INPUT_USD_PER_MILLION` and `RELAY_OLLAMA_OUTPUT_USD_PER_MILLION` before starting Relay. The external inference charge is $0. Turns answered without Ollama add zero inference cost. Missing counts or invalid rates leave the estimate unavailable. Relay’s Observability view totals metered turns for the day within the viewer’s customer scope. Previously imported turns use `relay.support_turn.historical`.

Expand **documentation_retrieval → search_manuals** for the search query, passage count, cited pages, and duration. Under **account_validation**, **lookup_account** shows the scoped account lookup and **lookup_policy** appears when a policy rule is requested. **search_tickets** appears under the support turn for a ticket-list lookup. Each executed operation is a Langfuse **TOOL** observation. The stdio MCP server also traces calls to the shared **search_manuals** function when Langfuse is configured.

Open **Scores** on a new support-turn trace to inspect Relay’s deterministic RAG evaluation (0 to 1). `faithfulness` measures how many documentation steps have support in their cited retrieved passages. `context_utilization` measures how many retrieved passages support the displayed answer. SQL-only lookups skip this evaluation.

For questions matching the 15 documentation reference cases, `context_precision` measures the fraction of relevant passages before citation filtering, `context_recall` measures coverage of the labeled manuals, and `answer_relevance` checks the answer against the reference content pattern. An empty retrieval scores zero on the labeled retrieval metrics. Reference-dependent scores are omitted for unlabeled questions. Trace metadata under `rag_evaluation` identifies the reference, evaluator, and counts.


### SLO measurement

One evaluation window is a complete run of the labeled starter workload with optional model synthesis disabled. Each objective is evaluated on that run. The evaluator records the target, pass/fail decision, per-case timing and outcome, and UTC timestamp. A missed objective returns a nonzero exit status after saving the report.

| Indicator | Target | Measurement |
| --- | --- | --- |
| Task success | ≥90% | Passing labeled cases / 50 |
| Structured case accuracy | ≥95% | Passing SQL and hybrid cases / 20, including account fields and regional scope |
| Critical misclassification | <3% | Critical labels assigned another severity / all critical labels |
| Required handoff completion | 100% | Turns with a handoff record / 15 labeled escalation cases |
| Low-confidence handoff | 100% | Handoffs / all turns below 70 confidence, including a dedicated unknown-query probe that must cross the threshold |
| Workflow p95 | ≤3,000 ms | Nearest-rank 95th percentile over 50 serial turns, timing the workflow and default synthesis on an open connection |
| External model spend | $0 per turn | Maximum reported external inference cost among the 50 turns in default mode |
| HTTP ticket creation p95 | ≤2 seconds at each concurrency | 60 requests each at 1, 4 and 12 workers on a disposable scaled SQLite copy. Every request must also return the expected status and result. |

Run the following from the project directory with the initialized PostgreSQL connection exported in `SUPPORT_DB`:

```sh
python evaluate.py --configured-db
# Create the synthetic load fixture once per extraction.
python generate_capstone_sql_data.py --sqlite evidence/validation/scaled.sqlite3
python load_check.py
```

The [PostgreSQL report](evidence/validation/slo-configured.json) records an in-process benchmark against the starter labels using a read-only transaction. The [HTTP report](evidence/validation/load.json) includes loopback transport, authentication, ticket persistence and response serialization. These runs measure local default-mode performance. Production availability, monthly support response times, infrastructure costs, and optional model latency require separate observations.

## Four-minute live demonstration

Run `python demo.py` and open [the guided walkthrough](http://127.0.0.1:8766/demo). Select **Start walkthrough**. Eight 30-second chapters drive the real console through document retrieval, SQL-based severity correction, escalation, human review, resolution and metrics. **Next chapter** advances immediately. Each launch uses a separate temporary database. Stop the demo process to discard that session.

## Deployment boundary

The included configuration serves an internal demonstration or pilot on one host. Operators and viewers use server-assigned customer scopes. A production rollout requires named identities, TLS, secret management, capacity and recovery testing, and durable external audit retention. The submission starts with SQLite and LangGraph. PostgreSQL/pgvector and Langfuse use the settings in .env.example.


## Tracker verification

Run the following from the project directory with test dependencies installed. The scaled generator adds 120 customers, 1,000 tickets, 50 incidents and 120 article records to the original fixtures. Skip the generation step if the fixture already exists. Its SQLite mode requires a new filename. An existing benchmark can be reused for load testing.

```sh
python generate_capstone_sql_data.py --sqlite evidence/validation/scaled.sqlite3
python evaluate.py
python check_tracker.py
python load_check.py
RELAY_JUDGE_MODEL=qwen3:4b-instruct-2507-q4_K_M python judge.py
```

The judge requires a local Ollama service with the named model. Read [the release review](PROJECT_REVIEW.md) for acceptance definitions, deployment gaps and security findings. To expose documentation search to an MCP client, configure a stdio server using the project Python executable and the absolute path to tool_server.py. It supports initialization, tool discovery and search_manuals with a query string. Authentication-sensitive account and ticket records are available through the role-checked application API.

Set RELAY_DAILY_MODEL_CALL_LIMIT to a nonnegative integer to change the UTC-day local inference budget. The observability screen reports local model calls recorded on visible turns. Cost records for historical turns created before this change are unavailable.

## Tracker SLO scorecard

Run `python workbook_slo.py` from the installed environment. It generates a temporary seeded SQLite workload, runs the labeled task and quality suites, benchmarks HTTP at 1, 4 and 12 workers, and grades the 15 documentation answers with local Ollama. Set `RELAY_JUDGE_MODEL` to choose an installed judge. The answer workload uses extractive synthesis. View the timestamped results in **Observability → Tracker SLOs** or `evidence/validation/workbook-slo.json`. The command exits nonzero on failed, invalid or unavailable checks.

The saved [16-objective scorecard](evidence/validation/workbook-slo.json) from 29 November 2026 recorded 16 passes. Open **Observability → Tracker SLOs** for individual targets and measured values.

Faithfulness checks the documentation answer against cited page text. Answer relevance checks labeled content criteria. Precision and recall aggregate relevant passages and expected manuals across the documentation fixtures. Accuracy combines task correctness and labeled answer relevance. Risk accuracy uses all severity-labeled acceptance and complex-case fixtures. End-to-end latency uses the worst of the three HTTP P95 measurements. RBAC counts failed access checks; guardrail effectiveness measures the fraction of defined control probes passed, including unrelated requests. The judge score is the mean normalized 0–4 rubric score; a failed negative control invalidates it. These measurements describe a synthetic benchmark window.
