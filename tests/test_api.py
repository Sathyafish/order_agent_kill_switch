import pytest

from order_agent.agent import AgentUnavailable, TokenCeilingExceeded
from order_agent.token_budget import InMemoryTokenStore
from tests.helpers import FakeAgent, FakeClock, ask, make_client


def test_missing_or_bad_key_401():
    client, agent, _ = make_client()
    assert client.post("/ask", json={"question": "hi"}).status_code == 401
    assert ask(client, key="nope").status_code == 401
    assert client.get("/stats").status_code == 401
    assert client.get("/stats", headers={"X-API-Key": "nope"}).status_code == 401
    assert agent.calls == 0


def test_support_key_403_and_agent_never_called_and_alert_sent():
    client, agent, alerts = make_client()
    assert ask(client, key="support-key-carol").status_code == 403
    assert client.get("/stats", headers={"X-API-Key": "support-key-carol"}).status_code == 403
    assert agent.calls == 0
    assert [e.kind for e in alerts.events] == ["role_denied", "role_denied"]


def test_sales_key_gets_answer():
    client, agent, _ = make_client()
    r = ask(client)
    assert r.status_code == 200 and r.json() == {"answer": "ok"}


def test_sixth_request_429_with_retry_after_and_agent_called_5_times():
    client, agent, _ = make_client()
    codes = [ask(client).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
    r = ask(client)
    assert r.json()["reason"] == "rate_limit"
    assert int(r.headers["Retry-After"]) >= 1
    assert agent.calls == 5


def test_429_sends_one_alert_through_throttled_alerter():
    client, _, alerts = make_client()
    for _ in range(15):
        ask(client)
    assert [e.kind for e in alerts.events] == ["kill_switch"]


def test_empty_whitespace_and_501_char_question_400_not_counted():
    client, agent, _ = make_client()
    for q in ["", "   ", "x" * 501]:
        assert ask(client, q).status_code == 400
    assert [ask(client).status_code for _ in range(5)] == [200] * 5
    assert agent.calls == 5


def test_500_char_question_ok():
    client, _, _ = make_client()
    assert ask(client, "x" * 500).status_code == 200


@pytest.mark.parametrize("payload", [None, {"question": 5}, {"other": "x"}, ["x"]])
def test_bad_body_rejected_not_counted(payload):
    client, agent, _ = make_client()
    r = client.post("/ask", json=payload, headers={"X-API-Key": "sales-key-alice"})
    assert r.status_code == 400
    assert agent.calls == 0
    assert [ask(client).status_code for _ in range(5)] == [200] * 5


def test_non_json_body_rejected():
    client, agent, _ = make_client()
    r = client.post("/ask", content=b"not json", headers={"X-API-Key": "sales-key-alice"})
    assert r.status_code == 400 and agent.calls == 0


def test_agent_unavailable_502_still_counts():
    agent = FakeAgent()
    agent.raises = AgentUnavailable("down")
    client, _, _ = make_client(agent=agent)
    assert [ask(client).status_code for _ in range(5)] == [502] * 5
    assert ask(client).status_code == 429


def test_keys_independent():
    client, _, _ = make_client()
    for _ in range(6):
        ask(client, key="sales-key-alice")
    assert ask(client, key="sales-key-alice").status_code == 429
    assert ask(client, key="sales-key-bob").status_code == 200


def test_per_key_token_budget_429_reason_token_budget_agent_not_called():
    clock = FakeClock()
    store = InMemoryTokenStore(per_key_limit=1600, clock=clock)
    client, agent, alerts = make_client(token_store=store, clock=clock)
    assert ask(client).status_code == 200  # settles to 100 tokens
    store.reserve("sales-key-alice", 1500)  # leave too little room
    r = ask(client)
    assert r.status_code == 429 and r.json()["reason"] == "token_budget"
    assert agent.calls == 1
    assert [e.kind for e in alerts.events] == ["token_budget"]


def test_global_token_budget_blocks_other_key_and_alerts_once():
    clock = FakeClock()
    store = InMemoryTokenStore(global_limit=1700, clock=clock)
    client, agent, alerts = make_client(token_store=store, clock=clock)
    keys = ["sales-key-alice", "sales-key-bob", "sales-key-dave"]
    codes = [ask(client, key=k).status_code for k in keys]
    assert codes == [200, 200, 429]
    ask(client, key="sales-key-dave")
    token_alerts = [e for e in alerts.events if e.kind == "token_budget"]
    assert len(token_alerts) == 1 and token_alerts[0].user == "global"
    assert agent.calls == 2


def test_tokens_settled_to_actual_so_cheap_answers_leave_room():
    client, _, _ = make_client()
    for _ in range(5):
        assert ask(client).status_code == 200
    stats = client.get("/stats", headers={"X-API-Key": "sales-key-alice"}).json()
    assert stats["tokens_spent"] == 500
    assert stats["key_tokens_remaining"] == 6000 - 500


def test_token_ceiling_exceeded_returns_422_and_records_tokens():
    agent = FakeAgent()
    agent.raises = TokenCeilingExceeded(1600)
    client, _, _ = make_client(agent=agent)
    assert ask(client).status_code == 422
    stats = client.get("/stats", headers={"X-API-Key": "sales-key-alice"}).json()
    assert stats["tokens_spent"] == 1600


def test_agent_unavailable_settles_tokens_used():
    agent = FakeAgent()
    agent.raises = AgentUnavailable("down", tokens_used=250)
    client, _, _ = make_client(agent=agent)
    ask(client)
    stats = client.get("/stats", headers={"X-API-Key": "sales-key-alice"}).json()
    assert stats["tokens_spent"] == 250


def test_stats_report_allowed_blocked_tokens_and_savings():
    client, _, _ = make_client()
    for _ in range(20):
        ask(client, key="sales-key-bob")
    s = client.get("/stats", headers={"X-API-Key": "sales-key-alice"}).json()
    assert (s["allowed"], s["blocked"], s["tokens_spent"]) == (5, 15, 500)
    assert s["estimated_tokens_saved"] == 1500
