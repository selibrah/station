#!/usr/bin/env python3
"""
pc2_render.py — Mac HQ Remote Render Bridge to Windows pc2-node (AMD RX 6600)

Features:
  - `--benchmark`: runs 5s 1080x1920 h264_amf vs libx264 benchmark on pc2-node
  - `--input <mp4> --output <mp4>`: pushes input via scp to C:\\StationWorker\\render_in\\,
    executes render_worker.py over SSH, pulls output from C:\\StationWorker\\render_out\\,
    verifies SHA-256 + ffprobe integrity, and cleans up remote staging files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
QUARANTINE_MANIFEST_PATH = REPO_ROOT / "plans" / "robot_tts_quarantine.json"
_NEURAL_VOICE_RE = re.compile(r"\b[a-z]{2}-[a-z]{2}-[a-z]+neural\b", re.I)


def _load_quarantine_policy(quarantine_file: Path | None = None) -> tuple[set[str], set[str], set[str]]:
    """Load quarantined filenames, banned TTS engines, and banned neural voices from robot_tts_quarantine.json."""
    qpath = quarantine_file or QUARANTINE_MANIFEST_PATH
    q_names: set[str] = set()
    banned_engines: set[str] = set()
    banned_voices: set[str] = set()
    if qpath.is_file():
        qdata = json.loads(qpath.read_text(encoding="utf-8"))
        for qk in ("quarantined_masters", "quarantined_videos", "quarantined_files"):
            for entry in (qdata.get(qk) or ()):
                ename = entry.get("filename") if isinstance(entry, dict) else str(entry)
                if ename:
                    q_names.add(Path(str(ename)).name.lower())
        for ek in ("banned_tts_engines", "banned_engines"):
            for eng in (qdata.get(ek) or ()):
                s = str(eng or "").strip().lower()
                if s:
                    banned_engines.add(s)
        for vk in ("banned_neural_voices", "banned_voices"):
            for v in (qdata.get(vk) or ()):
                s = str(v or "").strip().lower()
                if s:
                    banned_voices.add(s)
    return q_names, banned_engines, banned_voices


def verify_native_audio_provenance(
    input_path: Path,
    *,
    quarantine_file: Path | None = None,
) -> tuple[bool, list[str]]:
    """Law A (FLOW_NATIVE_AUDIO_ONLY) guard before pc2-node remote render offload."""
    errors: list[str] = []
    clean_name = input_path.name
    try:
        q_names, banned_engines, banned_voices = _load_quarantine_policy(quarantine_file)
    except Exception as exc:
        return False, [f"BLOCKED_NO_EDGE_TTS_OVERDUB: unreadable quarantine manifest: {exc}"]

    if clean_name.lower() in q_names:
        errors.append(
            f"BLOCKED_NO_EDGE_TTS_OVERDUB: '{clean_name}' is listed in robot_tts_quarantine.json"
        )

    for sidecar in (input_path.with_suffix(".json"), input_path.with_name(f"{input_path.stem}.meta.json")):
        if not sidecar.is_file():
            continue
        try:
            raw = sidecar.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            errors.append(f"BLOCKED_NO_EDGE_TTS_OVERDUB: unreadable sidecar '{sidecar.name}': {exc}")
            continue
        low = raw.lower()
        hits: list[str] = []
        for eng in sorted(banned_engines):
            if re.search(rf"(?<![a-z0-9_]){re.escape(eng)}(?![a-z0-9_])", low):
                hits.append(eng)
        for voice in sorted(banned_voices):
            if voice in low:
                hits.append(voice)
        m_nv = _NEURAL_VOICE_RE.search(low)
        if m_nv and m_nv.group(0) not in hits:
            hits.append(m_nv.group(0))
        if hits:
            errors.append(
                f"BLOCKED_NO_EDGE_TTS_OVERDUB: synthetic TTS provenance '{hits[0]}' in sidecar '{sidecar.name}'"
            )

    return len(errors) == 0, errors


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run_local_ffprobe(path: Path) -> dict[str, Any] | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    proc = subprocess.run(
        [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), {})
    return {
        "duration_s": round(float(data.get("format", {}).get("duration", 0.0) or 0.0), 3),
        "width": v.get("width"),
        "height": v.get("height"),
        "video_codec": v.get("codec_name"),
        "has_audio": bool(a),
        "audio_codec": a.get("codec_name"),
    }


def run_benchmark(pc2_host: str = "pc2-node", duration: int = 5) -> dict[str, Any]:
    cmd = [
        "ssh",
        "-o",
        "ConnectTimeout=10",
        pc2_host,
        f"python C:\\StationWorker\\scripts\\render_worker.py benchmark --duration {int(duration)}",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"Remote benchmark failed: {proc.stderr.strip() or proc.stdout.strip()}")
    return json.loads(proc.stdout.strip())


def run_remote_render(
    input_path: Path,
    output_path: Path,
    pc2_host: str = "pc2-node",
    encoder: str = "auto",
    normalize_lufs: float | None = None,
    micro_hash: bool = False,
    crf: int = 20,
    keep_remote: bool = False,
    require_audio: bool = True,
    quarantine_file: Path | None = None,
) -> dict[str, Any]:
    if not input_path.exists():
        raise FileNotFoundError(f"Local input not found: {input_path}")
    prov_ok, prov_errs = verify_native_audio_provenance(input_path, quarantine_file=quarantine_file)
    if not prov_ok:
        raise RuntimeError("; ".join(prov_errs))
    output_path.parent.mkdir(parents=True, exist_ok=True)

    job_id = uuid.uuid4().hex[:10]
    remote_in = rf"C:\StationWorker\render_in\{job_id}_{input_path.name}"
    remote_out = rf"C:\StationWorker\render_out\{job_id}_{output_path.name}"
    scp_in = f"C:/StationWorker/render_in/{job_id}_{input_path.name}"
    scp_out = f"C:/StationWorker/render_out/{job_id}_{output_path.name}"

    try:
        up = subprocess.run(
            ["scp", "-O", "-q", "-o", "ConnectTimeout=10", str(input_path), f"{pc2_host}:{scp_in}"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if up.returncode != 0:
            raise RuntimeError(f"scp upload failed: {up.stderr.strip()}")

        args = [
            "python",
            r"C:\StationWorker\scripts\render_worker.py",
            "transcode",
            "--input",
            remote_in,
            "--output",
            remote_out,
            "--encoder",
            encoder,
            "--crf",
            str(crf),
        ]
        if normalize_lufs is not None:
            args.extend(["--normalize-lufs", str(normalize_lufs)])
        if micro_hash:
            args.append("--micro-hash")

        tx = subprocess.run(
            ["ssh", "-o", "ConnectTimeout=10", pc2_host, subprocess.list2cmdline(args)],
            capture_output=True,
            text=True,
            timeout=300,
        )
        if tx.returncode != 0:
            raise RuntimeError(f"Remote transcode failed: {tx.stderr.strip() or tx.stdout.strip()}")
        remote_meta = json.loads(tx.stdout.strip())

        down = subprocess.run(
            ["scp", "-O", "-q", "-o", "ConnectTimeout=10", f"{pc2_host}:{scp_out}", str(output_path)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if down.returncode != 0:
            raise RuntimeError(f"scp download failed: {down.stderr.strip()}")

        local_sha = sha256_file(output_path)
        if local_sha != remote_meta["sha256"]:
            raise RuntimeError(f"Output SHA-256 mismatch: local={local_sha} remote={remote_meta['sha256']}")

        local_probe = run_local_ffprobe(output_path)
        if require_audio and isinstance(local_probe, dict) and not local_probe.get("has_audio"):
            raise RuntimeError(
                f"Output lost native audio track after pc2-node render ({output_path.name}); Law A requires native audio"
            )
        return {
            "ok": True,
            "job_id": job_id,
            "pc2_host": pc2_host,
            "local_output": str(output_path),
            "local_bytes": output_path.stat().st_size,
            "sha256_verified": local_sha,
            "encoder_used": remote_meta["encoder_used"],
            "fallback_reason": remote_meta.get("fallback_reason"),
            "remote_elapsed_s": remote_meta["elapsed_s"],
            "remote_probe": remote_meta["output_probe"],
            "local_probe": local_probe,
        }
    finally:
        if not keep_remote:
            cleanup_py = (
                "import os\n"
                f"for p in [r'{remote_in}', r'{remote_out}']:\n"
                "    if os.path.exists(p):\n"
                "        os.remove(p)\n"
            )
            try:
                subprocess.run(
                    ["ssh", "-o", "ConnectTimeout=10", pc2_host, "python", "-"],
                    input=cleanup_py,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
            except Exception:
                pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Mac HQ -> pc2-node remote render bridge")
    parser.add_argument("--pc2-host", default="pc2-node")
    parser.add_argument("--benchmark", action="store_true", help="Run RX 6600 h264_amf vs libx264 benchmark")
    parser.add_argument("--duration", type=int, default=5)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--encoder", choices=["auto", "h264_amf", "libx264"], default="auto")
    parser.add_argument("--normalize-lufs", type=float, default=None)
    parser.add_argument("--micro-hash", action="store_true")
    parser.add_argument("--crf", type=int, default=20)
    parser.add_argument("--keep-remote", action="store_true")
    args = parser.parse_args()

    if args.benchmark:
        res = run_benchmark(pc2_host=args.pc2_host, duration=args.duration)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if not args.input or not args.output:
        parser.error("--input and --output are required unless --benchmark is set")

    res = run_remote_render(
        input_path=args.input,
        output_path=args.output,
        pc2_host=args.pc2_host,
        encoder=args.encoder,
        normalize_lufs=args.normalize_lufs,
        micro_hash=args.micro_hash,
        crf=args.crf,
        keep_remote=args.keep_remote,
    )
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
