"""Pure-Python Yamaha .STY/.PRS/.BCS/.PCS to Casio .AC7 conversion service.

Wraps vendored MIT services.y2c modules + Tone-Mutant ctx_tables + ac7_service (zero Qt imports).
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

from constants.constants import CTX_700_800
from services.ac7_service import (
    abbreviate_rhythm_name,
    adapt_variations_for_2var,
    edit_ac7_metadata,
    load_ac7,
    remap_ac7_tones,
    sanitize_fat_filename,
    save_ac7,
    split_4var_ac7,
)
from services.ctx_tables import (
    DRUM_BANK,
    MAX_AC7_BYTES,
    build_y2c_tone_table,
    get_instruments_for_model,
    get_model_spec,
    is_dsp_tone,
    lookup_instrument,
    map_tone_to_model,
)
from services.remap_table_service import (
    RemapTable,
    apply_velocity_boost,
    load_default_remap_table,
)
from services.y2c import ac7 as y2c_ac7
from services.y2c import convert, drummap, ir, tonemap, yamaha

logger = logging.getLogger(__name__)


def _resolve_maps_dir() -> Path:
    try:
        from utils.utils import resource_path
        p = Path(resource_path("services/y2c/maps"))
        if p.is_dir():
            return p
    except Exception as exc:
        logger.debug("Fallback y2c maps path resolution: %s", exc)
    return Path(__file__).resolve().parent / "y2c" / "maps"


def _resolve_resource(rel_path: str) -> Path:
    try:
        from utils.utils import resource_path
        p = Path(resource_path(rel_path))
        if p.exists():
            return p
    except Exception as exc:
        logger.debug("Fallback resource resolution for %s: %s", rel_path, exc)
    return Path(__file__).resolve().parents[1] / rel_path


MAPS_DIR = _resolve_maps_dir()
_PSR_VOICES_PATH = _resolve_resource("constants/yamaha_psr_ctx_voices.json")
_EFFECT_PROFILES_PATH = _resolve_resource("constants/ctx_effect_profiles.json")
_PSR_VOICES_CACHE: Optional[dict] = None
_EFFECT_PROFILES_CACHE: Optional[dict] = None

DRUM_MAP_CHOICES = (
    "auto-kit",
    "yamaha-xg-ctx",
    "yamaha-brush-ctx",
    "yamaha-elec-dance-ctx",
    "yamaha-orch-ctx",
    "yamaha-latin-perc-ctx",
    "twokit-std-latin",
    "identity",
    "ctx-oriental",
    "persian",
)
DRUM_QUANTIZE_CHOICES = ("none", "1/16", "1/32")
CHORD_FIX_CHOICES = ("casm-7th", "maj7-to-maj", "maj7-drop", "none")
VARIATION_MODES = ("v1_v2", "v3_v4", "v1_v4", "split", "all_4var")
EFFECT_PROFILE_CHOICES = ("auto", "none", "ballad", "latin", "rock", "dance", "jazz", "pop")

_LATIN_PERC_KEYS = frozenset({
    54, 56, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 73, 74, 75, 76, 77, 82
})

# Official Yamaha XG/PSR drum kit program (0-based, MSB=127) -> Casio CT-X Bank 120 program.
YAMAHA_TO_CTX_DRUM_KIT: Dict[int, int] = {
    0: 0,     # Standard Kit 1 -> Standrd1
    1: 1,     # Standard Kit 2 -> Standrd2
    8: 8,     # Room Kit       -> Room Set
    16: 16,   # Power Kit      -> PowerSet
    17: 17,   # Rock Kit       -> Rock Set
    24: 24,   # Electronic Kit -> Elec.Set
    25: 25,   # Analog Kit     -> DrmMchn1
    27: 27,   # Dance Kit      -> Dance 2
    32: 32,   # Jazz Kit       -> Jazz Set
    40: 40,   # Brush Kit      -> BrushSet
    48: 48,   # Orchestra Kit  -> Orch.Set
    58: 25,   # T8 Kit (TR-808) -> DrmMchn1
    59: 30,   # T9 Kit (TR-909) -> DrmMchn2
    64: 26,   # House Kit      -> Dance 1
    80: 1,    # PSR-463 Studio/Live Std -> Standrd2
    87: 16,   # Power Kit alt  -> PowerSet
    112: 27,  # Dance Kit alt  -> Dance 2
    126: 51,  # China Kit 2    -> ChinaSet
}

# Yamaha World/SFX Drum Kits (MSB=126) -> Casio CT-X Bank 120 program.
YAMAHA_MSB126_TO_CTX_DRUM_KIT: Dict[int, int] = {
    0: 0,     # SFX Kit 1      -> Standrd1
    1: 0,     # SFX Kit 2      -> Standrd1
    36: 52,   # Arabic Kit     -> ArabicSt
    39: 54,   # Indian Kit 1   -> IndianSt
    40: 49,   # Cuban Kit      -> LatinSt1
    114: 54,  # Indian Kit 2   -> IndianSt
    124: 51,  # China Kit 1    -> ChinaSet
}


def load_psr_voice_table() -> dict:
    global _PSR_VOICES_CACHE
    if _PSR_VOICES_CACHE is None:
        if _PSR_VOICES_PATH.is_file():
            try:
                _PSR_VOICES_CACHE = json.loads(_PSR_VOICES_PATH.read_text(encoding="utf-8"))
            except Exception:
                _PSR_VOICES_CACHE = {"voices": {}, "gm_fallback_aix": {}}
        else:
            _PSR_VOICES_CACHE = {"voices": {}, "gm_fallback_aix": {}}
    return _PSR_VOICES_CACHE


def load_effect_profiles() -> Dict[str, dict]:
    global _EFFECT_PROFILES_CACHE
    if _EFFECT_PROFILES_CACHE is None:
        if _EFFECT_PROFILES_PATH.is_file():
            try:
                data = json.loads(_EFFECT_PROFILES_PATH.read_text(encoding="utf-8"))
                _EFFECT_PROFILES_CACHE = data.get("profiles", {})
            except Exception:
                _EFFECT_PROFILES_CACHE = {}
        else:
            _EFFECT_PROFILES_CACHE = {}
    return _EFFECT_PROFILES_CACHE


def map_yamaha_drum_kit(
    msb: int,
    lsb: int,
    prog: int,
    target_model: str = CTX_700_800,
) -> tuple[int, int, str]:
    """Map a Yamaha drum/percussion voice (msb, lsb, prog) to a valid Casio CT-X (bank, program, name)."""
    msb_i, prog_i = int(msb), int(prog)
    if msb_i == 0:
        mapped = map_tone_to_model(0, prog_i, target_model)
        return mapped.dst_bank, mapped.dst_program, mapped.dst_name
    if msb_i == 126:
        dst_prog = YAMAHA_MSB126_TO_CTX_DRUM_KIT.get(prog_i, 0)
    else:
        dst_prog = YAMAHA_TO_CTX_DRUM_KIT.get(prog_i, 0)
    inst = lookup_instrument(target_model, DRUM_BANK, dst_prog)
    if inst is not None:
        return DRUM_BANK, inst.program, inst.name
    fallback = lookup_instrument(target_model, DRUM_BANK, 0)
    return DRUM_BANK, 0, (fallback.name if fallback is not None else "Standrd1")


@dataclass
class ConversionResult:
    output_paths: List[str] = field(default_factory=list)
    preview_midi_path: Optional[str] = None
    sizes_bytes: Dict[str, int] = field(default_factory=dict)
    tone_mappings: List[dict] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    log_lines: List[str] = field(default_factory=list)
    promoted_elements: List[str] = field(default_factory=list)
    casm_notes: List[str] = field(default_factory=list)


@dataclass
class BatchStyResult:
    source_folder: str
    output_dir: str
    converted_files: List[dict] = field(default_factory=list)
    skipped_duplicates: List[tuple] = field(default_factory=list)
    errors: List[tuple] = field(default_factory=list)
    cancelled: bool = False
    report_txt_path: Optional[str] = None
    report_json_path: Optional[str] = None


STY_EXTENSIONS = {".sty", ".prs", ".bcs", ".pcs"}


def promote_missing_core_elements(
    rhythm: ir.Rhythm,
    target_model: str = CTX_700_800,
    variation_mode: str = "v1_v2",
) -> List[str]:
    """Promote fallback sections into missing core slots so Intro/Ending/Var2 are never silently lost."""
    notes: List[str] = []
    if "Intro1" not in rhythm.elements:
        donor = next((k for k in ("Intro2", "Intro3", "Intro4") if k in rhythm.elements), None)
        if donor is not None:
            el = copy.deepcopy(rhythm.elements[donor])
            el.name = "Intro1"
            rhythm.elements["Intro1"] = el
            notes.append(f"Promoted {donor} -> Intro1 ({el.bars} bars).")
    if "Ending1" not in rhythm.elements:
        donor = next((k for k in ("Ending2", "Ending3", "Ending4") if k in rhythm.elements), None)
        if donor is not None:
            el = copy.deepcopy(rhythm.elements[donor])
            el.name = "Ending1"
            rhythm.elements["Ending1"] = el
            notes.append(f"Promoted {donor} -> Ending1 ({el.bars} bars).")
    if "Variation2" not in rhythm.elements and "Variation1" in rhythm.elements:
        el = copy.deepcopy(rhythm.elements["Variation1"])
        el.name = "Variation2"
        rhythm.elements["Variation2"] = el
        notes.append(f"Duplicated Variation1 -> Variation2 ({el.bars} bars).")
    if "Fill2" not in rhythm.elements and "Fill1" in rhythm.elements:
        el = copy.deepcopy(rhythm.elements["Fill1"])
        el.name = "Fill2"
        rhythm.elements["Fill2"] = el
        notes.append(f"Duplicated Fill1 -> Fill2 ({el.bars} bars).")
    return notes


def available_drum_maps() -> List[str]:
    if not MAPS_DIR.is_dir():
        return list(DRUM_MAP_CHOICES)
    found = {p.stem for p in MAPS_DIR.glob("*.json")}
    if not found:
        return list(DRUM_MAP_CHOICES)
    ordered = ["auto-kit"]
    ordered.extend(name for name in DRUM_MAP_CHOICES if name != "auto-kit" and name in found)
    ordered.extend(sorted(found - set(ordered)))
    return ordered


def inspect_yamaha_style(sty_path: str | Path) -> dict:
    style, rhythm = convert.load(str(sty_path))
    meter = (style.numerator, style.denominator)
    sections = []
    for sec in yamaha.musical_sections(style):
        el_name = ir.ELEMENT_MAP.get(sec.name)
        el = rhythm.elements.get(el_name) if el_name else None
        sections.append({
            "yamaha_section": sec.name,
            "casio_element": el_name,
            "bars": el.bars if el else 0,
            "parts": {r: len(p.notes) for r, p in el.parts.items()} if el else {},
        })
    warnings = []
    if meter not in convert.CTX_METERS:
        warnings.append(f"Meter {meter[0]}/{meter[1]} may not be accepted by all CT-X models.")
    return {
        "path": str(sty_path),
        "format": style.sff_version or "SFF?",
        "division": style.division,
        "tempo_bpm": style.tempo_bpm,
        "meter": f"{meter[0]}/{meter[1]}",
        "numerator": meter[0],
        "denominator": meter[1],
        "ctabs_count": len(style.ctabs),
        "sections": sections,
        "description": convert.describe(style, rhythm),
        "warnings": warnings,
    }


def _load_optional_yamaha_voices() -> Dict[str, dict]:
    vp = MAPS_DIR / "yamaha-voices.json"
    if vp.is_file():
        return json.loads(vp.read_text(encoding="utf-8"))
    return {}


def _resolve_drum_map(drum_map_name: str) -> Optional[Path]:
    candidate = Path(drum_map_name)
    if candidate.is_file():
        return candidate
    in_maps = MAPS_DIR / f"{drum_map_name}.json"
    if in_maps.is_file():
        return in_maps
    return None


def _assign_drum_kits(
    rhythm: ir.Rhythm,
    dmap: Optional[drummap.DrumMap],
    target_model: str,
) -> Dict[str, tuple[int, int, str]]:
    """Assign Casio CT-X (bank, program, name) to every drum/perc part in the rhythm IR."""
    explicit_kits = dmap.part_kits if dmap is not None else {}
    resolved_by_role: Dict[str, tuple[int, int, str]] = {}

    for role in ("perc", "drum"):
        if role in explicit_kits:
            kit_prog = int(explicit_kits[role])
            inst = lookup_instrument(target_model, DRUM_BANK, kit_prog)
            if inst is not None:
                resolved_by_role[role] = (DRUM_BANK, inst.program, inst.name)
            else:
                fb = lookup_instrument(target_model, DRUM_BANK, 0)
                resolved_by_role[role] = (DRUM_BANK, 0, fb.name if fb is not None else "Standrd1")

    for el in rhythm.elements.values():
        for role, part in el.parts.items():
            if not part.is_drum:
                continue
            if role in resolved_by_role:
                bank, prog, name = resolved_by_role[role]
            else:
                bank, prog, name = map_yamaha_drum_kit(part.msb, part.lsb, part.tone, target_model)
            part.casio_tone = (prog, bank)
            part.casio_name = name
    return resolved_by_role


def _apply_mix_and_tones(
    ac7_obj: y2c_ac7.Ac7,
    rhythm: ir.Rhythm,
    log_lines: List[str],
    default_drum_kits: Optional[Dict[str, tuple[int, int, str]]] = None,
) -> List[dict]:
    applied: List[dict] = []
    # Apply clean CT-X MIX_DEFAULTS for reverb/chorus first
    for role, defaults in convert.MIX_DEFAULTS.items():
        y2c_ac7.set_mix(ac7_obj, role, reverb=defaults["reverb"], chorus=defaults["chorus"])

    priority_order = ("Variation1", "Variation2", "Fill1", "Fill2", "Intro1", "Ending1")
    ordered_el_names = [n for n in priority_order if n in rhythm.elements]
    ordered_el_names.extend(n for n in rhythm.elements if n not in priority_order)

    # Pick representative busiest part per role (preferring Variation1/Variation2 on ties)
    best_parts = {}
    for el_name in ordered_el_names:
        el = rhythm.elements[el_name]
        for role, part in el.parts.items():
            cur = best_parts.get(role)
            if cur is None or len(part.notes) > len(cur.notes):
                best_parts[role] = part

    # Determine per-role fallback volume from the first explicit CC 7 in priority order
    fallback_volume: Dict[str, int] = {}
    for el_name in ordered_el_names:
        el = rhythm.elements[el_name]
        for role, part in el.parts.items():
            if role not in fallback_volume and getattr(part, "volume_explicit", False) and part.volume > 0:
                fallback_volume[role] = int(part.volume)

    # Seed all elements with representative fallback tone/volume/pan
    for role, part in best_parts.items():
        fb_vol = fallback_volume.get(role, part.volume)
        if fb_vol is not None and fb_vol > 0:
            y2c_ac7.set_mix(ac7_obj, role, volume=max(0, min(127, int(fb_vol))))
        if part.pan is not None:
            y2c_ac7.set_mix(ac7_obj, role, pan=max(0, min(127, int(part.pan))))
        if getattr(part, "casio_tone", None):
            prog, bank = part.casio_tone
            y2c_ac7.set_tone(ac7_obj, role, prog, bank=bank)
            cname = getattr(part, "casio_name", f"B{bank}:P{prog}")
            applied.append({
                "role": role,
                "src_msb": part.msb,
                "src_lsb": part.lsb,
                "src_prog": part.tone,
                "dst_bank": bank,
                "dst_program": prog,
                "dst_name": cname,
            })
            label = "Drum kit" if part.is_drum else "Tone"
            log_lines.append(
                f"{label} {role}: Yamaha ({part.msb}/{part.lsb}/{part.tone}) -> Casio {cname} (B{bank}:P{prog})"
            )

    # Reset any unused drum/perc part in the template so inherited kits (e.g. BrushSet P40) never linger
    kit_defaults = default_drum_kits or {}
    for drum_role in ("perc", "drum"):
        if drum_role not in best_parts:
            bank, prog, cname = kit_defaults.get(drum_role, (DRUM_BANK, 0, "Standrd1"))
            y2c_ac7.set_tone(ac7_obj, drum_role, prog, bank=bank)
            log_lines.append(
                f"Drum kit {drum_role} (unused template reset): -> Casio {cname} (B{bank}:P{prog})"
            )

    # Per-element pass: preserve each section's own tone, volume, and pan inside MIXR
    vol_by_role: Dict[str, List[tuple[str, int]]] = {}
    for el_idx, ac7_el in enumerate(ac7_obj.elements):
        ir_el = rhythm.elements.get(ac7_el.role)
        if ir_el is None:
            continue
        for role, part in ir_el.parts.items():
            if getattr(part, "volume_explicit", False) and part.volume > 0:
                vol = int(part.volume)
            else:
                vol = fallback_volume.get(role, part.volume)
            if vol is not None and vol > 0:
                clamped_vol = max(0, min(127, int(vol)))
                y2c_ac7.set_mix(ac7_obj, role, elements={el_idx}, volume=clamped_vol)
                vol_by_role.setdefault(role, []).append((ac7_el.role, clamped_vol))
            if part.pan is not None:
                y2c_ac7.set_mix(ac7_obj, role, elements={el_idx}, pan=max(0, min(127, int(part.pan))))
            if getattr(part, "casio_tone", None):
                prog, bank = part.casio_tone
                y2c_ac7.set_tone(ac7_obj, role, prog, bank=bank, elements={el_idx})

    for role, entries in vol_by_role.items():
        if len({v for _el, v in entries}) > 1:
            detail = ", ".join(f"{el}={v}" for el, v in entries)
            log_lines.append(f"Per-element volume {role}: {detail}")
    return applied


def _apply_auto_kit_drums(
    rhythm: ir.Rhythm,
    target_model: str,
    dedupe_window: int,
    log_lines: List[str],
) -> Dict[str, tuple[int, int, str]]:
    """Select exact Casio drum kit and kit-specific note map per drum/perc role."""
    resolved_by_role: Dict[str, tuple[int, int, str]] = {}
    maps_cache: Dict[str, drummap.DrumMap] = {}

    def _get_map(name: str) -> Optional[drummap.DrumMap]:
        if name not in maps_cache:
            mp = _resolve_drum_map(name)
            if mp is None:
                return None
            maps_cache[name] = drummap.DrumMap.load(str(mp), unmapped="keep")
        return maps_cache[name]

    for role in ("perc", "drum"):
        # Compute note histogram and dominant Yamaha (msb, lsb, prog)
        hist: Dict[int, int] = {}
        kit_votes: Dict[tuple[int, int, int], int] = {}
        for el in rhythm.elements.values():
            part = el.parts.get(role)
            if part is None or not part.is_drum or not part.notes:
                continue
            k = (int(part.msb), int(part.lsb), int(part.tone))
            kit_votes[k] = kit_votes.get(k, 0) + len(part.notes)
            for n in part.notes:
                hist[n.key] = hist.get(n.key, 0) + 1
        if not kit_votes:
            continue
        msb, lsb, prog = max(kit_votes.items(), key=lambda kv: kv[1])[0]
        dst_bank, dst_prog, dst_name = map_yamaha_drum_kit(msb, lsb, prog, target_model)

        # Auto-promote perc part to LatinSt1 (120:49) when >= 65% of >= 6 notes are Latin percussion
        total_notes = sum(hist.values())
        latin_notes = sum(c for key, c in hist.items() if key in _LATIN_PERC_KEYS)
        promoted = False
        if (
            role == "perc"
            and total_notes >= 6
            and (latin_notes / float(total_notes)) >= 0.65
            and msb == 127
            and prog in (0, 1, 8, 16, 24, 80)
        ):
            latin_inst = lookup_instrument(target_model, DRUM_BANK, 49)
            if latin_inst is not None:
                dst_bank, dst_prog, dst_name = DRUM_BANK, latin_inst.program, latin_inst.name
                promoted = True

        # Pick kit-specific note map
        if prog == 40 and msb == 127:
            map_name = "yamaha-brush-ctx"
        elif prog == 48 and msb == 127:
            map_name = "yamaha-orch-ctx"
        elif msb == 127 and prog in (24, 25, 27, 58, 59, 64, 112):
            map_name = "yamaha-elec-dance-ctx"
        else:
            map_name = "yamaha-xg-ctx"

        dm = _get_map(map_name)
        dropped = merged = 0
        for el in rhythm.elements.values():
            part = el.parts.get(role)
            if part is None or not part.is_drum:
                continue
            if dm is not None:
                kept = []
                for n in part.notes:
                    mapped = dm.apply(n.key, role)
                    if mapped is None:
                        dropped += 1
                    elif isinstance(mapped, tuple):
                        n.key = mapped[1]
                        kept.append(n)
                    else:
                        n.key = int(mapped)
                        kept.append(n)
                before = len(kept)
                part.notes = drummap.dedupe(kept, window=max(0, int(dedupe_window)))
                merged += max(0, before - len(part.notes))
            part.casio_tone = (dst_prog, dst_bank)
            part.casio_name = dst_name

        resolved_by_role[role] = (dst_bank, dst_prog, dst_name)
        promo_tag = " [Latin auto-promoted]" if promoted else ""
        log_lines.append(
            f"Auto-kit {role}: Yamaha ({msb}/{lsb}/{prog}) -> {dst_name} (B{dst_bank}:P{dst_prog}) "
            f"via '{map_name}'{promo_tag} (dropped={dropped}, merged={merged})"
        )
    return resolved_by_role


def _apply_community_remap(
    rhythm: ir.Rhythm,
    remap_table: RemapTable,
    target_model: str,
    log_lines: List[str],
) -> set:
    """Apply AC7Editor remap.txt (tone + octave shift + velocity boost / MegaVoice zone filter)."""
    matched_parts = 0
    matched_keys = set()
    for el_name, el in rhythm.elements.items():
        for role, part in el.parts.items():
            if part.is_drum:
                continue
            entry = remap_table.lookup(part.msb, part.lsb, part.tone)
            if entry is None:
                continue
            mapped = map_tone_to_model(entry.dst_bank, entry.dst_prog, target_model)
            part.casio_tone = (mapped.dst_program, mapped.dst_bank)
            part.casio_name = mapped.dst_name
            if entry.is_megavoice and entry.max_note_velocity is not None:
                kept = [n for n in part.notes if n.vel <= entry.max_note_velocity]
                if kept:
                    part.notes = kept
            if entry.octave_shift:
                shift = entry.octave_shift * 12
                for n in part.notes:
                    n.key = max(0, min(127, n.key + shift))
            if entry.velocity_boost_pct:
                for n in part.notes:
                    n.vel = apply_velocity_boost(n.vel, entry.velocity_boost_pct)
            matched_parts += 1
            matched_keys.add((el_name, role))
    if matched_parts:
        log_lines.append(f"Community remap.txt matched {matched_parts} melodic part(s).")
    return matched_keys


def _apply_psr_voice_table(
    rhythm: ir.Rhythm,
    matched_by_remap: set,
    target_model: str,
    log_lines: List[str],
) -> int:
    """Apply verified Yamaha PSR/XG -> CT-X voice table to melodic parts not hit by remap.txt."""
    tbl = load_psr_voice_table()
    voices = tbl.get("voices", {})
    gm_fb = tbl.get("gm_fallback_aix", {})
    hits = 0
    for el_name, el in rhythm.elements.items():
        for role, part in el.parts.items():
            if part.is_drum or (el_name, role) in matched_by_remap:
                continue
            key = f"{int(part.msb)}:{int(part.lsb)}:{int(part.tone)}"
            pair = voices.get(key) or gm_fb.get(str(int(part.tone)))
            if not pair or len(pair) != 2:
                continue
            mapped = map_tone_to_model(int(pair[0]), int(pair[1]), target_model)
            part.casio_tone = (mapped.dst_program, mapped.dst_bank)
            part.casio_name = mapped.dst_name
            hits += 1
    if hits:
        log_lines.append(f"PSR/XG voice table refined {hits} melodic part(s).")
    return hits


def _best_non_dsp_tone_for_program(program: int, target_model: str) -> tuple[int, int, str]:
    cands = []
    for inst in get_instruments_for_model(target_model):
        if inst.bank in (DRUM_BANK, 65) or inst.program != int(program):
            continue
        if not is_dsp_tone(inst.bank, inst.program):
            prefer = 0 if 1 <= inst.bank < 40 else (1 if inst.bank == 0 else 2)
            cands.append((prefer, inst.bank, inst.program, inst.name))
    if cands:
        cands.sort()
        return cands[0][1], cands[0][2], cands[0][3]
    gm0 = lookup_instrument(target_model, 0, max(0, min(127, int(program))))
    if gm0 is not None:
        return gm0.bank, gm0.program, gm0.name
    return 0, max(0, min(127, int(program))), f"P{program}"


def _enforce_dsp_budget(
    rhythm: ir.Rhythm,
    target_model: str,
    log_lines: List[str],
) -> None:
    """Eliminate DSP drop-out across variations and enforce CT-X 2-DSP hardware limit."""
    # Step A: Unify any role switching between different DSP tones across elements
    dsp_roles: Dict[str, tuple[int, int, int]] = {}  # role -> (total_notes, bank, prog)
    for role in ("bass", "chord1", "chord2", "chord3", "chord4", "chord5"):
        dsp_votes: Dict[tuple[int, int], int] = {}
        total_notes = 0
        for el in rhythm.elements.values():
            p = el.parts.get(role)
            if p is None or p.is_drum or not getattr(p, "casio_tone", None):
                continue
            prog, bank = p.casio_tone
            total_notes += len(p.notes)
            if is_dsp_tone(bank, prog):
                dsp_votes[(bank, prog)] = dsp_votes.get((bank, prog), 0) + max(1, len(p.notes))
        if not dsp_votes:
            continue
        best_bank, best_prog = max(dsp_votes.items(), key=lambda kv: kv[1])[0]
        if len(dsp_votes) >= 2:
            best_inst = lookup_instrument(target_model, best_bank, best_prog)
            bname = best_inst.name if best_inst is not None else f"B{best_bank}:P{best_prog}"
            for el in rhythm.elements.values():
                p = el.parts.get(role)
                if p is not None and not p.is_drum and getattr(p, "casio_tone", None):
                    p.casio_tone = (best_prog, best_bank)
                    p.casio_name = bname
            log_lines.append(f"DSP drop-out prevention on {role}: unified to {bname} (B{best_bank}:P{best_prog}).")
        dsp_roles[role] = (total_notes, best_bank, best_prog)

    # Step B: If > 2 roles use DSP tones, downgrade lowest-note-count excess roles to non-DSP
    if len(dsp_roles) > 2:
        ranked = sorted(dsp_roles.items(), key=lambda kv: -kv[1][0])
        for role, (_notes, _bank, prog) in ranked[2:]:
            nb, np, nname = _best_non_dsp_tone_for_program(prog, target_model)
            for el in rhythm.elements.values():
                p = el.parts.get(role)
                if p is not None and not p.is_drum and getattr(p, "casio_tone", None):
                    cp, cb = p.casio_tone
                    if is_dsp_tone(cb, cp):
                        p.casio_tone = (np, nb)
                        p.casio_name = nname
            log_lines.append(f"DSP budget (max 2): downgraded {role} -> non-DSP {nname} (B{nb}:P{np}).")


def _apply_effect_profile(
    ac7_obj: y2c_ac7.Ac7,
    effect_profile: str,
    log_lines: List[str],
) -> None:
    """Inject hardware-verified CT-X header Reverb/Chorus/Delay TLV and MIXR sends."""
    if not effect_profile or effect_profile == "none":
        return
    profiles = load_effect_profiles()
    prof = profiles.get(effect_profile)
    if not prof:
        return
    hdr_hex = str(prof.get("header_tlv_hex", "")).strip()
    if hdr_hex:
        try:
            y2c_ac7.set_header_dsp_tlv(ac7_obj, bytes.fromhex(hdr_hex))
        except Exception as exc:
            log_lines.append(f"Skipped header effect TLV for '{effect_profile}': {exc}")
    mix = prof.get("mix", {})
    for role, vals in mix.items():
        if isinstance(vals, (list, tuple)) and len(vals) == 2:
            y2c_ac7.set_mix(ac7_obj, role, reverb=int(vals[0]), chorus=int(vals[1]))
    log_lines.append(f"Applied Casio effect profile '{effect_profile}' ({prof.get('label', effect_profile)}).")


def convert_yamaha_style(
    sty_path: str | Path,
    template_ac7_path: Optional[str | Path] = None,
    output_path: Optional[str | Path] = None,
    target_model: str = CTX_700_800,
    rhythm_name: Optional[str] = None,
    variation_mode: str = "v1_v2",
    chord_fix: str = "casm-7th",
    drum_map_name: str = "yamaha-xg-ctx",
    drum_dedupe_window: int = 4,
    drum_quantize: str = "none",
    transpose: int = 0,
    overrides: Optional[dict] = None,
    preview_midi_path: Optional[str | Path] = None,
    use_community_remap: bool = True,
    remap_table_path: Optional[str | Path] = None,
    preserve_controllers: bool = True,
    effect_profile: str = "none",
    enforce_dsp_budget: bool = True,
) -> ConversionResult:
    if output_path is None:
        raise ValueError("output_path is required.")
    result = ConversionResult()
    spec = get_model_spec(target_model)

    style, rhythm = convert.load(str(sty_path))
    result.log_lines.append(
        f"Loaded {Path(sty_path).name} ({style.sff_version or 'SFF?'}, {style.tempo_bpm} BPM, "
        f"{style.numerator}/{style.denominator})"
    )

    if rhythm.casm_notes:
        result.casm_notes.extend(rhythm.casm_notes)
        result.log_lines.extend(rhythm.casm_notes)

    # 0. Promote Intro B -> Intro1, Ending B -> Ending1, Var1 -> Var2, Fill1 -> Fill2 when missing
    promoted = promote_missing_core_elements(rhythm, target_model=target_model, variation_mode=variation_mode)
    if promoted:
        result.promoted_elements.extend(promoted)
        result.log_lines.extend(promoted)

    # 1. Clamp bars to Casio CT-X slot limits
    for name, was, now in convert.clamp_elements(rhythm):
        msg = f"Clamped {name}: {was} -> {now} bars."
        result.warnings.append(msg)
        result.log_lines.append(msg)

    # 2. Load template .AC7 or build a clean 6-element / 8-part container from scratch
    tpl_str = str(template_ac7_path).strip() if template_ac7_path else ""
    if tpl_str:
        template_ac7, _tpl_name, _tpl_raw = load_ac7(tpl_str)
        if len(template_ac7.elements) < 6:
            raise ValueError(f"Template AC7 must have at least 6 elements; got {len(template_ac7.elements)}.")
    else:
        if variation_mode in ("all_4var", "split"):
            raise ValueError(
                f"Variation mode '{variation_mode}' requires a 12-element template AC7 file."
            )
        bars_map = {name: el.bars for name, el in rhythm.elements.items()}
        template_ac7 = y2c_ac7.build_scratch_ac7(
            name="RHYTHM",
            tempo_bpm=style.tempo_bpm,
            numerator=style.numerator,
            denominator=style.denominator,
            bars_by_element=bars_map,
        )
        result.log_lines.append("Built 6-element / 8-part AC7 from scratch (no template required).")

    # 3. Fold chord parts that have no track in that template element into free chord slots
    available_by_el = {el.role: {t.role for t in el.tracks} for el in template_ac7.elements}
    for el_name, src_role, dst_role, n_notes in convert.fold_to_free_parts(rhythm, available_by_el):
        result.log_lines.append(f"Folded {el_name} {src_role} -> {dst_role} ({n_notes} notes)")

    # 4. Drum mapping (auto-kit per-part kit+map or fixed map) & optional drum quantization
    dmap: Optional[drummap.DrumMap] = None
    auto_drum_kits: Optional[Dict[str, tuple[int, int, str]]] = None
    if drum_map_name == "auto-kit":
        auto_drum_kits = _apply_auto_kit_drums(
            rhythm,
            target_model=target_model,
            dedupe_window=max(0, int(drum_dedupe_window)),
            log_lines=result.log_lines,
        )
    else:
        dmap_path = _resolve_drum_map(drum_map_name)
        if dmap_path is not None:
            dmap = drummap.DrumMap.load(str(dmap_path), unmapped="keep")
            dropped, merged, moved = drummap.remap(rhythm, dmap, window=max(0, int(drum_dedupe_window)))
            result.log_lines.append(
                f"Drum map '{drum_map_name}' (dedupe={int(drum_dedupe_window)}t): "
                f"dropped={dropped}, merged={merged}, moved={moved}"
            )
        else:
            result.warnings.append(f"Drum map '{drum_map_name}' not found; kept raw drum notes.")
    if drum_quantize and drum_quantize != "none":
        q_shifted = convert.quantize_drums(rhythm, grid=drum_quantize)
        result.log_lines.append(f"Quantized drums to {drum_quantize}: shifted {q_shifted} hit(s).")

    # 5. CASM chord parameters, chord fix & transpose
    casm_shifted = convert.apply_casm_chord_params(rhythm, chord_fix=chord_fix)
    if casm_shifted:
        result.log_lines.append(f"CASM chord params ('{chord_fix}'): adjusted {casm_shifted} note(s).")
    if chord_fix in ("maj7-to-maj", "maj7-drop"):
        fixed = convert.apply_chord_fix(rhythm, mode=chord_fix)
        result.log_lines.append(f"Chord fix '{chord_fix}': adjusted {fixed} notes.")
    if transpose:
        convert.transpose(rhythm, int(transpose))
        result.log_lines.append(f"Transposed melodic parts by {int(transpose):+d} semitones.")

    folded = convert.clamp_melodic_octaves(rhythm)
    if folded:
        result.log_lines.append(f"Normalized melodic octaves: folded {folded} out-of-range note(s).")

    # 6. Tone mapping built directly from Tone-Mutant constants.py + drum kit mapping
    tm = tonemap.ToneMap(_load_optional_yamaha_voices(), build_y2c_tone_table(target_model))
    convert.map_tones(rhythm, tm)
    if auto_drum_kits is not None:
        explicit_drum_kits = auto_drum_kits
    else:
        explicit_drum_kits = _assign_drum_kits(rhythm, dmap, target_model)

    # 6b. Optionally overlay AC7Editor community remap.txt (octave/velocity/MegaVoice)
    matched_by_remap: set = set()
    if use_community_remap:
        rt = RemapTable.from_file(remap_table_path) if remap_table_path else load_default_remap_table()
        if rt is not None:
            matched_by_remap = _apply_community_remap(rhythm, rt, target_model, result.log_lines)

    # 6c. Verified Yamaha PSR/XG -> CT-X voice table for any remaining melodic parts
    _apply_psr_voice_table(rhythm, matched_by_remap, target_model, result.log_lines)

    # 6d. Optional 2-DSP hardware budget & drop-out prevention
    if enforce_dsp_budget:
        _enforce_dsp_budget(rhythm, target_model, result.log_lines)

    # 7. Write MIDI preview if requested
    if preview_midi_path:
        mid_path = Path(preview_midi_path)
        mid_path.parent.mkdir(parents=True, exist_ok=True)
        convert.write_preview_midi(rhythm, str(mid_path))
        result.preview_midi_path = str(mid_path)
        result.log_lines.append(f"Preview MIDI written: {mid_path}")

    # 8. Apply rhythm into template/scratch AC7
    apply_rep = y2c_ac7.apply_rhythm(
        template_ac7,
        rhythm,
        clear_unused=True,
        preserve_controllers=preserve_controllers,
    )
    if apply_rep.get("stripped_drum_overrides"):
        result.log_lines.append(
            f"Stripped {apply_rep['stripped_drum_overrides']} template drum override atom(s) (0x31-0x33)."
        )
    if apply_rep.get("dropped"):
        for el_name, role, count in apply_rep["dropped"]:
            result.warnings.append(f"Dropped {count} notes from {el_name}/{role} (no matching track in template).")

    # 9. Apply mix defaults, tones, effect profile, metadata
    result.tone_mappings = _apply_mix_and_tones(
        template_ac7,
        rhythm,
        result.log_lines,
        default_drum_kits=explicit_drum_kits,
    )
    _apply_effect_profile(template_ac7, effect_profile, result.log_lines)
    max_len = spec["display_name_len"]
    explicit = (rhythm_name or "").strip()
    if explicit:
        raw_name = explicit if len(explicit) <= max_len else abbreviate_rhythm_name(explicit, max_len=max_len)
    else:
        raw_name = abbreviate_rhythm_name(Path(sty_path).stem, max_len=max_len)
    edit_ac7_metadata(
        template_ac7,
        name=raw_name,
        tempo=style.tempo_bpm,
        meter=(style.numerator, style.denominator),
        max_name_len=max_len,
    )

    # 10. Remap any remaining incompatible template tones (e.g. template from CT-X5000)
    remaps = remap_ac7_tones(template_ac7, target_model=target_model, overrides=overrides)
    if remaps:
        result.log_lines.append(f"Remapped {len(remaps)} incompatible MIXR tone entries for {target_model}.")

    # 11. Variation handling & save
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    if variation_mode == "split" and len(template_ac7.elements) >= 12:
        part_a, part_b = split_4var_ac7(template_ac7, target_model=target_model, overrides=overrides)
        stem = out_p.stem[:20].rstrip("._ ")
        path_a = out_p.with_name(sanitize_fat_filename(f"{stem}_A.AC7"))
        path_b = out_p.with_name(sanitize_fat_filename(f"{stem}_B.AC7"))
        for label, obj, target_path in (("A (V1/V2)", part_a, path_a), ("B (V3/V4)", part_b, path_b)):
            save_ac7(obj, target_path)
            sz = target_path.stat().st_size
            result.output_paths.append(str(target_path))
            result.sizes_bytes[str(target_path)] = sz
            result.log_lines.append(f"Saved {label}: {target_path} ({sz} bytes)")
            if sz > MAX_AC7_BYTES:
                result.warnings.append(f"'{target_path.name}' exceeds 64 KB ({sz} bytes).")
    else:
        pair = variation_mode if variation_mode in ("v1_v2", "v3_v4", "v1_v4") else "v1_v2"
        final_obj = adapt_variations_for_2var(template_ac7, pair=pair) if pair != "v1_v2" else template_ac7
        clean_out = out_p.with_name(sanitize_fat_filename(out_p.name))
        save_ac7(final_obj, clean_out)
        sz = clean_out.stat().st_size
        result.output_paths.append(str(clean_out))
        result.sizes_bytes[str(clean_out)] = sz
        result.log_lines.append(f"Saved AC7: {clean_out} ({sz} bytes)")
        if sz > MAX_AC7_BYTES:
            result.warnings.append(f"'{clean_out.name}' exceeds 64 KB ({sz} bytes).")

    return result


def convert_yamaha_folder(
    sty_folder: str | Path,
    template_ac7_path: Optional[str | Path] = None,
    output_dir: Optional[str | Path] = None,
    target_model: str = CTX_700_800,
    variation_mode: str = "v1_v2",
    chord_fix: str = "casm-7th",
    drum_map_name: str = "yamaha-xg-ctx",
    drum_dedupe_window: int = 4,
    drum_quantize: str = "none",
    transpose: int = 0,
    use_community_remap: bool = True,
    export_preview_midi: bool = False,
    skip_duplicates: bool = True,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    preserve_controllers: bool = True,
    effect_profile: str = "none",
    enforce_dsp_budget: bool = True,
) -> BatchStyResult:
    """Convert all Yamaha style files in a folder to clean, uniquely named .AC7 files."""
    if output_dir is None:
        raise ValueError("output_dir is required.")
    src_dir = Path(sty_folder)
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Style folder not found: {src_dir}")
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    spec = get_model_spec(target_model)
    max_len = spec["display_name_len"]

    sty_files = sorted(
        (p for p in src_dir.iterdir() if p.is_file() and p.suffix.lower() in STY_EXTENSIONS),
        key=lambda x: x.name.lower(),
    )
    batch = BatchStyResult(source_folder=str(src_dir), output_dir=str(out_dir))
    seen_hashes: Dict[str, str] = {}
    used_internal_names: set = set()
    used_filenames: set = set()

    total = len(sty_files)
    for idx, p in enumerate(sty_files, start=1):
        if cancel_event is not None and cancel_event.is_set():
            batch.cancelled = True
            break
        if progress_cb is not None:
            progress_cb(idx, total, p.name)
        try:
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
            if skip_duplicates and digest in seen_hashes:
                batch.skipped_duplicates.append((p.name, seen_hashes[digest]))
                continue
            seen_hashes[digest] = p.name

            short_name = abbreviate_rhythm_name(p.stem, max_len=max_len, used_names=used_internal_names)
            base_stem = abbreviate_rhythm_name(p.stem, max_len=20, used_names=used_filenames)
            out_path = out_dir / sanitize_fat_filename(f"{base_stem}.AC7")
            preview_mid = str(out_dir / f"{base_stem}.mid") if export_preview_midi else None

            res = convert_yamaha_style(
                sty_path=p,
                template_ac7_path=template_ac7_path,
                output_path=out_path,
                target_model=target_model,
                rhythm_name=short_name,
                variation_mode=variation_mode,
                chord_fix=chord_fix,
                drum_map_name=drum_map_name,
                drum_dedupe_window=drum_dedupe_window,
                drum_quantize=drum_quantize,
                transpose=transpose,
                preview_midi_path=preview_mid,
                use_community_remap=use_community_remap,
                preserve_controllers=preserve_controllers,
                effect_profile=effect_profile,
                enforce_dsp_budget=enforce_dsp_budget,
            )
            batch.converted_files.append({
                "source": p.name,
                "internal_name": short_name,
                "outputs": [Path(op).name for op in res.output_paths],
                "sizes_bytes": {Path(k).name: v for k, v in res.sizes_bytes.items()},
                "promoted": res.promoted_elements,
                "casm_notes": res.casm_notes,
                "warnings": res.warnings,
            })
        except Exception as exc:
            batch.errors.append((p.name, str(exc)))

    report_json = out_dir / "conversion_report.json"
    report_txt = out_dir / "conversion_report.txt"
    payload = {
        "source_folder": batch.source_folder,
        "output_dir": batch.output_dir,
        "target_model": target_model,
        "variation_mode": variation_mode,
        "converted_count": len(batch.converted_files),
        "skipped_duplicates": batch.skipped_duplicates,
        "errors": batch.errors,
        "cancelled": batch.cancelled,
        "files": batch.converted_files,
    }
    report_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lines = [
        f"Batch STY -> AC7 Report ({target_model}, mode={variation_mode})",
        f"Source: {batch.source_folder}",
        f"Output: {batch.output_dir}",
        f"Converted: {len(batch.converted_files)} | Skipped duplicates: {len(batch.skipped_duplicates)} | Errors: {len(batch.errors)} | Cancelled: {batch.cancelled}",
        "",
    ]
    for item in batch.converted_files:
        outs = ", ".join(item["outputs"])
        extra = ""
        if item["promoted"]:
            extra += f" | promoted={len(item['promoted'])}"
        if item["casm_notes"]:
            extra += f" | casm={len(item['casm_notes'])}"
        if item["warnings"]:
            extra += f" | warn={len(item['warnings'])}"
        lines.append(f"OK   {item['source']} -> {item['internal_name']} ({outs}){extra}")
    for dup, orig in batch.skipped_duplicates:
        lines.append(f"SKIP {dup} (duplicate of {orig})")
    for name, err in batch.errors:
        lines.append(f"ERR  {name}: {err}")
    report_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
    batch.report_json_path = str(report_json)
    batch.report_txt_path = str(report_txt)
    return batch
