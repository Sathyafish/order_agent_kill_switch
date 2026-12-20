"""LangChain agent on a self-hosted Llama (OpenAI-compatible endpoint).

Two read-only tools, a step limit, and a per-request token ceiling that aborts
the run. Token use is summed across every LLM call in the request.
"""

import json
from dataclasses import dataclass
from typing import Protocol

from langchain.agents import create_agent
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

try:  # langgraph ships with langchain 1.x
    from langgraph.errors import GraphRecursionError
except ImportError:  # pragma: no cover

    class GraphRecursionError(Exception):  # type: ignore[no-redef]
        pass


from order_agent.data import CustomerStore

SYSTEM_PROMPT = (
    "You help the sales team look up customer and account information. "
    "Answer only from the results of your tools. If a tool returns 'not found', "
    "say so. Never guess or invent customer data."
)


@dataclass(frozen=True)
class AgentResult:
    answer: str
    tokens: int


class Agent(Protocol):
    def ask(self, question: str) -> AgentResult: ...


class AgentUnavailable(Exception):
    def __init__(self, message: str = "", tokens_used: int = 0):
        super().__init__(message)
        self.tokens_used = tokens_used


class TokenCeilingExceeded(Exception):
    def __init__(self, tokens_used: int):
        super().__init__(f"token ceiling exceeded after {tokens_used} tokens")
        self.tokens_used = tokens_used


class TokenCounter(BaseCallbackHandler):
    """Sums tokens across LLM calls and raises once the ceiling is passed."""

    raise_error = True  # let TokenCeilingExceeded abort the run

    def __init__(self, ceiling: int):
        self.ceiling = ceiling
        self.total = 0
        self._prompt_chars = 0

    def add(self, tokens: int) -> None:
        self.total += tokens
        if self.total > self.ceiling:
            raise TokenCeilingExceeded(self.total)

    def on_chat_model_start(self, serialized, messages, **kwargs):
        self._prompt_chars = sum(len(str(m.content)) for batch in messages for m in batch)

    def on_llm_end(self, response, **kwargs):
        used = None
        text = ""
        try:
            message = response.generations[0][0].message
            text = str(message.content)
            usage = getattr(message, "usage_metadata", None)
            if usage:
                used = usage.get("total_tokens")
        except (AttributeError, IndexError):
            pass
        if used is None:  # server did not report usage: estimate ~4 chars per token
            used = (self._prompt_chars + len(text)) // 4
        self.add(int(used))


def build_tools(store: CustomerStore) -> list:
    @tool
    def get_customer(customer_id: str) -> str:
        """Look up one customer (name, email, segment) by id, for example C001."""
        record = store.get_customer(customer_id)
        return json.dumps(record) if record else "not found"

    @tool
    def get_account(customer_id: str) -> str:
        """Look up one customer's account (plan, balance, status) by customer id."""
        record = store.get_account(customer_id)
        return json.dumps(record) if record else "not found"

    return [get_customer, get_account]


class LlamaAgent:
    def __init__(
        self,
        store: CustomerStore,
        base_url: str,
        model: str,
        max_tokens: int,
        api_key: str = "not-needed",
        ceiling: int = 1500,
        max_steps: int = 4,
    ):
        self.ceiling = ceiling
        self.max_steps = max_steps
        llm = ChatOpenAI(
            base_url=base_url,
            model=model,
            api_key=api_key,
            max_tokens=max_tokens,
            max_retries=0,
            timeout=60,
            temperature=0,
        )
        self._agent = create_agent(
            llm, build_tools(store), system_prompt=SYSTEM_PROMPT
        )

    def ask(self, question: str) -> AgentResult:
        counter = TokenCounter(self.ceiling)
        try:
            out = self._agent.invoke(
                {"messages": [{"role": "user", "content": question}]},
                config={
                    # each step is a model node plus a tools node
                    "recursion_limit": self.max_steps * 2 + 1,
                    "callbacks": [counter],
                },
            )
        except TokenCeilingExceeded:
            raise
        except GraphRecursionError:
            return AgentResult(
                "I could not finish this request within the step limit.",
                counter.total,
            )
        except Exception as exc:
            raise AgentUnavailable(str(exc), tokens_used=counter.total) from exc
        content = out["messages"][-1].content
        if isinstance(content, list):
            content = "".join(
                b.get("text", "") if isinstance(b, dict) else str(b) for b in content
            )
        return AgentResult(str(content), counter.total)
