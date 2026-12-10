"""Local symmetric encryption for stored SSH credentials.

Uses Fernet (AES-128-CBC + HMAC) from the ``cryptography`` package.
The encryption key is derived from a master secret (set via NAS_MONITOR_SECRET
env var, otherwise generated and stored in ``data/.secret`` on first run).
Changing the master secret makes existing credentials unreadable — keep it safe.
"""
from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

DATA_DIR = Path(os.environ.get("NAS_MONITOR_DATA", Path(__file__).resolve().parent.parent / "data"))
SECRET_FILE = DATA_DIR / ".secret"


def _load_or_create_secret() -> bytes:
    env = os.environ.get("NAS_MONITOR_SECRET")
    if env:
        return env.encode("utf-8")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if SECRET_FILE.exists():
        return SECRET_FILE.read_bytes()
    secret = os.urandom(32)
    SECRET_FILE.write_bytes(secret)
    try:
        os.chmod(SECRET_FILE, 0o600)
    except OSError:
        pass
    return secret


def _fernet() -> Fernet:
    digest = hashlib.sha256(_load_or_create_secret()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(plaintext: str) -> str:
    if not plaintext:
        return ""
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str:
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken:
        return ""


def encrypt_bytes(data: bytes) -> str:
    return _fernet().encrypt(data).decode("ascii")


def decrypt_bytes(token: str) -> bytes:
    if not token:
        return b""
    try:
        return _fernet().decrypt(token.encode("ascii"))
    except InvalidToken:
        return b""
