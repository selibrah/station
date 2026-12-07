#!/Users/rocket/video-ai/bin/python3
"""
mac_lipsync_studio.py — Mac Apple-Silicon 1-to-10 Lip-Sync Studio CLI & S20 FE Pusher

Blasts out 1..10 broadcast-grade Spanish or English clones on Mac using edge-tts,
cv2 Haar Face-Safe checks, whisper-cli (when present), /opt/homebrew/bin/ffmpeg,
and Workstream 1's broadcast_compositor, then optionally pushes finished clones
straight to Galaxy S20 FE (jazolino-s20fe:~/rootation/ready_to_post/).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
NODE_CONTROL_DIR = REPO_ROOT / "apps" / "node-control"
if str(NODE_CONTROL_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_CONTROL_DIR))

import block6_factory  # noqa: E402
import lipsync_cloner  # noqa: E402
import node_platform  # noqa: E402


def detect_mac_toolchain() -> dict[str, Any]:
    """Probe local Mac Apple-Silicon video/audio toolchain capabilities."""
    ffmpeg_path = "/opt/homebrew/bin/ffmpeg" if Path("/opt/homebrew/bin/ffmpeg").exists() else node_platform.find_ffmpeg()
    edge_tts_path = str(Path.home() / "video-ai" / "bin" / "edge-tts")
    if not Path(edge_tts_path).exists():
        edge_tts_path = shutil.which("edge-tts") or ""
    edge_py = importlib.util.find_spec("edge_tts") is not None

    cv2_haar = False
    try:
        if importlib.util.find_spec("cv2") is not None:
            import cv2  # type: ignore
            cascade_p = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
            cv2_haar = cascade_p.exists()
    except Exception:
        cv2_haar = False

    whisper_bin = shutil.which("whisper-cli") or ""
    whisper_model = ""
    for base in (Path.home() / ".cache" / "whisper", Path.home() / "models", Path.home() / "whisper"):
        if base.exists():
            bins = sorted(base.glob("ggml-*.bin"))
            if bins:
                whisper_model = str(bins[0])
                break

    return {
        "ffmpeg": ffmpeg_path,
        "ffmpeg_ok": bool(ffmpeg_path and (Path(ffmpeg_path).exists() or shutil.which(ffmpeg_path))),
        "edge_tts": edge_tts_path or ("python:edge_tts" if edge_py else ""),
        "edge_tts_ok": bool(edge_tts_path or edge_py),
        "cv2_haar_face_safe": cv2_haar,
        "whisper_cli": whisper_bin,
        "whisper_model": whisper_model,
    }


def resolve_or_pull_source(source_arg: str, *, s20fe_host: str = "jazolino-s20fe", dry_run: bool = False) -> Path | None:
    """Resolve a local video path or pull an S20 FE winner clip into a local cache."""
    raw = (source_arg or "").strip()
    if not raw:
        return None
    direct = Path(raw).expanduser()
    if direct.exists() and direct.is_file():
        return direct.resolve()

    resolved = lipsync_cloner._resolve_clone_source(raw)
    if resolved:
        return resolved

    if dry_run:
        return None

    # Attempt pull from S20 FE if user passed an S20 FE filename
    cache_dir = lipsync_cloner.ROOTATION_DIR / "mac_studio_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(raw).name
    local_target = cache_dir / safe_name
    for remote_dir in ("ready_to_post", "archive_reels", "generated", "assets"):
        remote_spec = f"{s20fe_host}:~/rootation/{remote_dir}/{safe_name}"
        proc = subprocess.run(
            ["scp", "-q", remote_spec, str(local_target)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode == 0 and local_target.exists() and local_target.stat().st_size > 1000:
            return local_target
    return None


def push_files_to_s20fe(files: list[Path], *, s20fe_host: str = "jazolino-s20fe") -> dict[str, Any]:
    """Push finished broadcast clones cleanly via scp to jazolino-s20fe:~/rootation/ready_to_post/."""
    existing = [p for p in files if p.exists() and p.is_file()]
    if not existing:
        return {"ok": False, "pushed": [], "error": "No output files to push"}

    dest = f"{s20fe_host}:~/rootation/ready_to_post/"
    cmd = ["scp", "-q", *[str(p) for p in existing], dest]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if proc.returncode == 0:
            return {"ok": True, "pushed": [p.name for p in existing], "dest": dest, "error": ""}
        return {"ok": False, "pushed": [], "dest": dest, "error": (proc.stderr or proc.stdout or "scp failed")[-250:]}
    except Exception as exc:
        return {"ok": False, "pushed": [], "dest": dest, "error": str(exc)[:250]}


def run_studio(args: argparse.Namespace) -> dict[str, Any]:
    toolchain = detect_mac_toolchain()
    pk = lipsync_cloner._normalize_page_key(args.page)
    lang = lipsync_cloner._normalize_lang(args.lang)
    n = max(1, min(10, int(args.count or 5)))
    broll_p = Path(args.broll).expanduser().resolve() if args.broll else None
    if broll_p and not broll_p.exists():
        return {"ok": False, "error": f"B-roll path not found: {broll_p}", "toolchain": toolchain}

    variants = lipsync_cloner.generate_clone_scripts(
        page_key=pk,
        count=n,
        target_lang=lang,
        source_angle=Path(args.source).stem,
        use_ai=not args.no_ai,
    )

    if args.dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "page_key": pk,
            "target_lang": lang,
            "mode": args.mode,
            "source": args.source,
            "persona_voice": lipsync_cloner.PERSONA_VOICES[pk],
            "toolchain": toolchain,
            "push_target": f"{args.s20fe_host}:~/rootation/ready_to_post/" if args.push_s20fe else "",
            "variants": variants,
        }

    if not toolchain["ffmpeg_ok"]:
        return {"ok": False, "error": "ffmpeg not found on Mac", "toolchain": toolchain}

    src_p = resolve_or_pull_source(args.source, s20fe_host=args.s20fe_host, dry_run=False)
    if not src_p:
        return {"ok": False, "error": f"Source video not found locally or on {args.s20fe_host}: {args.source}"}

    out_dir = Path(args.out_dir).expanduser().resolve() if args.out_dir else lipsync_cloner.READY_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    vref = lipsync_cloner.extract_persona_voice_ref(src_p, pk)
    broll_pool = [broll_p] if broll_p else lipsync_cloner._discover_broll_candidates()
    ts_tag = time.strftime("%m%d_%H%M")
    outputs: list[dict[str, Any]] = []
    promoted_paths: list[Path] = []

    with tempfile.TemporaryDirectory(prefix="mac_lipsync_") as td:
        wd = Path(td)
        for idx, var in enumerate(variants, 1):
            cur_broll = broll_pool[(idx - 1) % len(broll_pool)] if broll_pool else None
            tts_wav = wd / f"tts_{idx}.wav"
            tts_res = lipsync_cloner.synthesize_persona_tts(
                var["spoken_script"],
                tts_wav,
                page_key=pk,
                lang=lang,
                backend="auto",
            )
            wav_arg = str(tts_res.get("wav_path") or "")

            synced_mp4 = wd / f"synced_{idx}.mp4"
            sync_res = lipsync_cloner.apply_lipsync(
                src_p,
                Path(wav_arg) if wav_arg else Path(),
                synced_mp4,
                mode=args.mode,
                broll_path=cur_broll,
            )
            if not sync_res.get("ok"):
                outputs.append({"variant_idx": idx, "ok": False, "error": sync_res.get("error")})
                continue

            safe_angle = re.sub(r"[^a-zA-Z0-9]+", "_", var["angle"]).strip("_")[:20] or f"V{idx}"
            out_name = f"{pk.upper()}_MacClone_{ts_tag}_{idx:02d}_{safe_angle}.mp4"
            out_tmp = wd / out_name

            comp_res = lipsync_cloner._compose_with_workstream1(
                hook_path=synced_mp4,
                output_path=out_tmp,
                variant=var,
                broll_path=cur_broll,
                page_key=pk,
                audio_override_path=wav_arg,
            )
            if not comp_res.get("ok") or not out_tmp.exists():
                outputs.append({"variant_idx": idx, "ok": False, "error": comp_res.get("error")})
                continue

            info = block6_factory.probe_media(out_tmp)
            lufs = block6_factory.measure_integrated_lufs(out_tmp)
            qa = block6_factory.evaluate_reel_qa(info, lufs=lufs)

            final_path = out_dir / out_name
            shutil.copy2(out_tmp, final_path)
            promoted_paths.append(final_path)
            outputs.append({
                "variant_idx": idx,
                "ok": True,
                "file": str(final_path),
                "angle": var["angle"],
                "tts_backend": tts_res.get("backend"),
                "lipsync_mode": sync_res.get("mode"),
                "duration_sec": info.get("duration_sec"),
                "size_mb": info.get("size_mb"),
                "qa_passed": bool(qa.get("passed")),
                "caption": var["caption"],
            })

    push_res: dict[str, Any] | None = None
    if args.push_s20fe and promoted_paths:
        push_res = push_files_to_s20fe(promoted_paths, s20fe_host=args.s20fe_host)

    return {
        "ok": True,
        "elapsed_sec": round(time.time() - t0, 2),
        "page_key": pk,
        "target_lang": lang,
        "voice_ref": str(vref) if vref else "",
        "toolchain": toolchain,
        "created_count": len(promoted_paths),
        "outputs": outputs,
        "s20fe_push": push_res,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Mac Apple-Silicon 1-to-10 Lip-Sync Studio & S20 FE Pusher")
    p.add_argument("--source", required=True, help="Local MP4/MOV path or S20 FE filename")
    p.add_argument("--page", default="sofia", choices=["sofia", "carlos", "lupita"], help="Persona page key")
    p.add_argument("--count", type=int, default=5, help="Number of clones to generate (1..10)")
    p.add_argument("--lang", default="es-US", choices=["es-US", "en-US"], help="Target voice/script language")
    p.add_argument("--mode", default="auto", choices=["auto", "broll_remaster", "colab"], help="Lip-sync mode")
    p.add_argument("--broll", default="", help="Optional 4K Rootation jar B-roll MOV/MP4 path")
    p.add_argument("--out-dir", default="", help="Output directory (defaults to READY_DIR)")
    p.add_argument("--no-ai", action="store_true", help="Skip Pocket AI :19830 and use curated bank")
    p.add_argument("--push-s20fe", action="store_true", help="Push finished clones to S20 FE ready_to_post/")
    p.add_argument("--s20fe-host", default="jazolino-s20fe", help="SSH host alias for S20 FE")
    p.add_argument("--dry-run", action="store_true", help="Print plan & scripts without rendering or pushing")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    res = run_studio(args)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
