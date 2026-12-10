"""SSH-based Linux server metric collector.

Runs a fixed set of read-only shell commands on the target server and parses
their output into a normalized metrics dict. No agent is installed on targets.

Each command's output is wrapped in `<<<KEY>>>` / `<<<END_KEY>>>` markers so the
parser is independent of command count, header lines and kernel formatting.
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
    return out


# Each block is emitted as "<<<KEY>>>" ... "<<<END_KEY>>>" on its own line.
_BLOCKS = [
    ("load", "head -n 1 /proc/loadavg"),
    ("cores", "nproc 2>/dev/null || getconf _NPROCESSORS_ONLN"),
    ("mem", "free -b 2>/dev/null || free -m"),
    ("df", "df -PB1 -x tmpfs -x devtmpfs 2>/dev/null || df -B1"),
    ("net", "cat /proc/net/dev"),
    ("uname", "uname -srm"),
    ("os", "cat /etc/os-release 2>/dev/null || cat /etc/issue 2>/dev/null"),
    ("uptime", "uptime -p 2>/dev/null || cat /proc/uptime"),
    ("ts", "date +%s"),
    ("host", "hostname"),
]


def _build_command() -> str:
    parts = []
    for key, cmd in _BLOCKS:
        parts.append(f"echo '<<<{key}>>>'; {cmd}; echo '<<<END_{key}>>>';")
    return " ".join(parts)


def _split_sections(raw: str) -> dict[str, str]:
    sections: dict[str, str] = {}
    for key, _ in _BLOCKS:
        marker = f"<<<{key}>>>"
        end = f"<<<END_{key}>>>"
        if marker not in raw or end not in raw:
            raise CollectError(f"采集输出缺少区块 {key}")
        sections[key] = raw.split(marker, 1)[1].split(end, 1)[0].strip("\n")
    return sections


def _f(value: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _parse_mem(text: str) -> dict[str, float]:
    total = used = free = buffcache = available = 0.0
    for line in text.splitlines():
        parts = line.split()
        if parts and parts[0].lower().startswith("mem:"):
            nums = [_f(x) for x in parts[1:]]
            if nums:
                # free -b columns after "Mem:": total used free shared buff/cache available
                total = nums[0]
                used = nums[1] if len(nums) > 1 else 0.0
                free = nums[2] if len(nums) > 2 else 0.0
                buffcache = nums[4] if len(nums) > 4 else 0.0
                available = nums[5] if len(nums) > 5 else free
            break
    percent = round(used / total * 100, 1) if total else 0.0
    return {
        "total": total,
        "used": used,
        "free": free,
        "buff_cache": buffcache,
        "available": available,
        "percent": percent,
    }


def _parse_disks(text: str) -> list[dict[str, Any]]:
    disks: list[dict[str, Any]] = []
    for line in text.splitlines():
        parts = line.split()
        # df -PB1 output: Filesystem 1B-blocks Used Available Use% Mounted-on
        # Skip the header line and any non-filesystem line.
        if len(parts) < 6 or parts[0] in ("Filesystem", "filesystem"):
            continue
        if not (parts[0].startswith("/") or parts[0].startswith("UUID=") or parts[0].startswith("tmpfs")):
            continue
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
    disks.sort(key=lambda d: d["total"], reverse=True)
    return disks


def _parse_network(text: str) -> list[dict[str, Any]]:
    networks: list[dict[str, Any]] = []
    for line in text.splitlines():
        if ":" not in line:
            continue
        iface, numbers = line.split(":", 1)
        vals = [_f(x) for x in numbers.split()]
        if len(vals) < 16:
            continue
        iface = iface.strip()
        if not iface or iface == "lo":
            continue
        networks.append(
            {
                "interface": iface,
                "rx_bytes": vals[0],
                "rx_packets": vals[1],
                "tx_bytes": vals[8],
                "tx_packets": vals[9],
            }
        )
    return networks


def _parse_os(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip().strip('"')
    for line in text.splitlines():
        if line.startswith("NAME="):
            return line.split("=", 1)[1].strip().strip('"')
    return text.splitlines()[0] if text.strip() else ""


def collect(server: dict[str, Any]) -> dict[str, Any]:
    client = _client(server)
    try:
        raw = _run(client, _build_command())
    finally:
        client.close()

    s = _split_sections(raw)

    # --- CPU ---
    load_line = s["load"].split()
    load1, load5, load15 = (_f(x) for x in load_line[:3]) if len(load_line) >= 3 else (0.0, 0.0, 0.0)
    cpu_count = int(_f(s["cores"].strip().splitlines()[0] if s["cores"].strip() else "")) or 1
    cpu = {
        "cores": cpu_count,
        "load1": load1,
        "load5": load5,
        "load15": load15,
        "load_percent": round(load1 / cpu_count * 100, 1),
    }

    # uname -srm => sysname release machine (e.g. "Linux 6.1.0-12-amd64 x86_64")
    uname = s["uname"].split()
    kernel = " ".join(uname[:2]) if len(uname) >= 2 else ""
    arch = uname[2] if len(uname) >= 3 else ""

    return {
        "timestamp": int(_f(s["ts"].strip().splitlines()[0] if s["ts"].strip() else "0")),
        "hostname": s["host"].strip().splitlines()[0] if s["host"].strip() else "",
        "cpu": cpu,
        "memory": _parse_mem(s["mem"]),
        "disks": _parse_disks(s["df"]),
        "network": _parse_network(s["net"]),
        "os": {
            "name": _parse_os(s["os"]),
            "kernel": kernel,
            "architecture": arch,
            "uptime": s["uptime"].strip().splitlines()[0] if s["uptime"].strip() else "",
        },
    }
