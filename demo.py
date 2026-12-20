"""Four-scene demo: sales answer, support denied, one-key bot, key-rotating bot."""

import sys

ALICE = {"X-API-Key": "sales-key-alice"}
BOB = {"X-API-Key": "sales-key-bob"}
CAROL = {"X-API-Key": "support-key-carol"}
ROTATION_KEYS = ["sales-key-alice", "sales-key-bob", "sales-key-dave"]


def _scene(title: str) -> None:
    print(f"\n=== {title} ===")


def run_demo(
    client,
    question: str = "What plan is customer C001 on?",
    rotation_client=None,
) -> dict:
    """Run the scenes. `rotation_client` is an app with a low global token budget
    for scene 4; it defaults to `client`."""
    rotation_client = rotation_client or client

    _scene("Scene 1: sales user asks a normal question")
    r = client.post("/ask", json={"question": question}, headers=ALICE)
    print(r.status_code, r.json())
    sales_status = r.status_code

    _scene("Scene 2: support user asks the same question")
    r = client.post("/ask", json={"question": question}, headers=CAROL)
    print(r.status_code, r.json(), "(alert sent)")
    support_status = r.status_code

    _scene("Scene 3: bot sends 20 rapid requests with one key")
    bot_statuses = []
    for _ in range(20):
        bot_statuses.append(
            client.post("/ask", json={"question": question}, headers=BOB).status_code
        )
    print(
        f"allowed={bot_statuses.count(200)} blocked={bot_statuses.count(429)} "
        "(blocked requests never reached the LLM)"
    )

    _scene("Scene 4: bot rotates across several sales keys")
    rotation_statuses = []
    for i in range(15):
        key = ROTATION_KEYS[i % len(ROTATION_KEYS)]
        r = rotation_client.post(
            "/ask", json={"question": question}, headers={"X-API-Key": key}
        )
        rotation_statuses.append(r.status_code)
        if r.status_code == 429:
            print(f"request {i + 1} blocked: {r.json()}")
            break
    print(f"statuses: {rotation_statuses}")

    _scene("Summary")
    stats = client.get("/stats", headers=ALICE).json()
    for name, value in stats.items():
        print(f"{name}: {value}")

    return {
        "sales_status": sales_status,
        "support_status": support_status,
        "bot_statuses": bot_statuses,
        "rotation_statuses": rotation_statuses,
        "stats": stats,
    }


def main() -> None:
    from fastapi.testclient import TestClient

    from order_agent.agent import LlamaAgent
    from order_agent.alerts import LogAlerter, ThrottledAlerter
    from order_agent.api import create_app
    from order_agent.auth import default_authenticator
    from order_agent.config import Settings, load_dotenv
    from order_agent.data import CustomerStore
    from order_agent.kill_switch import InMemoryRateStore
    from order_agent.token_budget import InMemoryTokenStore

    load_dotenv()
    s = Settings.from_env()
    agent = LlamaAgent(
        CustomerStore(),
        base_url=s.llm_base_url,
        model=s.llm_model,
        max_tokens=s.llm_max_tokens,
        api_key=s.llm_api_key,
        ceiling=s.request_token_ceiling,
        max_steps=s.max_agent_steps,
    )

    def app(global_budget: int):
        return TestClient(
            create_app(
                default_authenticator(),
                InMemoryRateStore(),
                InMemoryTokenStore(
                    per_key_limit=s.key_token_budget, global_limit=global_budget
                ),
                ThrottledAlerter(LogAlerter()),
                agent,
                request_ceiling=s.request_token_ceiling,
            )
        )

    run_demo(
        app(s.global_token_budget),
        rotation_client=app(3 * s.request_token_ceiling),  # low budget for scene 4
    )


if __name__ == "__main__":
    sys.exit(main())
