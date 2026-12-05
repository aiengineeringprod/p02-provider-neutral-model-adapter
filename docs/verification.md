# Verification evidence

## Current fixture Compose/browser release

Run date: 2026-12-05. Namespace: `ci-p02-5e6ad0cc37f8`.
Source SHA-256: `888921c3cd7af75b87e437025c61df2f70b2291051aad638b26d651a1fe5df16`.
The fingerprint matched before/after verification.

| Check | Result |
|---|---|
| Compose configuration, image builds and readiness | passed |
| Backend tests | **104 passed, zero skipped** |
| Frontend tests, type check and production build | **11 passed, zero skipped** |
| Chromium end-to-end flow | **1 passed, zero skipped** |
| Public readiness, OpenAPI and Swagger | passed; **9 paths** |
| Working screenshots | **7 refreshed** |
| Owned stack and temporary-volume cleanup | passed |

```bash
python3 .github/scripts/compose_ci.py --project-id p02 --browser
```

The browser verifies fixture generation, normalized output and usage, injected
rate-limit retry, capability refusal before an unsupported Azure request,
history, Code Explained, embedded Swagger and seven questions in each quiz track.
The 390 px workbench has no horizontal overflow.
[JSON/log evidence](../../../quality/ci-checks/p02-browser-release/results.json)
and the [working workbench screenshot](screenshots/workbench.png) are retained;
all seven README-linked captures now come from this container run.

This is a fixture working-tree run, not hosted Actions, a clean checkout or live
provider acceptance. No Azure or OpenAI-compatible credentials/calls were used.
Existing databases/volumes were untouched. Collector trace queries, deployment,
independent sign-off and live-provider validation remain open. The historical
benchmark and backend lint were not rerun by this campaign.

## Historical native evidence

Status key: **Verified** (run and passing in this session), **Partially** (some parts run),
**Not verified** (not run; reason given). Results are from the local session described at the end.

## Commands and results

| Check | Command | Result |
|---|---|---|
| Backend unit tests (no database) | `pytest -m "not db"` in a venv | **81 passed** |
| Backend API tests (isolated PostgreSQL 17) | `TEST_DATABASE_URL=...p02_test pytest` | **104 passed** total (23 `db` tests) |
| Backend lint | `ruff check app tests` | 7 minor findings (E501 line length, one UP031); not gating |
| Frontend types | `tsc --noEmit` | **Passed** (exit 0) |
| Frontend unit tests | `vitest run` (colon-free copy) | **11 passed** (2 files: format, quiz) |
| Frontend production build | `npm run build` (colon-free copy) | **Passed** |
| Browser flow and screenshots | Playwright, Chromium, live stack on 5202 | **1 test passed**; **7 screenshots** written |
| OpenAPI export | `curl /openapi.json` from the running API | Written to `api/openapi.json` (9 paths) |
| Declared offline workload | `eval/benchmark.py`, 64 requests, concurrency 4 | **64/64 succeeded**; see `eval/results.json` |
| Compose configuration | `docker compose config --quiet` | **Passed** (exit 0; parses without the daemon) |
| Compose stack health | `docker compose up --build -d`, `/health/ready` | **Not verified** (Docker engine did not respond) |
| Compose test profile | `docker compose --profile test run --rm tests` | **Not verified** |

Why Docker was not verified: `docker version` reported the client, but every request to the
Docker Desktop engine timed out (exit 124) for the whole session. The stack was therefore run
natively: uvicorn with the same environment variables against PostgreSQL 17 (Homebrew), and the
Vite dev server on port 5202 with its `/api`, `/health`, `/openapi.json` and `/docs` proxy. The
Dockerfiles and `compose.yaml` were written but not built.

Two local workarounds were needed because the project path contains `:`. Python venv creation,
Vite's filesystem allow-list, Vitest module resolution and `npx` all fail with that path. Vitest,
the build and the UI server ran from a colon-free mirror of `frontend/`. Python tests ran from the
project path with `PYTHONPATH=.`.

## Acceptance criteria (PRD section 12)

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Setup and execution work from a clean checkout using documented commands | **Partially** | Native run verified (venv, uvicorn, Vite). Compose path not run. |
| 2 | API contracts and configuration are versioned | **Verified** | `CONTRACT_VERSION = "p02.generation/v1"` in `contracts.py`, returned by `/health/live`; `test_openapi_documents_every_operation_with_a_summary`; `api/openapi.json` exported. |
| 3 | At least 10 positive, negative and boundary tests exist | **Verified** | `test_contracts.py`: 15 rejected and 12 accepted boundary values, plus fingerprint and extra-field cases; `test_errors.py`: 12 mappings; `test_service.py`: 24 policy cases. |
| 4 | Authorization and tenant isolation tests pass | **Verified** | `test_protected_routes_require_a_valid_key`, `test_identity_in_body_must_match_the_credential`, `test_tenant_isolation_hides_other_tenants_records`, `test_list_returns_the_tenant_latest_first`, `test_metrics_are_operator_only_and_expose_adapter_counters`, `test_code_endpoint_is_allowlisted`. Run against PostgreSQL 17. |
| 5 | Timeout, retry and unknown-outcome behaviour is demonstrated | **Verified** | Unit: `test_rate_limit_is_retried_then_succeeds_with_backoff`, `test_retries_stop_at_the_configured_limit`, `test_backoff_doubles_and_respects_the_cap`, `test_timeout_on_non_retry_safe_provider_is_unknown_outcome`, `test_deadline_stops_retries_before_the_next_backoff`. Adapter: `test_azure_server_error_is_unknown_outcome_because_azure_is_not_retry_safe`, `test_azure_429_is_normalised_and_retried_by_the_service`. API: `test_unknown_outcome_scenario_is_never_reported_as_success`, `test_stale_in_progress_record_is_reconciled_to_unknown_outcome`. UI flow: injected `rate_limited_once` shows one retry. |
| 6 | Traces and operational metrics are queryable | **Partially** | Metrics: `/metrics` returns `p02_invocations_total` (test-verified). Traces: spans `generation.accept` and `provider.attempt` are created in code, and Jaeger is in Compose, but no trace was exported or queried in Jaeger. |
| 7 | README includes architecture, local run, test, security and troubleshooting | **Verified** | `README.md` sections; detail in `docs/architecture.md`. |
| 8 | Known limitations and deferred production controls are documented | **Verified** | `docs/architecture.md` (deferred controls, residual risks), README "Known limitations". |

## PRD functional requirements (section 5)

| FR | Requirement | Where covered |
|---|---|---|
| 1 | Validated request with tenant, caller, purpose, correlation | `ModelRequest`, `Principal`, `X-Request-ID` middleware |
| 2 | Explicit, versioned contract | `CONTRACT_VERSION`, OpenAPI export |
| 3 | Validate all externally supplied proposals | JSON object validation in `service.execute`; strict Pydantic input |
| 4 | Deadlines, budgets, retry limits, cancellation | Deadline and budget in `service.py`; retry limit per request. Cancellation: **deferred** (deadline bounds the call; no cancel endpoint). |
| 5 | Persist state for idempotency, recovery and audit | `store.py`, `test_same_key_and_payload_replays_the_same_invocation`, reconciliation test |
| 6 | Structured result with status and actionable error codes | `Invocation`, `ErrorInfo`, taxonomy endpoint |
| 7 | Health, readiness and operational metrics | `/health/live`, `/health/ready`, `/metrics` |
| 8 | Deterministic fixtures and replayable scenarios | `FixtureProvider` scenarios; UI scenario selector |

## Browser evidence

The Playwright flow (`frontend/e2e/project.spec.ts`) connects, sends a fixture prompt, injects a
rate limit, sends an Azure request with a scenario and observes `capability_unsupported`, then
visits Invocation History, Knowledge Base pages, Code Explained (including `azure_openai.py`),
Tools, Glossary, API Explorer with embedded Swagger, all four quiz tracks with seven questions,
and a 390 px layout with no horizontal overflow. Screenshots:
`workbench.png`, `invocation-history.png`, `knowledge-base.png`, `code-explained.png`,
`api-explorer.png`, `understanding.png`, `mobile.png`.

## Benchmark (offline fixture workload)

`eval/results.json`: 64 requests, concurrency 4, all succeeded. Client-observed end-to-end latency
p50 13.82 ms, p95 28.46 ms, p99 32.47 ms, throughput about 242 requests/s. These numbers describe
service overhead on one laptop through the Vite proxy. They are not model latency or capacity
claims. The run used a single process with no load from other tenants.

## Not verified during the historical native run

- Live Azure OpenAI inference, authentication (API key or managed identity), and the `max_completion_tokens` field on a real deployment.
- The OpenAI-compatible adapter against any real server.
- Docker Compose build, startup, health and the `tests` / `ui-tests` profiles (Docker engine unresponsive; `compose config` passed).
- Azure Bicep compilation (`az` and Bicep CLI not installed) and any cloud deployment.
- Trace export and querying in Jaeger; OTLP export.
- Load tests beyond the 64-request smoke benchmark; failure injection at the database layer.
- Clean-checkout setup on another machine.
