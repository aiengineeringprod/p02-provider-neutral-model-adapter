"""Adapter conformance and SDK-path tests.

The Azure and OpenAI-compatible adapters are exercised through their real LangChain/OpenAI
client code. Only the HTTP transport is replaced by httpx.MockTransport, so no network or
paid call is made.
"""

import json

import httpx
import pytest
from langchain_openai import AzureChatOpenAI, ChatOpenAI
from pydantic import SecretStr

from app.config import Settings
from app.errors import ProviderFailure
from app.providers import (
    KNOWN_CAPABILITIES,
    AzureOpenAIProvider,
    FixtureProvider,
    OpenAICompatibleProvider,
    ProviderCall,
    build_providers,
)
from app.service import execute
from tests.helpers import make_request

CHAT_OK = {
    "id": "chatcmpl-test",
    "object": "chat.completion",
    "created": 0,
    "model": "gpt-test",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "hello from the mock"},
            "finish_reason": "stop",
        }
    ],
    "usage": {"prompt_tokens": 9, "completion_tokens": 4, "total_tokens": 13},
}


def mock_transport(responses: list[httpx.Response]):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return responses.pop(0) if responses else httpx.Response(200, json=CHAT_OK)

    return httpx.MockTransport(handler), seen


def json_response(status: int, body: dict) -> httpx.Response:
    return httpx.Response(status, json=body)


def attach_mock_chat(provider, transport) -> None:
    http_client = httpx.AsyncClient(transport=transport)
    if isinstance(provider, OpenAICompatibleProvider):
        provider._chat = ChatOpenAI(
            base_url="https://compat.invalid/v1",
            model="gpt-test",
            api_key=SecretStr("k"),
            temperature=0,
            max_retries=0,
            http_async_client=http_client,
        )
    else:
        provider._model = AzureChatOpenAI(
            azure_endpoint="https://azure.invalid",
            azure_deployment="gpt-test",
            api_version="2024-10-21",
            api_key=SecretStr("k"),
            temperature=0,
            max_retries=0,
            http_async_client=http_client,
        )


def unconfigured() -> Settings:
    return Settings(database_url="postgresql+asyncpg://unused")


def configured_azure() -> Settings:
    return Settings(
        database_url="postgresql+asyncpg://unused",
        azure_endpoint="https://azure.invalid",
        azure_deployment="gpt-test",
        azure_api_key="unit-test-key-not-real",
    )


ADAPTERS = [
    (FixtureProvider, FixtureProvider),
    (AzureOpenAIProvider, lambda: AzureOpenAIProvider(unconfigured())),
    (OpenAICompatibleProvider, lambda: OpenAICompatibleProvider(unconfigured())),
]


@pytest.mark.parametrize(("_", "factory"), ADAPTERS)
def test_every_adapter_declares_the_shared_interface(_, factory):
    provider = factory()
    assert isinstance(provider.name, str) and provider.name
    assert set(provider.capabilities) <= KNOWN_CAPABILITIES
    assert isinstance(provider.retry_safe, bool)


def test_registry_exposes_three_adapters_and_only_fixture_is_configured_by_default():
    providers = build_providers(unconfigured())
    assert set(providers) == {"fixture", "azure_openai", "openai_compatible"}
    assert {name: p.configured for name, p in providers.items()} == {
        "fixture": True,
        "azure_openai": False,
        "openai_compatible": False,
    }
    assert providers["fixture"].retry_safe is True
    assert providers["azure_openai"].retry_safe is False


async def test_unconfigured_remote_adapters_raise_configuration_without_network():
    for provider in (AzureOpenAIProvider(unconfigured()), OpenAICompatibleProvider(unconfigured())):
        with pytest.raises(ProviderFailure) as raised:
            await provider.complete(ProviderCall("hi", "text", 16, 1))
        assert raised.value.category == "configuration"


async def test_fixture_is_deterministic_and_respects_the_output_cap():
    provider = FixtureProvider()
    call = ProviderCall("one two three four five six seven eight nine ten", "text", 4, 1)
    first = await provider.complete(call)
    second = await provider.complete(call)
    assert first.text == second.text
    assert len(first.text.split()) <= 4
    assert first.total_tokens == first.prompt_tokens + first.completion_tokens


async def test_fixture_json_is_a_parsable_object():
    result = await FixtureProvider().complete(ProviderCall("summarise this", "json", 64, 1))
    assert isinstance(json.loads(result.text), dict)


async def test_fixture_scenarios_inject_faults_on_the_chosen_attempt_only():
    provider = FixtureProvider()
    with pytest.raises(ProviderFailure) as first:
        await provider.complete(ProviderCall("x", "text", 8, 1, scenario="rate_limited_once"))
    assert first.value.category == "rate_limit"
    ok = await provider.complete(ProviderCall("x", "text", 8, 2, scenario="rate_limited_once"))
    assert ok.text


async def test_openai_compatible_success_maps_text_and_usage_through_the_sdk_path():
    transport, seen = mock_transport([json_response(200, CHAT_OK)])
    provider = OpenAICompatibleProvider(unconfigured())
    attach_mock_chat(provider, transport)
    result = await provider.complete(ProviderCall("say hello", "text", 32, 1))
    assert result.text == "hello from the mock"
    assert (result.prompt_tokens, result.completion_tokens, result.total_tokens) == (9, 4, 13)
    assert seen[0].url.path.endswith("/chat/completions")


async def test_azure_success_uses_the_deployment_path_through_the_sdk():
    transport, seen = mock_transport([json_response(200, CHAT_OK)])
    provider = AzureOpenAIProvider(configured_azure())
    attach_mock_chat(provider, transport)
    result = await provider.complete(ProviderCall("say hello", "text", 32, 1))
    assert result.text == "hello from the mock"
    assert result.total_tokens == 13
    assert "/openai/deployments/gpt-test/chat/completions" in str(seen[0].url)


async def test_azure_json_mode_sends_a_json_object_response_format():
    transport, seen = mock_transport([json_response(200, CHAT_OK)])
    provider = AzureOpenAIProvider(configured_azure())
    attach_mock_chat(provider, transport)
    await provider.complete(ProviderCall("return json", "json", 32, 1))
    body = json.loads(seen[0].content)
    assert body["response_format"] == {"type": "json_object"}
    assert body["max_completion_tokens"] == 32  # the SDK sends the output cap under this name


async def test_azure_429_is_normalised_and_retried_by_the_service():
    limited = json_response(429, {"error": {"message": "slow down", "type": "rate"}})
    transport, seen = mock_transport([limited, json_response(200, CHAT_OK)])
    provider = AzureOpenAIProvider(configured_azure())
    attach_mock_chat(provider, transport)
    outcome = await execute(
        make_request(provider="azure_openai", max_retries=1), provider, sleep=_no_sleep
    )
    assert outcome.status == "succeeded"
    assert outcome.attempts[0].category == "rate_limit"
    assert len(seen) == 2


async def test_azure_server_error_is_unknown_outcome_because_azure_is_not_retry_safe():
    transport, seen = mock_transport([json_response(500, {"error": {"message": "boom"}})])
    provider = AzureOpenAIProvider(configured_azure())
    attach_mock_chat(provider, transport)
    outcome = await execute(
        make_request(provider="azure_openai", max_retries=3), provider, sleep=_no_sleep
    )
    assert outcome.status == "unknown_outcome"
    assert outcome.error.category == "unknown_remote_outcome"
    assert len(seen) == 1


async def test_azure_auth_failure_is_terminal_and_message_is_safe():
    transport, _ = mock_transport(
        [json_response(401, {"error": {"message": "key sk-secret-123 invalid"}})]
    )
    provider = AzureOpenAIProvider(configured_azure())
    attach_mock_chat(provider, transport)
    outcome = await execute(make_request(provider="azure_openai"), provider, sleep=_no_sleep)
    assert outcome.error.category == "authentication"
    assert "sk-secret-123" not in outcome.error.message


async def _no_sleep(_seconds: float) -> None:
    return None
