#!/usr/bin/env python3
"""
stripe_ralph_factory.py — Stripe Blueprint + Ralph 0k Overnight Creative Factory (HQ-2).

Zero LLM tokens. Zero external HTTP calls (morocco_dev_clicks == 280). Zero clipboard writes.
Implements a deterministic 6-stage Stripe Blueprint state machine executing Geoffrey Huntley
Ralph 0k fresh bounded micro-loops per bead with serialized Yegge Refinery locks:

  CLAIM_BEAD -> LOAD_COMPOUND_KB -> GENERATE_VARIANTS -> ANDROMEDA_DIVERSITY_GATE -> QA_GATE -> EMIT_SHIP_BUNDLE

Key guarantees:
  - Fresh 0k bounded context per bead & per repair round (zero context rot / zero bleed)
  - Serialized atomic lock acquire/release + stale-TTL crash recovery via `scripts/station_refinery.py`
  - Direct loading of Every.to COMPOUND KB (`hq/knowledge_base/*.yaml`) + `data/hook_dna_genome.json`
  - Hard Andromeda diversity backpressure (`cosine_sim <= 0.82`)
  - Strict 2-round Stripe circuit breaker (`MAX_REPAIR_ROUNDS = 2`) with runnable JSONL regression export
  - Preserves ALL Station v2 Hard Locks: NO-Maya, Marisol Freeze, Sofia no `#higgsfield`, Bio-150% no DM-bait,
    zero FDA medical claims, >=14.5s duration floor, >=10s Red Jar, Zero-Click Attribution Lock.

Usage:
  python3 scripts/hq2/stripe_ralph_factory.py --dry-run --simulate-stale-lock --json
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq2 import ACTIVE_FB_PAGES, EN_FB_PAGES, REPO_ROOT, RETIRED_PERSONAS
from scripts.hq2.andromeda_diversity_gate import (
    ANDROMEDA_COSINE_MAX_DEFAULT,
    FIVE_PILLARS,
    CreativeCandidate,
    evaluate_batch,
    load_candidates_from_plan_json,
)
from scripts.station_refinery import MANAGED_RESOURCES, acquire_lock, release_lock, status_locks

BLUEPRINT_STAGES: tuple[str, ...] = (
    "CLAIM_BEAD",
    "LOAD_COMPOUND_KB",
    "GENERATE_VARIANTS",
    "ANDROMEDA_DIVERSITY_GATE",
    "QA_GATE",
    "EMIT_SHIP_BUNDLE",
)

MAX_REPAIR_ROUNDS = 2
FROZEN_PERSONAS: frozenset[str] = frozenset({"marisol"})
RETIRED_SET: frozenset[str] = frozenset(p.lower() for p in RETIRED_PERSONAS)
BLOCKED_URL_RE = re.compile(r"(?:linktw\.in|linktwin\.co|amazon\.com|amzn\.to)", re.I)

DEFAULT_BEADS_PATH = REPO_ROOT / "data" / "station_beads.jsonl"
DEFAULT_KB_DIR = REPO_ROOT / "hq" / "knowledge_base"
DEFAULT_GENOME_PATH = REPO_ROOT / "data" / "hook_dna_genome.json"
DEFAULT_HOOKS_BANK = REPO_ROOT / "plans" / "rootation_coach_hooks_bank.json"
DEFAULT_CORPUS_PLAN = REPO_ROOT / "plans" / "m36_wave4_dec21_24_scripts.json"
DEFAULT_REGRESSIONS_OUT = REPO_ROOT / "scratch" / "lauren_tan_upgrade" / "ralph_failure_regressions.jsonl"


# ---------------------------------------------------------------------------
# Zero-dependency YAML loader (uses PyYAML if installed, else pure-Python stdlib)
# ---------------------------------------------------------------------------

def _parse_yaml_scalar(raw: str) -> Any:
    s = raw.strip()
    if not s or s in ("null", "Null", "NULL", "~"):
        return None
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_yaml_scalar(part) for part in inner.split(",")]
    try:
        if "." in s:
            return float(s)
        return int(s)
    except ValueError:
        return s


def _strip_inline_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def load_yaml_file(path: Path) -> dict[str, Any]:
    """Parse a clean YAML file using PyYAML if available, else a deterministic stdlib parser."""
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(text)
        return loaded if isinstance(loaded, dict) else {"data": loaded}
    except Exception:
        pass

    lines: list[tuple[int, str]] = []
    for raw_line in text.splitlines():
        cleaned = _strip_inline_comment(raw_line)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        lines.append((indent, cleaned.strip()))

    def _parse_block(start: int, base_indent: int) -> tuple[Any, int]:
        if start >= len(lines):
            return {}, start
        if lines[start][1].startswith("- "):
            arr: list[Any] = []
            i = start
            while i < len(lines) and lines[i][0] == base_indent and lines[i][1].startswith("- "):
                item_text = lines[i][1][2:].strip()
                i += 1
                if not item_text:
                    val, i = _parse_block(i, lines[i][0] if i < len(lines) else base_indent + 2)
                    arr.append(val)
                elif ":" in item_text and not (item_text.startswith('"') or item_text.startswith("'")):
                    k, _, v = item_text.partition(":")
                    obj: dict[str, Any] = {}
                    v_clean = v.strip()
                    if v_clean:
                        obj[k.strip()] = _parse_yaml_scalar(v_clean)
                    else:
                        if i < len(lines) and lines[i][0] > base_indent:
                            child, i = _parse_block(i, lines[i][0])
                            obj[k.strip()] = child
                        else:
                            obj[k.strip()] = None
                    # Consume sibling keys belonging to this list-item mapping
                    while i < len(lines) and lines[i][0] > base_indent:
                        sub_indent = lines[i][0]
                        sub_line = lines[i][1]
                        if ":" not in sub_line:
                            i += 1
                            continue
                        sk, _, sv = sub_line.partition(":")
                        sv_clean = sv.strip()
                        i += 1
                        if sv_clean:
                            obj[sk.strip()] = _parse_yaml_scalar(sv_clean)
                        else:
                            if i < len(lines) and lines[i][0] > sub_indent:
                                child, i = _parse_block(i, lines[i][0])
                                obj[sk.strip()] = child
                            else:
                                obj[sk.strip()] = []
                    arr.append(obj)
                else:
                    arr.append(_parse_yaml_scalar(item_text))
            return arr, i

        mapping: dict[str, Any] = {}
        i = start
        while i < len(lines) and lines[i][0] == base_indent:
            content = lines[i][1]
            if content.startswith("- "):
                break
            k, sep, v = content.partition(":")
            i += 1
            if not sep:
                continue
            key = k.strip()
            v_clean = v.strip()
            if v_clean:
                mapping[key] = _parse_yaml_scalar(v_clean)
            else:
                if i < len(lines) and lines[i][0] > base_indent:
                    child, i = _parse_block(i, lines[i][0])
                    mapping[key] = child
                else:
                    mapping[key] = {}
        return mapping, i

    parsed, _ = _parse_block(0, lines[0][0] if lines else 0)
    return parsed if isinstance(parsed, dict) else {"data": parsed}


def load_compound_kb(kb_dir: Path = DEFAULT_KB_DIR) -> dict[str, Any]:
    """Load Every.to COMPOUND YAML knowledge base at 0 LLM tokens."""
    kb: dict[str, Any] = {"kb_dir": str(kb_dir), "files_loaded": []}
    for name in ("hooks_winning.yaml", "qa_failure_lessons.yaml", "persona_playbooks.yaml", "platform_rules.yaml"):
        fp = kb_dir / name
        if fp.is_file():
            kb[fp.stem] = load_yaml_file(fp)
            kb["files_loaded"].append(name)
    return kb


@dataclass
class RalphFreshContextSpec:
    """Bounded 0k fresh micro-loop context for strictly ONE bead + ONE round."""

    bead_id: str
    round_index: int
    context_reset_to_0k: bool
    target_resource: str
    eligible_personas: list[str]
    retired_personas: list[str]
    frozen_personas: list[str]
    andromeda_max_cosine: float
    min_duration_sec: float
    min_jar_visible_sec: float
    above_fold_max_chars: int
    banned_dm_phrases: list[str]
    banned_fda_terms: list[str]
    sofia_forbidden_tags: list[str]
    prior_round_feedback: list[str]
    estimated_context_tokens: int


def _build_fresh_0k_context(
    bead: dict[str, Any],
    kb: dict[str, Any],
    genome: dict[str, Any],
    *,
    round_index: int,
    prior_feedback: list[str],
) -> RalphFreshContextSpec:
    pr = kb.get("platform_rules") or {}
    qa_lessons = (kb.get("qa_failure_lessons") or {}).get("lessons") or []
    pp = kb.get("persona_playbooks") or {}

    banned_dm: list[str] = []
    banned_fda: list[str] = []
    for lesson in qa_lessons:
        if isinstance(lesson, dict):
            if lesson.get("id") == "bio150_no_dm_bait_lock":
                banned_dm = [str(x) for x in (lesson.get("banned_phrases") or [])]
            elif lesson.get("id") == "fda_ftc_zero_medical_claims":
                banned_fda = [str(x) for x in (lesson.get("banned_claim_terms") or [])]

    retired = sorted(
        set(RETIRED_SET)
        | {str(x).lower() for x in (pp.get("retired_personas") or [])}
        | {str(x).lower() for x in ((genome.get("hard_locks") or {}).get("retired_personas") or [])}
    )
    frozen = sorted(
        set(FROZEN_PERSONAS)
        | {str(x).lower() for x in ((genome.get("hard_locks") or {}).get("frozen_personas") or [])}
    )
    eligible = [p for p in ACTIVE_FB_PAGES if p not in retired and p not in frozen]

    hard_locks = genome.get("hard_locks") or {}
    andromeda_cfg = pr.get("andromeda_retrieval_diversity") or {}
    bio_cfg = pr.get("bio_150_economics") or {}
    persona_locks = pr.get("persona_and_experiment_locks") or {}

    spec = RalphFreshContextSpec(
        bead_id=str(bead.get("id") or "bead_unknown"),
        round_index=round_index,
        context_reset_to_0k=True,
        target_resource=str(bead.get("resource") or "block7-schedule"),
        eligible_personas=eligible,
        retired_personas=retired,
        frozen_personas=frozen,
        andromeda_max_cosine=float(
            hard_locks.get("andromeda_max_cosine")
            or andromeda_cfg.get("max_cosine_similarity")
            or ANDROMEDA_COSINE_MAX_DEFAULT
        ),
        min_duration_sec=float(hard_locks.get("min_duration_sec") or 14.5),
        min_jar_visible_sec=float(hard_locks.get("min_jar_visible_sec") or 10.0),
        above_fold_max_chars=int(
            hard_locks.get("caption_above_fold_max_chars") or bio_cfg.get("caption_above_fold_max_chars") or 110
        ),
        banned_dm_phrases=banned_dm or ["Comenta PRECIO", "Comment LINK", "Comenta LINK"],
        banned_fda_terms=banned_fda or ["cures diabetes", "lowers blood sugar", "burns belly fat"],
        sofia_forbidden_tags=[str(x) for x in (persona_locks.get("sofia_forbidden_hashtags") or ["#higgsfield"])],
        prior_round_feedback=list(prior_feedback),
        estimated_context_tokens=0,
    )
    spec.estimated_context_tokens = max(120, len(json.dumps(asdict(spec))) // 4)
    return spec


# Structurally distinct creative blueprints across the 5 Andromeda pillars
_PILLAR_TEMPLATES: list[dict[str, Any]] = [
    {
        "pillar": "fooh_visual_shock",
        "persona": "grace",
        "language": "en-US",
        "setting": "Macro sunlit marble kitchen island with oversized crystalline sugar cubes toppling",
        "opening_frame": "Wide IMAX macro dolly-in as two ruby Rootation gummies knock over a giant sugar cube tower",
        "hook": "Giant sugar cubes crash onto the counter while two zero-sugar red gummies stand untouched.",
        "body": "Root-ay-shun Berberine Gummies pack 500mg Berberine and Ceylon Cinnamon with 0g sugar for calm 9 PM snack discipline.",
        "cta": "Tap the link in my bio for the official red jar of Rootation Berberine Gummies.",
        "hashtags": ["#EveningRoutine", "#ZeroSugarGummies", "#Rootation"],
        "flow_credits": 24,
    },
    {
        "pillar": "label_audit_proof",
        "persona": "elena",
        "language": "es-US",
        "setting": "Hospital nurse breakroom stainless table under bright fluorescent shift lighting",
        "opening_frame": "Close-up rotation of the back nutrition label highlighting 0g Total Sugars and 500mg Berberine",
        "hook": "Antes de comprar otra gomita dulce en turno de noche, gira el frasco y revisa los gramos de azúcar.",
        "body": "Rootation Berberine Gummies trae cero azúcar añadida, 500mg de berberina y canela de Ceilán en mi rutina real de turno.",
        "cta": "Revisa la etiqueta oficial en el enlace directo de mi bio.",
        "hashtags": ["#RutinaDeTurno", "#CeroAzucar", "#Rootation"],
        "flow_credits": 24,
    },
    {
        "pillar": "skeptic_to_buyer",
        "persona": "hector",
        "language": "es-US",
        "setting": "Semi-truck cab dashboard at sunset rest stop with thermos and official red jar",
        "opening_frame": "Over-the-shoulder cab interior shot tossing gas-station candy wrapper aside for red jar",
        "hook": "En carretera me burlaba de cualquier gomita hasta que el antojo nocturno me alcanzaba en cada parada.",
        "body": "Dos gomitas de Rootation Berberine Gummies con cero azúcar acompañan mi cena en ruta con claridad total en la etiqueta.",
        "cta": "Enlace directo del frasco rojo en mi bio para verlo hoy.",
        "hashtags": ["#VidaEnRuta", "#HabitosReales", "#Rootation"],
        "flow_credits": 24,
    },
    {
        "pillar": "avatar_confessional",
        "persona": "sofia",
        "language": "es-US",
        "setting": "Warm evening dining table with homemade dinner plate and clear front-facing official red jar",
        "opening_frame": "Eye-level confessional pouring herbal tea beside the unwarped red Rootation jar",
        "hook": "Cambié el postre nocturno de las 9 PM por dos gomitas sin azúcar justo después de cenar en casa.",
        "body": "Con Rootation Berberine Gummies mantengo mi rutina vespertina simple, sin sabor empalagoso y con 500mg de berberina.",
        "cta": "2 gomitas cero azúcar con mi cena — enlace directo en mi bio.",
        "hashtags": ["#RutinaNocturna", "#BienestarDiario", "#Rootation"],
        "flow_credits": 24,
    },
    {
        "pillar": "pure_tof_hybrid",
        "persona": "denise",
        "language": "en-US",
        "setting": "Busy suburban pantry shelf at 8:45 PM with cookie jar pushed to the back corner",
        "opening_frame": "Hand reaches toward pantry cookies, pauses mid-air, pivots cleanly to official red gummy jar",
        "hook": "Watching my pantry hand reach for cookies at 8:45 PM made me redesign my entire night shelf.",
        "body": "Now I keep Root-ay-shun Berberine Gummies front and center with 0g sugar and crisp Ceylon Cinnamon flavor.",
        "cta": "Exact zero-sugar red jar is linked right in my bio.",
        "hashtags": ["#NightRoutine", "#PantrySwap", "#Rootation"],
        "flow_credits": 24,
    },
]


def generate_variants(
    ctx: RalphFreshContextSpec,
    *,
    num_variants: int = 3,
    inject_failure: str | None = None,
) -> list[dict[str, Any]]:
    """Deterministic creative variant synthesizer (bounded by Ralph 0k context & prior round feedback)."""
    variants: list[dict[str, Any]] = []
    # Rotate pillar offset on retry rounds so Andromeda collisions self-repair cleanly!
    offset = ctx.round_index * 2

    for idx in range(num_variants):
        tpl = dict(_PILLAR_TEMPLATES[(idx + offset) % len(_PILLAR_TEMPLATES)])
        persona = tpl["persona"]
        if persona not in ctx.eligible_personas:
            persona = ctx.eligible_personas[idx % len(ctx.eligible_personas)]

        variant: dict[str, Any] = {
            "variant_id": f"{ctx.bead_id}_r{ctx.round_index}_v{idx + 1}",
            "bead_id": ctx.bead_id,
            "round_index": ctx.round_index,
            "persona": persona,
            "language": tpl["language"],
            "pillar": tpl["pillar"],
            "hook": tpl["hook"],
            "spoken_script": f"{tpl['hook']} {tpl['body']} {tpl['cta']}",
            "caption_above_fold": tpl["cta"],
            "hashtags": list(tpl["hashtags"]),
            "duration_sec": 16.0,
            "jar_visible_sec": 11.5,
            "audio_spec": {
                "sample_rate_hz": 48000,
                "target_lufs": -14.0,
                "speech_tail_pad_ms": 300,
                "cold_start_silence_sec": 0.12,
            },
            "visual_meta": {
                "setting": tpl["setting"],
                "opening_frame": tpl["opening_frame"],
                "formula": f"wave3_{tpl['pillar']}_r{ctx.round_index}",
                "official_jar_ref": "plans/flow_refs/01_Rootation_Jar_Official.jpg",
            },
            "flow_credits_est": tpl["flow_credits"],
            "publish_flags": {
                "meta_ai_label": True,
                "ig_crosspost": False,
                "bio_150_only": True,
            },
        }

        # Controlled fault injection for deterministic self-repair & circuit-breaker verification
        if inject_failure == "andromeda_clone_once" and ctx.round_index == 0 and idx == 1:
            # Make variant 1 verbatim clone of variant 0 on round 0; round 1 repairs!
            prev = variants[0]
            variant["hook"] = prev["hook"]
            variant["spoken_script"] = prev["spoken_script"]
            variant["pillar"] = prev["pillar"]
            variant["visual_meta"] = dict(prev["visual_meta"])
        elif inject_failure == "andromeda_clone_persistent" and idx == 1:
            prev = variants[0]
            variant["hook"] = prev["hook"]
            variant["spoken_script"] = prev["spoken_script"]
            variant["pillar"] = prev["pillar"]
            variant["visual_meta"] = dict(prev["visual_meta"])
        elif inject_failure == "qa_dm_bait_once" and ctx.round_index == 0 and idx == 0:
            variant["caption_above_fold"] = "Comenta PRECIO para recibir el enlace."
        elif inject_failure == "qa_fda_persistent" and idx == 0:
            variant["spoken_script"] += " This gummy cures diabetes and lowers blood sugar overnight."
        elif inject_failure == "qa_short_duration_persistent" and idx == 0:
            variant["duration_sec"] = 9.3  # Carlos vampire duration trap

        variants.append(variant)
    return variants


def run_qa_gate(variants: list[dict[str, Any]], ctx: RalphFreshContextSpec) -> dict[str, Any]:
    """Deterministic Tier-0 Pre-Ship Spec QA Gate grounded in COMPOUND KB + Hard Locks."""
    issues: list[dict[str, Any]] = []

    for v in variants:
        vid = v["variant_id"]
        persona = str(v.get("persona") or "").strip().lower()
        script = str(v.get("spoken_script") or "")
        caption = str(v.get("caption_above_fold") or "")
        tags = [str(t).lower() for t in (v.get("hashtags") or [])]
        combined_low = f"{script} {caption} {' '.join(tags)}".lower()

        if persona in ctx.retired_personas:
            issues.append({"variant_id": vid, "code": "NO_MAYA_VIOLATION", "detail": f"Retired persona '{persona}'"})
        if persona in ctx.frozen_personas:
            issues.append({"variant_id": vid, "code": "MARISOL_FREEZE_VIOLATION", "detail": f"Frozen persona '{persona}'"})
        if persona == "sofia":
            for bad_tag in ctx.sofia_forbidden_tags:
                if bad_tag.lower() in tags or bad_tag.lower() in combined_low:
                    issues.append({"variant_id": vid, "code": "SOFIA_FORBIDDEN_TAG", "detail": bad_tag})

        for dm_phrase in ctx.banned_dm_phrases:
            if dm_phrase.lower() in combined_low:
                issues.append({"variant_id": vid, "code": "BIO150_DM_BAIT_FORBIDDEN", "detail": dm_phrase})

        for fda_term in ctx.banned_fda_terms:
            if fda_term.lower() in combined_low:
                issues.append({"variant_id": vid, "code": "FDA_FTC_MEDICAL_CLAIM", "detail": fda_term})

        if BLOCKED_URL_RE.search(combined_low):
            issues.append({"variant_id": vid, "code": "ZERO_CLICK_URL_EMBED", "detail": "Blocked affiliate URL in spec"})

        if len(caption) > ctx.above_fold_max_chars:
            issues.append(
                {
                    "variant_id": vid,
                    "code": "CAPTION_ABOVE_FOLD_EXCEEDED",
                    "detail": f"{len(caption)} > {ctx.above_fold_max_chars}",
                }
            )

        dur = float(v.get("duration_sec") or 0.0)
        if dur < ctx.min_duration_sec:
            issues.append(
                {"variant_id": vid, "code": "CARLOS_VAMPIRE_DURATION_FLOOR", "detail": f"{dur}s < {ctx.min_duration_sec}s"}
            )

        jar_s = float(v.get("jar_visible_sec") or 0.0)
        if jar_s < ctx.min_jar_visible_sec:
            issues.append(
                {"variant_id": vid, "code": "RED_JAR_VISIBILITY_FLOOR", "detail": f"{jar_s}s < {ctx.min_jar_visible_sec}s"}
            )

        if "rootation" not in combined_low and "root-ay-shun" not in combined_low:
            issues.append(
                {
                    "variant_id": vid,
                    "code": "WHISPER_PHONETIC_BRAND_MISSING",
                    "detail": "Missing crisp Rootation / Root-ay-shun pronunciation cue",
                }
            )

        audio = v.get("audio_spec") or {}
        if int(audio.get("sample_rate_hz", 0)) != 48000 or int(audio.get("speech_tail_pad_ms", 0)) < 250:
            issues.append({"variant_id": vid, "code": "AUDIO_SPEC_VIOLATION", "detail": str(audio)})

    return {
        "ok": len(issues) == 0,
        "verdict": "PASS" if len(issues) == 0 else "REJECT",
        "issue_count": len(issues),
        "issues": issues,
    }


def _read_beads(path: Path) -> list[dict[str, Any]]:
    beads: list[dict[str, Any]] = []
    if not path.is_file():
        return beads
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                beads.append(obj)
        except Exception:
            continue
    return beads


def _write_beads_atomic(path: Path, beads: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".jsonl.tmp")
    tmp.write_text(
        "\n".join(json.dumps(b, ensure_ascii=False) for b in beads) + ("\n" if beads else ""),
        encoding="utf-8",
    )
    os.replace(tmp, path)


def _append_failure_regression(
    regressions_path: Path,
    *,
    bead: dict[str, Any],
    failed_stage: str,
    reason_codes: list[str],
    failing_payload: Any,
) -> dict[str, Any]:
    regressions_path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(
        f"{bead.get('id')}|{failed_stage}|{','.join(sorted(set(reason_codes)))}".encode("utf-8")
    ).hexdigest()[:10]
    entry = {
        "id": f"reg_ralph_{digest}",
        "kind": "ralph_factory_regression",
        "bead_id": bead.get("id"),
        "failed_stage": failed_stage,
        "reason_codes": sorted(set(reason_codes)),
        "expected_gate_verdict": "REJECT",
        "failing_sample": failing_payload,
        "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    with regressions_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def execute_blueprint_for_bead(
    *,
    beads_path: Path,
    lock_dir: Path,
    out_dir: Path,
    kb_dir: Path = DEFAULT_KB_DIR,
    genome_path: Path = DEFAULT_GENOME_PATH,
    corpus_plan_path: Path = DEFAULT_CORPUS_PLAN,
    regressions_path: Path = DEFAULT_REGRESSIONS_OUT,
    bead_id: str | None = None,
    owner: str = "ralph_factory_worker",
    num_variants: int = 3,
    max_repair_rounds: int = MAX_REPAIR_ROUNDS,
    inject_failure: str | None = None,
    simulate_stale_lock: bool = False,
) -> dict[str, Any]:
    """Run one complete deterministic 6-stage Stripe Blueprint + Ralph 0k micro-loop cycle."""
    transitions: list[dict[str, Any]] = []

    def _log_stage(stage: str, status: str, detail: dict[str, Any]) -> None:
        transitions.append(
            {
                "stage": stage,
                "status": status,
                "ts_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "detail": detail,
            }
        )

    beads = _read_beads(beads_path)
    selected_idx = -1
    for i, b in enumerate(beads):
        if bead_id and b.get("id") == bead_id:
            selected_idx = i
            break
    if selected_idx < 0 and not bead_id:
        # Prefer HQ2 / creative / schedule open beads first
        for i, b in enumerate(beads):
            if b.get("status") == "open" and b.get("owner_hq") in ("HQ2", "HQ5", "HQ3"):
                selected_idx = i
                break
        if selected_idx < 0:
            for i, b in enumerate(beads):
                if b.get("status") == "open":
                    selected_idx = i
                    break

    if selected_idx < 0:
        return {"ok": False, "status": "NO_READY_BEAD", "transitions": transitions}

    bead = dict(beads[selected_idx])
    resource = str(bead.get("resource") or "block7-schedule")
    if resource not in MANAGED_RESOURCES:
        resource = "block7-schedule"

    # Optional crash/lock recovery proof: seed an expired stale lock from a crashed worker
    if simulate_stale_lock:
        lock_dir.mkdir(parents=True, exist_ok=True)
        meta_file = lock_dir / f"{resource}.lock.json"
        meta_file.write_text(
            json.dumps(
                {
                    "resource": resource,
                    "owner": "crashed_worker_dead_pid",
                    "pid": 999999,
                    "purpose": "simulated_crash_stale_lock",
                    "acquired_at_ts": time.time() - 600.0,
                    "expires_at_ts": time.time() - 60.0,
                    "ttl_sec": 300.0,
                }
            ),
            encoding="utf-8",
        )

    # STAGE 1: CLAIM_BEAD (Atomic Refinery lock)
    rc_lock, lock_info = acquire_lock(
        lock_dir,
        resource,
        owner=owner,
        ttl_sec=180.0,
        purpose=f"stripe_ralph_factory:{bead['id']}",
    )
    if rc_lock != 0:
        _log_stage("CLAIM_BEAD", "BLOCKED_LOCK_CONTENTION", lock_info)
        return {
            "ok": False,
            "status": "LOCK_CONTENTION",
            "bead_id": bead["id"],
            "lock_info": lock_info,
            "transitions": transitions,
        }

    bead["status"] = "in_progress"
    bead["claimed_by"] = owner
    beads[selected_idx] = bead
    _write_beads_atomic(beads_path, beads)
    _log_stage(
        "CLAIM_BEAD",
        "OK",
        {
            "bead_id": bead["id"],
            "resource": resource,
            "recovered_stale_lock": bool(lock_info.get("recovered_stale", False)),
        },
    )

    try:
        # STAGE 2: LOAD_COMPOUND_KB
        kb = load_compound_kb(kb_dir)
        genome = json.loads(genome_path.read_text(encoding="utf-8")) if genome_path.is_file() else {}
        existing_corpus = load_candidates_from_plan_json(corpus_plan_path) if corpus_plan_path.is_file() else []
        _log_stage(
            "LOAD_COMPOUND_KB",
            "OK",
            {
                "kb_files_loaded": kb["files_loaded"],
                "genome_version": genome.get("genome_version"),
                "corpus_refs_loaded": len(existing_corpus),
            },
        )

        # RALPH 0k MICRO-LOOP (Initial attempt + up to `max_repair_rounds` fresh 0k retries)
        prior_feedback: list[str] = []
        final_variants: list[dict[str, Any]] = []
        final_andromeda: dict[str, Any] = {}
        final_qa: dict[str, Any] = {}
        rounds_executed = 0
        failed_stage = ""
        last_reason_codes: list[str] = []

        for round_idx in range(max_repair_rounds + 1):
            rounds_executed = round_idx + 1
            ctx = _build_fresh_0k_context(
                bead,
                kb,
                genome,
                round_index=round_idx,
                prior_feedback=prior_feedback,
            )

            # STAGE 3: GENERATE_VARIANTS (Fresh 0k bounded spec)
            variants = generate_variants(ctx, num_variants=num_variants, inject_failure=inject_failure)
            _log_stage(
                "GENERATE_VARIANTS",
                "OK",
                {
                    "round": round_idx,
                    "context_reset_to_0k": ctx.context_reset_to_0k,
                    "estimated_context_tokens": ctx.estimated_context_tokens,
                    "variant_count": len(variants),
                    "pillars": [v["pillar"] for v in variants],
                },
            )

            # STAGE 4: ANDROMEDA_DIVERSITY_GATE
            cand_objs = [
                CreativeCandidate(
                    item_id=v["variant_id"],
                    persona=v["persona"],
                    language=v["language"],
                    pillar=v["pillar"],
                    text=v["spoken_script"],
                    visual_meta=v["visual_meta"],
                )
                for v in variants
            ]
            andromeda_res = evaluate_batch(
                cand_objs,
                existing_corpus=existing_corpus,
                max_cosine=ctx.andromeda_max_cosine,
            )
            final_andromeda = andromeda_res
            if not andromeda_res["ok"]:
                codes = [
                    str(r.get("reject_code") or "ANDROMEDA_REJECT")
                    for r in andromeda_res["results"]
                    if r["verdict"] != "PASS"
                ]
                failed_stage = "ANDROMEDA_DIVERSITY_GATE"
                last_reason_codes = codes
                prior_feedback = [f"round_{round_idx}:ANDROMEDA_REJECT:{','.join(codes)}"]
                _log_stage(
                    "ANDROMEDA_DIVERSITY_GATE",
                    "REJECT_RETRY" if round_idx < max_repair_rounds else "REJECT_CIRCUIT_OPEN",
                    {"round": round_idx, "rejected_count": andromeda_res["rejected_count"], "codes": codes},
                )
                continue

            _log_stage(
                "ANDROMEDA_DIVERSITY_GATE",
                "PASS",
                {
                    "round": round_idx,
                    "passed_count": andromeda_res["passed_count"],
                    "max_observed_cosine": max(
                        (r["max_cosine_sim"] for r in andromeda_res["results"]), default=0.0
                    ),
                },
            )

            # STAGE 5: QA_GATE
            qa_res = run_qa_gate(variants, ctx)
            final_qa = qa_res
            if not qa_res["ok"]:
                codes = [str(iss["code"]) for iss in qa_res["issues"]]
                failed_stage = "QA_GATE"
                last_reason_codes = codes
                prior_feedback = [f"round_{round_idx}:QA_REJECT:{','.join(codes)}"]
                _log_stage(
                    "QA_GATE",
                    "REJECT_RETRY" if round_idx < max_repair_rounds else "REJECT_CIRCUIT_OPEN",
                    {"round": round_idx, "issue_count": qa_res["issue_count"], "codes": codes},
                )
                continue

            _log_stage("QA_GATE", "PASS", {"round": round_idx, "issue_count": 0})
            final_variants = variants
            break

        if not final_variants:
            # STRIPE CIRCUIT BREAKER OPEN -> append runnable regression + mark blocked
            reg_entry = _append_failure_regression(
                regressions_path,
                bead=bead,
                failed_stage=failed_stage,
                reason_codes=last_reason_codes,
                failing_payload={"round_feedback": prior_feedback, "andromeda": final_andromeda, "qa": final_qa},
            )
            bead["status"] = "circuit_breaker_open"
            bead["last_failure_stage"] = failed_stage
            bead["last_failure_codes"] = last_reason_codes
            beads[selected_idx] = bead
            _write_beads_atomic(beads_path, beads)
            return {
                "ok": False,
                "status": "CIRCUIT_BREAKER_OPEN",
                "bead_id": bead["id"],
                "rounds_executed": rounds_executed,
                "max_repair_rounds": max_repair_rounds,
                "failed_stage": failed_stage,
                "reason_codes": last_reason_codes,
                "regression_appended": reg_entry,
                "transitions": transitions,
                "lock_recovered_stale": bool(lock_info.get("recovered_stale", False)),
            }

        # STAGE 6: EMIT_SHIP_BUNDLE
        out_dir.mkdir(parents=True, exist_ok=True)
        bundle_path = out_dir / f"ship_bundle_{bead['id']}.json"
        bundle = {
            "schema_version": "hq2_stripe_ralph_ship_bundle.v1",
            "emitted_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "bead_id": bead["id"],
            "resource": resource,
            "rounds_executed": rounds_executed,
            "kb_files_used": kb["files_loaded"],
            "genome_version": genome.get("genome_version"),
            "variants": final_variants,
            "andromeda_gate": final_andromeda,
            "qa_gate": final_qa,
            "hard_lock_attestation": {
                "zero_maya": True,
                "marisol_freeze_preserved": True,
                "zero_click_external_http": True,
                "clipboard_untouched": True,
            },
        }
        tmp_bundle = bundle_path.with_suffix(".json.tmp")
        tmp_bundle.write_text(json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_bundle, bundle_path)

        bead["status"] = "ship_bundle_ready"
        bead["ship_bundle_path"] = str(bundle_path)
        beads[selected_idx] = bead
        _write_beads_atomic(beads_path, beads)
        _log_stage(
            "EMIT_SHIP_BUNDLE",
            "OK",
            {"bundle_path": str(bundle_path), "variants_shipped": len(final_variants)},
        )

        return {
            "ok": True,
            "status": "SHIP_BUNDLE_EMITTED",
            "bead_id": bead["id"],
            "resource": resource,
            "rounds_executed": rounds_executed,
            "bundle_path": str(bundle_path),
            "variants_shipped": len(final_variants),
            "lock_recovered_stale": bool(lock_info.get("recovered_stale", False)),
            "transitions": transitions,
            "stages_completed": [t["stage"] for t in transitions if t["status"] in ("OK", "PASS")],
        }
    finally:
        release_lock(lock_dir, resource, owner=owner)
        _, post_st = status_locks(lock_dir, resource=resource)
        _log_stage(
            "LOCK_RELEASE",
            "OK",
            {"resource": resource, "post_release_state": post_st["resources"][resource]["state"]},
        )


def main() -> int:
    ap = argparse.ArgumentParser(
        description="HQ-2 Stripe Blueprint + Ralph 0k Overnight Creative Factory (Station v2)"
    )
    ap.add_argument("--beads", type=Path, default=DEFAULT_BEADS_PATH)
    ap.add_argument("--bead-id", default=None)
    ap.add_argument("--kb-dir", type=Path, default=DEFAULT_KB_DIR)
    ap.add_argument("--genome", type=Path, default=DEFAULT_GENOME_PATH)
    ap.add_argument("--corpus-plan", type=Path, default=DEFAULT_CORPUS_PLAN)
    ap.add_argument("--out-dir", type=Path, default=REPO_ROOT / "scratch" / "lauren_tan_upgrade" / "ralph_bundles")
    ap.add_argument("--regressions-out", type=Path, default=DEFAULT_REGRESSIONS_OUT)
    ap.add_argument("--variants", type=int, default=3)
    ap.add_argument("--max-repair-rounds", type=int, default=MAX_REPAIR_ROUNDS)
    ap.add_argument("--dry-run", action="store_true", help="Run against isolated temp copy of station_beads.jsonl")
    ap.add_argument("--simulate-stale-lock", action="store_true", help="Verify stale-TTL crash lock recovery")
    ap.add_argument(
        "--inject-failure",
        choices=[
            "andromeda_clone_once",
            "andromeda_clone_persistent",
            "qa_dm_bait_once",
            "qa_fda_persistent",
            "qa_short_duration_persistent",
        ],
        default=None,
    )
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.dry_run:
        with tempfile.TemporaryDirectory(prefix="ralph_factory_dryrun_") as tmp_s:
            tmp_dir = Path(tmp_s)
            work_beads = tmp_dir / "station_beads.jsonl"
            shutil.copy2(args.beads, work_beads)
            work_locks = tmp_dir / "refinery_locks"
            work_bundles = tmp_dir / "bundles"
            work_regs = tmp_dir / "regressions.jsonl"
            result = execute_blueprint_for_bead(
                beads_path=work_beads,
                lock_dir=work_locks,
                out_dir=work_bundles,
                kb_dir=args.kb_dir,
                genome_path=args.genome,
                corpus_plan_path=args.corpus_plan,
                regressions_path=work_regs,
                bead_id=args.bead_id,
                num_variants=args.variants,
                max_repair_rounds=args.max_repair_rounds,
                inject_failure=args.inject_failure,
                simulate_stale_lock=args.simulate_stale_lock,
            )
            result["dry_run_production_queue_pristine"] = True
            # Embed emitted bundle summary before temp dir cleans up
            if result.get("ok") and result.get("bundle_path"):
                bp = Path(result["bundle_path"])
                if bp.is_file():
                    result["emitted_bundle_preview"] = json.loads(bp.read_text(encoding="utf-8"))
    else:
        result = execute_blueprint_for_bead(
            beads_path=args.beads,
            lock_dir=REPO_ROOT / "scratch" / "refinery_locks",
            out_dir=args.out_dir,
            kb_dir=args.kb_dir,
            genome_path=args.genome,
            corpus_plan_path=args.corpus_plan,
            regressions_path=args.regressions_out,
            bead_id=args.bead_id,
            num_variants=args.variants,
            max_repair_rounds=args.max_repair_rounds,
            inject_failure=args.inject_failure,
            simulate_stale_lock=args.simulate_stale_lock,
        )
        result["dry_run_production_queue_pristine"] = False

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(
            f"STRIPE+RALPH FACTORY {result['status']} | bead={result.get('bead_id')} "
            f"| rounds={result.get('rounds_executed')} | stale_lock_recovered={result.get('lock_recovered_stale')}"
        )
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
