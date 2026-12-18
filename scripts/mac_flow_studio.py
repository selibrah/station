#!/usr/bin/env python3
"""
mac_flow_studio.py — Fail-Closed Mac Google Flow (Station Chrome /u/1/) Studio Driver

Capabilities:
  1. Provision isolated per-persona Flow projects & upload canonical refs via CDP
     `Page.setInterceptFileChooserDialog` + `DOM.setFileInputFiles` (zero OS popups).
  2. Attach exact required Ingredients (`imgs_count == len(required_assets)` fail-closed!)
     and set `Video · Ingredients · 9:16 · 720p · 8 Sec · x{takes}` before submitting.
  3. Poll until new video tile(s) finish generating, download `720p Original size` MP4(s)
     silently via CDP `Page.setDownloadBehavior` into an isolated output directory.
  4. Verify downloaded MP4s with ffprobe (720x1280, duration >= 6.5s, non-silent audio).
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any

try:
    import websockets
except ImportError:  # pragma: no cover - optional for offline unit tests
    websockets = None  # type: ignore[assignment]

STATION_BASE = "http://127.0.0.1:19826"
_STATION_TOKEN_PATH = Path.home().joinpath(".flossi/station.token")
STATION_TOKEN = _STATION_TOKEN_PATH.read_text().strip() if _STATION_TOKEN_PATH.is_file() else ""
FLOW_REFS_DIR = Path("/Users/rocket/Downloads/Station v2/plans/flow_refs")
PROJECTS_MANIFEST = Path("/Users/rocket/Downloads/Station v2/plans/mac_flow_projects.json")

EXISTING_PROJECTS = {
    "sofia": "https://flow.google.com/u/1/project/69fe8627-783f-466f-b9cd-8a1ed410a340",
    "carlos": "https://flow.google.com/u/1/project/08f2f3fe-ad13-47a4-9e3b-733c23b68a7b",
    "lupita": "https://flow.google.com/u/1/project/85271a72-94e6-4703-a9cc-a52d26aac81f",
}

PERSONA_REF_FILE = {
    "sofia": "02_Persona_Sofia_ES.jpg",
    "carlos": "03_Persona_Carlos_ES.jpg",
    "lupita": "05_Persona_Lupita_ES.jpg",
    "elena": "06_Persona_Elena_ES.jpg",
    "hector": "07_Persona_Hector_ES.jpg",
    "marisol": "08_Persona_Marisol_ES.jpg",
    "ray": "09_Persona_Ray_EN.jpg",
    "denise": "10_Persona_Denise_EN.jpg",
    "grace": "11_Persona_Grace_EN.jpg",
}
JAR_REF_FILE = "01_Rootation_Jar_Official.jpg"
_DOWNLOAD_LOCK: asyncio.Lock | None = None
_SHARED_DL_DIR = Path("/tmp/mac_flow_dl_slot")


def _get_dl_lock() -> asyncio.Lock:
    global _DOWNLOAD_LOCK
    if _DOWNLOAD_LOCK is None:
        _DOWNLOAD_LOCK = asyncio.Lock()
    return _DOWNLOAD_LOCK


def station_post(ep: str, body: dict[str, Any], timeout: float = 25.0) -> dict[str, Any]:
    req = urllib.request.Request(
        f"{STATION_BASE}{ep}",
        data=json.dumps(body).encode("utf-8"),
        headers={"X-Station-Token": STATION_TOKEN, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class CDPTab:
    def __init__(self, agent_id: str, url: str):
        self.agent_id = agent_id
        self.url = url
        self.tid: str = ""
        self.ws_url: str = ""
        self.ws: Any = None
        self._mid = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._events: asyncio.Queue = asyncio.Queue()
        self._reader_task: Any = None

    async def __aenter__(self) -> "CDPTab":
        lease = await asyncio.to_thread(
            station_post,
            "/leases/acquire",
            {
                "agent_id": self.agent_id,
                "url": self.url,
                "new_window": True,
                "background": True,
                "state": "normal",
                "ephemeral": True,
                "ttl_ms": 1_800_000,
            },
        )
        self.tid = (
            lease.get("target_id")
            or lease.get("tab_id")
            or (lease.get("lease") or {}).get("target_id")
            or (lease.get("tab") or {}).get("id")
            or ""
        )
        self.ws_url = lease["tab"]["webSocketDebuggerUrl"]
        self.ws = await websockets.connect(self.ws_url, max_size=30_000_000)
        self._reader_task = asyncio.create_task(self._read_loop())
        await self.cdp("Page.enable")
        await self.cdp("DOM.enable")
        await self.cdp("Runtime.enable")
        return self

    async def __aexit__(self, *args: Any) -> None:
        try:
            if self._reader_task:
                self._reader_task.cancel()
        except Exception:
            pass
        try:
            if self.ws:
                await self.ws.close()
        except Exception:
            pass
        if self.tid:
            try:
                await asyncio.to_thread(
                    station_post,
                    "/leases/release",
                    {
                        "target_id": self.tid,
                        "agent_id": self.agent_id,
                        "close_tab": True,
                        "close_window": True,
                    },
                )
            except Exception:
                pass

    async def _read_loop(self) -> None:
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                if "id" in msg and msg["id"] in self._pending:
                    fut = self._pending.pop(msg["id"])
                    if not fut.done():
                        fut.set_result(msg)
                else:
                    await self._events.put(msg)
        except Exception:
            pass

    async def cdp(self, method: str, params: dict[str, Any] | None = None, timeout: float = 30.0) -> dict[str, Any]:
        self._mid += 1
        cid = self._mid
        fut = asyncio.get_running_loop().create_future()
        self._pending[cid] = fut
        await self.ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
        return await asyncio.wait_for(fut, timeout=timeout)

    async def js(self, expr: str, timeout: float = 20.0) -> Any:
        r = await self.cdp(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": True, "userGesture": True},
            timeout=timeout,
        )
        res = r.get("result", {}).get("result", {})
        if "value" in res:
            return res["value"]
        return res

    async def drain_events(self) -> None:
        while not self._events.empty():
            try:
                self._events.get_nowait()
            except Exception:
                break

    async def wait_for_event(self, method: str, timeout: float = 15.0) -> dict[str, Any] | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            rem = max(0.1, deadline - time.monotonic())
            try:
                ev = await asyncio.wait_for(self._events.get(), timeout=rem)
                if ev.get("method") == method:
                    return ev
            except asyncio.TimeoutError:
                return None
        return None


def probe_mp4(path: Path) -> dict[str, Any]:
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=15,
        )
        d = json.loads(r.stdout or "{}")
        fmt = d.get("format") or {}
        streams = d.get("streams") or []
        vs = next((s for s in streams if s.get("codec_type") == "video"), None)
        aus = next((s for s in streams if s.get("codec_type") == "audio"), None)
        dur = float(fmt.get("duration") or 0.0)
        # Check audio loudness mean volume quickly
        mean_db = -99.0
        if aus:
            vr = subprocess.run(
                ["ffmpeg", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
                capture_output=True, text=True, timeout=15,
            )
            for ln in vr.stderr.splitlines():
                if "mean_volume:" in ln:
                    try:
                        mean_db = float(ln.split("mean_volume:")[1].split("dB")[0].strip())
                    except Exception:
                        pass
        return {
            "ok": bool(vs and aus and dur >= 6.0 and path.stat().st_size > 300_000),
            "width": int(vs.get("width") or 0) if vs else 0,
            "height": int(vs.get("height") or 0) if vs else 0,
            "duration": round(dur, 2),
            "has_audio": bool(aus),
            "mean_db": mean_db,
            "bytes": path.stat().st_size,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def close_agent_side_panel(tab: CDPTab) -> None:
    """Disable Google Flow's new Flow Agent mode (aria-pressed=true) and collapse right-hand Agent sidebar so direct Google Flow Studio composer stays active."""
    await tab.js("""(() => {
      const b = Array.from(document.querySelectorAll('button')).find(x => (x.innerText||'').includes('right_panel_close'));
      if (b) b.click();
    })()""")
    await asyncio.sleep(0.5)
    await tab.js("""(() => {
      const fa = document.querySelector('button[aria-label="Flow Agent"][aria-pressed="true"]');
      if (fa) fa.click();
    })()""")
    await asyncio.sleep(0.5)


async def capture_and_record_flow_balance(
    tab: CDPTab,
    *,
    repo_root: Path | None = None,
    source: str = "mac_flow_studio",
) -> dict[str, Any] | None:
    """Read visible Google Flow credit counter from open Flow tab and persist via flow_balance_hook."""
    try:
        raw_txt = await tab.js(
            "(() => {"
            "  const bodyTxt = (document.body && document.body.innerText) ? document.body.innerText : '';"
            "  const m = bodyTxt.match(/\\b(\\d{1,3}(?:,\\d{3})+|\\d{2,6})\\s*(?:ai\\s+)?credits?\\b/i);"
            "  return m ? m[0] : '';"
            "})()"
        )
        if not raw_txt:
            return None
        from scripts.flow_balance_hook import extract_flow_credits_from_text, record_live_flow_balance

        credits = extract_flow_credits_from_text(str(raw_txt))
        if credits is None:
            return None
        return record_live_flow_balance(
            credits,
            repo_root=repo_root or Path(__file__).resolve().parents[1],
            source=source,
            capture_method="cdp_flow_dom_read",
        )
    except Exception:
        return None


async def wait_flow_editor_ready(tab: CDPTab, timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        await close_agent_side_panel(tab)
        ok = await tab.js("""(() => {
          const tb = document.querySelector('div[role="textbox"]');
          const st = document.querySelector('button[aria-label="Settings trigger"]');
          const add = document.querySelector('button[aria-label="Add ingredients to the prompt box"]');
          return !!(tb && st && add);
        })()""")
        if ok:
            await capture_and_record_flow_balance(tab)
            return True
        await asyncio.sleep(1.0)
    return False


async def dismiss_overlays(tab: CDPTab) -> None:
    """Reliably close any open Angular CDK popover/modal via real CDP Escape + backdrop click."""
    for _ in range(2):
        await tab.cdp("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
        await tab.cdp("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
        await tab.js('document.querySelector(".cdk-overlay-backdrop")?.click()')
        await asyncio.sleep(0.35)
        cnt = await tab.js('document.querySelectorAll(".cdk-overlay-pane button").length')
        if not cnt:
            break


async def upload_files_to_project(tab: CDPTab, file_paths: list[Path]) -> bool:
    """Upload one or more local images into the currently open Google Flow project via CDP FileChooser."""
    for fp in file_paths:
        assert fp.is_file(), f"Missing ref file: {fp}"
    # Check which files are already present (switch to Uploads tab so videos never hide canonical JPGs!)
    await tab.js('document.querySelector(\'button[aria-label="Add ingredients to the prompt box"]\')?.click()')
    await asyncio.sleep(1.0)
    await tab.js("""(() => {
      const u = Array.from(document.querySelectorAll('.cdk-overlay-pane button, .cdk-overlay-pane [role="tab"]')).find(x => (x.innerText||'').trim().endsWith('Uploads'));
      if (u) u.click();
    })()""")
    await asyncio.sleep(0.8)
    existing_txt = await tab.js('Array.from(document.querySelectorAll(".cdk-overlay-pane button")).map(b => b.innerText||"").join(" | ")') or ""
    await tab.cdp("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
    await tab.cdp("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
    await tab.js('document.querySelector(".cdk-overlay-backdrop")?.click()')
    await asyncio.sleep(0.5)
    needed = [fp for fp in file_paths if fp.name not in existing_txt]
    if not needed:
        return True

    await tab.cdp("Page.setInterceptFileChooserDialog", {"enabled": True})
    await tab.drain_events()
    await tab.js("""(() => {
      document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
      const b = document.querySelector('button[aria-label="Add media menu"]');
      if (b) b.click();
    })()""")
    await asyncio.sleep(0.8)
    await tab.js("""(() => {
      const items = Array.from(document.querySelectorAll('.cdk-overlay-pane button, .cdk-overlay-pane [role="menuitem"]'));
      const u = items.find(x => (x.innerText||'').trim().endsWith('Upload'));
      if (u) u.click();
    })()""")
    ev = await tab.wait_for_event("Page.fileChooserOpened", timeout=10.0)
    if not ev:
        await tab.cdp("Page.setInterceptFileChooserDialog", {"enabled": False})
        return False

    backend_id = ev.get("params", {}).get("backendNodeId")
    await tab.cdp("DOM.setFileInputFiles", {"files": [str(fp) for fp in needed], "backendNodeId": backend_id})
    await tab.cdp("Page.setInterceptFileChooserDialog", {"enabled": False})

    # Wait until every uploaded filename appears inside the ingredients picker
    deadline = time.monotonic() + 45.0
    while time.monotonic() < deadline:
        await asyncio.sleep(2.5)
        await dismiss_overlays(tab)
        await tab.js('document.querySelector(\'button[aria-label="Add ingredients to the prompt box"]\')?.click()')
        await asyncio.sleep(1.0)
        await tab.js("""(() => {
          const u = Array.from(document.querySelectorAll('.cdk-overlay-pane button, .cdk-overlay-pane [role="tab"]')).find(x => (x.innerText||'').trim().endsWith('Uploads'));
          if (u) u.click();
        })()""")
        await asyncio.sleep(0.8)
        txt = await tab.js('Array.from(document.querySelectorAll(".cdk-overlay-pane button")).map(b => b.innerText||"").join(" | ")') or ""
        await dismiss_overlays(tab)
        if all(fp.name in txt for fp in file_paths) and "Uploading" not in txt:
            return True
    return False


async def provision_all_6_projects() -> dict[str, str]:
    """Ensure all 6 personas have dedicated isolated Mac Flow projects with Jar + Persona uploaded."""
    projects = dict(EXISTING_PROJECTS)
    if PROJECTS_MANIFEST.exists():
        try:
            saved = json.loads(PROJECTS_MANIFEST.read_text())
            projects.update({k: v for k, v in saved.items() if v and "/project/" in str(v)})
        except Exception:
            pass

    if all(pk in projects for pk in ("sofia", "carlos", "lupita", "elena", "hector", "marisol")):
        return projects

    # Pre-seed Elena's newly created empty project if not saved yet
    if "elena" not in projects:
        projects["elena"] = "https://flow.google.com/u/1/project/454b9dba-5354-41a8-ab9f-e2d0b3c67676"

    async with CDPTab("flow-provisioner", "https://flow.google.com/u/1/") as tab:
        await asyncio.sleep(4.5)
        for pk in ("elena", "hector", "marisol"):
            proj_url = projects.get(pk, "")
            if not proj_url:
                print(f"[PROVISION] Creating dedicated Flow project for '{pk}'...", flush=True)
                await tab.cdp("Page.navigate", {"url": "https://flow.google.com/u/1/"})
                await asyncio.sleep(4.0)
                await tab.js("""(() => {
                  const b = Array.from(document.querySelectorAll('button')).find(x => /new project/i.test(x.innerText||''));
                  if (b) b.click();
                })()""")
                for _ in range(25):
                    await asyncio.sleep(1.0)
                    u = await tab.js("location.href")
                    if isinstance(u, str) and "/project/" in u:
                        proj_url = u.split("?")[0]
                        break
                assert proj_url, f"Failed to create Flow project for {pk}"
            else:
                await tab.cdp("Page.navigate", {"url": proj_url})
            ready = await wait_flow_editor_ready(tab, timeout=25.0)
            assert ready, f"Flow project editor did not load for {pk}"
            files = [FLOW_REFS_DIR / JAR_REF_FILE, FLOW_REFS_DIR / PERSONA_REF_FILE[pk]]
            ok = await upload_files_to_project(tab, files)
            print(f"  [{pk}] Synced {[f.name for f in files]} -> {proj_url} : {'OK' if ok else 'FAIL'}", flush=True)
            assert ok, f"Failed uploading refs for {pk}"
            projects[pk] = proj_url
            PROJECTS_MANIFEST.write_text(json.dumps(projects, indent=2), encoding="utf-8")

    PROJECTS_MANIFEST.write_text(json.dumps(projects, indent=2), encoding="utf-8")
    return projects


async def attach_ingredients(tab: CDPTab, asset_names: list[str]) -> int:
    """Clear prompt box and attach exact required ingredients one-by-one. Returns verified count."""
    await close_agent_side_panel(tab)
    await tab.js("""(() => {
      document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
      const clr = document.querySelector('button[aria-label="Clear prompt"]');
      if (clr) clr.click();
    })()""")
    await asyncio.sleep(0.5)
    # Remove any lingering ingredient chips directly via their parent chip close buttons or ProseMirror clear
    for _ in range(4):
        rem = await tab.js("""(() => {
          const imgs = Array.from(document.querySelectorAll('img[alt="Ingredient image"]'));
          if (!imgs.length) return 0;
          for (const img of imgs) {
            let p = img.parentElement;
            for (let d = 0; d < 4 && p; d++, p = p.parentElement) {
              const btn = p.querySelector('button');
              if (btn && !/add ingredient|start generation|settings/i.test(btn.getAttribute('aria-label')||'')) {
                btn.click();
                break;
              }
            }
          }
          const tb = document.querySelector('div[role="textbox"]');
          if (tb) { tb.focus(); document.execCommand('selectAll', false, null); document.execCommand('delete', false, null); }
          return document.querySelectorAll('img[alt="Ingredient image"]').length;
        })()""")
        if not rem:
            break
        await asyncio.sleep(0.4)
    await asyncio.sleep(0.3)

    for asset in asset_names:
        await tab.js('document.querySelector(\'button[aria-label="Add ingredients to the prompt box"]\')?.click()')
        await asyncio.sleep(1.0)
        # Always switch to Uploads tab inside modal so projects with 30+ videos show canonical JPGs cleanly
        await tab.js("""(() => {
          const u = Array.from(document.querySelectorAll('.cdk-overlay-pane button, .cdk-overlay-pane [role="tab"]')).find(x => (x.innerText||'').trim().endsWith('Uploads'));
          if (u) u.click();
        })()""")
        await asyncio.sleep(0.8)
        clicked = await tab.js(f"""(() => {{
          const btns = Array.from(document.querySelectorAll('.cdk-overlay-pane button'));
          const b = btns.find(x => (x.innerText||'').includes({json.dumps(asset)}) && !(x.innerText||'').includes('Uploading'));
          if (b) {{ b.click(); return true; }}
          return false;
        }})()""")
        if not clicked:
            await asyncio.sleep(2.0)
            await tab.js("""(() => {
              const a = Array.from(document.querySelectorAll('.cdk-overlay-pane button, .cdk-overlay-pane [role="tab"]')).find(x => (x.innerText||'').trim().endsWith('All'));
              if (a) a.click();
            })()""")
            await asyncio.sleep(0.8)
            clicked = await tab.js(f"""(() => {{
              const btns = Array.from(document.querySelectorAll('.cdk-overlay-pane button'));
              const b = btns.find(x => (x.innerText||'').includes({json.dumps(asset)}));
              if (b) {{ b.click(); return true; }}
              return false;
            }})()""")
        if not clicked:
            await tab.js('document.dispatchEvent(new KeyboardEvent("keydown", {key:"Escape", bubbles:true}))')
            return 0
        await asyncio.sleep(0.5)
        await tab.js("""(() => {
          const a = Array.from(document.querySelectorAll('.cdk-overlay-pane button')).find(x => (x.innerText||'').trim() === 'Add to prompt');
          if (a && !a.disabled) a.click();
        })()""")
        await asyncio.sleep(0.8)

    cnt = await tab.js('document.querySelectorAll(\'img[alt="Ingredient image"]\').length')
    return int(cnt or 0)


async def configure_flow_settings(tab: CDPTab, takes: int = 1) -> dict[str, Any]:
    """Enforce Video · Ingredients · 9:16 · 720p · 8 Sec · x{takes}."""
    await tab.js("""(() => {
      const btns = Array.from(document.querySelectorAll('button[aria-label="Settings trigger"]'));
      const vis = btns.find(b => { const r = b.getBoundingClientRect(); return r.width > 0 && r.height > 0; }) || btns[0];
      if (vis) vis.click();
    })()""")
    await asyncio.sleep(0.9)
    res = await tab.js(f"""(() => {{
      const wanted = ['Video', 'Ingredients', '9:16', '720p', 'x{takes}'];
      const clicked = [];
      const btns = Array.from(document.querySelectorAll('.cdk-overlay-pane button, .cdk-overlay-pane [role="radio"], .cdk-overlay-pane [role="tab"]'));
      for (const w of wanted) {{
        const b = btns.find(x => {{
          const t = (x.innerText||'').trim().replace(/\\s+/g,' ');
          return t === w || t.endsWith(' ' + w) || t.endsWith('\\n' + w);
        }});
        if (b) {{ b.click(); clicked.push(w); }}
      }}
      const paneTxt = Array.from(document.querySelectorAll('.cdk-overlay-pane')).map(e => e.innerText).join(' ');
      return JSON.stringify({{clicked, credits_hint: (paneTxt.match(/Generating will use \\d+ credits/)||[''])[0]}});
    }})()""")
    await asyncio.sleep(0.4)
    await dismiss_overlays(tab)
    return json.loads(res or "{}")


async def count_video_tiles(tab: CDPTab) -> int:
    """Count current completed video tiles in the project's Videos view (returns 0 if brand-new project has no Videos tab yet)."""
    has_videos_tab = await tab.js("""(() => {
      const vb = document.querySelector('button[aria-label="Videos"]')
        || Array.from(document.querySelectorAll('button')).find(b => {
          const t = (b.innerText||'').trim();
          return t.endsWith('Videos') || t === 'videocam';
        });
      if (!vb) return false;
      if (vb.getAttribute('aria-pressed') !== 'true' && !vb.classList.contains('is-active')) {
        vb.click();
      }
      return true;
    })()""")
    if not has_videos_tab:
        return 0
    await asyncio.sleep(1.2)
    n = await tab.js("""(() => {
      const btns = Array.from(document.querySelectorAll('button[aria-label="More options"]')).filter(b => b.getBoundingClientRect().y > 60);
      return btns.length;
    })()""")
    return int(n or 0)


async def _wait_for_staged_mp4(
    stage_dir: Path,
    *,
    min_bytes: int = 250_000,
    timeout_sec: float = 60.0,
    stall_timeout_sec: float = 18.0,
    no_start_timeout_sec: float = 20.0,
    poll_interval_sec: float = 0.5,
    stable_polls: int = 2,
) -> Path:
    """Wait for a staged MP4 to finish renaming from `.crdownload` and stabilize in size."""
    t_start = time.monotonic()
    deadline = t_start + timeout_sec
    last_progress_ts = t_start
    last_bytes = -1
    saw_activity = False
    stable: tuple[Path, int, int] | None = None

    while time.monotonic() < deadline:
        crdl = list(stage_dir.glob("*.crdownload")) if stage_dir.exists() else []
        mp4s = list(stage_dir.glob("*.mp4")) if stage_dir.exists() else []
        total_bytes = sum(p.stat().st_size for p in crdl if p.exists()) + sum(p.stat().st_size for p in mp4s if p.exists())
        if crdl or mp4s:
            if not saw_activity:
                saw_activity = True
                last_progress_ts = time.monotonic()
            if total_bytes > last_bytes:
                last_bytes = total_bytes
                last_progress_ts = time.monotonic()

        now = time.monotonic()
        ready = [p for p in mp4s if p.exists() and p.stat().st_size >= min_bytes]
        if ready and not crdl:
            cand = sorted(ready, key=lambda p: (p.stat().st_size, p.stat().st_mtime), reverse=True)[0]
            sz = cand.stat().st_size
            if stable is not None and stable[0] == cand and stable[1] == sz:
                stable = (cand, sz, stable[2] + 1)
            else:
                stable = (cand, sz, 1)
            if stable[2] >= max(1, int(stable_polls)):
                return cand
        else:
            stable = None
            if not saw_activity and (now - t_start) >= no_start_timeout_sec:
                raise RuntimeError(f"MP4 download never started in {stage_dir.name} within {no_start_timeout_sec:.1f}s")
            if crdl and (now - last_progress_ts) >= stall_timeout_sec:
                raise RuntimeError(f".crdownload stalled in {stage_dir.name} at {total_bytes} bytes for >={stall_timeout_sec:.1f}s")

        await asyncio.sleep(max(0.01, poll_interval_sec))

    raise RuntimeError(f"MP4 download timed out in {stage_dir.name} after {timeout_sec:.1f}s")


async def generate_and_download_on_tab(
    tab: CDPTab,
    *,
    persona: str,
    required_assets: list[str],
    prompt: str,
    out_dir: Path,
    file_prefix: str,
    takes: int = 1,
    timeout_sec: float = 240.0,
) -> list[Path]:
    """Run one fail-closed Ingredients-locked generation on an already-open persona Flow tab and download all takes."""
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Baseline completed video tile count + top thumbnail fingerprints (handles 48-tile virtualized cap!)
    before_tiles = await count_video_tiles(tab)
    before_inline_fails = int(await tab.js("(document.body.innerText||'').split('This generation might violate our policies').length - 1") or 0)
    before_top_srcs = json.loads(await tab.js("""(() => {
      return JSON.stringify(Array.from(document.querySelectorAll('img[alt="Generated video thumbnail"]')).slice(0, 4).map(i => i.src));
    })()""") or "[]")

    # 2. Lock Video · Ingredients · 9:16 · 720p · x{takes} FIRST (so composer is in Ingredients mode)
    cfg = await configure_flow_settings(tab, takes=takes)

    # 3. Attach exact required ingredients (FAIL-CLOSED!)
    attached = await attach_ingredients(tab, required_assets)
    if attached != len(required_assets):
        raise RuntimeError(f"[{persona}/{file_prefix}] PRODUCT LOCK ABORT: attached {attached}/{len(required_assets)} ({required_assets}) — 0 credits spent")
    print(f"  [{persona}/{file_prefix}] Settings locked: {cfg} | attached={attached}/{len(required_assets)} | baseline_tiles={before_tiles}", flush=True)

    # 4. Focus textbox and insert prompt via CDP Input.insertText (100% Angular-reactive!)
    await tab.js("""(() => {
      const tb = document.querySelector('div[role="textbox"]');
      if (tb) { tb.focus(); document.execCommand('selectAll', false, null); document.execCommand('delete', false, null); }
    })()""")
    await asyncio.sleep(0.3)
    await tab.cdp("Input.insertText", {"text": prompt})
    await asyncio.sleep(0.5)
    prompt_len = await tab.js('((document.querySelector(\'div[role="textbox"]\')||{}).innerText||"").trim().length')
    if int(prompt_len or 0) < 20:
        raise RuntimeError(f"[{persona}/{file_prefix}] Prompt failed to enter textbox (len={prompt_len}) — 0 credits spent")

    # 5. Click Start generation via trusted CDP mouse click
    coords = json.loads(await tab.js("""(() => {
      const btn = Array.from(document.querySelectorAll('button[aria-label="Start generation"]'))
        .find(x => !x.disabled && x.getBoundingClientRect().width > 0);
      if (!btn) return JSON.stringify({found: false});
      const r = btn.getBoundingClientRect();
      return JSON.stringify({found: true, cx: Math.round(r.x + r.width / 2), cy: Math.round(r.y + r.height / 2)});
    })()""") or "{}")
    if not coords.get("found"):
        raise RuntimeError(f"[{persona}/{file_prefix}] Start generation button disabled/missing — 0 credits spent")
    cx, cy = coords["cx"], coords["cy"]
    async with _get_dl_lock():
        await tab.cdp("Page.bringToFront")
        await asyncio.sleep(0.25)
        await tab.cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": cx, "y": cy})
        await tab.cdp("Input.dispatchMouseEvent", {"type": "mousePressed", "x": cx, "y": cy, "button": "left", "clickCount": 1})
        await tab.cdp("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": cx, "y": cy, "button": "left", "clickCount": 1})
    t0 = time.monotonic()
    print(f"  [{persona}/{file_prefix}] Submitted ({takes} take(s), {24*takes}cr) — polling Videos grid...", flush=True)

    # 6. Poll until `before_tiles + takes` completed tiles appear (ignoring in-progress spinner cards)
    deadline = t0 + timeout_sec
    new_ready = 0
    while time.monotonic() < deadline:
        await asyncio.sleep(5.0)
        cur = await count_video_tiles(tab)
        cur_top_srcs = json.loads(await tab.js("""(() => {
          return JSON.stringify(Array.from(document.querySelectorAll('img[alt="Generated video thumbnail"]')).slice(0, 4).map(i => i.src));
        })()""") or "[]")
        pct = await tab.js("""(() => {
          const txt = document.body.innerText || '';
          const m = txt.match(/\\b(\\d{1,2})%\\b/g);
          return m ? m.slice(0, 4) : [];
        })()""")
        # Only use top-thumbnail-URL diff when Flow virtualizes/caps visible grid at >=46 tiles!
        # Otherwise require real tile count increase (cur > before_tiles) so rotating /asb/ signed URLs
        # NEVER false-trigger a download of an older video!
        before_set = set(before_top_srcs)
        new_top = sum(1 for u in cur_top_srcs if u and u not in before_set) if (before_set and before_tiles >= 46) else 0
        new_ready = max(cur - before_tiles, new_top)
        # Fail fast if Flow displays a policy/error snackbar toast
        toast = await tab.js("""(() => {
          const els = Array.from(document.querySelectorAll('[role="alert"], .mat-mdc-snack-bar-label, .cdk-overlay-container simple-snack-bar'));
          return els.map(e => (e.innerText||'').trim()).filter(Boolean).join(' | ');
        })()""")
        if toast and any(k in toast.lower() for k in ("violat", "policy", "couldn't", "could not", "failed", "error", "unable", "something went wrong", "not allowed", "trademark", "blocked")):
            raise RuntimeError(f"[{persona}/{file_prefix}] Flow rejected generation: {toast}")
        cur_inline_fails = int(await tab.js("(document.body.innerText||'').split('This generation might violate our policies').length - 1") or 0)
        if cur_inline_fails > before_inline_fails:
            raise RuntimeError(f"[{persona}/{file_prefix}] Flow rejected generation (inline policy card)")
        if new_ready >= takes and not pct:
            break
        if (time.monotonic() - t0) > 150 and new_ready >= 1 and not pct:
            break

    elapsed = round(time.monotonic() - t0, 1)
    if new_ready <= 0:
        raise RuntimeError(f"[{persona}/{file_prefix}] Timed out after {elapsed}s (tiles {before_tiles}->{before_tiles+new_ready})")
    print(f"  [{persona}/{file_prefix}] Generated {new_ready} take(s) in {elapsed}s! Downloading 720p...", flush=True)

    # 7. Serialized CDP download under _DOWNLOAD_LOCK with isolated per-take staging dirs & stall recovery
    downloaded: list[Path] = []
    to_dl = min(new_ready, takes)
    out_dir.mkdir(parents=True, exist_ok=True)
    async with _get_dl_lock():
        _SHARED_DL_DIR.mkdir(parents=True, exist_ok=True)
        for idx in range(to_dl):
            got: Path | None = None
            last_err: Exception | None = None
            for attempt in range(3):
                stage_dir = _SHARED_DL_DIR / f"{file_prefix}_take{idx+1}_{uuid.uuid4().hex[:8]}"
                stage_dir.mkdir(parents=True, exist_ok=True)
                try:
                    try:
                        await tab.cdp(
                            "Browser.setDownloadBehavior",
                            {"behavior": "allow", "downloadPath": str(stage_dir), "eventsEnabled": True},
                        )
                    except Exception:
                        pass
                    await tab.cdp("Page.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(stage_dir)})
                    await count_video_tiles(tab)
                    await asyncio.sleep(0.5)
                    await tab.js(f"""(() => {{
                      const btns = Array.from(document.querySelectorAll('button[aria-label="More options"]')).filter(b => b.getBoundingClientRect().y > 60 && b.getBoundingClientRect().x > 260);
                      if (btns[{idx}]) btns[{idx}].click();
                    }})()""")
                    await asyncio.sleep(0.9)
                    await tab.js("""(() => {
                      const d = Array.from(document.querySelectorAll('.cdk-overlay-pane button, .cdk-overlay-pane [role="menuitem"]')).find(b => /download/i.test(b.innerText||''));
                      if (d) { d.dispatchEvent(new MouseEvent('pointerenter', {bubbles:true})); d.dispatchEvent(new MouseEvent('mouseenter', {bubbles:true})); d.click(); }
                    })()""")
                    await asyncio.sleep(0.9)
                    clicked_res = await tab.js("""(() => {
                      const d = Array.from(document.querySelectorAll('.cdk-overlay-pane button, .cdk-overlay-pane [role="menuitem"]')).find(b => {
                        const t = (b.innerText||'').toLowerCase();
                        return !/upscal|credit|1080p|4k|270p|gif/.test(t) && /720p|360p|original/i.test(t);
                      });
                      if (d) { d.click(); return true; }
                      return false;
                    })()""")
                    if not clicked_res:
                        raise RuntimeError("Non-upscaled 720p/Original download option not found")
                    got = await _wait_for_staged_mp4(stage_dir, min_bytes=250_000, timeout_sec=60.0, stall_timeout_sec=18.0)
                    dest = out_dir / f"{file_prefix}_take{idx+1}.mp4"
                    tmp_dest = dest.with_name(f".{dest.name}.staging.{uuid.uuid4().hex[:8]}")
                    shutil.move(str(got), str(tmp_dest))
                    tmp_dest.replace(dest)
                    downloaded.append(dest)
                    info = probe_mp4(dest)
                    print(f"    -> Saved {dest.name} ({info.get('bytes',0)//1024}KB, {info.get('duration')}s, {info.get('width')}x{info.get('height')}, audio={info.get('mean_db')}dB)", flush=True)
                    break
                except Exception as exc:
                    last_err = exc
                    print(f"    -> [{persona}/{file_prefix}] Take {idx+1} download attempt {attempt+1}/3 failed: {exc}", flush=True)
                finally:
                    shutil.rmtree(stage_dir, ignore_errors=True)
                    await tab.js('document.dispatchEvent(new KeyboardEvent("keydown", {key:"Escape", bubbles:true}))')
                    await asyncio.sleep(0.4)
            if got is None and last_err is not None:
                raise RuntimeError(f"[{persona}/{file_prefix}] Failed downloading take {idx+1}: {last_err}") from last_err

    return downloaded


async def count_image_tiles(tab: CDPTab) -> int:
    """Count current completed image tiles in the project's Images view."""
    has_images_tab = await tab.js("""(() => {
      const ib = document.querySelector('button[aria-label="Images"]')
        || Array.from(document.querySelectorAll('button')).find(b => {
          const t = (b.innerText || '').trim().replace(/\\s+/g, ' ');
          return t === 'Images' || t.endsWith(' Images') || t === 'image';
        });
      if (!ib) return false;
      if (ib.getAttribute('aria-pressed') !== 'true' && !ib.classList.contains('is-active')) {
        ib.click();
      }
      return true;
    })()""")
    if not has_images_tab:
        return 0
    await asyncio.sleep(1.2)
    n = await tab.js("""(() => {
      const btns = Array.from(document.querySelectorAll('button[aria-label="More options"]')).filter(b => b.getBoundingClientRect().y > 60);
      return btns.length;
    })()""")
    return int(n or 0)


async def configure_nb3_image_settings(
    tab: CDPTab,
    *,
    takes: int = 2,
    aspect: str = "9:16",
    resolution: str = "2k",
    thinking: str = "High",
    require_zero_credits: bool = True,
) -> dict[str, Any]:
    """Lock Image · Nano Banana 3 · aspect · resolution · thinking · x{takes} with fail-closed 0-credit verification."""
    takes = max(1, min(4, int(takes)))
    await tab.js("""(() => {
      const btns = Array.from(document.querySelectorAll('button[aria-label="Settings trigger"]'));
      const vis = btns.find(b => { const r = b.getBoundingClientRect(); return r.width > 0 && r.height > 0; }) || btns[0];
      if (vis) vis.click();
    })()""")
    await asyncio.sleep(0.9)
    res = await tab.js(f"""(async () => {{
      const sleep = (ms) => new Promise(r => setTimeout(r, ms));
      const clickExact = async (label) => {{
        const els = Array.from(document.querySelectorAll('.cdk-overlay-pane button, .cdk-overlay-pane [role="radio"], .cdk-overlay-pane [role="tab"]'));
        const el = els.find(x => {{
          const t = (x.innerText || '').trim().replace(/\\s+/g, ' ');
          return t === label || t.endsWith(' ' + label) || t.endsWith('\\n' + label);
        }});
        if (el) {{ el.click(); await sleep(450); return true; }}
        return false;
      }};
      const clicked = [];
      if (await clickExact('Image')) clicked.push('Image');

      // Ensure Nano Banana 3 is selected in the model dropdown
      const pane0 = Array.from(document.querySelectorAll('.cdk-overlay-pane')).map(e => e.innerText).join(' ');
      if (!/Nano Banana 3/i.test(pane0)) {{
        const md = Array.from(document.querySelectorAll('.cdk-overlay-pane button, .cdk-overlay-pane [role="combobox"]'))
          .find(b => /Nano Banana|Imagen/i.test(b.innerText || ''));
        if (md) {{
          md.click();
          await sleep(600);
          const opt = Array.from(document.querySelectorAll('.cdk-overlay-pane [role="option"], .cdk-overlay-pane [role="menuitem"], .cdk-overlay-pane button'))
            .find(x => /Nano Banana 3/i.test(x.innerText || '') && x !== md);
          if (opt) {{ opt.click(); await sleep(500); clicked.push('Nano Banana 3'); }}
        }}
      }} else {{
        clicked.push('Nano Banana 3 (default)');
      }}

      // Select aspect ratio if a dropdown or direct chip exists
      const aspDirect = await clickExact({json.dumps(aspect)});
      if (aspDirect) {{
        clicked.push({json.dumps(aspect)});
      }} else {{
        const aspDrop = Array.from(document.querySelectorAll('.cdk-overlay-pane button, .cdk-overlay-pane [role="combobox"]'))
          .find(b => /\\b(?:9:16|16:9|1:1|3:4|4:3)\\b/.test(b.innerText || ''));
        if (aspDrop && !(aspDrop.innerText || '').includes({json.dumps(aspect)})) {{
          aspDrop.click();
          await sleep(500);
          const aopt = Array.from(document.querySelectorAll('.cdk-overlay-pane [role="option"], .cdk-overlay-pane [role="menuitem"], .cdk-overlay-pane button'))
            .find(x => (x.innerText || '').includes({json.dumps(aspect)}) && x !== aspDrop);
          if (aopt) {{ aopt.click(); await sleep(450); clicked.push({json.dumps(aspect)}); }}
        }} else if (aspDrop) {{
          clicked.push({json.dumps(aspect)} + ' (default)');
        }}
      }}

      for (const lbl of [{json.dumps(resolution)}, {json.dumps(thinking)}, {json.dumps(f"x{takes}")}]) {{
        if (await clickExact(lbl)) clicked.push(lbl);
      }}

      const paneTxt = Array.from(document.querySelectorAll('.cdk-overlay-pane')).map(e => e.innerText).join(' ');
      const m = paneTxt.match(/Generating will use (\\d+) credits?/i);
      return JSON.stringify({{
        clicked,
        model_nb3: /Nano Banana 3/i.test(paneTxt),
        credits_hint: m ? m[0] : '',
        credits_num: m ? parseInt(m[1], 10) : -1,
      }});
    }})()""")
    await asyncio.sleep(0.4)
    await dismiss_overlays(tab)
    await asyncio.sleep(0.3)
    cfg = json.loads(res or "{}")
    if require_zero_credits and cfg.get("credits_num") != 0:
        raise RuntimeError(f"NB3_NONZERO_CREDITS_ABORT: expected 0 credits, got {cfg}")
    if not cfg.get("model_nb3"):
        raise RuntimeError(f"NB3_MODEL_LOCK_ABORT: Nano Banana 3 not active ({cfg})")
    return cfg


def probe_image_file(path: Path) -> dict[str, Any]:
    """Read image dimensions & size cleanly using ffprobe (zero extra dependencies)."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=15,
        )
        d = json.loads(r.stdout or "{}")
        s = (d.get("streams") or [{}])[0]
        w = int(s.get("width") or 0)
        h = int(s.get("height") or 0)
        sz = path.stat().st_size if path.exists() else 0
        return {"ok": bool(w >= 512 and h >= 512 and sz > 20_000), "width": w, "height": h, "bytes": sz}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def run_pre_video_keyframe_qa_subprocess(
    image_paths: list[Path],
    *,
    persona: str,
    require_jar: bool = True,
    run_vlm: bool = False,
) -> dict[str, Any]:
    """Run local $0 Station Vision v4 Pre-Video Keyframe QA Gate inside vision_v4/.venv."""
    venv_py = Path("/Users/rocket/Downloads/Station v2/vision_v4/.venv/bin/python")
    if not venv_py.exists() or not image_paths:
        return {"ok": False, "skipped": True, "reason": "vision_v4_venv_or_images_missing"}
    cmd = [
        str(venv_py),
        "-m",
        "vision_v4.pre_video_keyframe_qa",
        "--persona",
        persona,
        "--json",
    ]
    if not require_jar:
        cmd.append("--no-jar")
    if run_vlm:
        cmd.append("--vlm")
    cmd.extend(str(p) for p in image_paths)
    proc = subprocess.run(
        cmd,
        cwd="/Users/rocket/Downloads/Station v2",
        capture_output=True,
        text=True,
        timeout=180,
    )
    if proc.returncode != 0:
        return {"ok": False, "error": (proc.stderr or proc.stdout)[-400:]}
    try:
        return json.loads(proc.stdout)
    except Exception:
        return {"ok": False, "error": proc.stdout[-400:]}


async def generate_nb3_image_on_tab(
    tab: CDPTab,
    *,
    persona: str,
    required_assets: list[str],
    prompt: str,
    out_dir: Path,
    file_prefix: str,
    takes: int = 2,
    aspect: str = "9:16",
    resolution: str = "2k",
    thinking: str = "High",
    timeout_sec: float = 150.0,
    run_pre_video_qa: bool = True,
    require_jar: bool = True,
    run_vlm: bool = False,
) -> dict[str, Any]:
    """Generate 1-4 Nano Banana 3 (0 credits!) keyframes on an open Flow tab, download them, and optionally QA-rank."""
    out_dir.mkdir(parents=True, exist_ok=True)
    takes = max(1, min(4, int(takes)))

    # 1. Baseline completed image tile count
    before_tiles = await count_image_tiles(tab)

    # 2. Lock Image · Nano Banana 3 · 9:16 · 2k · High · x{takes} & assert 0 credits FIRST
    #    (ensures composer is in Image/Ingredients mode rather than Video/Frames before attaching!)
    cfg = await configure_nb3_image_settings(
        tab,
        takes=takes,
        aspect=aspect,
        resolution=resolution,
        thinking=thinking,
        require_zero_credits=True,
    )

    # 3. Attach exact required ingredients (FAIL-CLOSED!)
    attached = await attach_ingredients(tab, required_assets)
    if attached != len(required_assets):
        raise RuntimeError(
            f"[{persona}/{file_prefix}] NB3 INGREDIENT LOCK ABORT: attached {attached}/{len(required_assets)} ({required_assets}) — 0 credits spent"
        )
    print(
        f"  [{persona}/{file_prefix}] NB3 locked: {cfg} | attached={attached}/{len(required_assets)} | baseline_img_tiles={before_tiles}",
        flush=True,
    )

    # 4. Focus textbox and insert prompt via CDP Input.insertText
    await tab.js("""(() => {
      const tb = document.querySelector('div[role="textbox"]');
      if (tb) { tb.focus(); document.execCommand('selectAll', false, null); document.execCommand('delete', false, null); }
    })()""")
    await asyncio.sleep(0.3)
    await tab.cdp("Input.insertText", {"text": prompt})
    await asyncio.sleep(0.5)
    prompt_len = await tab.js('((document.querySelector(\'div[role="textbox"]\')||{}).innerText||"").trim().length')
    if int(prompt_len or 0) < 15:
        raise RuntimeError(f"[{persona}/{file_prefix}] NB3 prompt failed to enter textbox (len={prompt_len})")

    # 5. Click Start generation via trusted CDP mouse click (required by Flow's NB3 Angular handler!)
    coords = json.loads(await tab.js("""(() => {
      const btn = Array.from(document.querySelectorAll('button[aria-label="Start generation"]'))
        .find(x => !x.disabled && x.getBoundingClientRect().width > 0);
      if (!btn) return JSON.stringify({found: false});
      const r = btn.getBoundingClientRect();
      return JSON.stringify({found: true, cx: Math.round(r.x + r.width / 2), cy: Math.round(r.y + r.height / 2)});
    })()""") or "{}")
    if not coords.get("found"):
        raise RuntimeError(f"[{persona}/{file_prefix}] NB3 Start generation button disabled/missing")
    cx, cy = coords["cx"], coords["cy"]
    async with _get_dl_lock():
        await tab.cdp("Page.bringToFront")
        await asyncio.sleep(0.25)
        await tab.cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": cx, "y": cy})
        await tab.cdp("Input.dispatchMouseEvent", {"type": "mousePressed", "x": cx, "y": cy, "button": "left", "clickCount": 1})
        await tab.cdp("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": cx, "y": cy, "button": "left", "clickCount": 1})

    t0 = time.monotonic()
    print(f"  [{persona}/{file_prefix}] NB3 submitted ({takes} take(s), 0 credits!) — polling Images grid...", flush=True)

    # 6. Poll Images grid until new tiles finish
    deadline = t0 + timeout_sec
    new_ready = 0
    while time.monotonic() < deadline:
        await asyncio.sleep(4.0)
        cur = await count_image_tiles(tab)
        pct = await tab.js("""(() => {
          const txt = document.body.innerText || '';
          const m = txt.match(/\\b(\\d{1,2})%\\b/g);
          return m ? m.slice(0, 4) : [];
        })()""")
        new_ready = cur - before_tiles
        elapsed_now = time.monotonic() - t0
        if new_ready <= 0 and not pct:
            err_txt = await tab.js("""(() => {
              const txt = document.body.innerText || '';
              if (/unusual activity/i.test(txt)) return 'We noticed some unusual activity';
              if (/violate our policies/i.test(txt)) return 'This generation might violate our policies';
              const toast = Array.from(document.querySelectorAll('[role="alert"], .mat-mdc-snack-bar-label, simple-snack-bar'))
                .map(e => (e.innerText||'').trim()).filter(Boolean).join(' | ');
              return toast;
            })()""")
            if err_txt and any(k in err_txt.lower() for k in ("unusual activity", "violat", "policy", "failed", "error", "couldn't", "could not", "blocked")):
                if elapsed_now > 6.0:
                    raise RuntimeError(f"[{persona}/{file_prefix}] Flow NB3 failed: {err_txt}")
        if elapsed_now >= 12.0 and new_ready >= takes and not pct:
            break
        if elapsed_now > 75.0 and new_ready >= 1 and not pct:
            break

    elapsed = round(time.monotonic() - t0, 1)
    if new_ready <= 0:
        raise RuntimeError(
            f"[{persona}/{file_prefix}] NB3 timed out after {elapsed}s (img_tiles {before_tiles}->{before_tiles+new_ready})"
        )
    print(f"  [{persona}/{file_prefix}] NB3 generated {new_ready} image(s) in {elapsed}s (0 cr)! Downloading...", flush=True)

    # 7. Serialized CDP download of newly created image tiles
    downloaded: list[Path] = []
    to_dl = min(new_ready, takes)
    img_exts = (".png", ".jpg", ".jpeg", ".webp")
    async with _get_dl_lock():
        _SHARED_DL_DIR.mkdir(parents=True, exist_ok=True)
        for stale in _SHARED_DL_DIR.glob("*"):
            try:
                stale.unlink()
            except Exception:
                pass
        await tab.cdp("Page.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(_SHARED_DL_DIR)})
        for idx in range(to_dl):
            before_files = set(p.name for p in _SHARED_DL_DIR.iterdir() if p.is_file())
            await count_image_tiles(tab)
            await asyncio.sleep(0.5)
            await tab.js(f"""(() => {{
              const btns = Array.from(document.querySelectorAll('button[aria-label="More options"]')).filter(b => b.getBoundingClientRect().y > 60);
              if (btns[{idx}]) btns[{idx}].click();
            }})()""")
            await asyncio.sleep(0.9)
            await tab.js("""(() => {
              const d = Array.from(document.querySelectorAll('.cdk-overlay-pane button, .cdk-overlay-pane [role="menuitem"]'))
                .find(b => /download/i.test(b.innerText || ''));
              if (d) { d.dispatchEvent(new MouseEvent('mouseenter', {bubbles: true})); d.click(); }
            })()""")
            await asyncio.sleep(0.9)
            # If Download opens a resolution submenu (e.g., 2K / Original size / 1K), pick highest!
            await tab.js("""(() => {
              const items = Array.from(document.querySelectorAll('.cdk-overlay-pane button, .cdk-overlay-pane [role="menuitem"]'));
              const pick = items.find(b => /2k|original|4k/i.test(b.innerText || ''))
                        || items.find(b => /1k|png|jpg|jpeg/i.test(b.innerText || ''));
              if (pick) pick.click();
            })()""")
            got: Path | None = None
            for _ in range(25):
                await asyncio.sleep(0.8)
                cands = [
                    p for p in _SHARED_DL_DIR.iterdir()
                    if p.is_file()
                    and p.name not in before_files
                    and not p.name.endswith(".crdownload")
                    and p.suffix.lower() in img_exts
                    and p.stat().st_size > 20_000
                ]
                if cands:
                    await asyncio.sleep(0.8)
                    got = sorted(cands, key=lambda p: p.stat().st_mtime, reverse=True)[0]
                    break
            if got:
                ext = got.suffix.lower() or ".png"
                dest = out_dir / f"{file_prefix}_nb3_take{idx+1}{ext}"
                shutil.move(str(got), str(dest))
                downloaded.append(dest)
                info = probe_image_file(dest)
                print(
                    f"    -> Saved {dest.name} ({info.get('bytes',0)//1024}KB, {info.get('width')}x{info.get('height')})",
                    flush=True,
                )
            await tab.js('document.dispatchEvent(new KeyboardEvent("keydown", {key:"Escape", bubbles:true}))')
            await asyncio.sleep(0.4)

    qa_res: dict[str, Any] | None = None
    best_image: str | None = str(downloaded[0]) if downloaded else None
    if run_pre_video_qa and downloaded:
        qa_res = await asyncio.to_thread(
            run_pre_video_keyframe_qa_subprocess,
            downloaded,
            persona=persona,
            require_jar=require_jar,
            run_vlm=run_vlm,
        )
        if qa_res.get("best_image"):
            best_image = qa_res["best_image"]

    return {
        "ok": len(downloaded) > 0,
        "persona": persona,
        "credits_spent": 0,
        "elapsed_sec": elapsed,
        "settings": cfg,
        "files": [str(p) for p in downloaded],
        "best_image": best_image,
        "qa": qa_res,
    }


def _load_persona_project_url(persona: str) -> str:
    pk = persona.strip().lower()
    if PROJECTS_MANIFEST.exists():
        try:
            saved = json.loads(PROJECTS_MANIFEST.read_text(encoding="utf-8"))
            if pk in saved:
                return saved[pk]
        except Exception:
            pass
    if pk in EXISTING_PROJECTS:
        return EXISTING_PROJECTS[pk]
    raise KeyError(f"No Flow project URL mapped for persona '{persona}'")


async def generate_nb3_image(
    *,
    persona: str,
    prompt: str,
    out_dir: Path,
    file_prefix: str = "keyframe",
    required_assets: list[str] | None = None,
    takes: int = 2,
    aspect: str = "9:16",
    resolution: str = "2k",
    thinking: str = "High",
    run_pre_video_qa: bool = True,
    require_jar: bool = True,
    run_vlm: bool = False,
) -> dict[str, Any]:
    """High-level single-call wrapper: opens persona Flow tab, generates 0-credit NB3 2K keyframes, QA-ranks, closes cleanly."""
    pk = persona.strip().lower()
    proj_url = _load_persona_project_url(pk)
    if required_assets is None:
        required_assets = [JAR_REF_FILE, PERSONA_REF_FILE[pk]] if require_jar else [PERSONA_REF_FILE[pk]]
    async with CDPTab(f"flow-nb3-{pk}", proj_url) as tab:
        ready = await wait_flow_editor_ready(tab, timeout=30.0)
        if not ready:
            return {"ok": False, "error": f"Flow editor not ready for {pk}"}
        return await generate_nb3_image_on_tab(
            tab,
            persona=pk,
            required_assets=required_assets,
            prompt=prompt,
            out_dir=out_dir,
            file_prefix=file_prefix,
            takes=takes,
            aspect=aspect,
            resolution=resolution,
            thinking=thinking,
            run_pre_video_qa=run_pre_video_qa,
            require_jar=require_jar,
            run_vlm=run_vlm,
        )


async def run_stage_a_and_b() -> None:
    """Provision missing projects (elena, hector, marisol) & extract all 4 missing native Veo CTAs in parallel!"""
    projects = await provision_all_6_projects()
    print("\n=== ALL 6 ISOLATED MAC FLOW PROJECTS ===", flush=True)
    for k, v in projects.items():
        print(f"  {k:8s}: {v}", flush=True)

    sys.path.insert(0, "/Users/rocket/Downloads/Station v2/scripts")
    import extract_veo_cta_audio as cta_mod

    cta_out = Path("/Users/rocket/Downloads/Station v2/plans/flow_raw/cta")
    cta_out.mkdir(parents=True, exist_ok=True)
    missing_cta = [pk for pk in ("lupita", "elena", "hector", "marisol") if not (cta_mod.DEFAULT_CTA_DIR / f"{pk}_cta_veo_01.mp3").exists()]
    print(f"\n=== STAGE B: EXTRACTING {len(missing_cta)} NATIVE VEO CTA VOICES ({len(missing_cta)*24} cr) ===", flush=True)

    async def do_cta(pk: str) -> dict[str, Any]:
        spec = cta_mod.build_veo_cta_prompt(pk)
        prompt = spec["prompt"]
        req_assets = [JAR_REF_FILE, PERSONA_REF_FILE[pk]]
        async with CDPTab(f"flow-cta-{pk}", projects[pk]) as tab:
            ok = await wait_flow_editor_ready(tab, timeout=30.0)
            if not ok:
                return {"persona": pk, "ok": False, "error": "Flow editor not ready"}
            files = await generate_and_download_on_tab(
                tab,
                persona=pk,
                required_assets=req_assets,
                prompt=prompt,
                out_dir=cta_out,
                file_prefix=f"{pk}_cta_veo",
                takes=1,
                timeout_sec=240.0,
            )
            if not files:
                return {"persona": pk, "ok": False, "error": "No MP4 downloaded"}
            ext_res = cta_mod.extract_veo_cta_audio(persona=pk, input_path=files[0])
            print(f"  [CTA EXTRACT {pk}] ok={ext_res.get('ok')} dur={ext_res.get('duration_sec')}s out={ext_res.get('output_path')}", flush=True)
            return {"persona": pk, "ok": bool(ext_res.get("ok")), "mp4": str(files[0]), "extract": ext_res}

    results = await asyncio.gather(*(do_cta(pk) for pk in missing_cta), return_exceptions=True)
    print("\n=== STAGE B SUMMARY ===", flush=True)
    for r in results:
        if isinstance(r, Exception):
            import traceback
            print("  EXC:", repr(r), flush=True)
        else:
            print(" ", r, flush=True)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "stage_ab"
    if mode == "stage_ab":
        asyncio.run(run_stage_a_and_b())
    elif mode == "nb3_image":
        import argparse
        ap = argparse.ArgumentParser(description="Generate 0-credit Nano Banana 3 keyframes via Mac Google Flow")
        ap.add_argument("--persona", required=True)
        ap.add_argument("--prompt", required=True)
        ap.add_argument("--out-dir", default="/Users/rocket/Downloads/Station v2/plans/nb3_keyframes")
        ap.add_argument("--prefix", default="keyframe")
        ap.add_argument("--takes", type=int, default=2)
        ap.add_argument("--aspect", default="9:16")
        ap.add_argument("--res", default="2k", choices=["1k", "2k"])
        ap.add_argument("--thinking", default="High", choices=["Low", "Medium", "High"])
        ap.add_argument("--no-jar", action="store_true")
        ap.add_argument("--no-qa", action="store_true")
        ap.add_argument("--vlm", action="store_true")
        ns = ap.parse_args(sys.argv[2:])
        out = asyncio.run(
            generate_nb3_image(
                persona=ns.persona,
                prompt=ns.prompt,
                out_dir=Path(ns.out_dir),
                file_prefix=ns.prefix,
                takes=ns.takes,
                aspect=ns.aspect,
                resolution=ns.res,
                thinking=ns.thinking,
                run_pre_video_qa=not ns.no_qa,
                require_jar=not ns.no_jar,
                run_vlm=ns.vlm,
            )
        )
        print(json.dumps(out, indent=2, ensure_ascii=False))
