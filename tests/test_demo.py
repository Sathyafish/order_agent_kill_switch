import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from demo import run_demo  # noqa: E402
from order_agent.token_budget import InMemoryTokenStore  # noqa: E402
from tests.helpers import FakeClock, make_client  # noqa: E402


def test_run_demo_scenes():
    clock = FakeClock()
    client, _, _ = make_client(clock=clock)
    rotation, _, _ = make_client(
        token_store=InMemoryTokenStore(global_limit=1700, clock=clock), clock=clock
    )
    out = run_demo(client, rotation_client=rotation)
    assert out["sales_status"] == 200
    assert out["support_status"] == 403
    assert out["bot_statuses"] == [200] * 5 + [429] * 15
    assert out["rotation_statuses"][-1] == 429
    assert 200 in out["rotation_statuses"]
    assert out["stats"]["blocked"] == 15
