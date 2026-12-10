#!/usr/bin/env python3
"""Build the fnOS FPK package for fnos-monitor.

What it does:
  1. Sync the runtime source (app.py, core/, static/, requirements.txt) from the
     project root into build-fpk/app/ so the FPK always matches the source.
  2. Ensure lifecycle scripts are executable and the required project layout exists.
  3. Download the official `fnpack` CLI (Windows or Linux amd64) on demand.
  4. Run `fnpack build` (--nosign by default for local debug) and emit the .fpk.

The package does NOT bundle Python, Flask, paramiko or cryptography. It declares
`install_dep_apps=python312` in the manifest so fnOS installs the Python runtime;
the lifecycle script creates a venv and pip-installs pure-Python deps at first
start on the NAS. This keeps the FPK tiny (a few KB of source + icons).

Usage:
  python build-fpk/build.py                     # local debug build, unsigned
  python build-fpk/build.py --signed            # requires developer cert imported
  python build-fpk/build.py --platform arm      # rewrite manifest platform for ARM
  python build-fpk/build.py --fnpack /path/to/fnpack   # use a local fnpack binary
"""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import stat
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJ = Path(__file__).resolve().parent          # build-fpk/
APPDIR = PROJ / "app"

FNPACK_VERSION = "1.3.4"
BASE_URL = f"https://static2.fnnas.com/fnpack/fnpack-{FNPACK_VERSION}"

# Source files copied into the FPK (relative to ROOT).
SYNC_FILES = ["app.py", "requirements.txt"]
SYNC_DIRS = ["core", "static"]

LIFECYCLE_SCRIPTS = [
    "main",
    "install_init", "install_callback",
    "upgrade_init", "upgrade_callback",
    "uninstall_init", "uninstall_callback",
    "config_init", "config_callback",
]
REQUIRED = [
    "manifest", "LICENSE", "ICON.PNG", "ICON_256.PNG",
    "config/privilege", "config/resource", "app/ui/config",
    "app/ui/index.cgi",
]


def log(msg: str) -> None:
    print(f"[build-fpk] {msg}")


def sync_source() -> None:
    """Copy runtime source from project root into build-fpk/app/."""
    APPDIR.mkdir(parents=True, exist_ok=True)
    for name in SYNC_FILES:
        src = ROOT / name
        if not src.exists():
            raise SystemExit(f"缺少源文件: {src}")
        shutil.copy2(src, APPDIR / name)
    for name in SYNC_DIRS:
        src = ROOT / name
        dst = APPDIR / name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pyo"))
    log("源码已同步到 build-fpk/app/（不含 __pycache__）")


def check_layout() -> None:
    missing = [p for p in REQUIRED if not (PROJ / p).exists()]
    missing += [f"cmd/{s}" for s in LIFECYCLE_SCRIPTS if not (PROJ / "cmd" / s).exists()]
    if missing:
        raise SystemExit("FPK 项目缺少必需文件: " + ", ".join(missing))
    for s in LIFECYCLE_SCRIPTS:
        p = PROJ / "cmd" / s
        st = p.stat()
        p.chmod(st.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    cgi = PROJ / "app" / "ui" / "index.cgi"
    st = cgi.stat()
    cgi.chmod(st.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    log("项目结构校验通过，生命周期脚本与 index.cgi 已设为可执行")


def set_platform(platform_name: str) -> None:
    mf = PROJ / "manifest"
    lines = mf.read_text(encoding="utf-8").splitlines()
    out = []
    for line in lines:
        if line.strip().startswith("platform"):
            key = line.split("=", 1)[0]
            out.append(f"{key}= {platform_name}")
        else:
            out.append(line)
    mf.write_text("\n".join(out) + "\n", encoding="utf-8")
    log(f"manifest.platform 已设为 {platform_name}")


def fnpack_binary(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit)
        if not p.exists():
            raise SystemExit(f"fnpack 不存在: {p}")
        return p
    system = platform.system().lower()
    if system.startswith("win"):
        # 注意：Windows 版本下载地址不带 .exe 后缀，但文件本身是 PE 可执行文件。
        url, name = f"{BASE_URL}-windows-amd64", "fnpack.exe"
    elif system.startswith("darwin"):
        mach = platform.machine().lower()
        suffix = "darwin-arm64" if mach in ("arm64", "aarch64") else "darwin-amd64"
        url, name = f"{BASE_URL}-{suffix}", "fnpack"
    else:
        mach = platform.machine().lower()
        suffix = "linux-arm" if mach in ("arm64", "aarch64") else "linux-amd64"
        url, name = f"{BASE_URL}-{suffix}", "fnpack"
    dest = PROJ / ".fnpack-bin" / name
    if dest.exists():
        log(f"使用已缓存 fnpack: {dest}")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    log(f"下载 fnpack: {url}")
    urllib.request.urlretrieve(url, dest)
    st = dest.stat()
    dest.chmod(st.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    log(f"fnpack 已就绪: {dest}")
    return dest


def build(signed: bool, platform_name: str | None, fnpack: str | None) -> Path:
    sync_source()
    check_layout()
    if platform_name:
        set_platform(platform_name)
    binary = fnpack_binary(fnpack)
    cmd = [str(binary), "build", "--directory", str(PROJ)]
    if not signed:
        cmd.append("--nosign")
    log("执行: " + " ".join(cmd))
    # fnpack writes <appname>.fpk into CWD; run from a clean dist dir.
    dist = PROJ / "dist"
    dist.mkdir(exist_ok=True)
    for f in dist.glob("*.fpk"):
        f.unlink()
    subprocess.run(cmd, cwd=str(dist), check=True)
    fpks = list(dist.glob("*.fpk"))
    if not fpks:
        raise SystemExit("构建结束但未找到 .fpk 产物")
    out = fpks[0]
    log(f"构建完成: {out} ({out.stat().st_size} bytes)")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="构建 fnos-monitor FPK 包")
    ap.add_argument("--signed", action="store_true", help="使用开发者证书签名（需先 fnpack cert import）")
    ap.add_argument("--platform", choices=["x86", "arm", "all"], help="覆盖 manifest 的 platform 字段")
    ap.add_argument("--fnpack", help="本地 fnpack 可执行文件路径")
    args = ap.parse_args()
    build(args.signed, args.platform, args.fnpack)


if __name__ == "__main__":
    main()
