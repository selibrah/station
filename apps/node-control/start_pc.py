#!/usr/bin/env python3
"""
start_pc.py — Universal Windows / macOS / Linux PC Node Launcher for Station Node Control

Boots the full 12-block Station Node Control stack natively on any PC:
  1. Isolated Desktop Brave (CDP :9222 -> Facebook Business Suite: DMs, Comments, Reels, Insights)
  2. Isolated Desktop Chrome (CDP :9223 -> Google Flow Ingredients-to-Video)
  3. pc_station_bridge.py (:19827 -> 100% Phone-Station-compatible CDP adapter + 50ms file uploads)
  4. Pocket AI Bridge (:19830, if Node.js + bridge script installed)
  5. Station Node Control server.py (:19840 -> all 12 blocks + Web UI + Tailscale ready)
"""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))
import node_platform  # noqa: E402
import pc_tunnel_setup  # noqa: E402


def _port_open(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.6):
            return True
    except OSError:
        return False


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def _spawn(cmd: list[str], *, log_file: Path | None = None, env: dict[str, str] | None = None) -> subprocess.Popen[Any]:
    kwargs: dict[str, Any] = {"env": env or os.environ.copy()}
    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        fh = log_file.open("a", encoding="utf-8")
        kwargs["stdout"] = fh
        kwargs["stderr"] = subprocess.STDOUT
    else:
        kwargs["stdout"] = subprocess.DEVNULL
        kwargs["stderr"] = subprocess.DEVNULL
    if node_platform.IS_WINDOWS:
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(cmd, **kwargs)


def main() -> None:
    ap = argparse.ArgumentParser(description="Start Station Node Control 12-Block PC Node (Windows/Mac/Linux)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("NODE_CONTROL_PORT", "19840")))
    ap.add_argument("--bridge-port", type=int, default=int(os.environ.get("PC_STATION_PORT", "19827")))
    ap.add_argument("--brave-cdp", type=int, default=int(os.environ.get("PC_BRAVE_CDP_PORT", "9222")))
    ap.add_argument("--chrome-cdp", type=int, default=int(os.environ.get("PC_CHROME_CDP_PORT", "9223")))
    ap.add_argument("--no-browsers", action="store_true", help="Do not auto-launch Brave/Chrome windows")
    args = ap.parse_args()

    data_dir = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(APP_DIR / "data")))
    data_dir.mkdir(parents=True, exist_ok=True)
    _load_env_file(data_dir / "node.env")

    env = os.environ.copy()
    env["NODE_CONTROL_DATA_DIR"] = str(data_dir)
    env["NODE_CONTROL_PORT"] = str(args.port)
    env["PC_STATION_PORT"] = str(args.bridge_port)
    env["PHONE_STATION_LOCAL_URL"] = f"http://127.0.0.1:{args.bridge_port}"
    env["PC_BRAVE_CDP_PORT"] = str(args.brave_cdp)
    env["PC_CHROME_CDP_PORT"] = str(args.chrome_cdp)

    procs: list[tuple[str, subprocess.Popen[Any]]] = []

    print(f"=== Station Node Control PC Launcher ({node_platform.os_summary()}) ===", flush=True)

    tunnel_cfg = pc_tunnel_setup.load_tunnel_config(data_dir / "pc_tunnel.json")
    proxy_url = pc_tunnel_setup.build_proxy_url(tunnel_cfg)
    tunnel_locked = bool(tunnel_cfg.get("enabled") and proxy_url)
    if tunnel_locked:
        t_port = int(tunnel_cfg.get("proxy_port") or 10808)
        if tunnel_cfg.get("phone_transport") == "usb_adb" and shutil.which("adb"):
            print(f"[tunnel] Forwarding USB ADB tcp:{t_port} -> tcp:{t_port}...", flush=True)
            try:
                subprocess.run(
                    ["adb", "forward", f"tcp:{t_port}", f"tcp:{t_port}"],
                    check=False,
                    timeout=5.0,
                )
            except Exception as e:
                print(f"[warn] adb forward failed: {e}", flush=True)
        print(
            f"[tunnel] Desktop Brave (:{args.brave_cdp}) LOCKED inside 4G Phone Tunnel -> {proxy_url} (zero DNS leak; Chrome :{args.chrome_cdp} stays on fast Wi-Fi)",
            flush=True,
        )

    # 1. Launch isolated Desktop Brave & Chrome with CDP ports enabled
    if not args.no_browsers:
        brave_exe = node_platform.find_brave_exe()
        if brave_exe and not _port_open(args.brave_cdp):
            prof = data_dir / "pc_brave_profile"
            prof.mkdir(parents=True, exist_ok=True)
            brave_cmd = [
                brave_exe,
                f"--remote-debugging-port={args.brave_cdp}",
                f"--user-data-dir={prof}",
                "--no-first-run",
                "--no-default-browser-check",
            ]
            if tunnel_locked:
                brave_cmd.extend([
                    f"--proxy-server={proxy_url}",
                    "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
                ])
            brave_cmd.append("https://business.facebook.com/latest/inbox/all")
            print(
                f"[1/4] Starting Desktop Brave (CDP :{args.brave_cdp}"
                + (f", 4G Tunnel: {proxy_url}" if tunnel_locked else "")
                + ")...",
                flush=True,
            )
            procs.append(("brave", _spawn(brave_cmd, env=env)))
        elif not brave_exe:
            print("[warn] Brave not found — install Brave Browser for Facebook Business Suite automation.", flush=True)

        chrome_exe = node_platform.find_chrome_exe()
        if chrome_exe and not _port_open(args.chrome_cdp):
            prof_c = data_dir / "pc_chrome_profile"
            prof_c.mkdir(parents=True, exist_ok=True)
            print(f"[2/4] Starting Desktop Chrome (CDP :{args.chrome_cdp})...", flush=True)
            procs.append((
                "chrome",
                _spawn([
                    chrome_exe,
                    f"--remote-debugging-port={args.chrome_cdp}",
                    f"--user-data-dir={prof_c}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    os.environ.get("FLOW_PROJECT_URL", "https://flow.google.com/"),
                ], env=env),
            ))
        elif not chrome_exe:
            print("[warn] Chrome not found — install Google Chrome for Google Flow video generation.", flush=True)

    # 2. Launch PC Station CDP Bridge (:19827)
    if not _port_open(args.bridge_port):
        print(f"[3/4] Starting PC Station CDP Bridge on 127.0.0.1:{args.bridge_port}...", flush=True)
        procs.append((
            "pc_bridge",
            _spawn([sys.executable, str(APP_DIR / "pc_station_bridge.py")], log_file=data_dir / "pc-bridge.log", env=env),
        ))
        time.sleep(0.8)

    # 3. Optional Pocket AI ($0 Gemini cookie bridge on :19830) if installed
    pocket_script = node_platform.rootation_dir() / "scripts" / "pocket_station_bridge.mjs"
    node_bin = shutil.which("node")
    if node_bin and pocket_script.is_file() and not _port_open(19830):
        print("[+] Starting Pocket AI Bridge on 127.0.0.1:19830...", flush=True)
        env["POCKET_STATION_PORT"] = "19830"
        procs.append((
            "pocket_ai",
            _spawn([node_bin, "--max-http-header-size=131072", str(pocket_script)], log_file=data_dir / "pocket-ai.log", env=env),
        ))

    # 4. Launch Station Node Control 12-block Web Server (:19840)
    print(f"[4/4] Starting Station Node Control (12 Blocks) on http://0.0.0.0:{args.port}...", flush=True)
    srv_proc = _spawn([sys.executable, str(APP_DIR / "server.py")], log_file=data_dir / "node-control.log", env=env)
    procs.append(("node_control", srv_proc))

    for _ in range(20):
        if _port_open(args.port):
            break
        time.sleep(0.3)

    ts_ip = node_platform.detect_tailscale_ip()
    print("", flush=True)
    print("  Station PC Node is LIVE!", flush=True)
    print(f"  Local URL     : http://127.0.0.1:{args.port}/", flush=True)
    if ts_ip:
        print(f"  Tailscale URL : http://{ts_ip}:{args.port}/", flush=True)
    print(f"  Access code   : {data_dir / 'passphrase.txt'}", flush=True)
    print("  Press Ctrl+C to stop cleanly.", flush=True)

    def _shutdown(*_: Any) -> None:
        print("\nStopping Station PC Node...", flush=True)
        for name, p in reversed(procs):
            if name in ("brave", "chrome"):
                continue  # Leave user's browser sessions clean unless manually closed
            try:
                p.terminate()
            except Exception:
                pass
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    while True:
        if srv_proc.poll() is not None:
            print("[warn] Station Node Control exited — restarting in 3s...", flush=True)
            time.sleep(3.0)
            srv_proc = _spawn([sys.executable, str(APP_DIR / "server.py")], log_file=data_dir / "node-control.log", env=env)
        time.sleep(2.0)


if __name__ == "__main__":
    main()
