"""Persistent server registry.

Each server entry:
  id, name, host, port, username, auth_type (password|key),
  password_enc, private_key_enc, passphrase_enc, interval (seconds),
  enabled (bool)
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any

DATA_DIR = Path(os.environ.get("NAS_MONITOR_DATA", Path(__file__).resolve().parent.parent / "data"))
CONFIG_FILE = DATA_DIR / "servers.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
DEFAULT_SETTINGS: dict[str, Any] = {"default_interval": 60}
_LOCK = threading.RLock()


def _ensure() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _read() -> list[dict[str, Any]]:
    _ensure()
    if not CONFIG_FILE.exists():
        return []
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def _write(servers: list[dict[str, Any]]) -> None:
    _ensure()
    tmp = CONFIG_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(servers, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CONFIG_FILE)


def list_servers() -> list[dict[str, Any]]:
    with _LOCK:
        return _read()


def get_server(server_id: str) -> dict[str, Any] | None:
    with _LOCK:
        for s in _read():
            if s.get("id") == server_id:
                return s
    return None


def add_server(server: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        servers = _read()
        server = dict(server)
        server.setdefault("id", uuid.uuid4().hex[:12])
        server.setdefault("enabled", True)
        servers.append(server)
        _write(servers)
        return server


def update_server(server_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    with _LOCK:
        servers = _read()
        for i, s in enumerate(servers):
            if s.get("id") == server_id:
                merged = dict(s)
                merged.update(patch)
                servers[i] = merged
                _write(servers)
                return merged
    return None


def delete_server(server_id: str) -> bool:
    with _LOCK:
        servers = _read()
        remaining = [s for s in servers if s.get("id") != server_id]
        if len(remaining) == len(servers):
            return False
        _write(remaining)
        return True


# ---------- global settings ----------

def get_settings() -> dict[str, Any]:
    """Return global settings, filling in defaults for missing keys."""
    with _LOCK:
        result = dict(DEFAULT_SETTINGS)
        if SETTINGS_FILE.exists():
            try:
                data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    result.update(data)
            except (json.JSONDecodeError, OSError):
                pass
        return result


def update_settings(patch: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        current = get_settings()
        current.update(patch)
        _ensure()
        tmp = SETTINGS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(SETTINGS_FILE)
        return current
