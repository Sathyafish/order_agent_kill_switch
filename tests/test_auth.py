from order_agent.auth import User, default_authenticator


def test_known_key_returns_user_with_role():
    auth = default_authenticator()
    assert auth.authenticate("sales-key-alice") == User("Alice", "sales")
    assert auth.authenticate("sales-key-dave") == User("Dave", "sales")
    assert auth.authenticate("support-key-carol").role == "support"


def test_unknown_none_and_empty_keys_return_none():
    auth = default_authenticator()
    assert auth.authenticate("nope") is None
    assert auth.authenticate(None) is None
    assert auth.authenticate("") is None


def test_key_matching_is_exact():
    auth = default_authenticator()
    assert auth.authenticate("sales-key-alice ") is None
    assert auth.authenticate("SALES-KEY-ALICE") is None
