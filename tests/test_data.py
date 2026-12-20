from order_agent.data import CustomerStore


def test_get_customer_returns_record():
    c = CustomerStore().get_customer("C001")
    assert c is not None and c["name"]


def test_get_account_returns_record():
    a = CustomerStore().get_account("C001")
    assert a is not None and a["plan"] and a["status"]


def test_unknown_customer_returns_none():
    s = CustomerStore()
    assert s.get_customer("C999") is None
    assert s.get_account("C999") is None
