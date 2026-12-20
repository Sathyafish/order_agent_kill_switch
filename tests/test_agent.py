import pytest

from order_agent.agent import (
    AgentUnavailable,
    LlamaAgent,
    TokenCeilingExceeded,
    TokenCounter,
    build_tools,
)
from order_agent.data import CustomerStore


def test_build_tools_names():
    assert {t.name for t in build_tools(CustomerStore())} == {
        "get_customer",
        "get_account",
    }


def test_tools_return_record_or_not_found():
    tools = {t.name: t for t in build_tools(CustomerStore())}
    assert "Acme" in tools["get_customer"].invoke({"customer_id": "C001"})
    assert tools["get_customer"].invoke({"customer_id": "C999"}) == "not found"
    assert tools["get_account"].invoke({"customer_id": "C999"}) == "not found"


def test_token_counter_raises_past_ceiling_with_total():
    counter = TokenCounter(ceiling=1500)
    counter.add(1000)
    with pytest.raises(TokenCeilingExceeded) as exc:
        counter.add(600)
    assert exc.value.tokens_used == 1600


def test_agent_configured_with_four_steps_and_ceiling():
    agent = LlamaAgent(CustomerStore(), "http://127.0.0.1:9/v1", "m", 300)
    assert agent.max_steps == 4 and agent.ceiling == 1500


def test_unreachable_llm_raises_agent_unavailable():
    agent = LlamaAgent(CustomerStore(), "http://127.0.0.1:9/v1", "m", 300)
    with pytest.raises(AgentUnavailable):
        agent.ask("What plan is C001 on?")
