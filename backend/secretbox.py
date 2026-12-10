"""Encryption for secrets stored in the database (Salesforce client secrets).

Key: SETTINGS_KEY (any long random string). Without it, a key derived from
DATABASE_URL is used, which still keeps secrets unreadable in a database
dump but not from someone who also has the connection string; set
SETTINGS_KEY for proper protection. Values written with the fallback key
stay readable after SETTINGS_KEY is added (MultiFernet).
"""

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken, MultiFernet


class SecretError(Exception):
    pass


def _fernet(material):
    digest = hashlib.sha256(f"sf-testhub-secrets::{material}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def has_dedicated_key():
    return bool(os.getenv("SETTINGS_KEY"))


def _box():
    keys = []
    if os.getenv("SETTINGS_KEY"):
        keys.append(_fernet(os.environ["SETTINGS_KEY"]))
    db_url = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or ""
    keys.append(_fernet(f"fallback::{db_url}"))
    return MultiFernet(keys)


def encrypt(value):
    return _box().encrypt(value.encode()).decode()


def decrypt(token):
    try:
        return _box().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise SecretError(
            "Stored secret cannot be decrypted (the encryption key changed). "
            "Edit the connection and enter the client secret again."
        ) from exc
