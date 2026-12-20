import threading

from order_agent.token_budget import InMemoryTokenStore
from tests.helpers import FakeClock


def store(clock=None, **kw):
    return InMemoryTokenStore(clock=clock or FakeClock(), **kw)


def test_reserve_within_budget_allowed():
    d = store().reserve("k", 1000)
    assert d.allowed and d.scope is None and d.reservation.tokens == 1000


def test_per_key_budget_blocks_with_scope_key():
    s = store()
    assert s.reserve("k", 6000).allowed
    d = s.reserve("k", 1)
    assert not d.allowed and d.scope == "key" and d.reservation is None


def test_global_budget_blocks_with_scope_global_even_if_key_has_room():
    s = store(per_key_limit=6000, global_limit=1000)
    d = s.reserve("k", 1001)
    assert not d.allowed and d.scope == "global"


def test_global_block_leaves_key_budget_unchanged():
    s = store(global_limit=1000)
    before = s.remaining("k")["key_remaining"]
    assert not s.reserve("k", 1001).allowed
    assert s.remaining("k")["key_remaining"] == before


def test_settle_to_lower_actual_frees_room():
    s = store()
    r = s.reserve("k", 6000).reservation
    assert not s.reserve("k", 1000).allowed
    s.settle(r, 100)
    assert s.reserve("k", 1000).allowed


def test_settle_records_actual_even_when_higher_than_reservation():
    s = store()
    r = s.reserve("k", 1000).reservation
    s.settle(r, 5000)
    assert s.remaining("k")["key_remaining"] == 1000


def test_budget_frees_as_window_slides():
    clock = FakeClock()
    s = store(clock)
    s.reserve("k", 6000)
    assert not s.reserve("k", 1).allowed
    clock.advance(3599)
    assert not s.reserve("k", 1).allowed
    clock.advance(1)
    assert s.reserve("k", 1).allowed


def test_global_window_is_longer_than_key_window():
    clock = FakeClock()
    s = store(clock, per_key_limit=1000, global_limit=1000)
    s.reserve("a", 1000)
    clock.advance(3600)  # key window over, global window (24h) not
    d = s.reserve("a", 1000)
    assert not d.allowed and d.scope == "global"


def test_keys_have_separate_key_budgets_but_share_global():
    s = store(per_key_limit=1000, global_limit=1500)
    assert s.reserve("a", 1000).allowed
    assert s.reserve("b", 500).allowed
    d = s.reserve("b", 500)
    assert not d.allowed and d.scope == "global"


def test_concurrent_reserves_never_exceed_budget():
    s = store()
    results = []

    def go():
        results.append(s.reserve("k", 1000).allowed)

    threads = [threading.Thread(target=go) for _ in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 6


def test_retry_after_min_1():
    clock = FakeClock()
    s = store(clock)
    s.reserve("k", 6000)
    clock.advance(3599.5)
    assert s.reserve("k", 1).retry_after == 1
