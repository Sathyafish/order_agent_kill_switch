"""Shared test doubles. Heavy imports (fastapi, langchain) stay lazy."""


class FakeClock:
    def __init__(self, now: float = 1_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeAgent:
    def __init__(self, tokens: int = 100):
        self.calls = 0
        self.tokens = tokens
        self.raises: Exception | None = None

    def ask(self, question: str):
        from order_agent.agent import AgentResult

        self.calls += 1
        if self.raises:
            raise self.raises
        return AgentResult("ok", self.tokens)


class RecordingAlerter:
    def __init__(self):
        self.events = []

    def send(self, event) -> None:
        self.events.append(event)


def make_client(
    agent=None,
    alerter=None,
    rate_limit: int = 5,
    token_store=None,
    clock=None,
    request_ceiling: int = 1500,
):
    """Build an app and TestClient with fakes. Returns (client, agent, alerter)."""
    from fastapi.testclient import TestClient

    from order_agent.alerts import ThrottledAlerter
    from order_agent.api import create_app
    from order_agent.auth import default_authenticator
    from order_agent.kill_switch import InMemoryRateStore
    from order_agent.token_budget import InMemoryTokenStore

    clock = clock or FakeClock()
    agent = agent or FakeAgent()
    recorder = alerter or RecordingAlerter()
    app = create_app(
        default_authenticator(),
        InMemoryRateStore(limit=rate_limit, clock=clock),
        token_store or InMemoryTokenStore(clock=clock),
        ThrottledAlerter(recorder, clock=clock),
        agent,
        clock=clock,
        request_ceiling=request_ceiling,
    )
    return TestClient(app), agent, recorder


def ask(client, question: str = "What plan is C001 on?", key: str = "sales-key-alice"):
    return client.post("/ask", json={"question": question}, headers={"X-API-Key": key})
