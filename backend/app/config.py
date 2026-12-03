import json
import os
from dataclasses import dataclass, field

from .contracts import Principal


@dataclass(frozen=True)
class Settings:
    """Runtime configuration. Secrets come from the environment, never from source."""

    database_url: str
    auth_keys: dict[str, Principal] = field(default_factory=dict)
    azure_endpoint: str = ""
    azure_deployment: str = ""
    azure_api_version: str = "2024-10-21"
    azure_api_key: str = ""
    openai_compatible_base_url: str = ""
    openai_compatible_model: str = ""
    openai_compatible_api_key: str = ""
    backoff_base_seconds: float = 0.25
    backoff_cap_seconds: float = 2.0
    max_concurrent_calls: int = 8
    stale_after_seconds: float = 150.0

    @classmethod
    def from_env(cls) -> "Settings":
        keys = json.loads(os.environ["AUTH_KEYS"])
        if not isinstance(keys, dict) or not keys:
            raise ValueError("AUTH_KEYS must be a non-empty object")
        if any(len(key) < 32 or key.startswith("replace-") for key in keys):
            raise ValueError("Every API key must be random and at least 32 characters")
        return cls(
            database_url=os.environ["DATABASE_URL"],
            auth_keys={key: Principal.model_validate(value) for key, value in keys.items()},
            azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", ""),
            azure_deployment=os.getenv("AZURE_OPENAI_DEPLOYMENT", ""),
            azure_api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
            azure_api_key=os.getenv("AZURE_OPENAI_API_KEY", ""),
            openai_compatible_base_url=os.getenv("OPENAI_COMPAT_BASE_URL", ""),
            openai_compatible_model=os.getenv("OPENAI_COMPAT_MODEL", ""),
            openai_compatible_api_key=os.getenv("OPENAI_COMPAT_API_KEY", ""),
        )
