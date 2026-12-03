"""OpenAI-compatible adapter (any server speaking /v1/chat/completions) via LangChain ChatOpenAI.

Works with hosted OpenAI-style gateways or local servers. The base URL and model are explicit
configuration; nothing is assumed about the vendor. Live calls were NOT verified in this project.
"""

from typing import ClassVar

from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from ..config import Settings
from ..errors import ProviderFailure
from .base import ModelProvider, ProviderCall, ProviderResult, invoke_chat


class OpenAICompatibleProvider(ModelProvider):
    name: ClassVar[str] = "openai_compatible"
    capabilities: ClassVar[frozenset[str]] = frozenset({"structured_output", "token_usage"})
    retry_safe: ClassVar[bool] = False

    def __init__(self, settings: Settings):
        self._model_name = settings.openai_compatible_model
        self._chat = None
        if settings.openai_compatible_base_url and settings.openai_compatible_model:
            self._chat = ChatOpenAI(
                base_url=settings.openai_compatible_base_url,
                model=settings.openai_compatible_model,
                api_key=SecretStr(settings.openai_compatible_api_key or "not-required-locally"),
                temperature=0,
                max_retries=0,
            )

    @property
    def configured(self) -> bool:
        return self._chat is not None

    @property
    def model(self) -> str | None:
        return self._model_name or None

    async def complete(self, call: ProviderCall) -> ProviderResult:
        if self._chat is None:
            raise ProviderFailure(
                "configuration",
                "PROVIDER_NOT_CONFIGURED",
                "OpenAI-compatible base URL or model is missing",
            )
        result = await invoke_chat(self._chat, call)
        return ProviderResult(
            text=result.text,
            model=result.model or self._model_name,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_tokens=result.total_tokens,
        )
