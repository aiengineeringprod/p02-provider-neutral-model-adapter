"""Normalises provider-native failures into the shared error taxonomy.

Messages are fixed strings per category. Provider exception text is never copied, because
it can echo prompts, endpoints or credentials.
"""

import asyncio

import openai
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
)

from .contracts import ErrorCategory


class ProviderFailure(Exception):
    """A normalised failure raised by an adapter or by the service layer."""

    def __init__(self, category: ErrorCategory, code: str, message: str):
        self.category = category
        self.code = code
        self.message = message
        super().__init__(f"{category}:{code}")


def normalise_exception(exc: BaseException) -> ProviderFailure:
    """Map a provider SDK exception to the taxonomy. Order matters: timeouts subclass connection errors."""
    if isinstance(exc, ProviderFailure):
        return exc
    if isinstance(exc, asyncio.TimeoutError | TimeoutError | APITimeoutError):
        return ProviderFailure("dependency_timeout", "PROVIDER_TIMEOUT", "Provider timed out")
    if isinstance(exc, RateLimitError):
        return ProviderFailure("rate_limit", "PROVIDER_RATE_LIMITED", "Provider rate limit reached")
    if isinstance(exc, AuthenticationError):
        return ProviderFailure(
            "authentication", "PROVIDER_AUTH_FAILED", "Provider rejected credentials"
        )
    if isinstance(exc, PermissionDeniedError):
        return ProviderFailure(
            "authorization", "PROVIDER_FORBIDDEN", "Provider denied this operation"
        )
    if isinstance(exc, NotFoundError):
        return ProviderFailure(
            "configuration", "PROVIDER_TARGET_NOT_FOUND", "Deployment or model not found"
        )
    if isinstance(exc, BadRequestError):
        return ProviderFailure(
            "validation", "PROVIDER_REJECTED_REQUEST", "Provider rejected the request shape"
        )
    if isinstance(exc, InternalServerError | APIConnectionError):
        return ProviderFailure(
            "dependency_unavailable", "PROVIDER_UNAVAILABLE", "Provider unavailable"
        )
    if isinstance(exc, APIStatusError):
        return ProviderFailure(
            "dependency_unavailable", "PROVIDER_ERROR", "Provider returned an error"
        )
    if isinstance(exc, openai.OpenAIError):
        return ProviderFailure("dependency_unavailable", "PROVIDER_ERROR", "Provider call failed")
    return ProviderFailure("internal", "INTERNAL_FAILURE", "Unexpected local failure")
