#!/usr/bin/env python3
"""
node_platform.py — Cross-Platform Runtime Adapter (Android Termux + Windows PC + macOS + Linux)

Zero external dependencies. Automatically detects the host OS and normalizes:
  - Device type & human labels ('android' | 'pc_windows' | 'pc_mac' | 'pc_linux')
  - Cross-platform paths (Downloads, Flow reference assets, Rootation dir)
  - Binary discovery (ffmpeg, ffprobe, bold caption font, Brave, Chrome, Tailscale)
  - Hardware telemetry (Battery / AC Desktop Power, RAM, Disk, Uptime)
  - Sleep / Wake-Lock management (termux-wake-lock, Win32 SetThreadExecutionState, caffeinate)
"""
from __future__ import annotations

import ctypes
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def detect_platform() -> str:
    override = os.environ.get("NODE_CONTROL_PLATFORM", "").strip().lower()
    if override in ("android", "pc_windows", "pc_mac", "pc_linux"):
        return override
    if Path("/data/data/com.termux").exists() or os.environ.get("TERMUX_VERSION"):
        return "android"
    if sys.platform == "win32":
        return "pc_windows"
    if sys.platform == "darwin":
        return "pc_mac"
    return "pc_linux"


DEVICE_TYPE: str = detect_platform()
IS_ANDROID: bool = DEVICE_TYPE == "android"
IS_WINDOWS: bool = DEVICE_TYPE == "pc_windows"
IS_MACOS: bool = DEVICE_TYPE == "pc_mac"
IS_LINUX: bool = DEVICE_TYPE == "pc_linux"
IS_PC: bool = not IS_ANDROID


def default_node_name() -> str:
    if IS_ANDROID:
        return "Galaxy S20 FE"
    host = platform.node() or "Station-PC"
    tag = {"pc_windows": "Windows PC", "pc_mac": "Mac Node", "pc_linux": "Linux PC"}.get(DEVICE_TYPE, "PC Node")
    return f"{host} ({tag})"


def os_summary() -> str:
    if IS_ANDROID:
        return "Android (Termux)"
    if IS_WINDOWS:
        return f"Windows {platform.release()} ({platform.machine()})"
    if IS_MACOS:
        return f"macOS {platform.mac_ver()[0]} ({platform.machine()})"
    return f"Linux {platform.release()} ({platform.machine()})"


def rootation_dir() -> Path:
    env = os.environ.get("ROOTATION_DIR", "").strip()
    if env:
        return Path(env)
    home = Path.home()
    if (home / "rootation").exists():
        return home / "rootation"
    if (home / "Projects" / "Rootation").exists():
        return home / "Projects" / "Rootation"
    return home / "rootation"


def downloads_dir() -> Path:
    env = os.environ.get("ANDROID_DOWNLOADS_DIR") or os.environ.get("STATION_DOWNLOADS_DIR")
    if env:
        return Path(env)
    if IS_ANDROID:
        return Path("/sdcard/Download")
    return Path.home() / "Downloads"


def flow_ref_dir() -> Path:
    env = os.environ.get("ROOTATION_FLOW_REF_DIR", "").strip()
    if env:
        return Path(env)
    if IS_ANDROID:
        return Path("/sdcard/Pictures/RootationRef")
    p = rootation_dir() / "assets" / "RootationRef"
    if p.exists():
        return p
    return rootation_dir() / "assets"


def find_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    candidates = [
        "/data/data/com.termux/files/usr/bin/ffmpeg",
        "/opt/homebrew/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        r"C:\ffmpeg\bin\ffmpeg.exe",
        str(Path.home() / "scoop" / "shims" / "ffmpeg.exe"),
    ]
    return next((c for c in candidates if Path(c).is_file()), "ffmpeg")


def find_ffprobe() -> str:
    found = shutil.which("ffprobe")
    if found:
        return found
    candidates = [
        "/data/data/com.termux/files/usr/bin/ffprobe",
        "/opt/homebrew/bin/ffprobe",
        "/usr/local/bin/ffprobe",
        r"C:\ffmpeg\bin\ffprobe.exe",
        str(Path.home() / "scoop" / "shims" / "ffprobe.exe"),
    ]
    return next((c for c in candidates if Path(c).is_file()), "ffprobe")


def find_bold_font() -> str:
    candidates = [
        # Android Termux
        "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        # Windows 10/11
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\calibrib.ttf",
        # Linux
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        # macOS
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/HelveticaNeue.ttc",
        "/System/Library/Fonts/Helvetica.ttc",
        # Android system fallback
        "/system/fonts/Roboto-Bold.ttf",
    ]
    return next((f for f in candidates if Path(f).is_file()), "")


def find_brave_exe() -> str:
    env = os.environ.get("STATION_BRAVE_EXE", "").strip()
    if env and Path(env).is_file():
        return env
    if IS_WINDOWS:
        la = os.environ.get("LOCALAPPDATA", "")
        pf = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        cands = [
            os.path.join(pf, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
            os.path.join(pf86, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
            os.path.join(la, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        ]
        return next((c for c in cands if Path(c).is_file()), "")
    if IS_MACOS:
        p = "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"
        return p if Path(p).is_file() else ""
    return shutil.which("brave-browser") or shutil.which("brave") or ""


def find_chrome_exe() -> str:
    env = os.environ.get("STATION_CHROME_EXE", "").strip()
    if env and Path(env).is_file():
        return env
    if IS_WINDOWS:
        la = os.environ.get("LOCALAPPDATA", "")
        pf = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        cands = [
            os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(la, "Google", "Chrome", "Application", "chrome.exe"),
        ]
        return next((c for c in cands if Path(c).is_file()), "")
    if IS_MACOS:
        p = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        return p if Path(p).is_file() else ""
    return shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser") or ""


def read_pc_battery() -> dict[str, Any]:
    """Cross-platform power & battery reader (reports clean AC Desktop Power on battery-less desktops)."""
    base = {
        "available": True,
        "percentage": 100,
        "temperature": None,
        "status": "AC_POWER",
        "plugged": "PLUGGED_AC",
        "health": "GOOD",
        "is_desktop_ac": True,
    }
    if IS_WINDOWS:
        try:
            class _SPS(ctypes.Structure):
                _fields_ = [
                    ("ACLineStatus", ctypes.c_byte),
                    ("BatteryFlag", ctypes.c_byte),
                    ("BatteryLifePercent", ctypes.c_byte),
                    ("SystemStatusFlag", ctypes.c_byte),
                    ("BatteryLifeTime", ctypes.c_ulong),
                    ("BatteryFullLifeTime", ctypes.c_ulong),
                ]

            sps = _SPS()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(sps)):  # type: ignore[attr-defined]
                no_batt = (sps.BatteryFlag & 128) != 0 or sps.BatteryLifePercent == 255
                ac = sps.ACLineStatus == 1
                if no_batt:
                    return base
                pct = max(0, min(100, int(sps.BatteryLifePercent)))
                return {
                    "available": True,
                    "percentage": pct,
                    "temperature": None,
                    "status": "CHARGING" if ac else "DISCHARGING",
                    "plugged": "PLUGGED_AC" if ac else "UNPLUGGED",
                    "health": "GOOD",
                    "is_desktop_ac": False,
                }
        except Exception:
            pass
        return base

    if IS_MACOS:
        try:
            out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=3).stdout
            if "InternalBattery" not in out:
                return base
            import re
            m_pct = re.search(r"(\d+)%", out)
            pct = int(m_pct.group(1)) if m_pct else 100
            ac = "AC Power" in out or "charging;" in out.lower() or "charged;" in out.lower()
            return {
                "available": True,
                "percentage": pct,
                "temperature": None,
                "status": "CHARGING" if ac else "DISCHARGING",
                "plugged": "PLUGGED_AC" if ac else "UNPLUGGED",
                "health": "GOOD",
                "is_desktop_ac": False,
            }
        except Exception:
            return base

    if IS_LINUX:
        try:
            ps_root = Path("/sys/class/power_supply")
            bat = next((d for d in ps_root.glob("BAT*")), None) if ps_root.exists() else None
            if not bat:
                return base
            pct = int((bat / "capacity").read_text().strip())
            st = (bat / "status").read_text().strip().upper()
            ac = st in ("CHARGING", "FULL", "NOT CHARGING")
            return {
                "available": True,
                "percentage": pct,
                "temperature": None,
                "status": st,
                "plugged": "PLUGGED_AC" if ac else "UNPLUGGED",
                "health": "GOOD",
                "is_desktop_ac": False,
            }
        except Exception:
            return base

    return base


def read_pc_ram() -> dict[str, Any]:
    """Cross-platform RAM reader (Windows Win32, macOS vm_stat/sysctl, Linux /proc/meminfo)."""
    if IS_WINDOWS:
        try:
            class _MEM(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            ms = _MEM()
            ms.dwLength = ctypes.sizeof(_MEM)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):  # type: ignore[attr-defined]
                total_mb = round(ms.ullTotalPhys / (1024 * 1024))
                avail_mb = round(ms.ullAvailPhys / (1024 * 1024))
                used_mb = max(0, total_mb - avail_mb)
                return {
                    "available": True,
                    "total_mb": total_mb,
                    "avail_mb": avail_mb,
                    "used_mb": used_mb,
                    "used_pct": round((used_mb / max(1, total_mb)) * 100, 1),
                }
        except Exception:
            pass

    if IS_MACOS:
        try:
            tot_b = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=2).stdout.strip())
            vm = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=2).stdout
            import re
            m_pg = re.search(r"page size of (\d+) bytes", vm)
            pg = int(m_pg.group(1)) if m_pg else 16384
            free_p = sum(
                int(m.group(1))
                for lbl in ("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable")
                for m in [re.search(rf"{lbl}:\s+(\d+)", vm)]
                if m
            )
            total_mb = round(tot_b / (1024 * 1024))
            avail_mb = min(total_mb, round((free_p * pg) / (1024 * 1024)))
            used_mb = max(0, total_mb - avail_mb)
            return {
                "available": True,
                "total_mb": total_mb,
                "avail_mb": avail_mb,
                "used_mb": used_mb,
                "used_pct": round((used_mb / max(1, total_mb)) * 100, 1),
            }
        except Exception:
            pass

    # Linux / Android fallback
    try:
        vals: dict[str, int] = {}
        for line in Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].rstrip(":") in ("MemTotal", "MemAvailable", "MemFree"):
                vals[parts[0].rstrip(":")] = int(parts[1])
        total_mb = round(vals.get("MemTotal", 0) / 1024)
        avail_mb = round(vals.get("MemAvailable", vals.get("MemFree", 0)) / 1024)
        used_mb = max(0, total_mb - avail_mb)
        if total_mb > 0:
            return {
                "available": True,
                "total_mb": total_mb,
                "avail_mb": avail_mb,
                "used_mb": used_mb,
                "used_pct": round((used_mb / total_mb) * 100, 1),
            }
    except Exception:
        pass
    return {"available": False, "total_mb": 0, "avail_mb": 0, "used_mb": 0, "used_pct": 0.0}


def read_pc_storage() -> dict[str, Any]:
    try:
        target = str(Path.home())
        st = shutil.disk_usage(target)
        total_gb = round(st.total / (1024 ** 3), 2)
        free_gb = round(st.free / (1024 ** 3), 2)
        used_gb = round((st.total - st.free) / (1024 ** 3), 2)
        return {
            "available": True,
            "total_gb": total_gb,
            "free_gb": free_gb,
            "used_gb": used_gb,
            "used_pct": round((used_gb / max(0.01, total_gb)) * 100, 1),
        }
    except Exception:
        return {"available": False, "total_gb": 0.0, "free_gb": 0.0, "used_gb": 0.0, "used_pct": 0.0}


_CAFFEINATE_PROC: subprocess.Popen[Any] | None = None


def set_wake_lock(enabled: bool) -> bool:
    """Prevent OS sleep across Android (termux-wake-lock), Windows (Win32), and macOS (caffeinate)."""
    global _CAFFEINATE_PROC
    if IS_ANDROID:
        cmd = "termux-wake-lock" if enabled else "termux-wake-unlock"
        if shutil.which(cmd):
            subprocess.run([cmd], timeout=3, check=False)
            return True
        return False
    if IS_WINDOWS:
        try:
            ES_CONTINUOUS = 0x80000000
            ES_SYSTEM_REQUIRED = 0x00000001
            flags = (ES_CONTINUOUS | ES_SYSTEM_REQUIRED) if enabled else ES_CONTINUOUS
            ctypes.windll.kernel32.SetThreadExecutionState(flags)  # type: ignore[attr-defined]
            return True
        except Exception:
            return False
    if IS_MACOS:
        try:
            if enabled:
                if _CAFFEINATE_PROC is None or _CAFFEINATE_PROC.poll() is not None:
                    _CAFFEINATE_PROC = subprocess.Popen(["caffeinate", "-i", "-s"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                if _CAFFEINATE_PROC is not None and _CAFFEINATE_PROC.poll() is None:
                    _CAFFEINATE_PROC.terminate()
                    _CAFFEINATE_PROC = None
            return True
        except Exception:
            return False
    return False


def detect_tailscale_ip() -> str:
    ts_bin = shutil.which("tailscale")
    if not ts_bin and IS_WINDOWS:
        cand = r"C:\Program Files\Tailscale\tailscale.exe"
        if Path(cand).is_file():
            ts_bin = cand
    if not ts_bin and IS_MACOS:
        cand = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
        if Path(cand).is_file():
            ts_bin = cand
    if ts_bin:
        try:
            out = subprocess.run([ts_bin, "ip", "-4"], capture_output=True, text=True, timeout=3).stdout.strip().splitlines()
            if out and out[0].startswith("100."):
                return out[0].strip()
        except Exception:
            pass
    return os.environ.get("NODE_CONTROL_TS_IP", "")


def platform_info() -> dict[str, Any]:
    return {
        "device_type": DEVICE_TYPE,
        "is_android": IS_ANDROID,
        "is_pc": IS_PC,
        "os_label": os_summary(),
        "supports_parallel_browsers": IS_PC,
        "supports_direct_cdp_upload": IS_PC,
        "downloads_dir": str(downloads_dir()),
        "flow_ref_dir": str(flow_ref_dir()),
        "brave_exe": find_brave_exe() if IS_PC else "com.brave.browser",
        "chrome_exe": find_chrome_exe() if IS_PC else "com.android.chrome",
        "ffmpeg": find_ffmpeg(),
    }
