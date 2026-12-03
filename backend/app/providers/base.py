"""The one interface every provider adapter implements, plus shared LangChain helpers.

An adapter's job is narrow: translate a ProviderCall into one provider request and return
either a ProviderResult or raise ProviderFailure (or a provider SDK exception, which the
service normalises). Retries, budgets, deadlines and JSON validation live in service.py,
so they behave identically for every provider.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import ClassVar

from langchain_core.messages import HumanMessage, SystemMessage

from ..contracts import ResponseFormat, Scenario

KNOWN_CAPABILITIES: frozenset[str] = frozenset(
    {"structured_output", "token_usage", "fault_injection"}
)

JSON_INSTRUCTION = (
    "Respond with exactly one JSON object and no surrounding text. Do not include markdown fences."
)


@dataclass(frozen=True)
class ProviderCall:
    prompt: str
    response_format: ResponseFormat
    max_output_tokens: int
    attempt: int
    scenario: Scenario = "none"


@dataclass(frozen=True)
class ProviderResult:
    text: str
    model: str | None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class ModelProvider(ABC):
    """Stable provider contract. Subclasses declare identity, capabilities and retry safety."""

    name: ClassVar[str]
    capabilities: ClassVar[frozenset[str]]
    # True only if repeating a timed-out or unacknowledged call cannot duplicate paid work.
    retry_safe: ClassVar[bool]

    @property
    def configured(self) -> bool:
        return True

    @property
    def model(self) -> str | None:
        return None

    @abstractmethod
    async def complete(self, call: ProviderCall) -> ProviderResult: ...

    async def aclose(self) -> None:
        return None


def build_messages(call: ProviderCall) -> list:
    system = "You are a concise assistant behind a provider-neutral adapter."
    if call.response_format == "json":
        system = f"{system} {JSON_INSTRUCTION}"
    return [SystemMessage(content=system), HumanMessage(content=call.prompt)]


async def invoke_chat(chat_model, call: ProviderCall) -> ProviderResult:
    """Shared LangChain chat invocation used by the Azure and OpenAI-compatible adapters."""
    model = chat_model.model_copy(update={"max_tokens": call.max_output_tokens})
    if call.response_format == "json":
        model = model.bind(response_format={"type": "json_object"})
    message = await model.ainvoke(build_messages(call))
    usage = message.usage_metadata or {}
    metadata = getattr(message, "response_metadata", {}) or {}
    return ProviderResult(
        text=str(message.content),
        model=metadata.get("model_name") or metadata.get("model"),
        prompt_tokens=usage.get("input_tokens"),
        completion_tokens=usage.get("output_tokens"),
        total_tokens=usage.get("total_tokens"),
    )
