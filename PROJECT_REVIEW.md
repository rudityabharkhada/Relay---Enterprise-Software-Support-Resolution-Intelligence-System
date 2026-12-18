# Relay project definition and release review

**25 November 2026 · Internal support pilot.** The service desk owns ticket triage and a human operator owns the final disposition of escalated cases. The release decision is open. No production environment or business sign-off is recorded.

## Approach and acceptance

Use the supplied synthetic accounts and manuals to deliver an end-to-end support desk first. Preserve an account-scoped history, attach evidence to decisions, and measure retrieval and human handoff independently. Exercise the full API against a separate scaled database before considering rollout.

| Actor and request | Expected operation | Success evidence |
| --- | --- | --- |
| Operator asks about HTTP 429 | Retrieve a relevant manual passage and page | The response explains retry handling and links to a supporting PDF page. |
| Operator asks about a subscription | Look up the selected account | Tier, region, status, SLA and renewal date match its SQL record. |
| Operator investigates a regional incident | Combine documentation with account and incident data | An open critical incident changes the planned route and opens a handoff. |
| Reviewer handles an escalation | Claim, document recovery, then resolve | Audit records retain both actions. A direct resolution attempt is denied. |
| Customer-scoped viewer reads cases | Filter accounts, tickets, case details and metrics on the server | Only assigned account data is returned. Writes are denied. |
| Human requests intervention or reports data loss | Reassess severity and transfer the conversation | Critical cases and mandatory handoffs reach the human queue. |

## Design decisions

**ADR 1 · Embedded storage and retrieval.** Use SQLite WAL for single-host transactions and persist sparse TF-IDF passage vectors in indexed SQL tables. An exact dot product with normalized document vectors ranks passages. Editorial headings repair PDF table breaks, and excerpts retain their page identity. The app and read-only MCP tool use the same index. This keeps deployment offline and repeatable. A larger deployment should measure database contention and retrieval quality before selecting a dedicated vector service.

**ADR 2 · Orchestration and memory.** Run classification, retrieval, account verification, severity reassessment and escalation as explicit Python stages. A transaction writes a ticket turn, evidence and audit event together. Short follow-ups may carry 2,500 characters of prior context; saved context is capped at 3,000 characters. A case retains its complete event history. No automatic deletion or cross-ticket conversational memory is enabled. The owner must set a retention period before onboarding real customers.

**ADR 3 · Prompt and tool boundaries.** The optional on-device model receives the user question and retrieved excerpts as data. The prompt asks for JSON with verbatim quotes. The application verifies quotes against the retrieved material. High-risk decisions stay in the deterministic workflow. The model has a 160-token generation limit and a default 100 attempted calls per UTC day. A zero budget uses retrieval alone. External inference charges are zero in this design. Hardware and operating costs are unmeasured. The evaluator uses a separate local judge and records a calibration control.

**ADR 4 · Authorization.** Internal operators may work across the service desk. A viewer is restricted to the account configured by the server, defaulting to account 1. Operators can also be restricted to one account. A successful login issues a random, expiring, HTTP-only session cookie. The database stores token digests. Login rotates the presented session; logout revokes it. Sessions issued under local demo mode cannot authorize a password-protected request.

## Verification and limitations

- The original 50-case suite is in `evaluate.py`. The additional audit in `check_tracker.py` checks answer-content criteria, citation text, document relevance, eight complex cases, account isolation, local tool invocation, restricted actions, and model budget exhaustion. The original build's outputs were also scored on the same extended fixtures. These comparisons establish improvement between builds. The project lacks an archived release identified as Prototype 2.
- `load_check.py` starts a loopback HTTP server against a disposable copy of the scaled dataset. It submits 60 tickets each at 1, 4 and 12 concurrent clients. Coverage includes documentation, a reported outage and a regional SQL escalation. Timing includes request/response transport, application work and database writes. These are single-host measurements.
- Faithfulness checks exact support for the delivered documentation answer in the cited PDF text. Answer relevance checks labeled content criteria. Context precision checks retrieved passages for both the expected manual and supporting content. Recall counts relevant expected manuals found with supporting passages. Overall accuracy combines content checks for the 15 documentation questions with the golden expected outcomes on the other 35. This is a labeled-fixture benchmark.
- The security review covered authentication, session expiry, logout, customer scope, role enforcement, parameterized SQL, mandatory escalation review and restricted tool input. All tested scope and control assertions are recorded in `evidence/validation/quality.json`. The code-path review and local control tests do not constitute an independent security certification.
- Remaining release risks include shared role credentials, local audit retention, no login throttling, single-host SQLite write serialization, optional model I/O inside the write transaction, and an uncalibrated small-model quality judge. External identity management, protected ingress, operational ownership and representative production load evidence are required for production acceptance.
- The dashboards and API expose scoped ticket counts, workflow latency, local-model attempts, daily budget, recorded outcomes and per-turn traces. The observability screenshot was refreshed during a real desktop/mobile browser test. HTTP latency in the workbook comes from the separate load test.

## Gates

| Gate | Evidence and disposition |
| --- | --- |
| Requirements and architecture | Definition, ADRs, use cases and diagrams ready. Sponsor approval pending. |
| Prototype 1 | Local FastAPI, source retrieval, SQL lookup and ticket persistence verified. |
| Prototype 2 capabilities | Hybrid routing, risk escalation, trace and review workflow verified on current build. Historical benchmark missing. |
| Backend production readiness | Local controls and load tests passed. Production sign-off deferred pending the risks above. |
| Prototype 3 | Browser workflow, cited responses, resolution, mobile search and metrics verified. |
| Go-live | Local console deployed. External destination, access and release-owner approval remain outstanding. |

The Excel tracker provides the local sprint board. No hosted Miro or Trello board has been created.
