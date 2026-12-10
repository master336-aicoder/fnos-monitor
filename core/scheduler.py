"""Background polling scheduler with a thread per enabled server."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

log = logging.getLogger("nas-monitor.scheduler")


class Scheduler:
    def __init__(self, get_servers: Callable[[], list[dict[str, Any]]], collect_fn: Callable[[dict[str, Any]], dict[str, Any]]):
        self._get_servers = get_servers
        self._collect = collect_fn
        self._threads: dict[str, threading.Thread] = {}
        self._stops: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self._latest: dict[str, dict[str, Any]] = {}
        self._status: dict[str, dict[str, Any]] = {}

    def latest(self, server_id: str) -> dict[str, Any] | None:
        return self._latest.get(server_id)

    def status(self, server_id: str) -> dict[str, Any]:
        return self._status.get(server_id, {"state": "never", "error": ""})

    def sync(self) -> None:
        """Start/stop/restart worker threads to match current server config."""
        servers = self._get_servers()
        desired = {s["id"]: s for s in servers if s.get("enabled", True)}
        with self._lock:
            for sid in list(self._threads):
                if sid not in desired:
                    self._stops[sid].set()
                    del self._threads[sid]
                    del self._stops[sid]
            for sid, server in desired.items():
                interval = self._interval(server)
                existing = self._threads.get(sid)
                if existing is not None and getattr(existing, "_interval", 0) == interval and existing.is_alive():
                    continue
                if existing is not None:
                    self._stops[sid].set()
                stop = threading.Event()
                thread = threading.Thread(
                    target=self._worker,
                    args=(sid, stop),
                    name=f"poll-{sid}",
                    daemon=True,
                )
                thread._interval = interval  # type: ignore[attr-defined]
                self._threads[sid] = thread
                self._stops[sid] = stop
                thread.start()

    @staticmethod
    def _interval(server: dict[str, Any]) -> int:
        try:
            return max(5, int(server.get("interval", 60)))
        except (TypeError, ValueError):
            return 60

    def refresh(self, server_id: str) -> dict[str, Any]:
        """Collect once immediately; returns latest metrics or raises."""
        server = next((s for s in self._get_servers() if s["id"] == server_id), None)
        if server is None:
            raise KeyError(server_id)
        return self._poll(server)

    def _poll(self, server: dict[str, Any]) -> dict[str, Any]:
        sid = server["id"]
        try:
            metrics = self._collect(server)
            self._latest[sid] = metrics
            self._status[sid] = {"state": "ok", "error": "", "at": metrics.get("timestamp")}
            return metrics
        except Exception as exc:  # noqa: BLE001 - surface any collector failure
            self._status[sid] = {"state": "error", "error": str(exc)[:300], "at": int(time.time())}
            raise

    def _worker(self, server_id: str, stop: threading.Event) -> None:
        # First poll immediately, then wait the configured interval.
        while not stop.is_set():
            server = next((s for s in self._get_servers() if s["id"] == server_id), None)
            if server is None:
                return
            try:
                self._poll(server)
            except Exception as exc:  # noqa: BLE001
                log.warning("poll %s failed: %s", server_id, exc)
            interval = self._interval(server)
            if stop.wait(interval):
                return
