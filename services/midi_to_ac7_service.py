"""From-scratch MIDI / JSON -> Casio .AC7 compiler wrapping vendored ac7maker (GPL-3.0).

Does not require a template .AC7 file. All output tones are validated and
optionally remapped to the target CT-X model (e.g., CT-X700/800).
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from constants.constants import CTX_700_800
from services.ac7_service import (
    edit_ac7_metadata,
    inspect_ac7,
    remap_ac7_tones,
    sanitize_fat_filename,
    save_ac7,
)
from services.ac7maker_engine import (
    ac7maker as _ac7maker_fn,
    chorus_def as _chorus_def,
    conversions as _conversions,
    inversions as _inversions,
    reverb_def as _reverb_def,
)
from services.ctx_tables import MAX_AC7_BYTES, get_model_spec
from services.y2c import ac7 as y2c_ac7

_AC7MAKER_LOCK = threading.Lock()

CHORD_CONVERSIONS: Tuple[str, ...] = tuple(_conversions)
INVERSIONS: Tuple[str, ...] = tuple(i for i in _inversions if i)
REVERB_TYPES: Tuple[str, ...] = tuple(_reverb_def.keys())
CHORUS_TYPES: Tuple[str, ...] = tuple(_chorus_def.keys())

DEFAULT_ELEMENT_NAMES: Tuple[str, ...] = (
    "Intro 1",
    "Variation 1",
    "Variation 2",
    "Fill 1",
    "Fill 2",
    "Ending 1",
    "Intro 2",
    "Variation 3",
    "Variation 4",
    "Fill 3",
    "Fill 4",
    "Ending 2",
)


def _finalize_ac7_bytes(
    raw_bytes: bytes,
    output_ac7_path: str | Path,
    target_model: str,
    overrides: Optional[dict] = None,
) -> dict:
    a = y2c_ac7.parse(raw_bytes)
    spec = get_model_spec(target_model)
    remaps = remap_ac7_tones(a, target_model=target_model, overrides=overrides)
    if len(a.name) > spec["display_name_len"]:
        edit_ac7_metadata(a, name=a.name, max_name_len=spec["display_name_len"])

    out_p = Path(output_ac7_path)
    out_p = out_p.with_name(sanitize_fat_filename(out_p.name))
    save_ac7(a, out_p)

    rep = inspect_ac7(out_p, target_model=target_model)
    warnings = list(rep.warnings)
    if rep.size_bytes > MAX_AC7_BYTES:
        warnings.append(f"Compiled AC7 exceeds 64 KB limit ({rep.size_bytes} bytes).")

    return {
        "output_path": str(out_p),
        "size_bytes": rep.size_bytes,
        "exceeds_64kb": rep.exceeds_64kb,
        "internal_name": rep.internal_name,
        "element_count": rep.element_count,
        "tempo_bpm": rep.tempo_bpm,
        "remapped_tones_count": len(remaps),
        "warnings": warnings,
    }


def compile_json_project_to_ac7(
    json_path: str | Path,
    output_ac7_path: str | Path,
    target_model: str = CTX_700_800,
    overrides: Optional[dict] = None,
) -> dict:
    """Compile an ac7maker JSON project file directly into a validated .AC7 file."""
    jp = Path(json_path)
    spec = json.loads(jp.read_text(encoding="utf-8"))
    spec["input_dir"] = str(jp.parent)
    with _AC7MAKER_LOCK:
        raw = _ac7maker_fn(spec)
    return _finalize_ac7_bytes(raw, output_ac7_path, target_model=target_model, overrides=overrides)


def compile_midi_files_to_ac7(
    rhythm_name: str,
    tempo_bpm: int,
    element_midi_map: Dict[str, str | Path],
    output_ac7_path: str | Path,
    target_model: str = CTX_700_800,
    time_sig: str = "4/4",
    part_tones: Optional[Dict[int, Tuple[int, int]]] = None,
    conversion_table: str = "Basic",
    overrides: Optional[dict] = None,
) -> dict:
    """Build an ac7maker JSON spec from {element_name: midi_path} and compile to .AC7."""
    num_str, den_str = time_sig.split("/")
    num = int(num_str)
    den = int(den_str)
    log_den = {4: 2, 8: 3}.get(den)
    if log_den is None:
        raise ValueError(f"Unsupported time signature denominator '{den}'. Use 4 or 8.")

    parts: List[dict] = []
    for p in range(1, 9):
        entry: dict = {"part": p}
        if part_tones and p in part_tones:
            bank, prog = part_tones[p]
            entry["bank_msb"] = int(bank)
            entry["patch"] = int(prog)
        parts.append(entry)

    # Normalise keys like "Variation 1" or "1".."12"
    norm_map: Dict[int, Path] = {}
    for k, v in element_midi_map.items():
        if not v:
            continue
        p = Path(v)
        if not p.is_file():
            raise FileNotFoundError(f"MIDI file not found for '{k}': {p}")
        if isinstance(k, int):
            idx = k
        elif str(k).isdigit():
            idx = int(k)
        else:
            lk = str(k).strip().lower()
            idx = next(
                (i + 1 for i, name in enumerate(DEFAULT_ELEMENT_NAMES) if name.lower() == lk),
                None,
            )
            if idx is None:
                raise ValueError(f"Unknown AC7 element name: '{k}'")
        norm_map[idx] = p

    # Common base directory for relative filenames inside ac7maker
    if norm_map:
        common_dir = os.path.commonpath([str(p.parent.resolve()) for p in norm_map.values()])
    else:
        raise ValueError("Provide at least one element MIDI file.")

    elements: List[dict] = []
    tracks: List[dict] = []
    for idx in range(1, 13):
        el: dict = {"element": idx}
        midi_p = norm_map.get(idx)
        if midi_p is not None:
            rel = os.path.relpath(str(midi_p.resolve()), common_dir)
            # Channels 9..16 follow Casio accompaniment convention (Perc, Drum, Bass, Chords 1-5)
            for part_num in range(1, 9):
                tr_entry: dict = {
                    "part": part_num,
                    "element": idx,
                    "source_file": rel,
                    "source_channel": part_num + 8,
                }
                if part_num >= 3:
                    tr_entry["conversion_table"] = conversion_table
                tracks.append(tr_entry)
        elif idx >= 7:
            el["omit"] = 1
        elements.append(el)

    clean_name = (rhythm_name or "NEW_RHY").encode("ascii", "replace").decode("ascii").strip()
    max_len = get_model_spec(target_model)["display_name_len"]
    spec = {
        "name": clean_name[:max_len],
        "target_model": "CT-X3000",
        "target_family": "CT-X",
        "input_dir": common_dir,
        "rhythm": {
            "name": clean_name[:max_len],
            "tempo": max(20, min(255, int(tempo_bpm))),
            "volume": 127,
            "parts": parts,
            "elements": elements,
            "tracks": tracks,
        },
    }
    with _AC7MAKER_LOCK:
        raw = _ac7maker_fn(spec)
    return _finalize_ac7_bytes(raw, output_ac7_path, target_model=target_model, overrides=overrides)
