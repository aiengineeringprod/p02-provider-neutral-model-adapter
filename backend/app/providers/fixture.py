"""Deterministic offline provider. It is a test fixture, not model inference.

Scenarios inject faults on chosen attempts so retry, timeout and error paths can be replayed
without any network access or cost.
"""

import hashlib
from typing import ClassVar

from ..errors import ProviderFailure
from .base import ModelProvider, ProviderCall, ProviderResult


class FixtureProvider(ModelProvider):
    name: ClassVar[str] = "fixture"
    capabilities: ClassVar[frozenset[str]] = frozenset(
        {"structured_output", "token_usage", "fault_injection"}
    )
    retry_safe: ClassVar[bool] = True
    MODEL: ClassVar[str] = "fixture-deterministic-v1"

    @property
    def model(self) -> str:
        return self.MODEL

    async def complete(self, call: ProviderCall) -> ProviderResult:
        scenario = call.scenario
        if scenario == "rate_limited_once" and call.attempt == 1:
            raise ProviderFailure(
                "rate_limit", "PROVIDER_RATE_LIMITED", "Fixture rate limit (injected)"
            )
        if scenario == "timeout_then_ok" and call.attempt == 1:
            raise ProviderFailure(
                "dependency_timeout", "PROVIDER_TIMEOUT", "Fixture timeout (injected)"
            )
        if scenario == "server_error":
            raise ProviderFailure(
                "dependency_unavailable", "PROVIDER_UNAVAILABLE", "Fixture 5xx (injected)"
            )
        if scenario == "auth_failure":
            raise ProviderFailure(
                "authentication", "PROVIDER_AUTH_FAILED", "Fixture auth failure (injected)"
            )
        if scenario == "unknown_outcome":
            raise ProviderFailure(
                "unknown_remote_outcome", "UNKNOWN_REMOTE_OUTCOME", "Reply lost (injected)"
            )

        prompt_words = len(call.prompt.split())
        if scenario == "malformed_output":
            text = '{"summary": "truncated'
        elif call.response_format == "json":
            digest = hashlib.sha256(call.prompt.encode()).hexdigest()
            text = (
                '{"summary": "fixture summary", "word_count": %d, "prompt_sha256_prefix": "%s"}'
                % (prompt_words, digest[:12])
            )
        else:
            preview = " ".join(call.prompt.split()[:8])
            text = f"Fixture reply: the prompt has {prompt_words} words and starts with: {preview}"

        words = text.split()
        if len(words) > call.max_output_tokens:
            text = " ".join(words[: call.max_output_tokens])
        completion_tokens = len(text.split())
        return ProviderResult(
            text=text,
            model=self.MODEL,
            prompt_tokens=prompt_words,
            completion_tokens=completion_tokens,
            total_tokens=prompt_words + completion_tokens,
        )
