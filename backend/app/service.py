"""Provider-independent execution policy.

This module owns every decision that must not depend on the vendor: capability negotiation,
configuration checks, the overall deadline, bounded retries with backoff, the retry-safety rule
for timeouts, the token budget, and JSON output validation. It is pure async logic, so the
unit tests drive it with fake providers and a fake clock.
"""

import asyncio
import json
import math
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from opentelemetry import trace

from .contracts import ERROR_TAXONOMY, Attempt, ErrorInfo, ModelRequest, Usage
from .errors import ProviderFailure, normalise_exception
from .providers import ModelProvider, ProviderCall

tracer = trace.get_tracer("p02-model-adapter", "1.0.0")
RETRYABLE = {"rate_limit", "dependency_timeout", "dependency_unavailable"}
RETRY_SAFE_CANDIDATES = {"dependency_timeout", "dependency_unavailable"}
Sleep = Callable[[float], Awaitable[None]]


@dataclass
class Outcome:
    status: str  # succeeded | failed | unknown_outcome
    model: str | None
    output: str | None = None
    parsed: dict[str, Any] | None = None
    usage: Usage = field(default_factory=lambda: Usage(total_tokens=0, reported=True))
    attempts: list[Attempt] = field(default_factory=list)
    error: ErrorInfo | None = None
    capabilities_required: list[str] = field(default_factory=list)


def required_capabilities(request: ModelRequest) -> list[str]:
    required: list[str] = []
    if request.response_format == "json":
        required.append("structured_output")
    if request.scenario != "none":
        required.append("fault_injection")
    return required


def estimate_tokens(text: str) -> int:
    """Conservative pre-call estimate (about four characters per token). Used only for budgeting."""
    return max(1, math.ceil(len(text) / 4))


def _error(failure: ProviderFailure) -> ErrorInfo:
    return ErrorInfo(
        category=failure.category,
        code=failure.code,
        message=failure.message,
        retryable=ERROR_TAXONOMY[failure.category][0],
    )


def _parse_object(text: str) -> dict[str, Any] | None:
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


async def execute(
    request: ModelRequest,
    provider: ModelProvider,
    *,
    sleep: Sleep = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
    backoff_base: float = 0.25,
    backoff_cap: float = 2.0,
) -> Outcome:
    required = required_capabilities(request)
    outcome = Outcome(status="failed", model=provider.model, capabilities_required=required)

    # Gate 1: capability negotiation. A missing feature is refused before any remote call.
    missing = sorted(set(required) - set(provider.capabilities))
    if missing:
        outcome.error = _error(
            ProviderFailure(
                "capability_unsupported",
                "CAPABILITY_UNSUPPORTED",
                f"Provider {provider.name} does not offer: {', '.join(missing)}",
            )
        )
        return outcome
    # Gate 2: deployment configuration. Still no remote call.
    if not provider.configured:
        outcome.error = _error(
            ProviderFailure(
                "configuration",
                "PROVIDER_NOT_CONFIGURED",
                f"Provider {provider.name} is not configured",
            )
        )
        return outcome

    deadline = clock() + request.timeout_seconds
    reserve = estimate_tokens(request.prompt) + request.max_output_tokens
    charged = 0  # tokens counted against the budget across every attempt
    prompt_sum = 0
    completion_sum = 0
    all_reported = True
    number = 0

    def usage() -> Usage:
        return Usage(
            prompt_tokens=prompt_sum if all_reported else None,
            completion_tokens=completion_sum if all_reported else None,
            total_tokens=charged,
            reported=all_reported,
        )

    def fail(failure: ProviderFailure) -> Outcome:
        outcome.status = (
            "unknown_outcome" if failure.category == "unknown_remote_outcome" else "failed"
        )
        outcome.error = _error(failure)
        outcome.usage = usage()
        return outcome

    while True:
        number += 1
        # Gate 3: the budget must cover the next call's estimated prompt plus its output cap.
        if charged + reserve > request.token_budget:
            return fail(
                ProviderFailure(
                    "token_budget_exceeded",
                    "TOKEN_BUDGET_EXHAUSTED",
                    "The remaining token budget cannot cover another call",
                )
            )
        remaining = deadline - clock()
        if remaining <= 0:
            return fail(
                ProviderFailure(
                    "dependency_timeout", "DEADLINE_EXCEEDED", "Deadline reached before the call"
                )
            )

        call = ProviderCall(
            prompt=request.prompt,
            response_format=request.response_format,
            max_output_tokens=request.max_output_tokens,
            attempt=number,
            scenario=request.scenario,
        )
        started = clock()
        failure: ProviderFailure | None = None
        result = None
        with tracer.start_as_current_span("provider.attempt") as span:
            span.set_attribute("p02.provider", provider.name)
            span.set_attribute("p02.attempt", number)
            try:
                result = await asyncio.wait_for(provider.complete(call), timeout=remaining)
            except TimeoutError:
                failure = ProviderFailure(
                    "dependency_timeout",
                    "DEADLINE_EXCEEDED",
                    "Provider did not answer before the deadline",
                )
            except Exception as exc:  # noqa: BLE001 - always normalised, never re-raised raw
                failure = normalise_exception(exc)
            latency_ms = (clock() - started) * 1000
            span.set_attribute("p02.outcome", "failed" if failure else "succeeded")

        if failure is None and result is not None:
            # Success at the transport level. Account for usage first, then validate.
            outcome.model = result.model or provider.model
            if result.total_tokens is not None:
                call_tokens = result.total_tokens
                prompt_sum += result.prompt_tokens or 0
                completion_sum += result.completion_tokens or 0
            else:
                call_tokens = reserve  # unreported usage is charged at the conservative estimate
                all_reported = False
            charged += call_tokens
            if charged > request.token_budget:
                outcome.attempts.append(
                    Attempt(
                        number=number,
                        outcome="failed",
                        category="token_budget_exceeded",
                        code="TOKEN_BUDGET_OVERRUN",
                        latency_ms=latency_ms,
                        total_tokens=call_tokens,
                    )
                )
                return fail(
                    ProviderFailure(
                        "token_budget_exceeded",
                        "TOKEN_BUDGET_OVERRUN",
                        "Reported tokens exceeded the budget; output discarded",
                    )
                )
            if request.response_format == "json":
                parsed = _parse_object(result.text)
                if parsed is None:
                    outcome.attempts.append(
                        Attempt(
                            number=number,
                            outcome="failed",
                            category="malformed_output",
                            code="MALFORMED_JSON_OUTPUT",
                            latency_ms=latency_ms,
                            total_tokens=call_tokens,
                        )
                    )
                    return fail(
                        ProviderFailure(
                            "malformed_output",
                            "MALFORMED_JSON_OUTPUT",
                            "Output is not a JSON object",
                        )
                    )
                outcome.parsed = parsed
            outcome.attempts.append(
                Attempt(
                    number=number,
                    outcome="succeeded",
                    latency_ms=latency_ms,
                    total_tokens=call_tokens,
                )
            )
            outcome.output = result.text
            outcome.status = "succeeded"
            outcome.usage = usage()
            return outcome

        assert failure is not None
        if failure.category in RETRY_SAFE_CANDIDATES and not provider.retry_safe:
            # A sent, non-idempotent call with no reply may still be running or already billed.
            failure = ProviderFailure(
                "unknown_remote_outcome",
                "UNKNOWN_REMOTE_OUTCOME",
                "No confirmed reply from a non-retry-safe provider; not retried",
            )
        # Gate 4: bounded retries. Only rate limits and retry-safe transport failures qualify.
        delay = min(backoff_base * (2 ** (number - 1)), backoff_cap)
        will_retry = (
            failure.category in RETRYABLE
            and (number - 1) < request.max_retries
            and clock() + delay < deadline
        )
        outcome.attempts.append(
            Attempt(
                number=number,
                outcome="failed",
                category=failure.category,
                code=failure.code,
                latency_ms=latency_ms,
                retryable=will_retry,
                backoff_ms=int(delay * 1000) if will_retry else 0,
            )
        )
        if not will_retry:
            return fail(failure)
        await sleep(delay)
