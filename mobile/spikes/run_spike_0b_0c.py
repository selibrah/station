#!/usr/bin/env python3
"""
Phase 0 — Spike 0B & Spike 0C Automated Hardware Verification Harness
Runs against physical Samsung Galaxy S20 FE 5G (SM-G781B, serial RFCR708JM5A).
"""
import json
import os
import statistics
import subprocess
import time
import urllib.error
import urllib.request

SERIAL = "RFCR708JM5A"
PKG = "dev.phonestation.v2"
A11Y_SVC = f"{PKG}/{PKG}.StationAccessibilityService"
APK_PATH = "/Users/rocket/Downloads/phone station v2/android-app/app/build/outputs/apk/debug/app-debug.apk"
FIXTURES_DIR = "/Users/rocket/Downloads/phone station v2/protocol/fixtures"
BASE_URL = "http://127.0.0.1:19827"

os.makedirs(FIXTURES_DIR, exist_ok=True)


def adb(*args, check=True):
    cmd = ["adb", "-s", SERIAL, *args]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if check and p.returncode != 0:
        raise RuntimeError(f"adb {' '.join(args)} failed: {p.stderr.strip() or p.stdout.strip()}")
    return p.stdout.strip()


def http_req(path, method="GET", body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(f"{BASE_URL}{path}", data=data, headers=headers, method=method)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            ms = (time.perf_counter() - t0) * 1000
            return resp.status, json.loads(resp.read().decode("utf-8")), ms
    except urllib.error.HTTPError as e:
        ms = (time.perf_counter() - t0) * 1000
        raw = e.read().decode("utf-8", "ignore")
        try:
            obj = json.loads(raw)
        except Exception:
            obj = {"raw": raw}
        return e.code, obj, ms


def setup_device():
    print("1) Installing debug APK (via adb install to bypass Android 13 Restricted Settings)...")
    out = adb("install", "-r", "-t", APK_PATH)
    print("   adb install:", out)

    print("2) Whitelisting for Doze & enabling StationAccessibilityService (preserving existing services)...")
    adb("shell", "dumpsys", "deviceidle", "whitelist", f"+{PKG}", check=False)
    cur = adb("shell", "settings", "get", "secure", "enabled_accessibility_services", check=False)
    parts = [x for x in cur.split(":") if x and x != "null"]
    if A11Y_SVC not in parts:
        parts.append(A11Y_SVC)
    adb("shell", "settings", "put", "secure", "enabled_accessibility_services", ":".join(parts))
    adb("shell", "settings", "put", "secure", "accessibility_enabled", "1")

    print("3) Launching MainActivity (starts StationForegroundService) & forwarding tcp:19827...")
    adb("shell", "am", "start", "-n", f"{PKG}/{PKG}.MainActivity")
    adb("forward", "tcp:19827", "tcp:19827")

    for _ in range(20):
        try:
            st, ping, ms = http_req("/ping")
            if st == 200 and ping.get("a11y_connected"):
                print(f"   ONLINE ({ms:.1f} ms): {json.dumps(ping)}")
                return ping
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError("Phone Station local server or AccessibilityService did not bind in time")


def measure_snapshots(name, fixture_file, runs=5):
    latencies = []
    snap = None
    for _ in range(runs):
        st, data, wall_ms = http_req("/snapshot")
        if st == 200 and data.get("ok"):
            latencies.append(data.get("latency_ms", wall_ms))
            snap = data
        time.sleep(0.15)
    assert snap is not None, f"Snapshot failed on {name}"
    with open(os.path.join(FIXTURES_DIR, fixture_file), "w") as f:
        json.dump(snap, f, indent=2, ensure_ascii=False)
    txt_bytes = len(snap["snapshot_text"].encode("utf-8"))
    p50 = statistics.median(latencies)
    print(f"\n=== SNAPSHOT BENCHMARK: {name} ===")
    print(f"  package={snap['package']} | p50={p50:.1f}ms (runs={[round(x,1) for x in latencies]})")
    print(f"  raw_nodes={snap['raw_node_count']} -> refs={snap['ref_count']} | clickable={snap['clickable_count']} | unlabeled_clickable={snap['unlabeled_clickable']} ({snap['unlabeled_clickable_pct']}%)")
    print(f"  snapshot_text={txt_bytes:,} B (~{txt_bytes//4:,} tok) | redacted={snap['redacted_count']} | checkout={snap['is_checkout_screen']} | hash={snap['screen_hash']}")
    print("  preview:")
    for line in snap["snapshot_text"].splitlines()[:12]:
        print("   ", line)
    return snap


def main():
    setup_device()

    # Safety & Guardrail Checks
    print("\n=== GUARDRAIL CHECKS ===")
    st_arch, d_arch, _ = http_req("/act", "POST", {"action": "open_app", "package": "com.ubercab.eats"})
    print(f"  Archived stub (Uber Eats 83KB) -> HTTP {st_arch} {d_arch.get('error_code')}: {d_arch.get('error')}")
    assert st_arch == 409 and d_arch.get("error_code") == "ERR_APP_ARCHIVED"

    st_deny, d_deny, _ = http_req("/act", "POST", {"action": "open_app", "package": "com.b3g.cih.online"})
    print(f"  Day-1 Denylist (CIH Bank)     -> HTTP {st_deny} {d_deny.get('error_code')}: {d_deny.get('error')}")
    assert st_deny == 403 and d_deny.get("error_code") == "ERR_DENYLISTED_PACKAGE"

    # Live Benchmark 0: Restored 128MB Ryanair app
    st_r, d_r, _ = http_req("/act", "POST", {"action": "open_app", "package": "com.ryanair.cheapflights"})
    if st_r == 200:
        time.sleep(4.5)
        measure_snapshots("com.ryanair.cheapflights (live 128MB app)", "ryanair_landing.json")

    # Live Benchmark 1: Glovo (where uiautomator returned 0 B!)
    st, d, _ = http_req("/act", "POST", {"action": "open_app", "package": "com.glovo"})
    assert st == 200, f"Failed to open Glovo: {d}"
    time.sleep(3.5)
    glovo_snap = measure_snapshots("com.glovo (live animated landing)", "glovo_landing.json")

    # Screenshot + API 33 1.15s throttle verification
    st_s1, s1, ms1 = http_req("/screenshot")
    st_s2, s2, ms2 = http_req("/screenshot")
    print(f"\n=== SCREENSHOT & API 33 THROTTLE ===")
    print(f"  Shot 1: HTTP {st_s1} ({ms1:.0f}ms) ok={s1.get('ok')} {s1.get('width')}x{s1.get('height')} bytes={s1.get('bytes')} err={s1.get('error_code')}")
    print(f"  Shot 2 (immediate): HTTP {st_s2} err={s2.get('error_code')} (expected ERR_SCREENSHOT_THROTTLED)")

    # Live Benchmark 2: Chrome on Google Flights public URL (where uiautomator=0 B & android layout=rc 1!)
    flights_url = "https://www.google.com/travel/flights?q=Flights+from+CMN+to+ORY"
    st, d, _ = http_req("/act", "POST", {"action": "open_app", "package": "com.android.chrome", "url": flights_url})
    assert st == 200, f"Failed to open Chrome: {d}"
    time.sleep(4.5)
    chrome_snap1 = measure_snapshots("com.android.chrome (Google Flights public URL)", "chrome_google_flights.json")

    # Live Gesture + ScreenHash Delta verification
    st_sc, d_sc, _ = http_req("/act", "POST", {"action": "scroll", "value": "down"})
    time.sleep(0.8)
    _, chrome_snap2, _ = http_req("/snapshot")
    print(f"\n=== GESTURE & SCREEN-HASH DELTA ===")
    print(f"  scroll down -> HTTP {st_sc} ok={d_sc.get('ok')} ({d_sc.get('latency_ms')}ms)")
    print(f"  hash before={chrome_snap1['screen_hash']} -> hash after={chrome_snap2.get('screen_hash')} (changed={chrome_snap1['screen_hash'] != chrome_snap2.get('screen_hash')})")

    # Kill switch test
    st_k, d_k, ms_k = http_req("/stop", "POST", {})
    print(f"\n=== KILL SWITCH ===")
    print(f"  POST /stop -> HTTP {st_k} ({ms_k:.1f}ms) {json.dumps(d_k)}")

    # Spike 0C Memory & Kill Audit under combined load
    mem = adb("shell", f"dumpsys meminfo {PKG} | grep -E 'TOTAL PSS:|TOTAL RSS:|TOTAL SWAP' | head -n 5", check=False)
    kills = adb("shell", f"logcat -b events -d | grep -E 'am_kill|am_proc_died' | grep '{PKG}' | tail -n 5", check=False)
    _, ping_end, _ = http_req("/ping")
    print(f"\n=== SPIKE 0C MEMORY & SURVIVAL AUDIT ===")
    print(f"  /ping PSS: {ping_end.get('pss_mb')} MB (budget <= 60 MB)")
    print(f"  dumpsys meminfo {PKG}:\n    " + mem.replace("\n", "\n    "))
    print(f"  am_kill / am_proc_died for {PKG}: {kills or '0 (NONE)'}")

    # Cleanly restore Termux foreground
    adb("shell", "am", "start", "-n", "com.termux/.app.TermuxActivity", check=False)
    print("\nSPIKE_0B_0C_COMPLETE")


if __name__ == "__main__":
    main()
