"""Settings from environment variables, with an optional git-ignored .env file."""

import os
from dataclasses import dataclass
from typing import Mapping


def load_dotenv(path: str = ".env") -> None:
    """Load KEY=VALUE lines into os.environ without overriding existing values."""
    try:
        with open(path) as fh:
            lines = fh.read().splitlines()
    except FileNotFoundError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        value = value.split(" #", 1)[0].strip().strip("'\"")
        os.environ.setdefault(name.strip(), value)


@dataclass(frozen=True)
class Settings:
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "llama3.1"
    llm_max_tokens: int = 300
    llm_api_key: str = "not-needed"
    request_token_ceiling: int = 1500
    max_agent_steps: int = 4
    key_token_budget: int = 6000
    global_token_budget: int = 50000

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        d = cls()
        return cls(
            llm_base_url=env.get("LLM_BASE_URL", d.llm_base_url),
            llm_model=env.get("LLM_MODEL", d.llm_model),
            llm_max_tokens=int(env.get("LLM_MAX_TOKENS", d.llm_max_tokens)),
            llm_api_key=env.get("LLM_API_KEY", d.llm_api_key),
            request_token_ceiling=int(
                env.get("REQUEST_TOKEN_CEILING", d.request_token_ceiling)
            ),
            max_agent_steps=int(env.get("MAX_AGENT_STEPS", d.max_agent_steps)),
            key_token_budget=int(env.get("KEY_TOKEN_BUDGET", d.key_token_budget)),
            global_token_budget=int(
                env.get("GLOBAL_TOKEN_BUDGET", d.global_token_budget)
            ),
        )
