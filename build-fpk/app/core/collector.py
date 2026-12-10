"""SSH-based Linux server metric collector.

Runs a fixed set of read-only shell commands on the target server and parses
their output into a normalized metrics dict. No agent is installed on targets.
"""
from __future__ import annotations

import re
import socket
from typing import Any

import paramiko

from . import crypto

DEFAULT_PORT = 22
DEFAULT_TIMEOUT = 8
COMMAND_TIMEOUT = 15


class CollectError(Exception):
    """Raised when metrics cannot be collected from a server."""


def _client(server: dict[str, Any]) -> paramiko.SSHClient:
    password = crypto.decrypt(server.get("password_enc", ""))
    private_key = crypto.decrypt(server.get("private_key_enc", ""))
    passphrase = crypto.decrypt(server.get("passphrase_enc", "")) or None

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    kwargs: dict[str, Any] = dict(
        hostname=server["host"],
        port=int(server.get("port") or DEFAULT_PORT),
        username=server["username"],
        timeout=int(server.get("timeout") or DEFAULT_TIMEOUT),
        allow_agent=False,
        look_for_keys=False,
    )
    if server.get("auth_type") == "key" and private_key:
        import io

        key = None
        for key_cls in (paramiko.RSAKey, paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.DSSKey):
            try:
                key = key_cls.from_private_key(io.StringIO(private_key), password=passphrase)
                break
            except Exception:
                continue
        if key is None:
            raise CollectError("无法解析私钥，请检查私钥格式或口令")
        kwargs["pkey"] = key
    else:
        if not password:
            raise CollectError("未配置密码")
        kwargs["password"] = password
    client.connect(**kwargs)
    return client


def _run(client: paramiko.SSHClient, command: str) -> str:
    stdin, stdout, stderr = client.exec_command(command, timeout=COMMAND_TIMEOUT)
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    if err.strip() and not out.strip():
        raise CollectError(err.strip()[:300])
    return out.strip()


def _f(value: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def collect(server: dict[str, Any]) -> dict[str, Any]:
    client = _client(server)
    try:
        raw = _run(
            client,
            "echo __BEGIN__; "
            "head -n 1 /proc/loadavg; "
            "nproc; "
            "free -b; "
            "df -PB1 -x tmpfs -x devtmpfs; "
            "cat /proc/net/dev; "
            "uname -srm; "
            "cat /etc/os-release 2>/dev/null || cat /etc/issue 2>/dev/null; "
            "uptime -p 2>/dev/null || cat /proc/uptime; "
            "date +%s; "
            "hostname; "
            "echo __END__",
        )
        if "__BEGIN__" not in raw or "__END__" not in raw:
            raise CollectError("采集命令输出不完整")
        body = raw.split("__BEGIN__", 1)[1].split("__END__", 1)[0].strip("\n")
        lines = body.splitlines()
    finally:
        client.close()

    idx = 0
    def next_line() -> str:
        nonlocal idx
        line = lines[idx] if idx < len(lines) else ""
        idx += 1
        return line

    # --- CPU ---
    load_line = next_line().split()
    load1, load5, load15 = (_f(x) for x in load_line[:3]) if len(load_line) >= 3 else (0.0, 0.0, 0.0)
    cpu_count = int(_f(next_line())) or 1
    cpu = {
        "cores": cpu_count,
        "load1": load1,
        "load5": load5,
        "load15": load15,
        "load_percent": round(load1 / cpu_count * 100, 1),
    }

    # --- Memory (free -b) ---
    mem_total = mem_used = mem_free = mem_buffcache = mem_available = 0
    for _ in range(3):  # header + mem + swap
        parts = next_line().split()
        if parts and parts[0].lower() == "mem:":
            nums = [_f(x) for x in parts[1:]]
            if nums:
                mem_total = nums[0]
                mem_used = nums[1] if len(nums) > 1 else 0
                mem_free = nums[2] if len(nums) > 2 else 0
                mem_buffcache = nums[5] if len(nums) > 5 else 0
                mem_available = nums[6] if len(nums) > 6 else mem_free
    mem_percent = round(mem_used / mem_total * 100, 1) if mem_total else 0.0

    # --- Disks (df -PB1) ---
    disks: list[dict[str, Any]] = []
    for line in lines[idx:]:
        parts = line.split()
        if len(parts) < 6 or not parts[0].startswith("/"):
            break
        total, used, avail = _f(parts[1]), _f(parts[2]), _f(parts[3])
        percent = round(used / total * 100, 1) if total else 0.0
        disks.append(
            {
                "filesystem": parts[0],
                "total": total,
                "used": used,
                "available": avail,
                "percent": percent,
                "mount": parts[5],
            }
        )
        idx += 1
    disks.sort(key=lambda d: d["total"], reverse=True)

    # --- Network (/proc/net/dev) ---
    networks: list[dict[str, Any]] = []
    for line in lines[idx:]:
        if ":" not in line:
            break
        iface, numbers = line.split(":", 1)
        vals = [_f(x) for x in numbers.split()]
        if len(vals) >= 16:
            iface = iface.strip()
            if iface != "lo":
                networks.append(
                    {
                        "interface": iface,
                        "rx_bytes": vals[0],
                        "rx_packets": vals[1],
                        "tx_bytes": vals[8],
                        "tx_packets": vals[9],
                    }
                )
        idx += 1

    # --- OS / kernel ---
    uname = next_line().split()
    kernel = uname[2] if len(uname) >= 3 else ""
    arch = uname[1] if len(uname) >= 2 else ""
    os_name = ""
    os_version = ""
    for _ in range(12):
        line = next_line()
        if line.startswith("PRETTY_NAME="):
            os_name = line.split("=", 1)[1].strip().strip('"')
            break
        if not line.startswith(("NAME=", "VERSION=", "ID=", "ID_LIKE=", "VERSION_ID=", "HOME_URL=", "DOCUMENTATION_URL=", "BUG_REPORT_URL=")) and line:
            os_name = line
            break
        if line.startswith("NAME=") and not os_name:
            os_name = line.split("=", 1)[1].strip().strip('"')

    uptime = next_line()
    timestamp = _f(next_line())
    hostname = next_line()

    return {
        "timestamp": int(timestamp),
        "hostname": hostname,
        "cpu": cpu,
        "memory": {
            "total": mem_total,
            "used": mem_used,
            "free": mem_free,
            "buff_cache": mem_buffcache,
            "available": mem_available,
            "percent": mem_percent,
        },
        "disks": disks,
        "network": networks,
        "os": {"name": os_name, "kernel": kernel, "architecture": arch, "uptime": uptime},
    }
