"""Versioned request, response and error contracts for the provider-neutral adapter."""

import hashlib
import json
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

CONTRACT_VERSION = "p02.generation/v1"

Provider = Literal["fixture", "azure_openai", "openai_compatible"]
ResponseFormat = Literal["text", "json"]
Scenario = Literal[
    "none",
    "rate_limited_once",
    "timeout_then_ok",
    "server_error",
    "auth_failure",
    "malformed_output",
    "unknown_outcome",
]
Capability = Literal["structured_output", "token_usage", "fault_injection"]
Status = Literal["in_progress", "succeeded", "failed", "unknown_outcome"]
ErrorCategory = Literal[
    "validation",
    "authentication",
    "authorization",
    "conflict",
    "capability_unsupported",
    "configuration",
    "rate_limit",
    "dependency_timeout",
    "dependency_unavailable",
    "unknown_remote_outcome",
    "malformed_output",
    "token_budget_exceeded",
    "internal",
]

# category -> (retryable by policy, HTTP status used only for gateway-level envelopes, meaning)
ERROR_TAXONOMY: dict[str, tuple[bool, int, str]] = {
    "validation": (False, 422, "Request failed schema or bounds checks. Input is not echoed."),
    "authentication": (False, 401, "Credential is missing or invalid."),
    "authorization": (False, 403, "Tenant or caller in the body does not match the credential."),
    "conflict": (False, 409, "Idempotency key reused with another payload, or still in progress."),
    "capability_unsupported": (
        False,
        422,
        "Provider lacks a feature the request needs. No call made.",
    ),
    "configuration": (False, 503, "Provider is not configured in this deployment. No call made."),
    "rate_limit": (
        True,
        429,
        "Provider rejected the call before processing. Retried with backoff.",
    ),
    "dependency_timeout": (
        True,
        504,
        "Deadline passed. Retried only if the provider is retry-safe.",
    ),
    "dependency_unavailable": (
        True,
        503,
        "Server or connection failure. Retried only if retry-safe.",
    ),
    "unknown_remote_outcome": (
        False,
        504,
        "A non-retry-safe call was sent without a confirmed reply.",
    ),
    "malformed_output": (False, 502, "Model output failed the requested JSON object contract."),
    "token_budget_exceeded": (False, 422, "Reported or reserved tokens exceed the request budget."),
    "internal": (False, 500, "Unexpected local failure. Details exist only in server logs."),
}


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Principal(Contract):
    tenant_id: str = Field(min_length=1, max_length=80)
    caller_id: str = Field(min_length=1, max_length=80)
    role: Literal["engineer", "operator"] = "engineer"


class ModelRequest(Contract):
    """Caller-supplied generation request. Tenant and caller must match the credential."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "request_id": "6f1b0c2e-7f5a-4a52-9d55-1f2c3a4b5c6d",
                    "tenant_id": "learning-lab",
                    "caller_id": "local-engineer",
                    "purpose": "Compare providers on one prompt",
                    "provider": "fixture",
                    "prompt": "Summarise why a provider adapter needs timeouts.",
                    "response_format": "text",
                    "max_output_tokens": 128,
                    "token_budget": 2048,
                    "timeout_seconds": 10,
                    "max_retries": 2,
                    "scenario": "rate_limited_once",
                }
            ]
        },
    )

    request_id: UUID = Field(default_factory=uuid4)
    tenant_id: str = Field(min_length=1, max_length=80)
    caller_id: str = Field(min_length=1, max_length=80)
    purpose: str = Field(min_length=5, max_length=200)
    provider: Provider = "fixture"
    prompt: str = Field(min_length=1, max_length=4000)
    response_format: ResponseFormat = "text"
    max_output_tokens: Annotated[int, Field(strict=True, ge=1, le=2048)] = 256
    token_budget: Annotated[int, Field(strict=True, ge=256, le=16384)] = 4096
    timeout_seconds: Annotated[float, Field(ge=0.1, le=60)] = 20
    max_retries: Annotated[int, Field(strict=True, ge=0, le=3)] = 2
    scenario: Scenario = "none"

    @field_validator("prompt")
    @classmethod
    def no_control_characters(cls, value: str) -> str:
        if any(ord(char) < 32 and char not in "\n\t" for char in value):
            raise ValueError("prompt contains control characters")
        return value

    def fingerprint(self) -> str:
        """Stable hash of the payload. request_id is excluded so retries of one call match."""
        payload = self.model_dump(mode="json", exclude={"request_id"})
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


class Usage(Contract):
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int = 0
    reported: bool = True


class Attempt(Contract):
    number: int
    outcome: Literal["succeeded", "failed"]
    category: ErrorCategory | None = None
    code: str | None = None
    latency_ms: float
    total_tokens: int | None = None
    retryable: bool = False
    backoff_ms: int = 0


class ErrorInfo(Contract):
    category: ErrorCategory
    code: str
    message: str
    retryable: bool


class Invocation(Contract):
    """One accepted generation call and its normalised outcome."""

    id: UUID
    tenant_id: str
    caller_id: str
    idempotency_key: str
    purpose: str
    provider: Provider
    model: str | None = None
    status: Status
    response_format: ResponseFormat
    scenario: Scenario
    limits: dict[str, Any]
    prompt_chars: int
    prompt_sha256: str
    request_fingerprint: str
    capabilities_required: list[str] = Field(default_factory=list)
    output: str | None = None
    parsed: dict[str, Any] | None = None
    usage: Usage = Field(default_factory=Usage)
    attempts: list[Attempt] = Field(default_factory=list)
    latency_ms: float | None = None
    error: ErrorInfo | None = None
    trace_id: str
    contract_version: str = CONTRACT_VERSION
    created_at: datetime
    completed_at: datetime | None = None


class ProviderInfo(Contract):
    name: Provider
    configured: bool
    model: str | None
    capabilities: list[Capability]
    retry_safe: bool


class TaxonomyEntry(Contract):
    category: ErrorCategory
    retryable: bool
    http_status: int
    meaning: str


class ErrorDetail(Contract):
    code: str
    message: str


class ErrorResponse(Contract):
    error: ErrorDetail
    request_id: str


class DomainError(Exception):
    """Gateway-level rejection rendered as the standard error envelope."""

    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.code = code
        self.message = message
        super().__init__(message)
