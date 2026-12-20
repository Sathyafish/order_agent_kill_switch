import threading

from order_agent.kill_switch import InMemoryRateStore
from tests.helpers import FakeClock


def test_first_five_allowed_sixth_blocked():
    store = InMemoryRateStore(clock=FakeClock())
    results = [store.check_and_record("k").allowed for _ in range(6)]
    assert results == [True] * 5 + [False]


def test_blocked_request_is_not_recorded():
    clock = FakeClock()
    store = InMemoryRateStore(clock=clock)
    for _ in range(5):
        store.check_and_record("k")
    for _ in range(10):
        assert not store.check_and_record("k").allowed
    clock.advance(3600)  # the original five expire; blocked ones must not linger
    assert all(store.check_and_record("k").allowed for _ in range(5))


def test_window_frees_up():
    clock = FakeClock()
    store = InMemoryRateStore(clock=clock)
    for _ in range(5):
        store.check_and_record("k")
    clock.advance(3599)
    assert not store.check_and_record("k").allowed
    clock.advance(1)
    assert store.check_and_record("k").allowed


def test_retry_after_is_seconds_until_oldest_expires_min_1():
    clock = FakeClock()
    store = InMemoryRateStore(clock=clock)
    for _ in range(5):
        store.check_and_record("k")
    clock.advance(600)
    assert store.check_and_record("k").retry_after == 3000
    clock.advance(2999.5)
    assert store.check_and_record("k").retry_after == 1


def test_keys_are_independent():
    store = InMemoryRateStore(clock=FakeClock())
    for _ in range(5):
        store.check_and_record("a")
    assert not store.check_and_record("a").allowed
    assert store.check_and_record("b").allowed


def test_concurrent_calls_never_exceed_limit():
    store = InMemoryRateStore(clock=FakeClock())
    allowed = []

    def hit():
        allowed.append(store.check_and_record("k").allowed)

    threads = [threading.Thread(target=hit) for _ in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert allowed.count(True) == 5
