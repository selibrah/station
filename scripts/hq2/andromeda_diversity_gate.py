#!/usr/bin/env python3
"""
andromeda_diversity_gate.py — Meta Andromeda Retrieval-Layer Semantic + Perceptual Diversity Gate (HQ-2).

Zero LLM tokens. Zero external affiliate/shortlink HTTP calls. Zero clipboard writes.
Enforces Meta Andromeda creative deduplication (`cosine_sim <= 0.82` hard threshold; fail-closed
`ANDROMEDA_SIMILARITY_TOO_HIGH` when exceeded) so near-duplicate Reels do not collapse into the
same Stage-1 retrieval cluster.

Features:
  - Deterministic zero-dependency local semantic TF-IDF + word/char n-gram cosine similarity
  - Deterministic local perceptual video frame-histogram + spatial-grid vectorization via `ffmpeg`
    (extracts 16x16 RGB24 frames at t=0.0s, 1.5s, 3.0s directly over pipe — zero temp files)
  - Optional `pc2-node` RX 6600 CLIP offload probe (`--use-pc2`) with guaranteed `$0.00` offline fallback
  - 5-Pillar Andromeda structural diversity coverage tracker + NO-Maya hard veto

Usage:
  python3 scripts/hq2/andromeda_diversity_gate.py --scan-outputs outputs --scan-plans plans/m36_wave4_dec21_24_scripts.json --json
  python3 scripts/hq2/andromeda_diversity_gate.py --candidate-json cand.json --corpus-json corpus.json --json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import shutil
import subprocess
import sys
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq2 import REPO_ROOT, RETIRED_PERSONAS

ANDROMEDA_COSINE_MAX_DEFAULT = 0.82
REJECT_CODE_SIMILARITY = "ANDROMEDA_SIMILARITY_TOO_HIGH"
REJECT_CODE_MAYA = "RETIRED_MAYA_PERSONA_VETO"
REJECT_CODE_VIDEO_UNREADABLE = "ANDROMEDA_VIDEO_UNREADABLE"

FIVE_PILLARS: tuple[str, ...] = (
    "fooh_visual_shock",
    "avatar_confessional",
    "label_audit_proof",
    "skeptic_to_buyer",
    "pure_tof_hybrid",
)

RETIRED_SET: frozenset[str] = frozenset(p.lower() for p in RETIRED_PERSONAS)

_STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "your", "have", "are", "was", "not",
        "but", "you", "our", "out", "into", "her", "his", "she", "they", "its", "just", "all",
        "con", "para", "por", "que", "los", "las", "una", "uno", "del", "pero", "como", "mas",
        "sin", "mis", "tus", "sus", "este", "esta", "eso", "aqui", "solo", "muy", "todo", "dia",
    }
)


@dataclass
class CreativeCandidate:
    item_id: str
    persona: str = "sofia"
    language: str = "es-US"
    pillar: str = "avatar_confessional"
    text: str = ""
    video_path: str | None = None
    visual_meta: dict[str, Any] = field(default_factory=dict)
    cross_lang_translation: bool = False


def _strip_accents(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def _tokenize_semantic(text: str) -> list[str]:
    clean = _strip_accents(text).lower()
    clean = re.sub(r"[^a-z0-9\s]", " ", clean)
    words = [w for w in clean.split() if len(w) >= 2 and w not in _STOPWORDS]
    feats: list[str] = []
    # Unigrams (weighted x2 for core concept precision)
    for w in words:
        feats.append(f"w:{w}")
        feats.append(f"w:{w}")
    # Word bigrams
    for i in range(len(words) - 1):
        feats.append(f"bi:{words[i]}_{words[i + 1]}")
    # Compact character 4-grams (captures morphological ES/EN overlap)
    compact = "_".join(words)
    if len(compact) >= 4:
        for i in range(0, min(len(compact) - 3, 280), 2):
            feats.append(f"c4:{compact[i:i + 4]}")
    return feats


def _l2_normalize_sparse(vec: dict[str, float]) -> dict[str, float]:
    norm = math.sqrt(sum(v * v for v in vec.values()))
    if norm <= 1e-12:
        return {}
    return {k: v / norm for k, v in vec.items()}


def _l2_normalize_dense(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        return [0.0 for _ in vec]
    return [v / norm for v in vec]


def cosine_sparse(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    dot = sum(val * b.get(k, 0.0) for k, val in a.items())
    return max(0.0, min(1.0, float(dot)))


def cosine_dense(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    return max(0.0, min(1.0, float(dot)))


def build_tfidf_vectors(texts: list[str]) -> list[dict[str, float]]:
    """Deterministic zero-dependency TF-IDF sparse L2-normalized vectors."""
    tokenized = [_tokenize_semantic(t) for t in texts]
    n_docs = max(1, len(tokenized))
    df: Counter[str] = Counter()
    for toks in tokenized:
        for tok in set(toks):
            df[tok] += 1

    vectors: list[dict[str, float]] = []
    for toks in tokenized:
        if not toks:
            vectors.append({})
            continue
        tf = Counter(toks)
        total = float(len(toks))
        vec: dict[str, float] = {}
        for tok, cnt in tf.items():
            # Smooth IDF so single-pair comparisons still work crisply
            idf = math.log((n_docs + 1.0) / (df[tok] + 1.0)) + 1.0
            vec[tok] = (cnt / total) * idf
        vectors.append(_l2_normalize_sparse(vec))
    return vectors


def _extract_ffmpeg_frame_rgb16(video_path: Path, timestamp_sec: float) -> bytes | None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not video_path.is_file():
        return None
    cmd = [
        ffmpeg_bin,
        "-v",
        "error",
        "-ss",
        f"{timestamp_sec:.2f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-vf",
        "scale=16:16:flags=area",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=6)
        expected = 16 * 16 * 3
        if proc.returncode == 0 and len(proc.stdout) >= expected:
            return proc.stdout[:expected]
    except Exception:
        return None
    return None


def extract_video_perceptual_vector(video_path: Path) -> list[float] | None:
    """Compute a 128-dim perceptual frame-histogram + 4x4 spatial color + motion fingerprint."""
    frames: list[bytes] = []
    for ts in (0.0, 1.5, 3.0):
        raw = _extract_ffmpeg_frame_rgb16(video_path, ts)
        if raw is not None:
            frames.append(raw)
    if not frames:
        return None

    # 64-bin quantized RGB color histogram (4 x 4 x 4) across sampled hook keyframes
    hist = [0.0] * 64
    # 4x4 spatial quadrant mean RGB (16 cells x 3 channels = 48 dims)
    grid = [0.0] * 48
    # 16-cell temporal motion energy (abs diff between frames)
    motion = [0.0] * 16

    for raw in frames:
        for py in range(16):
            gy = py // 4
            for px in range(16):
                gx = px // 4
                idx = (py * 16 + px) * 3
                r, g, b = raw[idx], raw[idx + 1], raw[idx + 2]
                b_idx = ((r >> 6) << 4) | ((g >> 6) << 2) | (b >> 6)
                hist[b_idx] += 1.0
                g_off = (gy * 4 + gx) * 3
                grid[g_off] += r / 255.0
                grid[g_off + 1] += g / 255.0
                grid[g_off + 2] += b / 255.0

    n_f = float(len(frames))
    hist = [h / (256.0 * n_f) for h in hist]
    grid = [v / (16.0 * n_f) for v in grid]

    if len(frames) >= 2:
        f0, f1 = frames[0], frames[-1]
        for py in range(16):
            gy = py // 4
            for px in range(16):
                gx = px // 4
                idx = (py * 16 + px) * 3
                diff = (
                    abs(f1[idx] - f0[idx])
                    + abs(f1[idx + 1] - f0[idx + 1])
                    + abs(f1[idx + 2] - f0[idx + 2])
                ) / (3.0 * 255.0)
                motion[gy * 4 + gx] += diff / 16.0

    # Emphasize spatial layout + color distribution + opening motion
    combined = [v * 1.4 for v in hist] + [v * 1.0 for v in grid] + [v * 1.8 for v in motion]
    return _l2_normalize_dense(combined)


def _visual_meta_to_sparse(item: CreativeCandidate) -> dict[str, float]:
    """Deterministic structural visual-layout feature vector for JSON creative specs."""
    meta = item.visual_meta or {}
    parts: list[str] = [
        f"pillar:{item.pillar.lower()}",
        f"persona:{item.persona.lower()}",
    ]
    for key in ("setting", "formula", "symptom", "bystander", "opening_frame", "shot_style", "background"):
        val = str(meta.get(key) or "").strip()
        if val:
            for tok in _tokenize_semantic(val):
                parts.append(f"{key}:{tok}")
    cnt = Counter(parts)
    return _l2_normalize_sparse({k: float(v) for k, v in cnt.items()})


def probe_pc2_clip_backend(timeout_sec: float = 2.0) -> dict[str, Any]:
    """Optional fast probe for pc2-node RX 6600 CLIP offload; always falls back cleanly offline."""
    ssh_bin = shutil.which("ssh")
    if not ssh_bin:
        return {"available": False, "backend": "local_deterministic_fallback", "reason": "ssh_not_installed"}
    try:
        proc = subprocess.run(
            [
                ssh_bin,
                "-o",
                "BatchMode=yes",
                "-o",
                f"ConnectTimeout={max(1, int(timeout_sec))}",
                "pc2-node",
                "python -c \"import importlib.util, json; print(json.dumps({'clip': bool(importlib.util.find_spec('open_clip') or importlib.util.find_spec('clip'))}))\"",
            ],
            capture_output=True,
            text=True,
            timeout=timeout_sec + 1.0,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            info = json.loads(proc.stdout.strip().splitlines()[-1])
            if info.get("clip"):
                return {"available": True, "backend": "pc2_rx6600_clip_ready", "reason": "ok"}
            return {
                "available": False,
                "backend": "local_deterministic_fallback",
                "reason": "pc2_reachable_no_clip_pkg",
            }
        return {
            "available": False,
            "backend": "local_deterministic_fallback",
            "reason": f"pc2_ssh_rc_{proc.returncode}",
        }
    except Exception as exc:
        return {
            "available": False,
            "backend": "local_deterministic_fallback",
            "reason": f"pc2_probe_fallback:{type(exc).__name__}",
        }


def compute_pairwise_similarity(
    *,
    cand: CreativeCandidate,
    ref: CreativeCandidate,
    cand_text_vec: dict[str, float],
    ref_text_vec: dict[str, float],
    cand_vid_vec: list[float] | None,
    ref_vid_vec: list[float] | None,
    cand_meta_vec: dict[str, float],
    ref_meta_vec: dict[str, float],
) -> dict[str, float]:
    has_text = bool(cand_text_vec and ref_text_vec)
    text_sim = cosine_sparse(cand_text_vec, ref_text_vec) if has_text else None

    if cand_vid_vec is not None and ref_vid_vec is not None:
        vis_sim: float | None = cosine_dense(cand_vid_vec, ref_vid_vec)
        vis_mode = "ffmpeg_rgb16_perceptual"
    elif cand_meta_vec and ref_meta_vec and (cand.visual_meta or ref.visual_meta):
        vis_sim = cosine_sparse(cand_meta_vec, ref_meta_vec)
        vis_mode = "visual_meta_structural"
    else:
        vis_sim = None
        vis_mode = "none"

    if text_sim is not None and vis_sim is not None:
        fused = 0.55 * text_sim + 0.45 * vis_sim
        # Guard against single-modality cloning (verbatim script over new clip or verbatim clip with new caption)
        if text_sim >= 0.90 or vis_sim >= 0.92:
            fused = max(fused, min(1.0, max(text_sim, vis_sim) * 0.94))
    elif text_sim is not None:
        fused = text_sim
    elif vis_sim is not None:
        fused = vis_sim
    else:
        fused = 0.0

    return {
        "text_cosine": round(text_sim, 4) if text_sim is not None else -1.0,
        "visual_cosine": round(vis_sim, 4) if vis_sim is not None else -1.0,
        "visual_mode": vis_mode,
        "fused_cosine": round(max(0.0, min(1.0, fused)), 4),
    }


def evaluate_candidate(
    candidate: CreativeCandidate,
    corpus: list[CreativeCandidate],
    *,
    max_cosine: float = ANDROMEDA_COSINE_MAX_DEFAULT,
    allow_cross_lang_exemption: bool = False,
) -> dict[str, Any]:
    """Fail-closed Andromeda gate for a single candidate against a reference corpus."""
    if candidate.persona.strip().lower() in RETIRED_SET:
        return {
            "item_id": candidate.item_id,
            "persona": candidate.persona,
            "verdict": "REJECT",
            "reject_code": REJECT_CODE_MAYA,
            "max_cosine_sim": 1.0,
            "threshold_max_cosine": max_cosine,
            "most_similar_id": None,
            "reason": f"Persona '{candidate.persona}' is permanently retired (NO-Maya lock).",
        }

    all_items = [candidate] + list(corpus)
    text_vecs = build_tfidf_vectors([it.text for it in all_items])
    meta_vecs = [_visual_meta_to_sparse(it) for it in all_items]
    vid_vecs: list[list[float] | None] = [
        extract_video_perceptual_vector(Path(it.video_path)) if it.video_path else None
        for it in all_items
    ]

    # Fail-closed when candidate declares a video_path that is missing/unreadable
    if candidate.video_path and vid_vecs[0] is None:
        return {
            "item_id": candidate.item_id,
            "persona": candidate.persona,
            "language": candidate.language,
            "pillar": candidate.pillar,
            "verdict": "REJECT",
            "reject_code": REJECT_CODE_VIDEO_UNREADABLE,
            "max_cosine_sim": 1.0,
            "threshold_max_cosine": max_cosine,
            "most_similar_id": None,
            "reason": f"Candidate video_path is missing or unreadable by ffmpeg: {candidate.video_path}",
        }

    best_fused = 0.0
    best_detail: dict[str, Any] | None = None
    best_ref: CreativeCandidate | None = None

    for idx, ref in enumerate(corpus, start=1):
        if ref.item_id == candidate.item_id:
            continue
        pair = compute_pairwise_similarity(
            cand=candidate,
            ref=ref,
            cand_text_vec=text_vecs[0],
            ref_text_vec=text_vecs[idx],
            cand_vid_vec=vid_vecs[0],
            ref_vid_vec=vid_vecs[idx],
            cand_meta_vec=meta_vecs[0],
            ref_meta_vec=meta_vecs[idx],
        )
        if pair["fused_cosine"] >= best_fused:
            best_fused = pair["fused_cosine"]
            best_detail = pair
            best_ref = ref

    exempt_cross_lang = (
        allow_cross_lang_exemption
        and candidate.cross_lang_translation
        and best_ref is not None
        and candidate.language.lower() != best_ref.language.lower()
    )

    if best_fused > max_cosine and not exempt_cross_lang:
        return {
            "item_id": candidate.item_id,
            "persona": candidate.persona,
            "language": candidate.language,
            "pillar": candidate.pillar,
            "verdict": "REJECT",
            "reject_code": REJECT_CODE_SIMILARITY,
            "max_cosine_sim": round(best_fused, 4),
            "threshold_max_cosine": max_cosine,
            "most_similar_id": best_ref.item_id if best_ref else None,
            "similarity_breakdown": best_detail,
            "remediation": (
                f"Switch Andromeda structural pillar (avoid duplicating '{best_ref.item_id if best_ref else ''}'), "
                "change 0-3s visual interrupt & opening hook sentence, and re-run gate."
            ),
        }

    return {
        "item_id": candidate.item_id,
        "persona": candidate.persona,
        "language": candidate.language,
        "pillar": candidate.pillar,
        "verdict": "PASS",
        "reject_code": None,
        "max_cosine_sim": round(best_fused, 4),
        "threshold_max_cosine": max_cosine,
        "most_similar_id": best_ref.item_id if best_ref else None,
        "cross_lang_exempt": exempt_cross_lang,
        "similarity_breakdown": best_detail,
    }


def evaluate_batch(
    candidates: list[CreativeCandidate],
    existing_corpus: list[CreativeCandidate] | None = None,
    *,
    max_cosine: float = ANDROMEDA_COSINE_MAX_DEFAULT,
    allow_cross_lang_exemption: bool = False,
) -> dict[str, Any]:
    """Sequentially admit diverse candidates (each admitted item joins the corpus to block sibling clones)."""
    corpus: list[CreativeCandidate] = list(existing_corpus or [])
    results: list[dict[str, Any]] = []
    admitted: list[CreativeCandidate] = []
    rejected: list[dict[str, Any]] = []

    for cand in candidates:
        res = evaluate_candidate(
            cand,
            corpus,
            max_cosine=max_cosine,
            allow_cross_lang_exemption=allow_cross_lang_exemption,
        )
        results.append(res)
        if res["verdict"] == "PASS":
            admitted.append(cand)
            corpus.append(cand)
        else:
            rejected.append(res)

    pillar_counts = Counter(c.pillar for c in admitted)
    missing_pillars = [p for p in FIVE_PILLARS if pillar_counts.get(p, 0) == 0]

    return {
        "ok": len(rejected) == 0,
        "verdict": "PASS" if len(rejected) == 0 else "REJECT",
        "threshold_max_cosine": max_cosine,
        "total_candidates": len(candidates),
        "passed_count": len(admitted),
        "rejected_count": len(rejected),
        "pillar_distribution": dict(pillar_counts),
        "missing_pillars_for_5_quota": missing_pillars,
        "results": results,
    }


def _candidate_from_generic_dict(r: dict[str, Any], idx: int, prefix: str = "item") -> CreativeCandidate:
    text_parts = [
        str(r.get("text") or ""),
        str(r.get("hook") or ""),
        str(r.get("hook_en") or ""),
        str(r.get("hook_es") or ""),
        str(r.get("honest_tie_in") or ""),
        str(r.get("script") or r.get("voiceover") or r.get("spoken_script") or ""),
        str(r.get("caption") or ""),
    ]
    # Preserve exact `text` when supplied directly; otherwise join non-empty plan/hook fields
    text = str(r["text"]).strip() if r.get("text") else " ".join(p for p in text_parts if p).strip()
    vis_meta = dict(r.get("visual_meta") or {})
    if not vis_meta:
        for k in ("formula", "symptom", "setting", "bystander", "opening_frame", "shot_style", "background"):
            if r.get(k):
                vis_meta[k] = str(r[k])
    return CreativeCandidate(
        item_id=str(r.get("item_id") or r.get("job_id") or r.get("id") or f"{prefix}_{idx}"),
        persona=str(r.get("persona") or "sofia").lower(),
        language=str(r.get("language") or ("en-US" if str(r.get("lang", "")).lower().startswith("en") else "es-US")),
        pillar=str(r.get("pillar") or r.get("category") or "avatar_confessional"),
        text=text,
        video_path=r.get("video_path"),
        visual_meta=vis_meta,
        cross_lang_translation=bool(r.get("cross_lang_translation", False)),
    )


def load_candidates_from_plan_json(plan_path: Path) -> list[CreativeCandidate]:
    """Load CreativeCandidate items from plan JSONs, hook banks, or CreativeCandidate JSON dicts/lists."""
    if not plan_path.is_file():
        return []
    raw = json.loads(plan_path.read_text(encoding="utf-8", errors="replace"))
    out: list[CreativeCandidate] = []
    if isinstance(raw, dict) and isinstance(raw.get("jobs"), list):
        for idx, job in enumerate(raw["jobs"]):
            if not isinstance(job, dict):
                continue
            persona = str(job.get("persona") or "sofia").lower()
            cb = job.get("comment_bubble") or {}
            text_parts = [
                str(job.get("formula") or ""),
                str(cb.get("question") or ""),
                str(job.get("script") or job.get("voiceover") or job.get("spoken_script") or ""),
                str(job.get("caption") or ""),
                str(job.get("hook") or ""),
            ]
            out.append(
                CreativeCandidate(
                    item_id=str(job.get("job_id") or f"plan_{idx}"),
                    persona=persona,
                    language="en-US" if str(job.get("lang", "")).lower().startswith("en") else "es-US",
                    pillar=str(job.get("pillar") or "avatar_confessional"),
                    text=" ".join(p for p in text_parts if p).strip(),
                    video_path=job.get("video_path"),
                    visual_meta={
                        "formula": str(job.get("formula") or ""),
                        "setting": str(job.get("setting") or job.get("scene") or ""),
                        "opening_frame": str(job.get("short_kf_name") or ""),
                    },
                )
            )
    elif isinstance(raw, dict):
        out.append(_candidate_from_generic_dict(raw, 0, prefix=plan_path.stem))
    elif isinstance(raw, list):
        for idx, item in enumerate(raw):
            if isinstance(item, dict):
                out.append(_candidate_from_generic_dict(item, idx, prefix=plan_path.stem))
    return out


def scan_mp4_directory(outputs_dir: Path, max_files: int = 8) -> list[CreativeCandidate]:
    """Discover real rendered `.mp4` clips under outputs/ for perceptual Andromeda comparison."""
    if not outputs_dir.is_dir():
        return []
    mp4s = sorted(outputs_dir.rglob("*.mp4"))[:max_files]
    items: list[CreativeCandidate] = []
    for mp4 in mp4s:
        rel = mp4.as_posix()
        try:
            rel = mp4.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
        except ValueError:
            pass
        items.append(
            CreativeCandidate(
                item_id=rel,
                persona="sofia",
                language="es-US",
                pillar="avatar_confessional",
                text="",
                video_path=str(mp4),
            )
        )
    return items


def main() -> int:
    ap = argparse.ArgumentParser(
        description="HQ-2 Meta Andromeda Semantic + Perceptual Diversity Gate (cosine_sim <= 0.82)"
    )
    ap.add_argument("--max-cosine", type=float, default=ANDROMEDA_COSINE_MAX_DEFAULT)
    ap.add_argument("--candidate-json", type=Path, default=None)
    ap.add_argument("--corpus-json", type=Path, default=None)
    ap.add_argument("--scan-outputs", type=Path, default=None)
    ap.add_argument("--scan-plans", type=Path, default=None)
    ap.add_argument("--max-videos", type=int, default=6)
    ap.add_argument("--use-pc2", action="store_true", help="Probe pc2-node RX 6600 CLIP offload (falls back offline)")
    ap.add_argument("--allow-cross-lang-tag", action="store_true")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    backend_info = (
        probe_pc2_clip_backend()
        if args.use_pc2
        else {"available": False, "backend": "local_deterministic_tfidf_ffmpeg", "reason": "local_default_zero_cost"}
    )

    corpus: list[CreativeCandidate] = []
    candidates: list[CreativeCandidate] = []

    if args.corpus_json and args.corpus_json.is_file():
        corpus.extend(load_candidates_from_plan_json(args.corpus_json))

    if args.candidate_json and args.candidate_json.is_file():
        candidates.extend(load_candidates_from_plan_json(args.candidate_json))

    if args.scan_plans:
        candidates.extend(load_candidates_from_plan_json(args.scan_plans))

    if args.scan_outputs:
        candidates.extend(scan_mp4_directory(args.scan_outputs, max_files=args.max_videos))

    if not candidates:
        # Default live scan of Station v2 m36 wave4 plans + outputs sample
        default_plan = REPO_ROOT / "plans" / "m36_wave4_dec21_24_scripts.json"
        if default_plan.is_file():
            candidates.extend(load_candidates_from_plan_json(default_plan))
        default_out = REPO_ROOT / "outputs"
        if default_out.is_dir():
            candidates.extend(scan_mp4_directory(default_out, max_files=args.max_videos))

    batch = evaluate_batch(
        candidates,
        existing_corpus=corpus,
        max_cosine=args.max_cosine,
        allow_cross_lang_exemption=args.allow_cross_lang_tag,
    )
    payload = {
        "schema_version": "hq2_andromeda_diversity_gate.v1",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "backend": backend_info,
        "ffmpeg_available": bool(shutil.which("ffmpeg")),
        **batch,
    }

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(
            f"ANDROMEDA GATE {payload['verdict']} | passed={payload['passed_count']}/{payload['total_candidates']} "
            f"| rejected={payload['rejected_count']} | max_cosine<={args.max_cosine}"
        )
    return 0 if payload["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
