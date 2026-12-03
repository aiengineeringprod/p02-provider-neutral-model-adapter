import httpx
import openai
import pytest

from app.errors import ProviderFailure, normalise_exception


def sdk_error(cls, status: int):
    request = httpx.Request("POST", "https://provider.invalid/v1/chat/completions")
    response = httpx.Response(status, request=request)
    return cls("provider said something with a secret-looking text", response=response, body=None)


@pytest.mark.parametrize(
    ("exc", "category", "code"),
    [
        (sdk_error(openai.RateLimitError, 429), "rate_limit", "PROVIDER_RATE_LIMITED"),
        (sdk_error(openai.AuthenticationError, 401), "authentication", "PROVIDER_AUTH_FAILED"),
        (sdk_error(openai.PermissionDeniedError, 403), "authorization", "PROVIDER_FORBIDDEN"),
        (sdk_error(openai.NotFoundError, 404), "configuration", "PROVIDER_TARGET_NOT_FOUND"),
        (sdk_error(openai.BadRequestError, 400), "validation", "PROVIDER_REJECTED_REQUEST"),
        (
            sdk_error(openai.InternalServerError, 500),
            "dependency_unavailable",
            "PROVIDER_UNAVAILABLE",
        ),
        (
            openai.APIConnectionError(request=httpx.Request("POST", "https://x.invalid")),
            "dependency_unavailable",
            "PROVIDER_UNAVAILABLE",
        ),
        (
            openai.APITimeoutError(request=httpx.Request("POST", "https://x.invalid")),
            "dependency_timeout",
            "PROVIDER_TIMEOUT",
        ),
        (TimeoutError(), "dependency_timeout", "PROVIDER_TIMEOUT"),
        (RuntimeError("internal detail with prompt text"), "internal", "INTERNAL_FAILURE"),
    ],
)
def test_maps_sdk_and_runtime_errors_to_taxonomy(exc, category, code):
    failure = normalise_exception(exc)
    assert failure.category == category
    assert failure.code == code


def test_messages_never_echo_provider_or_local_text():
    failure = normalise_exception(RuntimeError("prompt=hunter2 key=sk-live"))
    assert "hunter2" not in failure.message and "sk-live" not in failure.message
    provider_failure = normalise_exception(sdk_error(openai.RateLimitError, 429))
    assert "secret-looking" not in provider_failure.message


def test_existing_provider_failure_passes_through_unchanged():
    original = ProviderFailure("rate_limit", "PROVIDER_RATE_LIMITED", "Limit")
    assert normalise_exception(original) is original
