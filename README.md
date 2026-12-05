# P02 / Provider-Neutral Model Adapter

Send one prompt through a typed adapter that hides the model vendor. Every provider implements
the same interface. A shared policy layer owns capability checks, deadlines, bounded retries,
token budgets and error normalisation. The workbench shows the normalised response, latency,
token usage and the error taxonomy for each call.

**Stack:** Python 3.11 / FastAPI / Pydantic v2 / SQLAlchemy async · LangChain `AzureChatOpenAI`
and `ChatOpenAI` · PostgreSQL 16 · React 19 / TypeScript / Vite · nginx · OpenTelemetry and Prometheus.

**Verification status:** the original build ran natively while Docker was unavailable.
Newer isolated fixture Compose/browser evidence is recorded separately in
[the verification report](docs/verification.md). Live Azure and OpenAI-compatible
endpoint validation remain independent gates.

![Model workbench after a successful fixture call](docs/screenshots/workbench.png)

## Run with Docker Compose

Docker Desktop with Compose v2 is required. From this directory:

```sh
# Generate local-only configuration. Do not overwrite an existing .env.
umask 077
test ! -e .env && printf 'P02_API_KEY=%s\nPOSTGRES_PASSWORD=%s\n' \
  "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" > .env

docker compose config --quiet
docker compose up --build -d
docker compose ps
curl --fail http://127.0.0.1:5202/health/ready
```

Open **http://127.0.0.1:5202**, choose **Connect**, and paste `P02_API_KEY` from your local
`.env`. The default provider is the offline fixture, so no network or paid call is made.

| Surface | URL |
|---|---|
| UI | http://127.0.0.1:5202 |
| Swagger UI (through the UI) | http://127.0.0.1:5202/docs |
| OpenAPI JSON | http://127.0.0.1:5202/openapi.json |
| Traces (Jaeger, service `p02-model-adapter`) | http://127.0.0.1:16688 |
| Metrics (operator key) | http://127.0.0.1:5202/metrics |

Only the UI and the trace viewer publish loopback ports. PostgreSQL and the API stay inside Compose.
Stop with `docker compose stop`. Invocation records survive restarts in the `postgres-data` volume.

### Screenshots

| Main working view | Knowledge Base | API Explorer |
|---|---|---|
| [workbench.png](docs/screenshots/workbench.png) | [knowledge-base.png](docs/screenshots/knowledge-base.png) | [api-explorer.png](docs/screenshots/api-explorer.png) |

| Invocation history | Code Explained | Check My Understanding | Mobile (390 px) |
|---|---|---|---|
| [invocation-history.png](docs/screenshots/invocation-history.png) | [code-explained.png](docs/screenshots/code-explained.png) | [understanding.png](docs/screenshots/understanding.png) | [mobile.png](docs/screenshots/mobile.png) |

## Try it

1. In **Model Workbench**, keep **Fixture (offline)** and select **Send through adapter**. The
   result shows the output, end-to-end latency, attempts and token usage.
2. Set **Injected scenario** to `rate_limited_once` and send again. Attempt 1 fails with
   `rate_limit`, is retried after backoff, and succeeds.
3. Select **Azure OpenAI** with scenario `server_error`. The request is refused with
   `capability_unsupported` before any remote call, because only the fixture can inject faults.
4. Open **Invocation History** and select a row, or **API Explorer** for the live taxonomy table.

## API

All routes require `X-API-Key`. Tenant and caller in the body must match the key.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health/live`, `/health/ready` | Liveness; readiness reports database state |
| GET | `/api/v1/session` | Authenticated identity |
| GET | `/api/v1/providers` | Adapter capabilities and configuration state (no secrets) |
| GET | `/api/v1/taxonomy` | Error categories, retryability and meaning |
| POST | `/api/v1/generations` | Send a prompt. `Idempotency-Key` required. 201 new, 200 replay, 409 conflict |
| GET | `/api/v1/generations` | Latest 50 invocations in the tenant |
| GET | `/api/v1/generations/{id}` | One invocation with attempts, usage and error |
| GET | `/api/v1/code/{module}` | Allowlisted source for learning |
| GET | `/metrics` | Operator-only Prometheus metrics |

```sh
curl --fail-with-body http://127.0.0.1:5202/api/v1/generations \
  -H "X-API-Key: $P02_API_KEY" \
  -H "Idempotency-Key: $(openssl rand -hex 16)" \
  -H 'Content-Type: application/json' \
  -d '{
    "tenant_id":"learning-lab",
    "caller_id":"local-engineer",
    "purpose":"Compare providers on one prompt",
    "provider":"fixture",
    "prompt":"Explain why adapters need deadlines.",
    "response_format":"text",
    "max_output_tokens":128,
    "token_budget":2048,
    "timeout_seconds":10,
    "max_retries":2,
    "scenario":"none"
  }'
```

Errors use `{"error":{"code","message"},"request_id"}`. Provider outcomes are not HTTP errors: a
failed or unknown provider call returns 201 with `status` set to `failed` or `unknown_outcome`,
an `error.category`, and every attempt. The contract is `p02.generation/v1`. The full schema is in
[api/openapi.json](api/openapi.json).

**Error taxonomy:** `validation`, `authentication`, `authorization`, `conflict`,
`capability_unsupported`, `configuration`, `rate_limit`, `dependency_timeout`,
`dependency_unavailable`, `unknown_remote_outcome`, `malformed_output`, `token_budget_exceeded`,
`internal`.

**Bounds:** prompt 1-4000 characters (no control characters); output 1-2048 tokens; budget
256-16384 tokens; deadline 0.1-60 s; retries 0-3; eight concurrent calls.

## Providers

| Provider | File | Configuration | Retry-safe | Capabilities |
|---|---|---|---|---|
| Fixture (default) | `backend/app/providers/fixture.py` | none | yes | structured output, token usage, fault injection |
| Azure OpenAI | `backend/app/providers/azure_openai.py` | `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT`, optional `AZURE_OPENAI_API_KEY` (otherwise Entra ID) | no | structured output, token usage |
| OpenAI-compatible | `backend/app/providers/openai_compatible.py` | `OPENAI_COMPAT_BASE_URL`, `OPENAI_COMPAT_MODEL`, optional `OPENAI_COMPAT_API_KEY` | no | structured output, token usage |

Edit `.env` to configure a remote provider, then run `docker compose up --build -d api`. Azure
was not reached during verification. The Azure path is covered by tests that use the real SDK
client with a mocked HTTP transport.

## Architecture and design

Read [docs/architecture.md](docs/architecture.md) for the request lifecycle, decision rules, ADRs,
the STRIDE threat model and the deferred production controls. In short:

- `service.py` is the only place that retries, spends budget or enforces the deadline.
- Adapters translate one call. `errors.py` maps every SDK exception into the taxonomy with fixed messages.
- Idempotency is a tenant-scoped unique key plus a payload fingerprint. A record stuck `in_progress`
  past its stale window is reported as `unknown_outcome`, never as success.
- Prompts are not stored, only their hash and length. Output text is stored (retention deferred).

## Tests

```sh
docker compose --profile test run --build --rm tests
docker compose --profile test run --build --rm ui-tests
```

The backend tests use a separate ephemeral PostgreSQL service (`test-db`), never the application
database. The database name must start with `p02_test`. Without `TEST_DATABASE_URL` the 23 API tests
are skipped and reported as skipped; `python -m pytest -m "not db"` runs the 81 unit tests alone.

Native run (Python 3.11+, outside any path containing `:`):

```sh
python3.11 -m venv "$HOME/.venvs/p02"
"$HOME/.venvs/p02/bin/pip" install './backend[test]'
cd backend
TEST_DATABASE_URL="postgresql+asyncpg://USER:PASS@127.0.0.1:5432/p02_test" \
  "$HOME/.venvs/p02/bin/python" -m pytest -q
```

Frontend (run from a path without `:`; Vitest and Vite's file-system checks fail on colon paths):

```sh
cd frontend && npm ci
node node_modules/typescript/bin/tsc --noEmit
node node_modules/vitest/vitest.mjs run
node node_modules/vite/bin/vite.js build
node node_modules/@playwright/test/cli.js install chromium
P02_API_KEY=... node node_modules/@playwright/test/cli.js test   # needs the stack on 5202
```

The browser test refreshes the screenshots in `docs/screenshots/`. The offline benchmark runs
with `P02_API_KEY=... python3 eval/benchmark.py` and writes `eval/results.json`.

## Security

- Secrets come only from `.env` (git-ignored) or the environment. `.env.example` has placeholders.
- `X-API-Key` is compared in constant time. Two roles: `engineer` and `operator`.
- Validation errors never echo request content. Provider exception text is replaced with fixed messages.
- Telemetry carries no prompt text. Metrics are operator-only.
- Outbound HTTP is made only by the two remote adapters, to the endpoint configured in `.env`. The models have no tools and nothing executes model output. Compose does not enforce a network egress policy.

Residual risks and the threat model are in [docs/architecture.md](docs/architecture.md). Local API
keys in `.env` are for development. Put an identity-aware gateway in front before any shared use.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `docker version` hangs or `docker compose up` never starts containers | Docker Desktop engine unresponsive. Restart Docker Desktop, then retry. |
| `401 AUTHENTICATION_REQUIRED` | The key does not match `P02_API_KEY` in `.env`. Recreate `api` after changing `.env`. |
| `409 IDEMPOTENCY_CONFLICT` | The key was reused with a different payload. Use a new `Idempotency-Key`. |
| `403 IDENTITY_MISMATCH` | Body `tenant_id` or `caller_id` differs from the key's principal. |
| Record status `failed`, category `configuration` | Azure or OpenAI-compatible settings are missing. Fixture needs none. |
| Record status `unknown_outcome` | A non-retry-safe call got no reply, or the executor stopped. Reconcile before resending. |
| `capability_unsupported` | The request needs a feature the provider lacks, for example a scenario on Azure. |
| `503 DATABASE_UNAVAILABLE` | PostgreSQL is not ready. Check `docker compose ps db`. |
| Port 5202 or 16688 already in use | Stop the other process or change the mapping in `compose.yaml`. |
| Vitest or Vite fails with "Cannot find module" or "outside of Vite serving allow list" | The path contains `:`. Run the frontend from a colon-free copy. |
| Playwright timeout on the connection form | The UI is not serving on 5202. Check `docker compose logs ui`. |

## Known limitations

- The original native build did not verify Compose; see [current verification](docs/verification.md) for fixture container evidence. Bicep and live Azure remain unverified.
- No cancellation endpoint. The deadline bounds each call, and an interrupted call is recorded as an outcome.
- Token accounting relies on provider-reported usage. Failed calls without usage are not charged.
  Token counts are not billing guarantees.
- Output text is retained with no retention or deletion job. Encryption at rest is not configured.
- Single API replica assumed. The concurrency cap is per process.
- The fixture is deterministic and is not a model. Its benchmark numbers are service overhead only.
- P02 does not include retrieval, tools, MCP or agent loops; those belong to later PRDs.

<!-- COMPOSE_CI:START -->
## Portable Compose CI

The [Compose CI workflow](.github/workflows/compose-ci.yml) runs on pull requests,
pushes to `main`/`master`, and manual dispatch. It builds images, executes backend
and frontend tests, starts a fresh fixture stack, and checks readiness, OpenAPI
and Swagger through the UI proxy.
This project also runs Playwright scenarios; install frontend dependencies and Chromium before running locally.

Run the same checks from this project directory:

```bash
python3 .github/scripts/compose_ci.py --project-id p02 --browser
```

CI generates temporary credentials from `.env.example`; it does not read or
overwrite your `.env`. It removes only its own temporary Compose stack and volumes.
Safe summaries, redacted logs and available browser screenshots are written to
`ci-artifacts/` (git-ignored). No Azure credentials or paid model calls are required.

Workflow presence/configuration validation is not a hosted CI success claim,
live Azure verification or production certification.
<!-- COMPOSE_CI:END -->
