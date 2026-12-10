"""飞牛NAS Linux 服务器监控 — Flask web app."""
from __future__ import annotations

import os
from typing import Any

from flask import Flask, jsonify, request, send_from_directory

from core import collector, config, crypto, history
from core.scheduler import Scheduler

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")

app = Flask(__name__, static_folder=None)
scheduler = Scheduler(config.list_servers, collector.collect)


def _public(server: dict[str, Any]) -> dict[str, Any]:
    """Strip encrypted secrets from a server record."""
    return {
        "id": server.get("id"),
        "name": server.get("name"),
        "host": server.get("host"),
        "port": server.get("port", 22),
        "username": server.get("username"),
        "auth_type": server.get("auth_type", "password"),
        "has_password": bool(server.get("password_enc")),
        "has_private_key": bool(server.get("private_key_enc")),
        "interval": server.get("interval", 60),
        "enabled": server.get("enabled", True),
    }


def _error(message: str, status: int = 400):
    return jsonify({"ok": False, "error": message}), status


# ---------- static UI ----------

@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/static/<path:filename>")
def static_files(filename: str):
    return send_from_directory(STATIC_DIR, filename)


# ---------- servers CRUD ----------

@app.route("/api/servers", methods=["GET"])
def api_servers():
    servers = []
    for s in config.list_servers():
        item = _public(s)
        item["status"] = scheduler.status(s["id"])
        item["latest"] = scheduler.latest(s["id"])
        servers.append(item)
    return jsonify({"ok": True, "servers": servers})


@app.route("/api/servers", methods=["POST"])
def api_add_server():
    data = request.get_json(silent=True) or {}
    missing = [k for k in ("name", "host", "username") if not data.get(k)]
    if missing:
        return _error("缺少必填项: " + ", ".join(missing))
    auth_type = data.get("auth_type", "password")
    if auth_type not in ("password", "key"):
        return _error("auth_type 必须是 password 或 key")
    record = {
        "name": str(data["name"]).strip(),
        "host": str(data["host"]).strip(),
        "port": int(data.get("port") or 22),
        "username": str(data["username"]).strip(),
        "auth_type": auth_type,
        "password_enc": crypto.encrypt(str(data.get("password") or "")),
        "private_key_enc": crypto.encrypt(str(data.get("private_key") or "")),
        "passphrase_enc": crypto.encrypt(str(data.get("passphrase") or "")),
        "interval": max(5, int(data.get("interval") or config.get_settings().get("default_interval", 60))),
        "enabled": bool(data.get("enabled", True)),
    }
    server = config.add_server(record)
    scheduler.sync()
    return jsonify({"ok": True, "server": _public(server)})


@app.route("/api/servers/<server_id>", methods=["PUT"])
def api_update_server(server_id: str):
    if config.get_server(server_id) is None:
        return _error("服务器不存在", 404)
    data = request.get_json(silent=True) or {}
    patch: dict[str, Any] = {}
    for key in ("name", "host", "username"):
        if key in data and str(data[key]).strip():
            patch[key] = str(data[key]).strip()
    if "port" in data:
        patch["port"] = int(data["port"] or 22)
    if "auth_type" in data:
        if data["auth_type"] not in ("password", "key"):
            return _error("auth_type 必须是 password 或 key")
        patch["auth_type"] = data["auth_type"]
    if "interval" in data:
        patch["interval"] = max(5, int(data["interval"] or 60))
    if "enabled" in data:
        patch["enabled"] = bool(data["enabled"])
    # Only overwrite a secret when a non-empty value is supplied.
    if data.get("password"):
        patch["password_enc"] = crypto.encrypt(str(data["password"]))
    if data.get("private_key"):
        patch["private_key_enc"] = crypto.encrypt(str(data["private_key"]))
    if data.get("passphrase"):
        patch["passphrase_enc"] = crypto.encrypt(str(data["passphrase"]))
    server = config.update_server(server_id, patch)
    scheduler.sync()
    return jsonify({"ok": True, "server": _public(server)})


@app.route("/api/servers/<server_id>", methods=["DELETE"])
def api_delete_server(server_id: str):
    if not config.delete_server(server_id):
        return _error("服务器不存在", 404)
    history.clear(server_id)
    scheduler.sync()
    return jsonify({"ok": True})


@app.route("/api/servers/<server_id>/refresh", methods=["POST"])
def api_refresh(server_id: str):
    try:
        metrics = scheduler.refresh(server_id)
        history.append(server_id, metrics)
        return jsonify({"ok": True, "metrics": metrics})
    except KeyError:
        return _error("服务器不存在", 404)
    except Exception as exc:  # noqa: BLE001
        return _error(f"采集失败: {exc}", 502)


@app.route("/api/servers/<server_id>/history")
def api_history(server_id: str):
    try:
        limit = min(720, max(1, int(request.args.get("limit", 120))))
    except ValueError:
        limit = 120
    return jsonify({"ok": True, "points": history.read(server_id, limit)})


@app.route("/api/settings", methods=["GET"])
def api_get_settings():
    return jsonify({"ok": True, "settings": config.get_settings()})


@app.route("/api/settings", methods=["PUT"])
def api_update_settings():
    data = request.get_json(silent=True) or {}
    patch: dict[str, Any] = {}
    if "default_interval" in data:
        try:
            patch["default_interval"] = max(5, int(data["default_interval"]))
        except (TypeError, ValueError):
            return _error("default_interval 必须是整数且不小于 5")
    settings = config.update_settings(patch)
    return jsonify({"ok": True, "settings": settings})


@app.route("/api/health")
def api_health():
    return jsonify({"ok": True, "service": "nas-monitor"})


def create_app() -> Flask:
    scheduler.sync()
    return app


if __name__ == "__main__":
    import logging

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    host = os.environ.get("NAS_MONITOR_HOST", "0.0.0.0")
    port = int(os.environ.get("NAS_MONITOR_PORT", "8686"))
    create_app().run(host=host, port=port, threaded=True)
