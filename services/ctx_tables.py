"""Unified CT-X model specifications, tone tables, and cross-model remapping.

Pure Python (stdlib + Tone-Mutant constants only; zero Qt imports).
Optional rich CT-X700/800 category/full-name metadata loaded from
constants/ctx800_tone_catalog.json (vendored from Denilsonnofficial/ctx800-editor,
GPL-3.0; see licenses/GPL-3.0.txt).
"""
from __future__ import annotations

import csv
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from constants.constants import (
    ALL_INSTRUMENTS_3000_5000,
    ALL_INSTRUMENTS_700_800,
    ALL_INSTRUMENTS_8000IN_9000IN,
    CTX_3000_5000,
    CTX_700_800,
    CTX_8000IN_9000IN,
)
from models.instrument import Instrument

MAX_AC7_BYTES = 65536
DRUM_BANK = 120
USER_TONE_BANK = 65

MODEL_CHOICES: Tuple[str, ...] = (CTX_700_800, CTX_3000_5000, CTX_8000IN_9000IN)

MODEL_SPECS: Dict[str, dict] = {
    CTX_700_800: {
        "tones_count": 600,
        "drum_kits_count": 36,
        "variations": 2,
        "user_rhythms": 10,
        "max_ac7_bytes": MAX_AC7_BYTES,
        "display_name_len": 8,
        "rbk_bank_size": 4,
        "has_user_tones": False,
        "has_usb_flash": True,  # CT-X800 has USB flash; CT-X700 uses USB-MIDI
    },
    CTX_3000_5000: {
        "tones_count": 800,
        "drum_kits_count": 37,
        "variations": 4,
        "user_rhythms": 50,
        "max_ac7_bytes": MAX_AC7_BYTES,
        "display_name_len": 12,
        "rbk_bank_size": 8,
        "has_user_tones": True,
        "has_usb_flash": True,
    },
    CTX_8000IN_9000IN: {
        "tones_count": 800,
        "drum_kits_count": 37,
        "variations": 4,
        "user_rhythms": 50,
        "max_ac7_bytes": MAX_AC7_BYTES,
        "display_name_len": 12,
        "rbk_bank_size": 8,
        "has_user_tones": True,
        "has_usb_flash": True,
    },
}

_MODEL_TABLES: Dict[str, Tuple[Instrument, ...]] = {
    CTX_700_800: ALL_INSTRUMENTS_700_800,
    CTX_3000_5000: ALL_INSTRUMENTS_3000_5000,
    CTX_8000IN_9000IN: ALL_INSTRUMENTS_8000IN_9000IN,
}

# Explicit drum kit fallbacks when a kit exists only on higher models
_DRUM_KIT_FALLBACKS: Dict[Tuple[int, int], Tuple[int, int]] = {
    (120, 75): (120, 0),  # StandrdE (CT-X3000/5000) -> Standrd1 (CT-X700/800)
}

logger = logging.getLogger(__name__)
_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")


def _resolve_resource(rel_path: str) -> Path:
    try:
        from utils.utils import resource_path
        p = Path(resource_path(rel_path))
        if p.exists():
            return p
    except Exception as exc:
        logger.debug("Fallback resource resolution for %s: %s", rel_path, exc)
    return Path(__file__).resolve().parents[1] / rel_path


_CTX800_CATALOG_PATH = _resolve_resource("constants/ctx800_tone_catalog.json")
_FORCED_STEREO_CSV_PATH = _resolve_resource("services/casio_rbk/patch_data/AiX Forced Stereo Tones.csv")
_CTX800_METADATA_CACHE: Optional[Dict[Tuple[int, int], dict]] = None
_FORCED_STEREO_CACHE: Optional[Dict[Tuple[int, int], Tuple[bool, bool]]] = None


def _load_forced_stereo_table() -> Dict[Tuple[int, int], Tuple[bool, bool]]:
    """Return {(bank, program): (mono_compatible_ctx, mono_compatible_cdp)}."""
    global _FORCED_STEREO_CACHE
    if _FORCED_STEREO_CACHE is not None:
        return _FORCED_STEREO_CACHE
    out: Dict[Tuple[int, int], Tuple[bool, bool]] = {}
    if _FORCED_STEREO_CSV_PATH.is_file():
        try:
            with open(_FORCED_STEREO_CSV_PATH, "r", encoding="utf-8", errors="replace") as f:
                reader = csv.reader(f)
                next(reader, None)  # header
                for row in reader:
                    if len(row) < 5:
                        continue
                    try:
                        prog = int(row[1].strip())
                        bank = int(row[2].strip())
                        mono_ctx = int(row[3].strip()) != 0
                        mono_cdp = int(row[4].strip()) != 0
                        out[(bank, prog)] = (mono_ctx, mono_cdp)
                    except ValueError:
                        continue
        except Exception:
            out = {}
    _FORCED_STEREO_CACHE = out
    return out


def is_forced_stereo_tone(bank: int, program: int, is_cdp: bool = False) -> bool:
    """Return True if the tone is forced stereo (ignores hard L/R panning) on CT-X / CDP-S."""
    entry = _load_forced_stereo_table().get((int(bank), int(program)))
    if entry is None:
        return False
    mono_ctx, mono_cdp = entry
    return not (mono_cdp if is_cdp else mono_ctx)


def is_dsp_tone(bank: int, program: int) -> bool:
    """Return True if the CT-X tone catalog flags this (bank, program) as having a built-in DSP."""
    return bool(get_tone_metadata(bank, program).get("dsp", False))


def _load_ctx800_metadata() -> Dict[Tuple[int, int], dict]:
    global _CTX800_METADATA_CACHE
    if _CTX800_METADATA_CACHE is not None:
        return _CTX800_METADATA_CACHE
    out: Dict[Tuple[int, int], dict] = {}
    if _CTX800_CATALOG_PATH.is_file():
        try:
            entries = json.loads(_CTX800_CATALOG_PATH.read_text(encoding="utf-8"))
            for item in entries:
                key = (int(item["bank"]), int(item["program"]))
                out[key] = {
                    "number": int(item.get("number", 0)),
                    "full_name": str(item.get("name", "")),
                    "category_name": str(item.get("category_name", "OTHER")),
                    "dsp": bool(item.get("dsp", False)),
                    "octave": int(item.get("octave", 0)),
                }
        except Exception:
            out = {}
    _CTX800_METADATA_CACHE = out
    return out


def get_tone_metadata(bank: int, program: int) -> dict:
    """Return full CT-X800 name, category, and DSP flag if available in catalog."""
    meta = _load_ctx800_metadata().get((int(bank), int(program)))
    if meta is not None:
        return dict(meta)
    if int(bank) == DRUM_BANK:
        return {"number": 0, "full_name": "", "category_name": "DRUM SET", "dsp": False, "octave": 0}
    if int(bank) == USER_TONE_BANK:
        return {"number": 0, "full_name": "", "category_name": "USER", "dsp": False, "octave": 0}
    return {"number": 0, "full_name": "", "category_name": "OTHER", "dsp": False, "octave": 0}


def get_categories_for_model(model: str = CTX_700_800) -> List[str]:
    cats = []
    seen = set()
    for inst in get_instruments_for_model(model):
        cat = get_tone_metadata(inst.bank, inst.program)["category_name"]
        if cat not in seen:
            seen.add(cat)
            cats.append(cat)
    return ["ALL"] + cats


def search_instruments(
    model: str = CTX_700_800,
    query: str = "",
    category: str = "ALL",
    drums_only: bool = False,
) -> List[dict]:
    """Filter model instruments by text query, category, or drum-kit flag."""
    q = (query or "").strip().lower()
    want_cat = (category or "ALL").upper()
    out: List[dict] = []
    for inst in get_instruments_for_model(model):
        if drums_only and inst.bank != DRUM_BANK:
            continue
        meta = get_tone_metadata(inst.bank, inst.program)
        cat = meta["category_name"]
        if want_cat != "ALL" and cat.upper() != want_cat:
            continue
        full_name = meta["full_name"] or inst.name
        haystack = f"{inst.id:03d} {inst.name} {full_name} {cat} b{inst.bank}:p{inst.program}".lower()
        if q and q not in haystack:
            continue
        out.append({
            "id": inst.id,
            "short_name": inst.name,
            "full_name": full_name,
            "category": cat,
            "dsp": meta["dsp"],
            "bank": inst.bank,
            "program": inst.program,
        })
    return out


@dataclass(frozen=True)
class ToneMappingResult:
    src_bank: int
    src_program: int
    src_name: str
    dst_bank: int
    dst_program: int
    dst_name: str
    status: str  # "exact", "override", "drum_fallback", "gm_program_match", "user_tone_fallback", "legacy_fallback"
    reason: str


def get_model_spec(model: str) -> dict:
    return MODEL_SPECS.get(model, MODEL_SPECS[CTX_700_800])


def get_instruments_for_model(model: str) -> Tuple[Instrument, ...]:
    return _MODEL_TABLES.get(model, ALL_INSTRUMENTS_700_800)


def _index_by_pair(model: str) -> Dict[Tuple[int, int], Instrument]:
    return {(inst.bank, inst.program): inst for inst in get_instruments_for_model(model)}


def lookup_instrument(model: str, bank: int, program: int) -> Optional[Instrument]:
    return _index_by_pair(model).get((int(bank), int(program)))


def lookup_instrument_any_model(bank: int, program: int) -> Tuple[Optional[str], Optional[Instrument]]:
    for model in MODEL_CHOICES:
        inst = lookup_instrument(model, bank, program)
        if inst is not None:
            return model, inst
    return None, None


def _tokens(name: str) -> set[str]:
    return {t.lower() for t in _TOKEN_RE.findall(name or "")}


def _name_similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    inter = ta & tb
    if not inter:
        # Substring fallback for abbreviated Casio names like "HnkyTonk" vs "HnkyTnk1"
        la, lb = a.lower().replace(" ", ""), b.lower().replace(" ", "")
        prefix = 0
        for ca, cb in zip(la, lb):
            if ca == cb:
                prefix += 1
            else:
                break
        return prefix / max(len(la), len(lb), 1) * 0.5
    return len(inter) / len(ta | tb)


def classify_tone_for_model(bank: int, program: int, target_model: str = CTX_700_800) -> dict:
    bank, program = int(bank), int(program)
    target = lookup_instrument(target_model, bank, program)
    if target is not None:
        return {
            "status": "exact",
            "src_name": target.name,
            "target": target,
            "source_model": target_model,
        }
    if bank == USER_TONE_BANK:
        src_model, src_inst = lookup_instrument_any_model(bank, program)
        return {
            "status": "user_tone",
            "src_name": src_inst.name if src_inst else f"User {program:03d}",
            "target": None,
            "source_model": src_model or CTX_3000_5000,
        }
    src_model, src_inst = lookup_instrument_any_model(bank, program)
    if src_inst is not None:
        return {
            "status": "only_3000_5000" if src_model != target_model else "missing",
            "src_name": src_inst.name,
            "target": None,
            "source_model": src_model,
        }
    return {
        "status": "legacy_unknown",
        "src_name": f"Unknown (B{bank}:P{program})",
        "target": None,
        "source_model": None,
    }


def _normalize_override_key(bank: int, program: int) -> str:
    return f"{int(bank)}:{int(program)}"


def _lookup_override(overrides: Optional[dict], bank: int, program: int) -> Optional[Tuple[int, int]]:
    if not overrides:
        return None
    for key in (
        f"{int(bank)}:{int(program)}",
        f"({int(bank)},{int(program)})",
        f"({int(bank)}, {int(program)})",
        (int(bank), int(program)),
    ):
        if key in overrides:
            val = overrides[key]
            if isinstance(val, (list, tuple)) and len(val) == 2:
                return int(val[0]), int(val[1])
            if isinstance(val, dict) and "bank" in val and "program" in val:
                return int(val["bank"]), int(val["program"])
    return None


def map_tone_to_model(
    bank: int,
    program: int,
    target_model: str = CTX_700_800,
    overrides: Optional[dict] = None,
) -> ToneMappingResult:
    bank, program = int(bank), int(program)
    info = classify_tone_for_model(bank, program, target_model)
    src_name = info["src_name"]

    # 1. Explicit user override
    ov = _lookup_override(overrides, bank, program)
    if ov is not None:
        dst_bank, dst_prog = ov
        dst_inst = lookup_instrument(target_model, dst_bank, dst_prog)
        return ToneMappingResult(
            src_bank=bank,
            src_program=program,
            src_name=src_name,
            dst_bank=dst_bank,
            dst_program=dst_prog,
            dst_name=dst_inst.name if dst_inst else f"B{dst_bank}:P{dst_prog}",
            status="override",
            reason="Manual override table",
        )

    # 2. Exact match in target model
    if info["status"] == "exact":
        t = info["target"]
        return ToneMappingResult(
            src_bank=bank,
            src_program=program,
            src_name=t.name,
            dst_bank=t.bank,
            dst_program=t.program,
            dst_name=t.name,
            status="exact",
            reason="Exact (bank, program) match",
        )

    target_instruments = get_instruments_for_model(target_model)

    # 3. User tone bank (65) — CT-X700/800 have no user tones
    if bank == USER_TONE_BANK:
        fallback = lookup_instrument(target_model, 1, 0) or target_instruments[0]
        return ToneMappingResult(
            src_bank=bank,
            src_program=program,
            src_name=src_name,
            dst_bank=fallback.bank,
            dst_program=fallback.program,
            dst_name=fallback.name,
            status="user_tone_fallback",
            reason="Target model has no User Tone memory; fell back to StagePno",
        )

    # 4. Drum kit (bank 120)
    if bank == DRUM_BANK:
        target_drums = [i for i in target_instruments if i.bank == DRUM_BANK]
        preferred = _DRUM_KIT_FALLBACKS.get((bank, program))
        if preferred:
            dst = lookup_instrument(target_model, preferred[0], preferred[1])
            if dst is not None:
                return ToneMappingResult(
                    src_bank=bank,
                    src_program=program,
                    src_name=src_name,
                    dst_bank=dst.bank,
                    dst_program=dst.program,
                    dst_name=dst.name,
                    status="drum_fallback",
                    reason=f"Drum kit fallback ({src_name} -> {dst.name})",
                )
        if target_drums:
            best = max(target_drums, key=lambda i: (_name_similarity(src_name, i.name), -abs(i.program - program)))
            return ToneMappingResult(
                src_bank=bank,
                src_program=program,
                src_name=src_name,
                dst_bank=best.bank,
                dst_program=best.program,
                dst_name=best.name,
                status="drum_fallback",
                reason="Closest drum kit in target model",
            )

    # 5. Melodic tone — match exact GM Program Change in target model
    candidates = [i for i in target_instruments if i.bank != DRUM_BANK and i.bank != USER_TONE_BANK and i.program == program]
    if candidates:
        def _score(inst: Instrument) -> Tuple[float, int, int]:
            sim = _name_similarity(src_name, inst.name) if info["status"] != "legacy_unknown" else 0.0
            # Prefer AiX banks (1..39) over plain GM bank (0) when no name clue is decisive
            prefer_aix = 1 if 1 <= inst.bank < 40 else (0 if inst.bank == 0 else -1)
            return (sim, prefer_aix, -inst.bank)

        best = max(candidates, key=_score)
        status = "gm_program_match" if info["status"] != "legacy_unknown" else "legacy_fallback"
        return ToneMappingResult(
            src_bank=bank,
            src_program=program,
            src_name=src_name,
            dst_bank=best.bank,
            dst_program=best.program,
            dst_name=best.name,
            status=status,
            reason=f"Matched GM program {program} in {target_model}",
        )

    # 6. Ultimate fallback (unrecognized program outside 0..127 or empty pool)
    fallback = lookup_instrument(target_model, 0, max(0, min(127, program))) or target_instruments[0]
    return ToneMappingResult(
        src_bank=bank,
        src_program=program,
        src_name=src_name,
        dst_bank=fallback.bank,
        dst_program=fallback.program,
        dst_name=fallback.name,
        status="legacy_fallback",
        reason="No matching bank/program found; fell back to safe target tone",
    )


def build_y2c_tone_table(target_model: str = CTX_700_800) -> Dict[str, dict]:
    """Build the tone table dict expected by services.y2c.tonemap.ToneMap."""
    out: Dict[str, dict] = {}
    for inst in get_instruments_for_model(target_model):
        if inst.bank == USER_TONE_BANK:
            continue
        out[str(inst.id)] = {
            "name": inst.name,
            "bank": inst.bank,
            "program": inst.program,
        }
    return out


def load_overrides(path: str | Path) -> Dict[str, List[int]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Overrides JSON must be an object mapping 'bank:program' to [bank, program]")
    cleaned: Dict[str, List[int]] = {}
    for k, v in data.items():
        if isinstance(v, (list, tuple)) and len(v) == 2:
            cleaned[str(k)] = [int(v[0]), int(v[1])]
    return cleaned


def save_overrides(path: str | Path, overrides: Dict[str, Iterable[int]]) -> None:
    normalized = {_normalize_override_key(*[int(x) for x in str(k).split(":")]): [int(v[0]), int(v[1])]
                  if ":" in str(k) else [int(v[0]), int(v[1])]
                  for k, v in overrides.items()}
    Path(path).write_text(json.dumps(normalized, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def export_mapping_table_csv(
    src_model: str,
    dst_model: str,
    path: str | Path,
    overrides: Optional[dict] = None,
) -> int:
    """Export a complete cross-model tone mapping CSV (useful in Excel/Calc)."""
    rows = []
    for inst in get_instruments_for_model(src_model):
        mapped = map_tone_to_model(inst.bank, inst.program, dst_model, overrides=overrides)
        rows.append([
            inst.id,
            inst.name,
            inst.bank,
            inst.program,
            mapped.dst_bank,
            mapped.dst_program,
            mapped.dst_name,
            mapped.status,
            mapped.reason,
        ])
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Src ID", "Src Name", "Src Bank", "Src Program",
            "Dst Bank", "Dst Program", "Dst Name", "Status", "Reason",
        ])
        writer.writerows(rows)
    return len(rows)
