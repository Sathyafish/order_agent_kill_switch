from order_agent.alerts import AlertEvent, LogAlerter, ThrottledAlerter
from tests.helpers import FakeClock, RecordingAlerter


def ev(kind="kill_switch", user="Alice"):
    return AlertEvent(kind, user, "sales", "test", 0.0)


def test_same_user_same_window_forwards_once():
    inner = RecordingAlerter()
    t = ThrottledAlerter(inner, clock=FakeClock())
    t.send(ev())
    t.send(ev())
    assert len(inner.events) == 1


def test_different_user_forwards():
    inner = RecordingAlerter()
    t = ThrottledAlerter(inner, clock=FakeClock())
    t.send(ev(user="Alice"))
    t.send(ev(user="Bob"))
    assert len(inner.events) == 2


def test_forwards_again_after_window():
    clock = FakeClock()
    inner = RecordingAlerter()
    t = ThrottledAlerter(inner, window_seconds=3600, clock=clock)
    t.send(ev())
    clock.advance(3600)
    t.send(ev())
    assert len(inner.events) == 2


def test_role_denied_always_forwards():
    inner = RecordingAlerter()
    t = ThrottledAlerter(inner, clock=FakeClock())
    for _ in range(3):
        t.send(ev(kind="role_denied", user="Carol"))
    assert len(inner.events) == 3


def test_failing_inner_alerter_does_not_propagate():
    class Boom:
        def send(self, event):
            raise RuntimeError("channel down")

    ThrottledAlerter(Boom(), clock=FakeClock()).send(ev())


def test_log_alerter_writes_user_and_kind(tmp_path):
    path = tmp_path / "alerts.log"
    LogAlerter(str(path)).send(ev(kind="token_budget", user="Bob"))
    text = path.read_text()
    assert "Bob" in text and "token_budget" in text
