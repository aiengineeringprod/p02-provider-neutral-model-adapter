import hashlib
import hmac
import logging
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.exc import SQLAlchemyError

from . import service
from .config import Settings
from .contracts import (
    CONTRACT_VERSION,
    ERROR_TAXONOMY,
    DomainError,
    ErrorResponse,
    Invocation,
    ModelRequest,
    Principal,
    ProviderInfo,
    TaxonomyEntry,
)
from .providers import build_providers
from .store import Store
from .telemetry import attempts, configure_tracing, invocations, latency, retries, tokens, tracer

logger = logging.getLogger("p02")
api_key = APIKeyHeader(name="X-API-Key", auto_error=False)
MAX_ACTIVE_CALLS_DEFAULT = 8

SOURCE_MODULES = {
    "contracts": "contracts.py",
    "errors": "errors.py",
    "service": "service.py",
    "base": "providers/base.py",
    "fixture": "providers/fixture.py",
    "azure_openai": "providers/azure_openai.py",
    "openai_compatible": "providers/openai_compatible.py",
    "store": "store.py",
    "main": "main.py",
}


async def authenticate(request: Request, key: Annotated[str | None, Depends(api_key)]) -> Principal:
    if key:
        for configured, principal in request.app.state.settings.auth_keys.items():
            if hmac.compare_digest(key, configured):
                return principal
    raise DomainError(401, "AUTHENTICATION_REQUIRED", "Provide a valid X-API-Key")


Identity = Annotated[Principal, Depends(authenticate)]
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[\w.-]+$")
]


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configured = settings or Settings.from_env()
        app.state.settings = configured
        app.state.store = Store(configured.database_url, configured.stale_after_seconds)
        app.state.providers = build_providers(configured)
        app.state.active_calls = 0
        tracing = configure_tracing()
        try:
            await app.state.store.initialize()
            yield
        finally:
            await app.state.store.close()
            for provider in app.state.providers.values():
                await provider.aclose()
            if tracing:
                tracing.shutdown()

    app = FastAPI(
        title="P02 | Provider-Neutral Model Adapter",
        version="1.0.0",
        description=(
            "Send one prompt through a typed, provider-neutral adapter. Every provider implements the "
            "same interface; the service owns capability negotiation, deadlines, bounded retries, token "
            "budgets and error normalisation. All operations require X-API-Key. POST uses "
            "Idempotency-Key and returns the normalised invocation record, including provider failures. "
            "Fixture mode is deterministic and offline; Azure and OpenAI-compatible modes need configuration."
        ),
        lifespan=lifespan,
        responses={
            code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 422, 429, 500, 503)
        },
        swagger_ui_parameters={"persistAuthorization": False},
        openapi_tags=[
            {
                "name": "Generation",
                "description": "Send a prompt through the adapter and read results.",
            },
            {
                "name": "Providers",
                "description": "Provider identity, capabilities and configuration state.",
            },
            {"name": "Contracts", "description": "Error taxonomy and contract version."},
            {"name": "Operations", "description": "Health, readiness and metrics."},
            {"name": "Knowledge", "description": "Allowlisted learning source."},
            {"name": "Session", "description": "Authenticated identity."},
        ],
    )

    @app.middleware("http")
    async def correlation(request: Request, call_next):
        request.state.request_id = str(uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def error_response(request: Request, status: int, code: str, message: str):
        return JSONResponse(
            status_code=status,
            content={
                "error": {"code": code, "message": message},
                "request_id": getattr(request.state, "request_id", str(uuid4())),
            },
        )

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        logger.warning("request_rejected code=%s request_id=%s", exc.code, request.state.request_id)
        return error_response(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Never echo request input: prompts are user content.
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        logger.warning("validation_rejected request_id=%s", request.state.request_id)
        return error_response(request, 422, "VALIDATION_FAILED", f"Invalid fields: {fields}")

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        logger.error(
            "request_failed type=%s request_id=%s", type(exc).__name__, request.state.request_id
        )
        return error_response(request, 500, "INTERNAL_FAILURE", "See server logs using request_id")

    @app.get("/health/live", tags=["Operations"], summary="Process liveness")
    async def live() -> dict[str, str]:
        return {"status": "alive", "version": "1.0.0", "contract": CONTRACT_VERSION}

    @app.get("/health/ready", tags=["Operations"], summary="Database readiness")
    async def ready(request: Request) -> dict[str, str]:
        try:
            await request.app.state.store.ready()
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            logger.error("readiness_failed type=%s", type(exc).__name__)
            raise DomainError(503, "DATABASE_UNAVAILABLE", "Database is not ready") from exc
        return {"status": "ready"}

    @app.get("/api/v1/session", tags=["Session"], summary="Authenticated identity")
    async def session(principal: Identity) -> Principal:
        return principal

    @app.get(
        "/api/v1/providers",
        response_model=list[ProviderInfo],
        tags=["Providers"],
        summary="Provider capabilities and configuration state",
        description="Lists every adapter behind the shared interface. Secrets are never returned.",
    )
    async def providers(request: Request, principal: Identity) -> list[ProviderInfo]:
        return [
            ProviderInfo(
                name=name,
                configured=provider.configured,
                model=provider.model,
                capabilities=sorted(provider.capabilities),
                retry_safe=provider.retry_safe,
            )
            for name, provider in request.app.state.providers.items()
        ]

    @app.get(
        "/api/v1/taxonomy",
        response_model=list[TaxonomyEntry],
        tags=["Contracts"],
        summary="Normalised error taxonomy",
    )
    async def taxonomy(principal: Identity) -> list[TaxonomyEntry]:
        return [
            TaxonomyEntry(
                category=category, retryable=retryable, http_status=status, meaning=meaning
            )
            for category, (retryable, status, meaning) in ERROR_TAXONOMY.items()
        ]

    @app.get("/metrics", tags=["Operations"], summary="Operator-only Prometheus metrics")
    async def metrics(principal: Identity) -> Response:
        if principal.role != "operator":
            raise DomainError(403, "OPERATOR_REQUIRED", "Metrics require an operator identity")
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    @app.post(
        "/api/v1/generations",
        response_model=Invocation,
        status_code=201,
        tags=["Generation"],
        summary="Send one prompt through the provider-neutral adapter",
        description=(
            "Runs the prompt through the chosen provider under the request deadline, retry limit and "
            "token budget. Returns 201 with the normalised record, including provider failures "
            "(status failed or unknown_outcome). Returns 200 with the same record when the same "
            "Idempotency-Key and payload are replayed. Returns 409 when the key is reused with a "
            "different payload."
        ),
        responses={201: {"description": "Invocation recorded with its normalised outcome"}},
    )
    async def create_generation(
        body: ModelRequest,
        request: Request,
        response: Response,
        principal: Identity,
        idempotency_key: IdempotencyKey,
    ) -> Invocation:
        if body.tenant_id != principal.tenant_id or body.caller_id != principal.caller_id:
            raise DomainError(
                403, "IDENTITY_MISMATCH", "Tenant and caller must match the credential"
            )
        state = request.app.state
        fingerprint = body.fingerprint()
        with tracer.start_as_current_span("generation.accept") as span:
            trace_id = f"{span.get_span_context().trace_id:032x}"
            created_at = datetime.now(UTC)
            record = Invocation(
                id=uuid4(),
                tenant_id=principal.tenant_id,
                caller_id=principal.caller_id,
                idempotency_key=idempotency_key,
                purpose=body.purpose,
                provider=body.provider,
                status="in_progress",
                response_format=body.response_format,
                scenario=body.scenario,
                limits={
                    "max_output_tokens": body.max_output_tokens,
                    "token_budget": body.token_budget,
                    "timeout_seconds": body.timeout_seconds,
                    "max_retries": body.max_retries,
                },
                prompt_chars=len(body.prompt),
                prompt_sha256=hashlib.sha256(body.prompt.encode()).hexdigest(),
                request_fingerprint=fingerprint,
                capabilities_required=service.required_capabilities(body),
                usage={"total_tokens": 0, "reported": True},
                trace_id=trace_id,
                created_at=created_at,
            )
            if state.active_calls >= state.settings.max_concurrent_calls:
                raise DomainError(
                    429, "CAPACITY_EXHAUSTED", "Concurrent call limit reached; retry later"
                )
            stored, created = await state.store.begin(record, fingerprint)
        if not created:
            response.status_code = 200
            response.headers["Location"] = f"/api/v1/generations/{stored.id}"
            return stored

        provider = state.providers[body.provider]
        state.active_calls += 1
        started = time.monotonic()
        try:
            outcome = await service.execute(
                body,
                provider,
                backoff_base=state.settings.backoff_base_seconds,
                backoff_cap=state.settings.backoff_cap_seconds,
            )
        finally:
            state.active_calls -= 1
        elapsed = time.monotonic() - started

        final = record.model_copy(
            update={
                "status": outcome.status,
                "model": outcome.model,
                "output": outcome.output,
                "parsed": outcome.parsed,
                "usage": outcome.usage,
                "attempts": outcome.attempts,
                "error": outcome.error,
                "latency_ms": round(elapsed * 1000, 2),
                "completed_at": datetime.now(UTC),
                "capabilities_required": outcome.capabilities_required,
            }
        )
        await state.store.finish(final)

        invocations.labels(provider=body.provider, status=final.status).inc()
        latency.labels(provider=body.provider).observe(elapsed)
        tokens.labels(provider=body.provider).inc(outcome.usage.total_tokens)
        for attempt in outcome.attempts:
            attempts.labels(provider=body.provider, outcome=attempt.outcome).inc()
            if attempt.retryable:
                retries.labels(provider=body.provider, category=attempt.category or "unknown").inc()
        logger.info(
            "invocation_finished id=%s provider=%s status=%s", final.id, body.provider, final.status
        )
        return final

    @app.get(
        "/api/v1/generations",
        response_model=list[Invocation],
        tags=["Generation"],
        summary="Latest 50 invocations in the authenticated tenant",
    )
    async def list_generations(request: Request, principal: Identity) -> list[Invocation]:
        return await request.app.state.store.list(principal.tenant_id)

    @app.get(
        "/api/v1/generations/{invocation_id}",
        response_model=Invocation,
        tags=["Generation"],
        summary="One invocation with attempts, usage and normalised error",
    )
    async def get_generation(
        invocation_id: UUID, request: Request, principal: Identity
    ) -> Invocation:
        return await request.app.state.store.get(str(invocation_id), principal.tenant_id)

    @app.get("/api/v1/code/{module}", tags=["Knowledge"], summary="Allowlisted learning source")
    async def code(module: str, principal: Identity) -> dict[str, str]:
        if module not in SOURCE_MODULES:
            raise DomainError(
                404, "MODULE_NOT_FOUND", f"Choose one of: {', '.join(SOURCE_MODULES)}"
            )
        path = Path(__file__).parent / SOURCE_MODULES[module]
        return {"module": f"app/{SOURCE_MODULES[module]}", "source": path.read_text()}

    return app


app = create_app()
