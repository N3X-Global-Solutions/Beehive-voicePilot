"""Encryption at rest for secrets the app must be able to read back: clients' phone-provider
credentials and the temporary passwords of client logins (which the admin hands to the client).

A Fernet key from CREDENTIALS_KEY, or one generated once and kept in DATA_DIR. Back it up with the
database: without it those values can't be read.
"""

import hashlib
import hmac
import json

from cryptography.fernet import Fernet, InvalidToken

from app.core import config


def _key() -> str:
    key = config.CREDENTIALS_KEY
    if not key:
        path = config.DATA_DIR / ".credentials_key"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(Fernet.generate_key().decode())
            path.chmod(0o600)
        key = path.read_text().strip()
    return key


def _fernet() -> Fernet:
    return Fernet(_key().encode())


def derive(label: str) -> str:
    """A stable secret for `label` (e.g. a webhook verify token), derived from the key: nothing to
    store, and it stays the same until the key changes."""
    return hmac.new(_key().encode(), label.encode(), hashlib.sha256).hexdigest()


def encrypt(values: dict[str, str]) -> str:
    return _fernet().encrypt(json.dumps(values).encode()).decode() if values else ""


def decrypt(token: str) -> dict[str, str]:
    if not token:
        return {}
    try:
        return json.loads(_fernet().decrypt(token.encode()))
    except InvalidToken:
        # The key changed (or the data dir was restored without it): the value must be set again.
        return {}
