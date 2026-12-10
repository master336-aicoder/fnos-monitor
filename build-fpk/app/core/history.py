"""Rolling history of collected metrics (one file per server, JSONL)."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

DATA_DIR = Path(os.environ.get("NAS_MONITOR_DATA", Path(__file__).resolve().parent.parent / "data"))
HISTORY_DIR = DATA_DIR / "history"
MAX_POINTS = 720
_LOCK = threading.RLock()


def _path(server_id: str) -> Path:
    safe = "".join(c for c in server_id if c.isalnum() or c in "-_")
    return HISTORY_DIR / f"{safe}.jsonl"


def append(server_id: str, metrics: dict[str, Any]) -> None:
    with _LOCK:
        HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        path = _path(server_id)
        entry = {
            "timestamp": metrics.get("timestamp"),
            "cpu": metrics.get("cpu", {}).get("load_percent", 0),
            "memory": metrics.get("memory", {}).get("percent", 0),
            "disks": metrics.get("disks", []),
            "network": metrics.get("network", []),
        }
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        lines.append(json.dumps(entry, ensure_ascii=False))
        lines = lines[-MAX_POINTS:]
        tmp = path.with_suffix(".jsonl.tmp")
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        tmp.replace(path)


def read(server_id: str, limit: int = 120) -> list[dict[str, Any]]:
    with _LOCK:
        path = _path(server_id)
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()[-limit:]
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out


def clear(server_id: str) -> None:
    with _LOCK:
        path = _path(server_id)
        if path.exists():
            path.unlink()
