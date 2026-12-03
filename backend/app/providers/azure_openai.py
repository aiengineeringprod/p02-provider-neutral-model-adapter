"""Azure OpenAI adapter built on LangChain AzureChatOpenAI.

Credentials: an API key when AZURE_OPENAI_API_KEY is set, otherwise Entra ID through
DefaultAzureCredential (managed identity in Azure). Retries are disabled inside the SDK so the
shared service policy is the only retry authority. Live calls were NOT verified in this project.
"""

from typing import ClassVar

from langchain_openai import AzureChatOpenAI
from pydantic import SecretStr

from ..config import Settings
from ..errors import ProviderFailure
from .base import ModelProvider, ProviderCall, ProviderResult, invoke_chat


class AzureOpenAIProvider(ModelProvider):
    name: ClassVar[str] = "azure_openai"
    capabilities: ClassVar[frozenset[str]] = frozenset({"structured_output", "token_usage"})
    retry_safe: ClassVar[bool] = False

    def __init__(self, settings: Settings):
        self._deployment = settings.azure_deployment
        self._model = None
        self._credential = None
        if not (settings.azure_endpoint and settings.azure_deployment):
            return
        kwargs: dict = {
            "azure_endpoint": settings.azure_endpoint,
            "azure_deployment": settings.azure_deployment,
            "api_version": settings.azure_api_version,
            "temperature": 0,
            "max_retries": 0,
        }
        if settings.azure_api_key:
            kwargs["api_key"] = SecretStr(settings.azure_api_key)
        else:
            from azure.identity import DefaultAzureCredential, get_bearer_token_provider

            self._credential = DefaultAzureCredential()
            kwargs["azure_ad_token_provider"] = get_bearer_token_provider(
                self._credential, "https://cognitiveservices.azure.com/.default"
            )
        self._model = AzureChatOpenAI(**kwargs)

    @property
    def configured(self) -> bool:
        return self._model is not None

    @property
    def model(self) -> str | None:
        return self._deployment or None

    async def complete(self, call: ProviderCall) -> ProviderResult:
        if self._model is None:
            raise ProviderFailure(
                "configuration",
                "PROVIDER_NOT_CONFIGURED",
                "Azure OpenAI endpoint or deployment is missing",
            )
        result = await invoke_chat(self._model, call)
        return ProviderResult(
            text=result.text,
            model=result.model or self._deployment,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_tokens=result.total_tokens,
        )

    async def aclose(self) -> None:
        if self._credential is not None:
            self._credential.close()
