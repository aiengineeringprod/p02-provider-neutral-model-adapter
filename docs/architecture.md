# Architecture, ADRs and threat model

Scope: the vertical slice required by [PRD P02](../../PRDs/P02_provider-neutral-model-adapter_PRD.md):
one prompt, one provider call per request, normalised output and a durable record. There is no
agent loop, retrieval, tool use or MCP surface.

## Components

```mermaid
flowchart LR
  UI[React workbench on 127.0.0.1:5202] -->|/api via nginx| API[FastAPI service]
  API --> AUTH[Authenticate: X-API-Key -> tenant, caller, role]
  AUTH --> GATE[Gates: identity, capabilities, configuration]
  GATE --> SVC[service.execute: deadline, retries, budget, JSON check]
  SVC --> P1[fixture adapter]
  SVC --> P2[azure_openai adapter: AzureChatOpenAI]
  SVC --> P3[openai_compatible adapter: ChatOpenAI]
  SVC --> ERR[errors.normalise_exception]
  API --> STORE[(PostgreSQL: model_invocations)]
  API --> OBS[OpenTelemetry spans + Prometheus]
```

| Module | Responsibility |
|---|---|
| `app/main.py` | Routes, authentication, idempotent submission, metrics, allowlisted source endpoint |
| `app/contracts.py` | Versioned Pydantic contracts, payload fingerprint, error taxonomy |
| `app/service.py` | Provider-independent policy: the only place that retries or spends budget |
| `app/errors.py` | Maps SDK and runtime exceptions to the taxonomy with fixed safe messages |
| `app/providers/base.py` | `ModelProvider` interface, `ProviderCall`, `ProviderResult`, shared LangChain helper |
| `app/providers/fixture.py` | Deterministic offline adapter with fault-injection scenarios |
| `app/providers/azure_openai.py` | Azure OpenAI through LangChain `AzureChatOpenAI` |
| `app/providers/openai_compatible.py` | Any chat-completions server through LangChain `ChatOpenAI` |
| `app/store.py` | Invocation records, tenant-scoped idempotency, stale-record reconciliation |
| `app/telemetry.py` | Metric definitions and OTLP tracing setup |

## Request lifecycle

1. **Authenticate.** `X-API-Key` maps to a principal. Body `tenant_id` and `caller_id` must match it (`IDENTITY_MISMATCH` otherwise). Tenant is never taken from the model or the prompt.
2. **Idempotency.** The fingerprint is a SHA-256 of the canonical payload without `request_id`. The tenant-scoped unique key inserts an `in_progress` record. Replays return the stored record (200); a changed payload returns 409.
3. **Capacity.** At most `MAX_CONCURRENT_CALLS` (default 8) calls run per process; excess returns 429 before a record is written.
4. **Gates** (no remote call on failure): required capabilities versus the provider's declared set, then deployment configuration.
5. **Attempt loop** (`service.execute`): budget pre-check, remaining-deadline `wait_for`, adapter call, usage accounting, JSON validation, then retry-or-stop.
6. **Persist and report.** The final record is written with status, output, usage, attempts, normalised error and latency. The response is 201 even when the provider failed, so the outcome is auditable.

## Decision rules

- **Retry authority.** Only `service.py` retries. SDK retries are disabled (`max_retries=0`) for both remote adapters.
- **Retryable categories.** `rate_limit` always (the provider rejected the call before processing). `dependency_timeout` and `dependency_unavailable` only when the provider is retry-safe.
- **Unknown outcome.** A timeout or server error from a non-retry-safe provider becomes `unknown_remote_outcome` and is never retried. The record status is `unknown_outcome`.
- **Backoff.** `min(base * 2^(n-1), cap)`, skipped if the next attempt would start after the deadline.
- **Token budget.** Before each call: `charged + estimated_prompt + max_output_tokens <= budget`. After each call: reported total is charged; unreported usage is charged at the reserve and the record is flagged `reported: false`.
- **JSON output.** Must parse to a single object, otherwise `malformed_output` (not retried).
- **Recovery.** A row still `in_progress` after `STALE_AFTER_SECONDS` (default 150) is reconciled to `unknown_outcome` with `EXECUTOR_INTERRUPTED`. Recovery never assumes success.

## ADRs

**ADR-001 Adapter interface, not a framework abstraction.** Every provider implements `ModelProvider` (name, capabilities, retry_safe, configured, `complete`). The service branches on declared properties, never on vendor names. Alternative rejected: depending on LangChain's chat interface as the contract, which would leak vendor semantics into policy.

**ADR-002 LangChain only inside adapters.** `AzureChatOpenAI` and `ChatOpenAI` are the model clients behind the interface. Retry, timeout and budget logic does not use LangChain's retry features, so behaviour is identical across providers and testable without network.

**ADR-003 Policy outside the adapter.** Retries, deadlines and budgets live in `service.py`. Adapters translate one call. Consequence: the same policy tests cover every provider.

**ADR-004 Capabilities are negotiated before a call.** Requests needing JSON output or fault injection are refused with `capability_unsupported` and cost nothing. Fault injection exists only in the fixture so that scenarios cannot reach a paid endpoint.

**ADR-005 Provider failures are records, not HTTP errors.** Gateway problems (authentication, validation, conflict) use the error envelope. Anything that happened at a provider is a 201 record with a normalised category, so audit and replay see the same evidence.

**ADR-006 No LangGraph in P02.** P02 is one call per request. A graph would add state without a behaviour to test. P01 demonstrates LangGraph.

**ADR-007 Store the output, not the prompt.** The record keeps prompt length and SHA-256 only. The output is kept so that replays and the UI work. Retention and deletion are deferred (see below).

## Threat model (STRIDE, summarised)

| Threat | Example | Control | Residual risk |
|---|---|---|---|
| Spoofing | Caller submits another tenant's ID | Credential-derived identity; body must match (403) | Shared API keys are local-development only |
| Tampering | Client changes payload under an old key | Fingerprint comparison on replay (409) | None known |
| Repudiation | Provider failure disappears | Records for every accepted call, including failures | Records are mutable by the DB owner; no WORM audit |
| Information disclosure | Prompt in logs or error bodies | Validation errors list field names only; SDK messages replaced with fixed text; prompt not stored | Output text is stored; provider-side retention is outside this system |
| Denial of service | Many slow calls | Concurrency cap, deadline, token budget, bounded retries | Single process; no per-tenant rate limit |
| Elevation of privilege | Engineer reads metrics or source | `/metrics` operator-only; code allowlist; no config exposure | No OIDC or RBAC beyond two roles |
| Prompt injection | Prompt asks the adapter to change tenant | Tenant comes from the credential only; the model is never asked to authorise anything | The model output is untrusted text; downstream consumers must treat it as data |

OWASP LLM Top 10 mapping in this slice: LLM01 (prompt injection) is limited by ADR-003 and the
identity rule; LLM02 (insecure output handling) is limited because output is rendered as text, not HTML;
LLM04 (model denial of service) by budgets and deadlines; LLM06 (excessive agency) is absent because
the adapter executes no tools. NIST AI RMF: MEASURE is supported by the attempts, usage and error
records; MANAGE by the policy limits.

## Deferred production controls

- Output retention and deletion policy, encryption at rest for `model_invocations`.
- Real cancellation of an in-flight call (today the deadline bounds it; there is no cancel endpoint).
- Per-tenant rate limits and quotas; cost attribution beyond token counts.
- Live verification of Azure and the OpenAI-compatible adapter against real endpoints.
- Provider circuit breakers; multi-replica coordination of the concurrency cap.
- Enterprise identity (OIDC) and immutable audit export.
