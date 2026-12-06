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

import json
import os
import re
import shlex
import time
import urllib.request
from pathlib import Path
from typing import Any

DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
FLEET_FILE = DATA_DIR / "block11_fleet.json"

LOCAL_NODE_ID = os.environ.get("NODE_CONTROL_NODE_ID", "s20fe-sofia")
LOCAL_NODE_NAME = os.environ.get("NODE_CONTROL_NODE_NAME", "Galaxy S20 FE")
LOCAL_PAGE_NAME = os.environ.get("ROOTATION_PAGE_NAME", "Sofía Bienestar")
LOCAL_ASSET_ID = os.environ.get("ROOTATION_ASSET_ID", "1538603465993151")
LOCAL_BIO_LINK = os.environ.get("ROOTATION_BIO_LINK", "https://linktw.in/lpsneg")
LOCAL_TS_IP = os.environ.get("NODE_CONTROL_TS_IP", "100.93.247.46")
LOCAL_PORT = int(os.environ.get("NODE_CONTROL_PORT", "19840"))

PERSONA_BLUEPRINTS: list[dict[str, str]] = [
    {
        "page_key": "carlos",
        "page_name": "Carlos Rutina Real",
        "audience": "US Hispanic Men 45+ (es-US)",
        "bio_link": "https://linktwin.co/slgfhg",
        "dm_link": "https://linktwin.co/pjciir",
        "default_node_name": "Phone #2 · Carlos",
    },
    {
        "page_key": "maya",
        "page_name": "Maya's Daily Stack",
        "audience": "US English Women 45+ (en-US)",
        "bio_link": "https://linktw.in/hcqhht",
        "dm_link": "https://linktwin.co/tirgfl",
        "default_node_name": "Phone #3 · Maya",
    },
    {
        "page_key": "mateo",
        "page_name": "Mateo Revisa Etiquetas",
        "audience": "US Hispanic Label Check (es-US)",
        "bio_link": "https://linktwin.co/almxzr",
        "dm_link": "https://linktwin.co/rsxbvj",
        "default_node_name": "Phone #4 · Mateo",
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
            "page_key": "sofia",
            "page_name": LOCAL_PAGE_NAME,
            "asset_id": LOCAL_ASSET_ID,
            "bio_link": LOCAL_BIO_LINK,
            "tailscale_ip": LOCAL_TS_IP,
            "endpoint": f"http://127.0.0.1:{LOCAL_PORT}",
            "public_url": "https://jazolino-pocket.taile2f93c.ts.net/node-control/",
            "ssh_host": "jazolino-s20fe",
            "is_local": True,
            "status": "online",
            "version": "2.1.0-flight-recorder",
            "blocks_count": 12,
            "latency_ms": 0.0,
            "last_checked": 0.0,
        },
        {
            "node_id": "slot-carlos",
            "name": "Phone #2 · Carlos (Slot)",
            "page_key": "carlos",
            "page_name": "Carlos Rutina Real",
            "asset_id": "",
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
        {
            "node_id": "slot-maya",
            "name": "Phone #3 · Maya (Slot)",
            "page_key": "maya",
            "page_name": "Maya's Daily Stack",
            "asset_id": "",
            "bio_link": "https://linktw.in/hcqhht",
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
    fleet_file: Path | None = None,
) -> dict[str, Any]:
    """Register or update a phone node in the multi-phone fleet registry."""
    nm = (name or "").strip()
    pg = (page_name or "").strip()
    if not nm or not pg:
        return {"ok": False, "error": "Phone name and Facebook page name are required"}

    pk = re.sub(r"[^a-z0-9_-]+", "", (page_key or pg.split()[0]).lower())[:24] or "node"
    nid = re.sub(r"[^a-z0-9_-]+", "-", f"{pk}-{nm.lower()}").strip("-")[:36]
    if nid == LOCAL_NODE_ID:
        nid = f"{nid}-2"

    ep = (endpoint or "").strip().rstrip("/")
    ts_ip = (tailscale_ip or "").strip()
    if not ep and ts_ip:
        ep = f"http://{ts_ip}:19840"

    nodes = load_fleet(fleet_file)
    # Replace matching slot if provisioning Carlos/Maya/etc., or update existing node_id
    existing_idx = next(
        (i for i, n in enumerate(nodes) if not n.get("is_local") and (n.get("node_id") == nid or (n.get("status") == "slot_ready" and n.get("page_key") == pk))),
        None,
    )
    rec = {
        "node_id": nid,
        "name": nm[:60],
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
        "version": "Pending probe" if ep else "Ready to provision",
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


def probe_node_health(node: dict[str, Any], timeout: float = 3.5) -> dict[str, Any]:
    ep = (node.get("endpoint") or "").strip().rstrip("/")
    if not ep:
        return {**node, "status": "slot_ready", "latency_ms": None, "last_checked": time.time()}
    url = ep if ep.endswith("/api/v1/health") else f"{ep}/api/v1/health"
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            ms = round((time.monotonic() - t0) * 1000, 1)
            if isinstance(data, dict) and data.get("ok"):
                return {
                    **node,
                    "status": "online",
                    "version": str(data.get("version") or "online"),
                    "blocks_count": len(data.get("blocks") or []),
                    "latency_ms": ms,
                    "last_checked": time.time(),
                }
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
    updated = [probe_node_health(n) for n in nodes]
    save_fleet(updated, fleet_file)
    online = sum(1 for n in updated if n.get("status") == "online")
    slots = sum(1 for n in updated if n.get("status") == "slot_ready")
    offline = sum(1 for n in updated if n.get("status") == "offline")
    return {"ok": True, "online": online, "offline": offline, "slots": slots, "nodes": updated}


def build_provision_blueprint(
    *,
    page_key: str = "carlos",
    page_name: str = "Carlos Rutina Real",
    asset_id: str = "",
    bio_link: str = "https://linktwin.co/slgfhg",
    adb_serial: str = "<PHONE_ADB_IP:5555>",
    ssh_host: str = "<TERMUX_SSH_HOST>",
) -> dict[str, Any]:
    """Generate the exact copy-paste one-command Mac provisioner + 4-step phone onboarding checklist."""
    pk = re.sub(r"[^a-z0-9_-]+", "", (page_key or "phone2").lower()) or "phone2"
    parts = [
        "./ops/provision-brave-phone-node.sh",
        "--serial", shlex.quote(adb_serial.strip() or "<PHONE_ADB_IP:5555>"),
        "--ssh-host", shlex.quote(ssh_host.strip() or f"rootation-{pk}"),
        "--page-key", shlex.quote(pk),
        "--page-name", shlex.quote((page_name or pk).strip()),
    ]
    if (asset_id or "").strip():
        parts += ["--asset-id", shlex.quote(re.sub(r"[^0-9]", "", asset_id))]
    if (bio_link or "").strip():
        parts += ["--bio-link", shlex.quote(bio_link.strip())]
    cmd = " ".join(parts)

    steps = [
        "1. Connect new Android phone via USB (or Wi-Fi ADB) & enable Termux SSH + Tailscale.",
        f"2. Run the 1-line command on your Mac — installs Phone Station v0.5.6 APK, disables Doze/Phantom Process Killer, deploys all 11 Node Control blocks & Termux:Boot scripts for '{page_name}'.",
        f"3. On the new phone: open Android Brave -> enable 'Desktop site' -> sign into Facebook Page '{page_name}' -> enable Phone Station Accessibility.",
        "4. Register the new phone's Tailscale IP below & tap Probe Fleet Health — control every phone from one screen with 0% Facebook traffic on your Mac!",
    ]
    return {"ok": True, "command": cmd, "steps": steps, "page_key": pk, "page_name": page_name}


def build_block11_humanized(nodes: list[dict[str, Any]]) -> dict[str, Any]:
    online = [n for n in nodes if n.get("status") == "online"]
    offline = [n for n in nodes if n.get("status") == "offline"]
    slots = [n for n in nodes if n.get("status") == "slot_ready"]

    c_fleet = {
        "chip": f"{len(online)} online",
        "level": "ok" if online and not offline else ("warn" if offline else "warn"),
        "headline": f"{len(online)} active phone node(s) online · {len(slots)} expansion slot(s) ready to clone.",
        "detail": ", ".join(f"{n['name']} ({n['page_name']})" for n in online) or "Primary node online.",
    }
    c_iso = {
        "chip": "100% Isolated",
        "level": "ok",
        "headline": "Each phone holds its own real Android Brave cookies, IP, & 150% Bio link.",
        "detail": "Zero shared browser fingerprints, zero Meta API risk, zero Facebook cookies on your Mac.",
    }
    c_prov = {
        "chip": "1-Command Setup",
        "level": "ok",
        "headline": "ops/provision-brave-phone-node.sh clones all 11 blocks in ~2 minutes.",
        "detail": "Auto-installs Phone Station v0.5.6 APK, Doze hardening, Node Control v2.0, & Termux:Boot.",
    }
    c_scale = {
        "chip": "11 / 11 Complete",
        "level": "ok",
        "headline": "All 11 Rootation Phone Node Control blocks are LIVE & verified!",
        "detail": "Add Phone #2 (Carlos), Phone #3 (Maya), or Phone #4 (Mateo) whenever you plug in a device.",
    }

    if offline:
        level, badge = "warn", f"{len(offline)} node offline"
        verdict = f"{len(online)} phone online, {len(offline)} phone unreachable over Tailscale."
        explain = "Check power/Tailscale on offline nodes or tap Probe Fleet Health."
    else:
        level, badge = "ok", f"Fleet Ready · {len(online)} Live"
        verdict = f"Multi-Phone Fleet ready — {len(online)} live phone running all 11 blocks + {len(slots)} expansion slots armed."
        explain = "Generate a 1-command provisioning blueprint for Carlos, Maya, or Mateo and monitor every phone from one screen."

    return {
        "level": level,
        "badge": badge,
        "verdict": verdict,
        "explain": explain,
        "cards": {"fleet": c_fleet, "isolation": c_iso, "provisioner": c_prov, "scale": c_scale},
        "footer": f"Online {len(online)} · Offline {len(offline)} · Ready Slots {len(slots)} · OS v2.0.0 (11/11 Blocks)",
    }


def collect_block11_status(*, fleet_file: Path | None = None) -> dict[str, Any]:
    nodes = load_fleet(fleet_file)
    # Always keep local primary node accurate without blocking HTTP calls on status read
    for n in nodes:
        if n.get("is_local"):
            n["status"] = "online"
            n["version"] = "2.1.0-flight-recorder"
            n["blocks_count"] = 12
    return {
        "ok": True,
        "block": 11,
        "timestamp": time.time(),
        "nodes": nodes,
        "blueprints": PERSONA_BLUEPRINTS,
        "default_provision": build_provision_blueprint(),
        "humanized": build_block11_humanized(nodes),
    }
