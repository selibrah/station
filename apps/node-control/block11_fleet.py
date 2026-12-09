#!/usr/bin/env python3
"""
block11_fleet.py — Block 11: Multi-Phone Fleet Manager & One-Command Provisioning

Manages your standalone Android Phone Node fleet (Galaxy S20 FE Sofía + expansion slots for
Carlos, Maya, Mateo, or any additional Android device over Tailscale):
  1. Persisted Fleet Registry (~/station-node-control/data/block11_fleet.json) pre-seeded with
     this S20 FE primary node + real 150% Bio LinkTwin links for Carlos, Maya, and Mateo.
  2. Live Multi-Node Health Probe (/api/v1/health across every registered node over Tailscale/LAN).
  3. One-Command ADB + Termux Provisioning Script Generator (ops/provision-brave-phone-node.sh)
     with exact persona env vars, asset_id, 150% Bio link, and 4-step 2-minute onboarding checklist.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import re
import shlex
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

import node_platform
import pages_registry
import peer_http

DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
FLEET_FILE = DATA_DIR / "block11_fleet.json"

LOCAL_NODE_ID = os.environ.get("NODE_CONTROL_NODE_ID", "s20fe-sofia" if node_platform.IS_ANDROID else f"pc-{node_platform.DEVICE_TYPE}")
LOCAL_NODE_NAME = os.environ.get("NODE_CONTROL_NODE_NAME", node_platform.default_node_name())
LOCAL_DEVICE_TYPE = node_platform.DEVICE_TYPE
LOCAL_PAGE_NAME = os.environ.get("ROOTATION_PAGE_NAME", "Sofía Bienestar")
LOCAL_ASSET_ID = os.environ.get("ROOTATION_ASSET_ID", "1538603465993151")
LOCAL_BIO_LINK = os.environ.get("ROOTATION_BIO_LINK", "https://linktw.in/lpsneg")
LOCAL_TS_IP = os.environ.get("NODE_CONTROL_TS_IP") or node_platform.detect_tailscale_ip() or "100.93.247.46"
LOCAL_PORT = int(os.environ.get("NODE_CONTROL_PORT", "19840"))
FALLBACK_APP_VERSION = "3.1.0-ux-sync-perfection"


def _get_app_version() -> str:
    srv = sys.modules.get("server")
    ver = getattr(srv, "APP_VERSION", "") if srv is not None else ""
    return str(ver or FALLBACK_APP_VERSION)

DEVICE_LABELS = {
    "android": "Android Phone",
    "pc_windows": "Windows PC",
    "pc_mac": "Mac Node",
    "pc_linux": "Linux PC",
}

PERSONA_BLUEPRINTS: list[dict[str, str]] = [
    {
        "page_key": "lupita",
        "page_name": "Doña Lupita Sin Filtro",
        "asset_id": "1538148346050856",
        "audience": "Crazy Viral Lab · 67yo Abuelita (es-US)",
        "bio_link": "https://linktwin.co/zrpgtq",
        "dm_link": "https://linktwin.co/dfmzia",
        "default_node_name": "Windows PC #1 · Doña Lupita",
    },
    {
        "page_key": "carlos",
        "page_name": "Carlos Rutina Real",
        "asset_id": "1503088536215663",
        "audience": "US Hispanic Men 45+ (es-US)",
        "bio_link": "https://linktwin.co/slgfhg",
        "dm_link": "https://linktwin.co/pjciir",
        "default_node_name": "Windows PC #1 · Carlos",
    },
    {
        "page_key": "maya",
        "page_name": "Maya's Daily Stack",
        "audience": "US English Women 45+ (en-US)",
        "bio_link": "https://linktw.in/hcqhht",
        "dm_link": "https://linktwin.co/tirgfl",
        "default_node_name": "Phone #2 · Maya",
    },
    {
        "page_key": "mateo",
        "page_name": "Mateo Revisa Etiquetas",
        "audience": "US Hispanic Label Check (es-US)",
        "bio_link": "https://linktwin.co/almxzr",
        "dm_link": "https://linktwin.co/rsxbvj",
        "default_node_name": "Phone #3 · Mateo",
    },
]


def _read_json(path: Path, default: Any) -> Any:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        pass
    return default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _default_nodes() -> list[dict[str, Any]]:
    return [
        {
            "node_id": LOCAL_NODE_ID,
            "name": LOCAL_NODE_NAME,
            "device_type": LOCAL_DEVICE_TYPE,
            "page_key": "sofia",
            "page_name": LOCAL_PAGE_NAME,
            "asset_id": LOCAL_ASSET_ID,
            "bio_link": LOCAL_BIO_LINK,
            "tailscale_ip": LOCAL_TS_IP,
            "endpoint": f"http://127.0.0.1:{LOCAL_PORT}",
            "public_url": "https://jazolino-pocket.taile2f93c.ts.net/node-control/" if node_platform.IS_ANDROID else "",
            "ssh_host": "jazolino-s20fe" if node_platform.IS_ANDROID else "",
            "is_local": True,
            "status": "online",
            "version": _get_app_version(),
            "blocks_count": 13,
            "latency_ms": 0.0,
            "last_checked": 0.0,
        },
        {
            "node_id": "slot-pc-win1",
            "name": "Windows PC #1 · Doña Lupita (Slot)",
            "device_type": "pc_windows",
            "page_key": "lupita",
            "page_name": "Doña Lupita Sin Filtro",
            "asset_id": "1538148346050856",
            "bio_link": "https://linktwin.co/zrpgtq",
            "tailscale_ip": "",
            "endpoint": "",
            "public_url": "",
            "ssh_host": "",
            "is_local": False,
            "status": "slot_ready",
            "version": "Ready for Windows PC",
            "blocks_count": 0,
            "latency_ms": None,
            "last_checked": 0.0,
        },
        {
            "node_id": "slot-carlos",
            "name": "Phone #2 · Carlos (Slot)",
            "device_type": "android",
            "page_key": "carlos",
            "page_name": "Carlos Rutina Real",
            "asset_id": "1503088536215663",
            "bio_link": "https://linktwin.co/slgfhg",
            "tailscale_ip": "",
            "endpoint": "",
            "public_url": "",
            "ssh_host": "",
            "is_local": False,
            "status": "slot_ready",
            "version": "Ready to provision",
            "blocks_count": 0,
            "latency_ms": None,
            "last_checked": 0.0,
        },
    ]


def load_fleet(fleet_file: Path | None = None) -> list[dict[str, Any]]:
    p = fleet_file or FLEET_FILE
    items = _read_json(p, None)
    if not isinstance(items, list) or not items:
        items = _default_nodes()
        _write_json(p, items)
    return items


def save_fleet(nodes: list[dict[str, Any]], fleet_file: Path | None = None) -> None:
    _write_json(fleet_file or FLEET_FILE, nodes)


def register_fleet_node(
    *,
    name: str,
    page_name: str,
    page_key: str = "",
    asset_id: str = "",
    bio_link: str = "",
    endpoint: str = "",
    tailscale_ip: str = "",
    public_url: str = "",
    ssh_host: str = "",
    device_type: str = "android",
    fleet_file: Path | None = None,
) -> dict[str, Any]:
    """Register or update an Android Phone or Windows/Mac/Linux PC node in the Hybrid Fleet."""
    nm = (name or "").strip()
    pg = (page_name or "").strip()
    if not nm or not pg:
        return {"ok": False, "error": "Node name and Facebook page name are required"}

    dt = device_type if device_type in DEVICE_LABELS else "android"
    pk = re.sub(r"[^a-z0-9_-]+", "", (page_key or pg.split()[0]).lower())[:24] or "node"
    nid = re.sub(r"[^a-z0-9_-]+", "-", f"{pk}-{nm.lower()}").strip("-")[:36]
    if nid == LOCAL_NODE_ID:
        nid = f"{nid}-2"

    ep = (endpoint or "").strip().rstrip("/")
    ts_ip = (tailscale_ip or "").strip()
    if not ep and ts_ip:
        ep = f"http://{ts_ip}:19840"

    nodes = load_fleet(fleet_file)
    existing_idx = next(
        (i for i, n in enumerate(nodes) if not n.get("is_local") and (n.get("node_id") == nid or (n.get("status") == "slot_ready" and n.get("page_key") == pk))),
        None,
    )
    rec = {
        "node_id": nid,
        "name": nm[:60],
        "device_type": dt,
        "page_key": pk,
        "page_name": pg[:60],
        "asset_id": re.sub(r"[^0-9]", "", asset_id or "")[:32],
        "bio_link": (bio_link or "").strip()[:140],
        "tailscale_ip": ts_ip[:64],
        "endpoint": ep[:160],
        "public_url": (public_url or "").strip()[:180],
        "ssh_host": (ssh_host or "").strip()[:60],
        "is_local": False,
        "status": "registered" if ep else "slot_ready",
        "version": "Pending probe" if ep else f"Ready for {DEVICE_LABELS[dt]}",
        "blocks_count": 0,
        "latency_ms": None,
        "last_checked": 0.0,
    }
    if existing_idx is not None:
        nodes[existing_idx] = rec
    else:
        nodes.append(rec)
    save_fleet(nodes, fleet_file)
    return {"ok": True, "node": rec}


def remove_fleet_node(node_id: str, *, fleet_file: Path | None = None) -> dict[str, Any]:
    if not node_id or node_id == LOCAL_NODE_ID:
        return {"ok": False, "error": "Cannot remove the primary active phone node"}
    nodes = load_fleet(fleet_file)
    new_nodes = [n for n in nodes if n.get("node_id") != node_id]
    if len(new_nodes) == len(nodes):
        return {"ok": False, "error": f"Node '{node_id}' not found"}
    save_fleet(new_nodes, fleet_file)
    return {"ok": True, "removed": node_id}


def _fetch_remote_hosted_pages(ep: str, timeout: float = 5.0) -> list[dict[str, Any]]:
    """Fetch active hosted pages from a remote peer node using X-QA-Peer-Key."""
    try:
        import block15_account_qa
        peer_key = block15_account_qa.ensure_qa_peer_key()
        req = urllib.request.Request(
            f"{ep}/api/v1/profiles/peer-overview",
            headers={"X-QA-Peer-Key": peer_key, "Accept": "application/json"},
        )
        with peer_http.urlopen(req, timeout=timeout) as resp:
            pdata = json.loads(resp.read().decode("utf-8", errors="replace"))
        if not isinstance(pdata, dict) or not pdata.get("ok"):
            return []
        hosted: list[dict[str, Any]] = []
        for p in (pdata.get("profiles") or []):
            if not isinstance(p, dict) or not p.get("enabled", True):
                continue
            hosted.append({
                "page_key": str(p.get("page_key") or ""),
                "page_name": str(p.get("page_name") or ""),
                "asset_id": str(p.get("asset_id") or ""),
                "bio_link": str(p.get("bio_link") or ""),
                "mode": str(p.get("mode") or "exploit"),
            })
        return hosted
    except Exception:
        return []


def probe_node_health(node: dict[str, Any], timeout: float = 6.0) -> dict[str, Any]:
    ep = (node.get("endpoint") or "").strip().rstrip("/")
    if not ep:
        return {**node, "status": "slot_ready", "latency_ms": None, "last_checked": time.time()}
    url = ep if ep.endswith("/api/v1/health") else f"{ep}/api/v1/health"
    t0 = time.monotonic()
    try:
        with peer_http.urlopen(url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            ms = round((time.monotonic() - t0) * 1000, 1)
            if isinstance(data, dict) and data.get("ok"):
                hw_gates = data.get("hw_gates") if isinstance(data.get("hw_gates"), dict) else {}
                degraded_reasons = list(hw_gates.get("degraded_reasons") or [])
                health_status = str(data.get("status") or "").strip().lower()
                is_degraded = health_status == "degraded" or bool(degraded_reasons)
                res_node = {
                    **node,
                    "status": "degraded" if is_degraded else "online",
                    "device_type": str(data.get("device_type") or node.get("device_type") or "android"),
                    "version": str(data.get("version") or "online"),
                    "blocks_count": len(data.get("blocks") or []),
                    "hw_gates": hw_gates,
                    "degraded_reasons": degraded_reasons,
                    "latency_ms": ms,
                    "last_checked": time.time(),
                }
                if not node.get("is_local"):
                    remote_pages = _fetch_remote_hosted_pages(ep, timeout=timeout)
                    if remote_pages:
                        res_node["hosted_pages"] = remote_pages
                return res_node
    except Exception:
        pass
    return {
        **node,
        "status": "offline",
        "latency_ms": round((time.monotonic() - t0) * 1000, 1),
        "last_checked": time.time(),
    }


def probe_all_fleet_nodes(*, fleet_file: Path | None = None) -> dict[str, Any]:
    nodes = load_fleet(fleet_file)
    if nodes:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, max(1, len(nodes)))) as ex:
            updated = list(ex.map(probe_node_health, nodes))
    else:
        updated = []
    save_fleet(updated, fleet_file)
    online = sum(1 for n in updated if n.get("status") == "online")
    degraded = sum(1 for n in updated if n.get("status") == "degraded")
    slots = sum(1 for n in updated if n.get("status") == "slot_ready")
    offline = sum(1 for n in updated if n.get("status") == "offline")
    return {
        "ok": True,
        "online": online,
        "degraded": degraded,
        "offline": offline,
        "slots": slots,
        "nodes": updated,
    }


def build_provision_blueprint(
    *,
    page_key: str = "carlos",
    page_name: str = "Carlos Rutina Real",
    asset_id: str = "",
    bio_link: str = "https://linktwin.co/slgfhg",
    adb_serial: str = "<PHONE_ADB_IP:5555>",
    ssh_host: str = "<TERMUX_SSH_HOST>",
    device_type: str = "pc_windows",
) -> dict[str, Any]:
    """Generate the exact 1-line setup command for Windows PC (PowerShell), Mac/Linux PC, or Android Phone."""
    dt = device_type if device_type in DEVICE_LABELS else "pc_windows"
    pk = re.sub(r"[^a-z0-9_-]+", "", (page_key or "node2").lower()) or "node2"
    clean_aid = re.sub(r"[^0-9]", "", asset_id or "")
    clean_bio = (bio_link or "").strip()
    clean_name = (page_name or pk).strip().replace('"', "")

    if dt == "pc_windows":
        parts = [
            "powershell -ExecutionPolicy Bypass -File .\\ops\\provision-pc-node.ps1",
            f'-PageKey "{pk}"',
            f'-PageName "{clean_name}"',
        ]
        if clean_aid:
            parts.append(f'-AssetId "{clean_aid}"')
        if clean_bio:
            parts.append(f'-BioLink "{clean_bio}"')
        parts.append("-InstallStartupTask")
        cmd = " ".join(parts)
        steps = [
            "1. On your Windows 10/11 PC: install Brave Browser, Google Chrome, Python 3, and Tailscale, then copy/clone the Station v2 folder.",
            f"2. Run the 1-line PowerShell command — installs FFmpeg & Pillow, syncs locked Rootation jar & persona assets, configures '{clean_name}', sets auto-start on logon, and launches all 12 blocks + PC CDP Bridge (:19827).",
            f"3. In the launched Brave window sign into Facebook Business Suite ('{clean_name}'); in the launched Chrome window sign into Google Flow (flow.google.com).",
            "4. Paste your Windows PC's Tailscale IP (100.x.y.z) in Register Node -> tap Probe Fleet Health to manage your Windows PC + Android Phones together!",
        ]
        return {"ok": True, "device_type": dt, "command": cmd, "steps": steps, "page_key": pk, "page_name": clean_name}

    if dt in ("pc_mac", "pc_linux"):
        parts = [
            "./ops/provision-pc-node.sh",
            "--page-key", shlex.quote(pk),
            "--page-name", shlex.quote(clean_name),
        ]
        if clean_aid:
            parts += ["--asset-id", shlex.quote(clean_aid)]
        if clean_bio:
            parts += ["--bio-link", shlex.quote(clean_bio)]
        cmd = " ".join(parts)
        steps = [
            f"1. On your {DEVICE_LABELS[dt]}: ensure Brave, Chrome, FFmpeg, Python 3, and Tailscale are installed.",
            f"2. Run the 1-line command inside Station v2 — sets up PC CDP Bridge (:19827), locked Rootation assets, and starts all 12 blocks for '{clean_name}'.",
            f"3. Sign into Facebook Business Suite ('{clean_name}') in Brave and Google Flow in Chrome.",
            "4. Register this PC's Tailscale IP below & tap Probe Fleet Health!",
        ]
        return {"ok": True, "device_type": dt, "command": cmd, "steps": steps, "page_key": pk, "page_name": clean_name}

    # Android Phone provisioning
    parts = [
        "./ops/provision-brave-phone-node.sh",
        "--serial", shlex.quote(adb_serial.strip() or "<PHONE_ADB_IP:5555>"),
        "--ssh-host", shlex.quote(ssh_host.strip() or f"rootation-{pk}"),
        "--page-key", shlex.quote(pk),
        "--page-name", shlex.quote(clean_name),
    ]
    if clean_aid:
        parts += ["--asset-id", shlex.quote(clean_aid)]
    if clean_bio:
        parts += ["--bio-link", shlex.quote(clean_bio)]
    cmd = " ".join(parts)
    steps = [
        "1. Connect new Android phone via USB (or Wi-Fi ADB) & enable Termux SSH + Tailscale.",
        f"2. Run the 1-line command on your Mac — installs Phone Station v0.5.6 APK, disables Doze/Phantom Process Killer, deploys all 12 Node Control blocks, locked Rootation assets & Termux:Boot for '{clean_name}'.",
        f"3. On the new phone: open Android Brave -> enable 'Desktop site' -> sign into Facebook Page '{clean_name}' -> enable Phone Station Accessibility.",
        "4. Register the new phone's Tailscale IP below & tap Probe Fleet Health!",
    ]
    return {"ok": True, "device_type": "android", "command": cmd, "steps": steps, "page_key": pk, "page_name": clean_name}


def build_block11_humanized(nodes: list[dict[str, Any]]) -> dict[str, Any]:
    online = [n for n in nodes if n.get("status") == "online"]
    offline = [n for n in nodes if n.get("status") == "offline"]
    slots = [n for n in nodes if n.get("status") == "slot_ready"]
    pc_cnt = sum(1 for n in online if str(n.get("device_type") or "").startswith("pc_"))
    ph_cnt = len(online) - pc_cnt

    c_fleet = {
        "chip": f"{len(online)} online",
        "level": "ok" if online and not offline else "warn",
        "headline": f"{ph_cnt} Android phone(s) + {pc_cnt} PC node(s) online · {len(slots)} expansion slot(s) armed.",
        "detail": ", ".join(f"{n['name']} ({n['page_name']})" for n in online) or "Primary node online.",
    }
    c_iso = {
        "chip": "Hybrid Phone + PC",
        "level": "ok",
        "headline": "Runs identically on Android Phones AND Windows / Mac / Linux PCs over Tailscale.",
        "detail": "PC nodes run Brave (:9222) + Chrome (:9223) in parallel with 50ms direct CDP file uploads.",
    }
    c_prov = {
        "chip": "1-Command Setup",
        "level": "ok",
        "headline": "Windows PowerShell (provision-pc-node.ps1) & Android ADB cloners ready.",
        "detail": "Auto-syncs locked Rootation jar, Persona sheets, 4K B-roll, and all 12 blocks in ~2 minutes.",
    }
    c_scale = {
        "chip": "13 / 13 Complete",
        "level": "ok",
        "headline": "All 13 Station Node Control blocks work natively on Phones & PCs!",
        "detail": "Add a Windows PC Node or extra Android Phone anytime and monitor them from one screen.",
    }

    all_hosted: list[dict[str, Any]] = []
    seen_hp: set[tuple[str, str]] = set()
    for n in online:
        nid = str(n.get("node_id") or "")
        for p in (n.get("hosted_pages") or []):
            pk = str(p.get("page_key") or "").lower()
            if (nid, pk) not in seen_hp:
                seen_hp.add((nid, pk))
                all_hosted.append(p)

    def _short_label(p: dict[str, Any]) -> str:
        if p.get("page_key") == "lupita":
            return "Doña Lupita"
        return str(p.get("page_name") or p.get("page_key") or "").split()[0]

    hosted_str = f" · Hosting {len(all_hosted)} active pages ({', '.join(_short_label(p) for p in all_hosted)})" if all_hosted else ""
    max_blocks = max((int(n.get("blocks_count") or 16) for n in online), default=16)

    if offline:
        level, badge = "warn", f"{len(offline)} node offline"
        verdict = f"{len(online)} node(s) online, {len(offline)} node unreachable over Tailscale."
        explain = "Check power/Tailscale on offline nodes or tap Probe Fleet Health."
    else:
        level, badge = "ok", f"Hybrid Fleet · {len(online)} Live"
        verdict = f"Hybrid Fleet ready — {len(online)} live node{'s' if len(online) != 1 else ''} running all {max_blocks} blocks{hosted_str} + {len(slots)} Phone/PC slot(s) armed."
        explain = "Generate a 1-line Windows PC PowerShell command or Android ADB command and control every device from one cockpit."

    return {
        "level": level,
        "badge": badge,
        "verdict": verdict,
        "explain": explain,
        "cards": {"fleet": c_fleet, "isolation": c_iso, "provisioner": c_prov, "scale": c_scale},
        "footer": f"Online {len(online)} (Phones:{ph_cnt} · PCs:{pc_cnt}) · Offline {len(offline)} · Slots {len(slots)} · OS v{_get_app_version()}",
    }


def collect_block11_status(*, fleet_file: Path | None = None) -> dict[str, Any]:
    nodes = load_fleet(fleet_file)
    try:
        active_pages = pages_registry.get_active_pages()
    except Exception:
        active_pages = []
    hosted_summary = [
        {
            "page_key": p.get("page_key", ""),
            "page_name": p.get("page_name", ""),
            "asset_id": p.get("asset_id", ""),
            "bio_link": p.get("bio_link", ""),
            "mode": p.get("mode", "exploit"),
        }
        for p in active_pages
    ]
    for n in nodes:
        if n.get("is_local"):
            n["status"] = "online"
            n["device_type"] = LOCAL_DEVICE_TYPE
            n["version"] = _get_app_version()
            n["blocks_count"] = 16
            if hosted_summary:
                n["hosted_pages"] = hosted_summary
        elif not n.get("device_type"):
            n["device_type"] = "android"
    return {
        "ok": True,
        "block": 11,
        "timestamp": time.time(),
        "local_platform": node_platform.platform_info(),
        "nodes": nodes,
        "blueprints": PERSONA_BLUEPRINTS,
        "default_provision": build_provision_blueprint(
            page_key="lupita",
            page_name="Doña Lupita Sin Filtro",
            asset_id="1538148346050856",
            bio_link="https://linktwin.co/zrpgtq",
            device_type="pc_windows",
        ),
        "humanized": build_block11_humanized(nodes),
    }
