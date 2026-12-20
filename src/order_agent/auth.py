"""API key authentication mapping a key to a user and role (demo table)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class User:
    name: str
    role: str


class Authenticator:
    def __init__(self, keys: dict[str, User]):
        self._keys = dict(keys)

    def authenticate(self, api_key: str | None) -> User | None:
        if not api_key:
            return None
        return self._keys.get(api_key)


def default_authenticator() -> Authenticator:
    return Authenticator(
        {
            "sales-key-alice": User("Alice", "sales"),
            "sales-key-bob": User("Bob", "sales"),
            "sales-key-dave": User("Dave", "sales"),
            "support-key-carol": User("Carol", "support"),
        }
    )
