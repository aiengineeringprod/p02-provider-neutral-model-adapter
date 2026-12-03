"""Service policy: capability gates, deadlines, retries, token budget and JSON validation.

These tests drive app.service.execute with scripted fake providers and a fake clock, so every
retry and timeout decision is deterministic and needs no network.
"""

import httpx
import openai
import pytest

from app.errors import ProviderFailure
from app.providers import ModelProvider, ProviderResult
from app.service import estimate_tokens, execute
from tests.helpers import make_request

ALL_CAPS = frozenset({"structured_output", "token_usage", "fault_injection"})


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class ScriptedProvider(ModelProvider):
    name = "scripted"

    def __init__(
        self, script, *, retry_safe=True, caps=ALL_CAPS, configured=True, clock=None, cost=0.0
    ):
        self.script = list(script)
        self.calls = []
        self.retry_safe = retry_safe
        self.capabilities = caps
        self._configured = configured
        self.clock = clock
        self.cost = cost

    @property
    def configured(self):
        return self._configured

    async def complete(self, call):
        self.calls.append(call)
        if self.clock is not None:
            self.clock.now += self.cost
        item = self.script.pop(0) if self.script else ok()
        if isinstance(item, BaseException):
            raise item
        return item


def ok(
    text="A bounded retry stops after a fixed number of attempts.",
    total=40,
    prompt=12,
    completion=28,
):
    return ProviderResult(
        text=text,
        model="scripted-model",
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=total,
    )


def rate_limited():
    return ProviderFailure("rate_limit", "PROVIDER_RATE_LIMITED", "limited")


async def run(request, provider, clock=None, **options):
    sleeps: list[float] = []
    clock = clock or FakeClock()

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        clock.now += seconds

    outcome = await execute(request, provider, sleep=fake_sleep, clock=clock, **options)
    return outcome, sleeps


async def test_success_records_one_attempt_and_usage():
    outcome, sleeps = await run(make_request(), ScriptedProvider([ok()]))
    assert outcome.status == "succeeded"
    assert outcome.output.startswith("A bounded retry")
    assert outcome.usage.total_tokens == 40 and outcome.usage.reported
    assert [a.outcome for a in outcome.attempts] == ["succeeded"]
    assert sleeps == []


async def test_json_format_returns_parsed_object():
    outcome, _ = await run(
        make_request(response_format="json"), ScriptedProvider([ok(text='{"summary": "ok"}')])
    )
    assert outcome.status == "succeeded"
    assert outcome.parsed == {"summary": "ok"}


@pytest.mark.parametrize("text", ['["a", "list"]', "not json at all", '{"truncated": '])
async def test_malformed_json_is_normalised_and_not_retried(text):
    provider = ScriptedProvider([ok(text=text)])
    outcome, sleeps = await run(make_request(response_format="json", max_retries=3), provider)
    assert outcome.status == "failed"
    assert outcome.error.category == "malformed_output"
    assert len(provider.calls) == 1 and sleeps == []
    assert outcome.parsed is None


async def test_missing_fault_injection_is_refused_before_any_call():
    provider = ScriptedProvider([ok()], caps=frozenset({"structured_output", "token_usage"}))
    outcome, _ = await run(make_request(scenario="rate_limited_once"), provider)
    assert outcome.status == "failed"
    assert outcome.error.category == "capability_unsupported"
    assert outcome.capabilities_required == ["fault_injection"]
    assert provider.calls == []


async def test_json_without_structured_output_capability_is_refused():
    provider = ScriptedProvider([ok()], caps=frozenset({"token_usage"}))
    outcome, _ = await run(make_request(response_format="json"), provider)
    assert outcome.error.category == "capability_unsupported"
    assert provider.calls == []


async def test_unconfigured_provider_makes_no_remote_call():
    provider = ScriptedProvider([ok()], configured=False)
    outcome, _ = await run(make_request(), provider)
    assert outcome.error.category == "configuration"
    assert outcome.error.code == "PROVIDER_NOT_CONFIGURED"
    assert provider.calls == []


async def test_rate_limit_is_retried_then_succeeds_with_backoff():
    provider = ScriptedProvider([rate_limited(), ok()])
    outcome, sleeps = await run(make_request(max_retries=2), provider)
    assert outcome.status == "succeeded"
    assert len(provider.calls) == 2
    assert outcome.attempts[0].retryable and outcome.attempts[0].backoff_ms == 250
    assert sleeps == [0.25]


async def test_retries_stop_at_the_configured_limit():
    provider = ScriptedProvider([rate_limited(), rate_limited(), rate_limited()])
    outcome, sleeps = await run(make_request(max_retries=1), provider)
    assert outcome.status == "failed"
    assert outcome.error.category == "rate_limit"
    assert outcome.error.retryable is True
    assert len(provider.calls) == 2 and len(outcome.attempts) == 2
    assert sleeps == [0.25]


async def test_zero_retries_means_exactly_one_call():
    provider = ScriptedProvider([rate_limited(), ok()])
    outcome, sleeps = await run(make_request(max_retries=0), provider)
    assert outcome.status == "failed" and len(provider.calls) == 1 and sleeps == []


async def test_backoff_doubles_and_respects_the_cap():
    provider = ScriptedProvider([rate_limited()] * 4)
    _, sleeps = await run(make_request(max_retries=3), provider, backoff_cap=0.75)
    assert sleeps == [0.25, 0.5, 0.75]


async def test_timeout_on_non_retry_safe_provider_is_unknown_outcome():
    provider = ScriptedProvider([TimeoutError(), ok()], retry_safe=False)
    outcome, sleeps = await run(make_request(max_retries=3), provider)
    assert outcome.status == "unknown_outcome"
    assert outcome.error.category == "unknown_remote_outcome"
    assert outcome.error.retryable is False
    assert len(provider.calls) == 1 and sleeps == []


async def test_timeout_on_retry_safe_provider_is_retried():
    provider = ScriptedProvider([TimeoutError(), ok()], retry_safe=True)
    outcome, _ = await run(make_request(max_retries=1), provider)
    assert outcome.status == "succeeded"
    assert outcome.attempts[0].category == "dependency_timeout"


async def test_server_error_on_non_retry_safe_provider_is_unknown_not_retried():
    failure = ProviderFailure("dependency_unavailable", "PROVIDER_UNAVAILABLE", "5xx")
    provider = ScriptedProvider([failure], retry_safe=False)
    outcome, _ = await run(make_request(max_retries=3), provider)
    assert outcome.status == "unknown_outcome" and len(provider.calls) == 1


async def test_authentication_failure_is_terminal():
    provider = ScriptedProvider([ProviderFailure("authentication", "PROVIDER_AUTH_FAILED", "no")])
    outcome, sleeps = await run(make_request(max_retries=3), provider)
    assert outcome.status == "failed"
    assert outcome.error.category == "authentication"
    assert len(provider.calls) == 1 and sleeps == []


async def test_deadline_stops_retries_before_the_next_backoff():
    clock = FakeClock()
    provider = ScriptedProvider([rate_limited(), ok()], clock=clock, cost=0.2)
    outcome, sleeps = await run(
        make_request(timeout_seconds=0.3, max_retries=3), provider, clock=clock
    )
    assert outcome.status == "failed"
    assert outcome.error.category == "rate_limit"
    assert len(provider.calls) == 1 and sleeps == []


async def test_budget_refuses_a_call_it_cannot_cover_without_calling():
    provider = ScriptedProvider([ok()])
    request = make_request(prompt="word " * 400, max_output_tokens=256, token_budget=256)
    outcome, _ = await run(request, provider)
    assert outcome.error.category == "token_budget_exceeded"
    assert provider.calls == []


async def test_reported_overrun_discards_output_and_is_flagged():
    provider = ScriptedProvider([ok(total=5000, prompt=4000, completion=1000)])
    outcome, _ = await run(make_request(token_budget=4096), provider)
    assert outcome.status == "failed"
    assert outcome.error.category == "token_budget_exceeded"
    assert outcome.output is None
    assert outcome.attempts[-1].code == "TOKEN_BUDGET_OVERRUN"


async def test_usage_is_summed_across_attempts_and_failed_attempts_are_not_charged():
    provider = ScriptedProvider([rate_limited(), ok(total=100, prompt=60, completion=40)])
    outcome, _ = await run(make_request(max_retries=1), provider)
    assert outcome.usage.total_tokens == 100
    assert outcome.usage.prompt_tokens == 60 and outcome.usage.completion_tokens == 40
    assert [a.outcome for a in outcome.attempts] == ["failed", "succeeded"]


async def test_unreported_usage_is_charged_at_the_conservative_estimate():
    request = make_request(max_output_tokens=50)
    provider = ScriptedProvider([ProviderResult(text="unmetered reply", model=None)])
    outcome, _ = await run(request, provider)
    assert outcome.status == "succeeded"
    assert outcome.usage.reported is False
    assert outcome.usage.prompt_tokens is None
    assert outcome.usage.total_tokens == estimate_tokens(request.prompt) + 50


async def test_unexpected_exception_is_internal_and_message_is_generic():
    provider = ScriptedProvider([RuntimeError("db password=hunter2")])
    outcome, _ = await run(make_request(), provider)
    assert outcome.error.category == "internal"
    assert "hunter2" not in outcome.error.message


async def test_sdk_rate_limit_from_provider_is_retried():
    response = httpx.Response(429, request=httpx.Request("POST", "https://x.invalid"))
    sdk = openai.RateLimitError("limited", response=response, body=None)
    provider = ScriptedProvider([sdk, ok()])
    outcome, _ = await run(make_request(max_retries=1), provider)
    assert outcome.status == "succeeded"
    assert outcome.attempts[0].category == "rate_limit"


def test_estimate_tokens_is_at_least_one_and_about_four_chars_per_token():
    assert estimate_tokens("") == 1
    assert estimate_tokens("abcd" * 10) == 10
