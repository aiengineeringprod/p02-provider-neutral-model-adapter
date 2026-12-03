"""Provider registry. Each adapter lives in its own module and implements ModelProvider."""

from ..config import Settings
from .azure_openai import AzureOpenAIProvider
from .base import KNOWN_CAPABILITIES, ModelProvider, ProviderCall, ProviderResult
from .fixture import FixtureProvider
from .openai_compatible import OpenAICompatibleProvider


def build_providers(settings: Settings) -> dict[str, ModelProvider]:
    adapters: list[ModelProvider] = [
        FixtureProvider(),
        AzureOpenAIProvider(settings),
        OpenAICompatibleProvider(settings),
    ]
    return {adapter.name: adapter for adapter in adapters}


__all__ = [
    "KNOWN_CAPABILITIES",
    "AzureOpenAIProvider",
    "FixtureProvider",
    "ModelProvider",
    "OpenAICompatibleProvider",
    "ProviderCall",
    "ProviderResult",
    "build_providers",
]
