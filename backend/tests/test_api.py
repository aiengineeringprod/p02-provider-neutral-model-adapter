"""API contract, authorization, tenant isolation and durability tests.

These need an isolated PostgreSQL database. Set TEST_DATABASE_URL to a database whose name starts
with p02_test. The Compose `tests` service provides one; without it these tests are skipped.
"""

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.contracts import Invocation, Principal
from app.main import create_app
from tests.helpers import make_request

KEY_A = "test-a-" + "a" * 40
KEY_B = "test-b-" + "b" * 40
KEY_OPERATOR = "test-op-" + "c" * 40

pytestmark = pytest.mark.db


def _database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; database-backed API tests were not run")
    if not url.rsplit("/", 1)[-1].startswith("p02_test"):
        pytest.fail("TEST_DATABASE_URL must point at a database whose name starts with p02_test")
    return url


@pytest.fixture
async def client():
    tenant = f"test-{uuid4()}"
    settings = Settings(
        database_url=_database_url(),
        auth_keys={
            KEY_A: Principal(tenant_id=tenant, caller_id="engineer", role="engineer"),
            KEY_B: Principal(tenant_id=f"other-{tenant}", caller_id="other", role="engineer"),
            KEY_OPERATOR: Principal(tenant_id=tenant, caller_id="ops", role="operator"),
        },
        backoff_base_seconds=0.0,
        backoff_cap_seconds=0.0,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
            yield http, app, tenant


def body(tenant, **changes):
    values = {
        "tenant_id": tenant,
        "caller_id": "engineer",
        "purpose": "Contract validation run",
        "prompt": "Explain why adapters normalise errors.",
    }
    values.update(changes)
    return values


def auth(key=KEY_A, idem=None):
    headers = {"X-API-Key": key}
    if idem:
        headers["Idempotency-Key"] = idem
    return headers


def idem() -> str:
    return uuid4().hex


async def post(http, payload, key=KEY_A, idem_key=None):
    return await http.post(
        "/api/v1/generations", json=payload, headers=auth(key, idem_key or idem())
    )


async def test_protected_routes_require_a_valid_key(client):
    http, _, tenant = client
    assert (await http.get("/api/v1/generations")).status_code == 401
    assert (
        await http.get("/api/v1/generations", headers=auth("wrong-key-" + "x" * 40))
    ).status_code == 401
    response = await http.post(
        "/api/v1/generations", json=body(tenant), headers={"Idempotency-Key": "k1"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"


async def test_idempotency_key_is_required(client):
    http, _, tenant = client
    response = await http.post("/api/v1/generations", json=body(tenant), headers=auth())
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_FAILED"


async def test_identity_in_body_must_match_the_credential(client):
    http, _, tenant = client
    response = await post(http, body(tenant, caller_id="someone-else"))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "IDENTITY_MISMATCH"


async def test_validation_errors_do_not_echo_the_prompt(client):
    http, _, tenant = client
    secret = "PROMPT-SECRET-XYZ"
    response = await post(http, body(tenant, prompt=secret, max_output_tokens=0))
    assert response.status_code == 422
    assert secret not in response.text
    assert response.json()["error"]["message"].startswith("Invalid fields:")
    assert "request_id" in response.json()


async def test_fixture_success_returns_normalised_record(client):
    http, _, tenant = client
    response = await post(http, body(tenant))
    assert response.status_code == 201
    record = Invocation.model_validate(response.json())
    assert record.status == "succeeded"
    assert record.provider == "fixture" and record.model == "fixture-deterministic-v1"
    assert record.output and record.usage.total_tokens > 0 and record.usage.reported
    assert record.latency_ms is not None and record.completed_at is not None
    assert len(record.trace_id) == 32
    assert len(record.prompt_sha256) == 64
    assert [a.outcome for a in record.attempts] == ["succeeded"]


async def test_same_key_and_payload_replays_the_same_invocation(client):
    http, _, tenant = client
    key = idem()
    payload = body(tenant)
    first = await post(http, payload, idem_key=key)
    replay = await post(http, payload, idem_key=key)
    assert first.status_code == 201 and replay.status_code == 200
    assert first.json()["id"] == replay.json()["id"]


async def test_same_key_with_different_payload_is_a_conflict(client):
    http, _, tenant = client
    key = idem()
    await post(http, body(tenant), idem_key=key)
    changed = await post(http, body(tenant, prompt="A different prompt entirely."), idem_key=key)
    assert changed.status_code == 409
    assert changed.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


async def test_rate_limit_scenario_recovers_after_one_retry(client):
    http, _, tenant = client
    response = await post(http, body(tenant, scenario="rate_limited_once", max_retries=2))
    record = response.json()
    assert record["status"] == "succeeded"
    assert [a["outcome"] for a in record["attempts"]] == ["failed", "succeeded"]
    assert record["attempts"][0]["category"] == "rate_limit"
    assert record["attempts"][0]["retryable"] is True


async def test_authentication_failure_is_terminal_and_recorded(client):
    http, _, tenant = client
    record = (await post(http, body(tenant, scenario="auth_failure", max_retries=3))).json()
    assert record["status"] == "failed"
    assert record["error"]["category"] == "authentication"
    assert len(record["attempts"]) == 1


async def test_unknown_outcome_scenario_is_never_reported_as_success(client):
    http, _, tenant = client
    record = (await post(http, body(tenant, scenario="unknown_outcome"))).json()
    assert record["status"] == "unknown_outcome"
    assert record["error"]["category"] == "unknown_remote_outcome"
    assert record["output"] is None


async def test_malformed_json_from_provider_is_rejected(client):
    http, _, tenant = client
    record = (
        await post(http, body(tenant, response_format="json", scenario="malformed_output"))
    ).json()
    assert record["status"] == "failed"
    assert record["error"]["category"] == "malformed_output"
    assert record["parsed"] is None


async def test_json_success_returns_a_parsed_object(client):
    http, _, tenant = client
    record = (await post(http, body(tenant, response_format="json"))).json()
    assert record["status"] == "succeeded"
    assert isinstance(record["parsed"], dict)


async def test_unconfigured_azure_is_recorded_as_configuration_failure(client):
    http, _, tenant = client
    record = (await post(http, body(tenant, provider="azure_openai"))).json()
    assert record["status"] == "failed"
    assert record["error"]["category"] == "configuration"
    assert record["attempts"] == []


async def test_capability_gap_is_refused_before_any_remote_call(client):
    http, _, tenant = client
    record = (
        await post(http, body(tenant, provider="azure_openai", scenario="server_error"))
    ).json()
    assert record["error"]["category"] == "capability_unsupported"
    assert record["attempts"] == []


async def test_tenant_isolation_hides_other_tenants_records(client):
    http, _, tenant = client
    created = (await post(http, body(tenant))).json()
    foreign = await http.get(f"/api/v1/generations/{created['id']}", headers=auth(KEY_B))
    assert foreign.status_code == 404
    assert foreign.json()["error"]["code"] == "INVOCATION_NOT_FOUND"
    other_list = (await http.get("/api/v1/generations", headers=auth(KEY_B))).json()
    assert all(item["id"] != created["id"] for item in other_list)
    own = await http.get(f"/api/v1/generations/{created['id']}", headers=auth())
    assert own.status_code == 200


async def test_stale_in_progress_record_is_reconciled_to_unknown_outcome(client):
    http, app, tenant = client
    key = idem()
    payload = make_request(tenant_id=tenant, caller_id="engineer", purpose="Crash recovery check")
    stale = Invocation(
        id=uuid4(),
        tenant_id=tenant,
        caller_id="engineer",
        idempotency_key=key,
        purpose=payload.purpose,
        provider="fixture",
        status="in_progress",
        response_format="text",
        scenario="none",
        limits={},
        prompt_chars=len(payload.prompt),
        prompt_sha256="0" * 64,
        request_fingerprint=payload.fingerprint(),
        trace_id="0" * 32,
        created_at=datetime.now(UTC) - timedelta(hours=1),
    )
    await app.state.store.begin(stale, payload.fingerprint())
    replay = await http.post(
        "/api/v1/generations",
        json=payload.model_dump(mode="json", exclude={"request_id"}),
        headers=auth(idem=key),
    )
    assert replay.status_code == 200
    assert replay.json()["status"] == "unknown_outcome"
    assert replay.json()["error"]["code"] == "EXECUTOR_INTERRUPTED"


async def test_list_returns_the_tenant_latest_first(client):
    http, _, tenant = client
    first = (await post(http, body(tenant))).json()
    second = (await post(http, body(tenant, prompt="Second prompt for ordering."))).json()
    items = (await http.get("/api/v1/generations", headers=auth())).json()
    assert [item["id"] for item in items[:2]] == [second["id"], first["id"]]


async def test_providers_endpoint_lists_adapters_without_secrets(client):
    http, _, _ = client
    providers = (await http.get("/api/v1/providers", headers=auth())).json()
    assert {p["name"] for p in providers} == {"fixture", "azure_openai", "openai_compatible"}
    fixture = next(p for p in providers if p["name"] == "fixture")
    assert fixture["configured"] is True and "fault_injection" in fixture["capabilities"]
    assert "api_key" not in str(providers).lower()


async def test_taxonomy_endpoint_lists_every_category(client):
    http, _, _ = client
    entries = (await http.get("/api/v1/taxonomy", headers=auth())).json()
    assert len(entries) == 13
    assert {e["category"] for e in entries} >= {
        "rate_limit",
        "unknown_remote_outcome",
        "authentication",
    }


async def test_metrics_are_operator_only_and_expose_adapter_counters(client):
    http, _, tenant = client
    await post(http, body(tenant))
    assert (await http.get("/metrics", headers=auth())).status_code == 403
    metrics = await http.get("/metrics", headers=auth(KEY_OPERATOR))
    assert metrics.status_code == 200
    assert "p02_invocations_total" in metrics.text


async def test_readiness_reports_database_state(client):
    http, _, _ = client
    assert (await http.get("/health/ready")).json() == {"status": "ready"}


async def test_code_endpoint_is_allowlisted(client):
    http, _, _ = client
    ok = await http.get("/api/v1/code/service", headers=auth())
    assert ok.status_code == 200 and "async def execute" in ok.json()["source"]
    assert (await http.get("/api/v1/code/..%2Fsecrets", headers=auth())).status_code == 404
    assert (await http.get("/api/v1/code/config", headers=auth())).status_code == 404


async def test_openapi_documents_every_operation_with_a_summary(client):
    http, _, _ = client
    schema = (await http.get("/openapi.json")).json()
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            assert operation.get("summary"), f"{method} {path} has no summary"
    assert "post" in schema["paths"]["/api/v1/generations"]
