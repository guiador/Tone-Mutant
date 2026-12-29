"""Pure-Python Casio .AC7 inspection, editing, tone remapping, and 4->2 variation adaptation.

Built on vendored MIT services.y2c.ac7 + services.ctx_tables (zero Qt imports).
"""
from __future__ import annotations

import copy
import re
import struct
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from constants.constants import CTX_700_800
from services.ctx_tables import (
    MAX_AC7_BYTES,
    classify_tone_for_model,
    get_model_spec,
    is_dsp_tone,
    is_forced_stereo_tone,
    map_tone_to_model,
)
from services.y2c import ac7 as y2c_ac7

_INVALID_FAT_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MULTI_DOT_RE = re.compile(r"\.{2,}")
_ROMAN_SUFFIXES = {"I", "II", "III", "IV"}
_FILLER_TOKENS = {"de", "del", "la", "el", "los", "las", "y"}
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z]+|\d+")


def _strip_ascii_alnum(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in norm if ch.isascii() and (ch.isalnum() or ch in " .-_"))


def _split_name_tokens(raw_name: str) -> List[str]:
    clean = _strip_ascii_alnum(raw_name)
    tokens: List[str] = []
    for chunk in re.split(r"[\s.\-_]+", clean):
        if not chunk:
            continue
        parts = _CAMEL_RE.findall(chunk)
        tokens.extend(parts if parts else [chunk])
    return tokens


def _make_unique_name(candidate: str, max_len: int, used_names: Optional[set]) -> str:
    if used_names is None:
        return candidate
    lowered = {str(n).lower() for n in used_names}
    if candidate.lower() not in lowered:
        used_names.add(candidate)
        return candidate
    for n in range(2, 100):
        suffix = str(n)
        head_len = max(1, max_len - len(suffix))
        alt = (candidate[:head_len] + suffix)[:max_len]
        if alt.lower() not in lowered:
            used_names.add(alt)
            return alt
    fallback = candidate[:max_len]
    used_names.add(fallback)
    return fallback


def abbreviate_rhythm_name(
    raw_name: str,
    max_len: int = 8,
    used_names: Optional[set] = None,
) -> str:
    """Abbreviate a rhythm name cleanly for Casio LCD displays (e.g. 8 chars on CT-X700/800).

    Strips accents/punctuation, preserves short numeric or Roman numeral suffixes
    (2, 21, 340, II, III), and takes the first 3-4 characters of each meaningful word.
    If `used_names` is supplied, resolves collisions case-insensitively and records the result.
    """
    if max_len <= 0:
        return ""
    tokens = _split_name_tokens(raw_name or "")
    if not tokens:
        return _make_unique_name("RHYTHM"[:max_len], max_len, used_names)

    joined = "".join(tokens)
    if len(joined) <= max_len:
        return _make_unique_name(joined, max_len, used_names)

    # Preserve short trailing numeric or Roman numeral differentiators (e.g., 2, 21, 340, II, III)
    suffix = ""
    lead_tokens = list(tokens)
    if len(lead_tokens) >= 2:
        last = lead_tokens[-1]
        if (last.isdigit() or last in _ROMAN_SUFFIXES) and len(last) <= 3 and len(last) < max_len:
            suffix = last
            lead_tokens = lead_tokens[:-1]

    # Optionally drop short filler words when there are >= 3 leading tokens and we need room
    if len(lead_tokens) >= 3 and sum(len(t) for t in lead_tokens) > (max_len - len(suffix)):
        filtered = [t for t in lead_tokens if t.lower() not in _FILLER_TOKENS]
        if filtered:
            lead_tokens = filtered

    rem = max_len - len(suffix)
    if rem <= 0:
        candidate = joined[:max_len]
    elif len(lead_tokens) == 1:
        candidate = lead_tokens[0][:rem] + suffix
    elif len(lead_tokens) == 2:
        t0, t1 = lead_tokens
        first_len = min(len(t0), max(1, (rem + 1) // 2 if rem < 8 else 4))
        second_len = min(len(t1), rem - first_len)
        # If t1 was shorter than its share, give leftover room back to t0
        leftover = rem - (first_len + second_len)
        if leftover > 0 and first_len < len(t0):
            first_len = min(len(t0), first_len + leftover)
        candidate = t0[:first_len] + t1[:second_len] + suffix
    else:
        # 3+ tokens: take up to 3 chars from the first, then distribute across the rest
        caps = [3] + [3] * (len(lead_tokens) - 1)
        # Trim or allocate proportionally to fit rem exactly
        takes = []
        budget = rem
        for i, tok in enumerate(lead_tokens):
            remaining_tokens = len(lead_tokens) - i - 1
            if budget <= 0:
                break
            if remaining_tokens == 0:
                take = min(len(tok), budget)
            elif len(tok) == 1:
                take = 1
            else:
                fair = max(1, min(caps[i], (budget + remaining_tokens) // (remaining_tokens + 1)))
                # Favor 3 chars on the opening word when space allows
                if i == 0 and budget >= 6:
                    fair = min(len(tok), 3)
                take = min(len(tok), fair, max(1, budget - remaining_tokens))
            takes.append(tok[:take])
            budget -= take
        candidate = "".join(takes) + suffix

    candidate = candidate[:max_len] or "RHYTHM"[:max_len]
    return _make_unique_name(candidate, max_len, used_names)

PAIR_MAP = {
    "v1_v2": ((0, 0), (1, 1), (2, 2), (3, 3), (4, 4), (5, 5)),
    "v3_v4": ((0, 0), (1, 7), (2, 8), (3, 9), (4, 10), (5, 5)),
    "v1_v4": ((0, 0), (1, 1), (2, 8), (3, 3), (4, 10), (5, 5)),
}


@dataclass
class Ac7PartSummary:
    part_index: int
    role: str
    bank: int
    program: int
    tone_name: str
    volume: int
    pan: int
    reverb: int
    chorus: int
    status: str          # "exact", "only_3000_5000", "user_tone", "legacy_unknown"
    element_index: int


@dataclass
class Ac7Report:
    filename: str
    size_bytes: int
    exceeds_64kb: bool
    internal_name: str
    raw_name: str
    element_count: int
    tempo_bpm: int
    time_signature: str
    element_bars: List[Tuple[str, int]]
    parts: List[Ac7PartSummary]
    warnings: List[str] = field(default_factory=list)
    ac7_obj: y2c_ac7.Ac7 | None = None
    has_eq_filters: bool = False
    has_drum_overrides: bool = False
    has_header_dsp: bool = False
    dsp_tone_parts: List[str] = field(default_factory=list)
    dsp_dropout_parts: List[str] = field(default_factory=list)
    forced_stereo_panned_parts: List[str] = field(default_factory=list)


def sanitize_fat_filename(filename: str, max_base: int = 24) -> str:
    """Clean double dots and illegal FAT characters, returning a clean .AC7 filename."""
    p = Path(filename)
    stem = p.stem
    # Collapse internal double dots (e.g., '2cumbiasur..ac7' -> stem '2cumbiasur.')
    stem = _MULTI_DOT_RE.sub(".", stem).rstrip(". ")
    stem = _INVALID_FAT_RE.sub("_", stem).strip()
    if not stem:
        stem = "RHYTHM"
    if len(stem) > max_base:
        stem = stem[:max_base].rstrip(". _")
    return f"{stem}.AC7"


def _primary_element_for_part(a: y2c_ac7.Ac7, part: int) -> int:
    # Prefer Variation 1 (index 1) if present and non-empty, otherwise 0.
    candidates = [1, 2, 0] + list(range(len(a.elements)))
    seen = set()
    for e in candidates:
        if e in seen or e >= len(a.elements):
            continue
        seen.add(e)
        row = y2c_ac7.mixer_row(a, e, part)
        if row is not None and any(row):
            return e
    return 0


def load_ac7(path_or_bytes: str | Path | bytes) -> Tuple[y2c_ac7.Ac7, str, bytes]:
    if isinstance(path_or_bytes, (bytes, bytearray)):
        raw = bytes(path_or_bytes)
        filename = "rhythm.AC7"
    else:
        p = Path(path_or_bytes)
        raw = p.read_bytes()
        filename = p.name
    return y2c_ac7.parse(raw), filename, raw


def save_ac7(ac7_obj: y2c_ac7.Ac7, output_path: str | Path) -> Path:
    data = y2c_ac7.build(ac7_obj)
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return dest


def inspect_ac7(
    path_or_bytes: str | Path | bytes,
    target_model: str = CTX_700_800,
) -> Ac7Report:
    a, filename, raw = load_ac7(path_or_bytes)
    spec = get_model_spec(target_model)
    meter = a.meter
    meter_str = f"{meter[0]}/{meter[1]}" if meter else "?"
    element_bars = [(el.role, el.bars) for el in a.elements]

    parts: List[Ac7PartSummary] = []
    warnings: List[str] = []

    if len(raw) > MAX_AC7_BYTES:
        warnings.append(f"Size {len(raw)} bytes exceeds 64 KB limit ({MAX_AC7_BYTES} bytes).")
    if ".." in filename:
        warnings.append(f"Filename contains double dots ('{filename}'); suggested: '{sanitize_fat_filename(filename)}'.")
    if len(a.name) > spec["display_name_len"]:
        warnings.append(
            f"Internal name '{a.name}' exceeds {spec['display_name_len']} characters for {target_model}."
        )
    if len(a.elements) > 6 and spec["variations"] == 2:
        warnings.append(
            f"12-element rhythm on 2-variation model ({target_model}): only block 1 (V1/V2/F1/F2) plays directly."
        )

    incompatible = []
    for part_idx in range(y2c_ac7.MIXR_PARTS):
        e = _primary_element_for_part(a, part_idx)
        row = y2c_ac7.mixer_row(a, e, part_idx)
        if row is None:
            continue
        prog, bank, vol, pan, rev, cho = row
        cls = classify_tone_for_model(bank, prog, target_model)
        role = y2c_ac7.PART_ROLE.get(part_idx, f"part{part_idx}")
        parts.append(Ac7PartSummary(
            part_index=part_idx,
            role=role,
            bank=bank,
            program=prog,
            tone_name=cls["src_name"],
            volume=vol,
            pan=pan,
            reverb=rev,
            chorus=cho,
            status=cls["status"],
            element_index=e,
        ))
        if cls["status"] != "exact":
            incompatible.append(f"{role}: {cls['src_name']} (B{bank}:P{prog})")

    # Also check ALL elements so hidden tones on V3/V4 or fills aren't missed
    lay = y2c_ac7.mixr_layout(a)
    if lay is not None:
        base, count = lay
        n_el = count // y2c_ac7.MIXR_PARTS
        extra = set()
        for e in range(n_el):
            for p in range(y2c_ac7.MIXR_PARTS):
                row = y2c_ac7.mixer_row(a, e, p)
                if not row:
                    continue
                prog, bank = row[0], row[1]
                cls = classify_tone_for_model(bank, prog, target_model)
                if cls["status"] != "exact":
                    extra.add((p, bank, prog, cls["src_name"]))
        if extra and not incompatible:
            for p, bank, prog, tname in sorted(extra):
                role = y2c_ac7.PART_ROLE.get(p, f"part{p}")
                incompatible.append(f"{role}: {tname} (B{bank}:P{prog})")

    if incompatible:
        warnings.append(
            f"Tones not available in {target_model}: " + ", ".join(incompatible[:6])
            + (" ..." if len(incompatible) > 6 else "")
        )

    # Extended binary & hardware diagnostics (EQ filters, drum overrides, header DSP, DSP drop-out, forced stereo)
    has_header_dsp = any(pid in (0x46, 0x48) for pid, _occ, _val in y2c_ac7.file_params(a))
    has_eq_filters = False
    has_drum_overrides = False
    for el in a.elements:
        if len(el.raw) < 8:
            continue
        o = 6
        seen_fe = False
        while o < len(el.raw):
            pid = el.raw[o]
            if pid == y2c_ac7.META or o + 1 >= len(el.raw):
                break
            ln = el.raw[o + 1]
            if pid == 0xFE:
                seen_fe = True
            elif pid == 0x36:
                has_eq_filters = True
            elif seen_fe and pid in (0x31, 0x32, 0x33):
                has_drum_overrides = True
            o += 2 + ln

    dsp_tone_parts: List[str] = []
    dsp_dropout_parts: List[str] = []
    forced_stereo_panned_parts: List[str] = []
    active_n = min(6, len(a.elements)) if spec["variations"] == 2 else len(a.elements)
    if lay is not None:
        _base, _count = lay
        n_el = min(active_n, _count // y2c_ac7.MIXR_PARTS)
        for p in range(y2c_ac7.MIXR_PARTS):
            role = y2c_ac7.PART_ROLE.get(p, f"part{p}")
            dsp_pairs = set()
            for e in range(n_el):
                row = y2c_ac7.mixer_row(a, e, p)
                if not row:
                    continue
                prog, bank = row[0], row[1]
                if is_dsp_tone(bank, prog):
                    dsp_pairs.add((bank, prog))
            if dsp_pairs:
                dsp_tone_parts.append(role)
            if len(dsp_pairs) >= 2:
                dsp_dropout_parts.append(role)
                warnings.append(
                    f"DSP drop-out risk on {role}: switches between different DSP tones across variations."
                )
    if len(dsp_tone_parts) > 2:
        warnings.append(
            f"Uses {len(dsp_tone_parts)} DSP tones across parts (CT-X hardware limit is 2 simultaneous DSPs)."
        )
    for psum in parts:
        if abs(psum.pan - 64) >= 16 and is_forced_stereo_tone(psum.bank, psum.program):
            forced_stereo_panned_parts.append(psum.role)
            warnings.append(
                f"Forced stereo tone panned off-center: {psum.role} ({psum.tone_name}, pan={psum.pan})."
            )

    return Ac7Report(
        filename=filename,
        size_bytes=len(raw),
        exceeds_64kb=len(raw) > MAX_AC7_BYTES,
        internal_name=a.name,
        raw_name=a.raw_name,
        element_count=len(a.elements),
        tempo_bpm=a.tempo,
        time_signature=meter_str,
        element_bars=element_bars,
        parts=parts,
        warnings=warnings,
        ac7_obj=a,
        has_eq_filters=has_eq_filters,
        has_drum_overrides=has_drum_overrides,
        has_header_dsp=has_header_dsp,
        dsp_tone_parts=dsp_tone_parts,
        dsp_dropout_parts=dsp_dropout_parts,
        forced_stereo_panned_parts=forced_stereo_panned_parts,
    )


def edit_ac7_metadata(
    ac7_obj: y2c_ac7.Ac7,
    name: Optional[str] = None,
    tempo: Optional[int] = None,
    meter: Optional[Tuple[int, int]] = None,
    max_name_len: Optional[int] = None,
) -> Dict[str, bool]:
    changed = {"name": False, "tempo": False, "meter": False}
    if name is not None:
        clean = name.encode("ascii", "replace").decode("ascii").strip()
        if max_name_len:
            clean = clean[:max_name_len]
        changed["name"] = y2c_ac7.set_name(ac7_obj, clean)
    if tempo is not None:
        changed["tempo"] = bool(y2c_ac7.set_tempo(ac7_obj, int(tempo)))
    if meter is not None:
        code, _verified, patched = y2c_ac7.set_meter(ac7_obj, int(meter[0]), int(meter[1]))
        changed["meter"] = bool(code is not None and patched > 0)
    return changed


def edit_ac7_part(
    ac7_obj: y2c_ac7.Ac7,
    part_index: int,
    bank: Optional[int] = None,
    program: Optional[int] = None,
    volume: Optional[int] = None,
    pan: Optional[int] = None,
    reverb: Optional[int] = None,
    chorus: Optional[int] = None,
    element_indices: Optional[List[int]] = None,
) -> int:
    role = y2c_ac7.PART_ROLE.get(int(part_index))
    if role is None:
        raise ValueError(f"Invalid part index: {part_index}")
    changed = 0
    if program is not None:
        changed = max(changed, y2c_ac7.set_tone(ac7_obj, role, program, bank=bank, elements=element_indices))
    elif bank is not None:
        changed = max(changed, y2c_ac7.set_mix(ac7_obj, role, elements=element_indices, bank=bank))
    mix_updates = {}
    if volume is not None:
        mix_updates["volume"] = volume
    if pan is not None:
        mix_updates["pan"] = pan
    if reverb is not None:
        mix_updates["reverb"] = reverb
    if chorus is not None:
        mix_updates["chorus"] = chorus
    if mix_updates:
        changed = max(changed, y2c_ac7.set_mix(ac7_obj, role, elements=element_indices, **mix_updates))
    return changed


def remap_ac7_tones(
    ac7_obj: y2c_ac7.Ac7,
    target_model: str = CTX_700_800,
    overrides: Optional[dict] = None,
) -> List[dict]:
    """Remap every incompatible MIXR (bank, program) entry to target_model."""
    lay = y2c_ac7.mixr_layout(ac7_obj)
    if lay is None:
        return []
    base, count = lay
    m = bytearray(ac7_obj.mixr)
    changes: List[dict] = []
    cache: Dict[Tuple[int, int], object] = {}

    for rec in range(count):
        e = rec // y2c_ac7.MIXR_PARTS
        p = rec % y2c_ac7.MIXR_PARTS
        o = base + 6 * rec
        prog = m[o]
        bank = m[o + 1]
        key = (bank, prog)
        if key not in cache:
            cache[key] = map_tone_to_model(bank, prog, target_model, overrides=overrides)
        res = cache[key]
        if (res.dst_bank, res.dst_program) != (bank, prog):
            m[o] = res.dst_program
            m[o + 1] = res.dst_bank
            changes.append({
                "element": e,
                "part": p,
                "role": y2c_ac7.PART_ROLE.get(p, f"part{p}"),
                "src_bank": bank,
                "src_program": prog,
                "src_name": res.src_name,
                "dst_bank": res.dst_bank,
                "dst_program": res.dst_program,
                "dst_name": res.dst_name,
                "status": res.status,
            })

    ac7_obj.mixr = bytes(m)
    return changes


def _clone_track_with_index(tr: y2c_ac7.Track) -> y2c_ac7.Track:
    return y2c_ac7.Track(
        code=tr.code,
        frames=[y2c_ac7.Frame(f.dt, f.code, f.val) for f in tr.frames],
        section=tr.section,
        stream_idx=None,
        raw_bytes=bytes(tr.raw_bytes) if tr.raw_bytes is not None else None,
        starter=bytes(tr.starter) if tr.starter is not None else None,
    )


def _has_shared_streams(a: y2c_ac7.Ac7) -> bool:
    for sec in ("DRUM", "OTHR"):
        want_drum = sec == "DRUM"
        seen = set()
        for el in a.elements:
            for tr in el.tracks:
                if tr.in_drum_section != want_drum or tr.stream_idx is None:
                    continue
                if tr.stream_idx in seen:
                    return True
                seen.add(tr.stream_idx)
    return False


def _reindex_streams(a: y2c_ac7.Ac7) -> None:
    """Rewrite TLV 0x20 stream index tables sequentially for DRUM and OTHR."""
    a.drum_streams = []
    a.othr_streams = []
    di = oi = 0
    for el in a.elements:
        drum_tracks = [t for t in el.tracks if t.in_drum_section]
        othr_tracks = [t for t in el.tracks if not t.in_drum_section]
        # Order element tracks with DRUM first then OTHR to match _drum_positions invariant
        el.tracks = drum_tracks + othr_tracks
        indices: List[int] = []
        for t in drum_tracks:
            t.stream_idx = di
            indices.append(di)
            di += 1
        for t in othr_tracks:
            t.stream_idx = oi
            indices.append(oi)
            oi += 1
        # Patch TLV 0x20 and TLV 0x22 in el.raw
        codes = bytes(t.code for t in el.tracks)
        idx_bytes = b"".join(struct.pack("<H", (i | 0x8000)) for i in indices)
        raw = bytearray(el.raw)
        o = 6
        while o < len(raw):
            pid = raw[o]
            if pid == y2c_ac7.META:
                break
            ln = raw[o + 1]
            if pid == 0x20 and ln == len(idx_bytes):
                raw[o + 2:o + 2 + ln] = idx_bytes
            elif pid == 0x22 and ln == len(codes):
                raw[o + 2:o + 2 + ln] = codes
            o += 2 + ln
        el.raw = bytes(raw)
        el.codes = list(codes)


def adapt_variations_for_2var(ac7_obj: y2c_ac7.Ac7, pair: str = "v1_v2") -> y2c_ac7.Ac7:
    """Return a copy of ac7_obj with chosen variation/fill pair placed into block 1 (V1/V2/F1/F2)."""
    out = copy.deepcopy(ac7_obj)
    if pair == "v1_v2" or len(out.elements) < 12:
        return out
    mapping = PAIR_MAP.get(pair)
    if mapping is None:
        raise ValueError(f"Unknown variation pair '{pair}'. Choose one of {sorted(PAIR_MAP)}.")

    src_elements = list(out.elements)
    src_mixr = bytes(out.mixr)
    lay = y2c_ac7.mixr_layout(out)
    new_mixr = bytearray(src_mixr)

    for dst_idx, src_idx in mapping:
        if dst_idx == src_idx:
            continue
        se = src_elements[src_idx]
        out.elements[dst_idx] = y2c_ac7.Element(
            index=dst_idx,
            raw=bytes(se.raw),
            bars=se.bars,
            codes=list(se.codes),
            tracks=[_clone_track_with_index(t) for t in se.tracks],
        )
        if lay is not None:
            base, count = lay
            n_el = count // y2c_ac7.MIXR_PARTS
            if src_idx < n_el and dst_idx < n_el:
                s_off = base + src_idx * y2c_ac7.MIXR_PARTS * 6
                d_off = base + dst_idx * y2c_ac7.MIXR_PARTS * 6
                new_mixr[d_off:d_off + y2c_ac7.MIXR_PARTS * 6] = src_mixr[s_off:s_off + y2c_ac7.MIXR_PARTS * 6]

    out.mixr = bytes(new_mixr)
    _reindex_streams(out)
    return out


def unlock_fixed_tracks(ac7_obj: y2c_ac7.Ac7) -> int:
    """Remove Casio factory track-lock events (0xE4 / 228) and insert unlock event (0xE5 / 229).

    Based on Ac7TrackLockRemover.py from shimpe/ac7parser (GPL-3.0; see licenses/GPL-3.0.txt).
    Only modifies decoded 3-byte frame streams that actually contain event 0xE4 so
    untouched variable-length tracks remain byte-identical. Returns count of unlocked tracks.
    """
    unlocked = 0
    for el in ac7_obj.elements:
        for tr in el.tracks:
            if not tr.frames:
                continue
            if not any(f.code == 0xE4 for f in tr.frames):
                continue
            filtered = [f for f in tr.frames if f.code != 0xE4]
            if not filtered or filtered[0].code != 0xE5:
                filtered.insert(0, y2c_ac7.Frame(0, 0xE5, 0))
            tr.frames = filtered
            tr.raw_bytes = None
            unlocked += 1
    if unlocked and _has_shared_streams(ac7_obj):
        _reindex_streams(ac7_obj)
    return unlocked


def swap_variation_blocks(ac7_obj: y2c_ac7.Ac7) -> y2c_ac7.Ac7:
    """Swap V1/V2/F1/F2 (elements 1..4) with V3/V4/F3/F4 (elements 7..10) and their MIXR rows."""
    if len(ac7_obj.elements) < 12:
        raise ValueError("Need a 12-element AC7 rhythm to swap variation blocks.")
    out = copy.deepcopy(ac7_obj)
    lay = y2c_ac7.mixr_layout(out)
    new_mixr = bytearray(out.mixr)
    row_len = y2c_ac7.MIXR_PARTS * 6
    for a_idx, b_idx in ((1, 7), (2, 8), (3, 9), (4, 10)):
        ea, eb = out.elements[a_idx], out.elements[b_idx]
        ea.index, eb.index = b_idx, a_idx
        out.elements[a_idx], out.elements[b_idx] = eb, ea
        if lay is not None:
            base, count = lay
            n_el = count // y2c_ac7.MIXR_PARTS
            if a_idx < n_el and b_idx < n_el:
                off_a = base + a_idx * row_len
                off_b = base + b_idx * row_len
                tmp = bytes(new_mixr[off_a:off_a + row_len])
                new_mixr[off_a:off_a + row_len] = new_mixr[off_b:off_b + row_len]
                new_mixr[off_b:off_b + row_len] = tmp
    out.mixr = bytes(new_mixr)
    _reindex_streams(out)
    return out


def _extract_controllers(frames: List[y2c_ac7.Frame]) -> List[Tuple[int, int, int]]:
    """Extract timed non-note controllers (pitch bend, mod, expression, cutoff, resonance)."""
    keep_codes = {0x8E, 0xB0, 0xB5, 0xBA, 0xBB}
    out: List[Tuple[int, int, int]] = []
    t = 0
    for f in frames:
        t += (f.dt + (f.val << 8)) if f.code == y2c_ac7.META else f.dt
        if f.code in keep_codes and not (f.code == 0xB5 and t == 0):
            out.append((t, f.code, f.val))
    return out


def apply_ac7_fade(
    ac7_obj: y2c_ac7.Ac7,
    target: str = "ending",
    source: str = "self",
    repeats: int = 1,
    min_vel_pct: int = 12,
) -> y2c_ac7.Ac7:
    """Return a copy of ac7_obj with Intro fade-in and/or Ending fade-out velocity ramps."""
    if target not in ("intro", "ending", "both"):
        raise ValueError(f"Invalid fade target '{target}'. Expected 'intro', 'ending', or 'both'.")
    if source not in ("self", "var1", "var2"):
        raise ValueError(f"Invalid fade source '{source}'. Expected 'self', 'var1', or 'var2'.")
    out = copy.deepcopy(ac7_obj)
    meter = out.meter or (4, 4)
    tpb = y2c_ac7.ticks_per_bar(*meter)
    reps = max(1, min(4, int(repeats)))
    min_ratio = max(0.05, min(0.80, float(min_vel_pct) / 100.0))

    targets: List[Tuple[int, bool]] = []
    if target in ("intro", "both") and len(out.elements) > 0:
        targets.append((0, True))
    if target in ("ending", "both") and len(out.elements) > 5:
        targets.append((5, False))

    lay = y2c_ac7.mixr_layout(out)
    src_mixr = bytes(out.mixr)
    new_mixr = bytearray(src_mixr)
    row_len = y2c_ac7.MIXR_PARTS * 6

    for dst_idx, is_fade_in in targets:
        if source in ("var1", "var2"):
            src_idx = 1 if source == "var1" else 2
            if src_idx >= len(out.elements):
                continue
            se = out.elements[src_idx]
            de = y2c_ac7.Element(
                index=dst_idx,
                raw=bytes(se.raw),
                bars=se.bars,
                codes=list(se.codes),
                tracks=[_clone_track_with_index(t) for t in se.tracks],
            )
            out.elements[dst_idx] = de
            if lay is not None:
                base, count = lay
                n_el = count // y2c_ac7.MIXR_PARTS
                if src_idx < n_el and dst_idx < n_el:
                    s_off = base + src_idx * row_len
                    d_off = base + dst_idx * row_len
                    new_mixr[d_off:d_off + row_len] = src_mixr[s_off:s_off + row_len]
            unit_ticks = max(1, se.bars * tpb)
            new_bars = min(16, max(1, se.bars * reps))
            y2c_ac7.set_bars(de, new_bars)
            total_ticks = max(1, new_bars * tpb)
            eff_reps = reps
        else:
            de = out.elements[dst_idx]
            unit_ticks = max(1, de.bars * tpb)
            total_ticks = unit_ticks
            eff_reps = 1

        for tr in de.tracks:
            base_notes = tr.notes()
            base_ctrls = _extract_controllers(tr.frames) if not tr.in_drum_section else []
            prefix = tr.prefix()
            faded_notes = []
            rep_ctrls = []
            for r in range(eff_reps):
                offset = r * unit_ticks
                for tick, dur, key, vel in base_notes:
                    nt = tick + offset
                    if nt >= total_ticks:
                        continue
                    pos = min(1.0, nt / float(total_ticks))
                    factor = (min_ratio + (1.0 - min_ratio) * pos) if is_fade_in else (1.0 - (1.0 - min_ratio) * pos)
                    new_vel = max(8, min(127, int(round(vel * factor))))
                    new_dur = max(1, min(dur, total_ticks - nt))
                    faded_notes.append((nt, new_dur, key, new_vel))
                for ct, ccode, cval in base_ctrls:
                    nct = ct + offset
                    if nct < total_ticks:
                        rep_ctrls.append((nct, ccode, cval))
            tr.frames = y2c_ac7.encode_track(
                faded_notes, prefix, total_ticks, is_drum=tr.in_drum_section, controllers=rep_ctrls
            )
            tr.raw_bytes = None

    out.mixr = bytes(new_mixr)
    _reindex_streams(out)
    return out


def get_ac7_track_settings(ac7_obj: y2c_ac7.Ac7, part_index: int) -> dict:
    """Decode Casio OTHR starter parameters and high note limit (0xE6) for a harmonic part."""
    if part_index < 2 or part_index >= y2c_ac7.MIXR_PARTS:
        raise ValueError("Track chord/limit settings apply only to harmonic parts (Bass, Chord 1-5).")
    target_track = None
    for el_idx in [1, 2, 0] + list(range(len(ac7_obj.elements))):
        if el_idx >= len(ac7_obj.elements):
            continue
        for tr in ac7_obj.elements[el_idx].tracks:
            if tr.part == part_index and not tr.in_drum_section:
                target_track = tr
                break
        if target_track is not None:
            break
    if target_track is None:
        return {
            "chord_table": 0 if part_index == 2 else 2,
            "breakpoint": 4 if part_index == 2 else 7,
            "inversion": 0,
            "retrigger": 0,
            "f_root": part_index == 2,
            "low_limit": 28 if part_index == 2 else 0,
            "high_limit": 0,
            "found": False,
        }
    st = target_track.starter or b"\x02\x70\x00"
    high_limit = next((f.val for f in target_track.frames if f.code == 0xE6), 0)
    return {
        "chord_table": st[0] & 0xFF,
        "breakpoint": (st[1] >> 4) & 0x0F,
        "inversion": (st[1] >> 2) & 0x03,
        "retrigger": st[1] & 0x03,
        "f_root": bool(st[2] & 0x80),
        "low_limit": st[2] & 0x7F,
        "high_limit": int(high_limit),
        "found": True,
    }


def edit_ac7_track_settings(
    ac7_obj: y2c_ac7.Ac7,
    part_index: int,
    chord_table: Optional[int] = None,
    breakpoint_pc: Optional[int] = None,
    inversion: Optional[int] = None,
    retrigger: Optional[int] = None,
    f_root: Optional[bool] = None,
    low_limit: Optional[int] = None,
    high_limit: Optional[int] = None,
    element_indices: Optional[List[int]] = None,
) -> int:
    """Update OTHR 3-byte starter parameters and optional 0xE6 high note limit for a harmonic part."""
    if part_index < 2 or part_index >= y2c_ac7.MIXR_PARTS:
        raise ValueError("Track chord/limit settings apply only to harmonic parts (Bass, Chord 1-5).")
    modified = 0
    for el in ac7_obj.elements:
        if element_indices is not None and el.index not in element_indices:
            continue
        for tr in el.tracks:
            if tr.part != part_index or tr.in_drum_section:
                continue
            st = bytearray(tr.starter if tr.starter and len(tr.starter) == 3 else b"\x02\x70\x00")
            cur_tbl = st[0] & 0xFF
            cur_brk = (st[1] >> 4) & 0x0F
            cur_inv = (st[1] >> 2) & 0x03
            cur_ret = st[1] & 0x03
            cur_fr = 1 if (st[2] & 0x80) else 0
            cur_low = st[2] & 0x7F

            new_tbl = cur_tbl if chord_table is None else max(0, min(14, int(chord_table)))
            new_brk = cur_brk if breakpoint_pc is None else (int(breakpoint_pc) & 0x0F)
            new_inv = cur_inv if inversion is None else max(0, min(2, int(inversion)))
            new_ret = cur_ret if retrigger is None else (int(retrigger) & 0x03)
            new_fr = cur_fr if f_root is None else (1 if f_root else 0)
            new_low = cur_low if low_limit is None else max(0, min(127, int(low_limit)))
            tr.starter = bytes([new_tbl, (new_brk << 4) | (new_inv << 2) | new_ret, (new_fr << 7) | new_low])

            if high_limit is not None:
                hl = max(0, min(127, int(high_limit)))
                frames = list(tr.frames)
                if hl == 0:
                    frames = [f for f in frames if f.code != 0xE6]
                else:
                    found_e6 = False
                    for idx, f in enumerate(frames):
                        if f.code == 0xE6:
                            frames[idx] = y2c_ac7.Frame(f.dt, 0xE6, hl)
                            found_e6 = True
                            break
                    if not found_e6:
                        insert_at = 0
                        while insert_at < len(frames) and frames[insert_at].code in (0xE5, 0xB5) and frames[insert_at].dt == 0:
                            insert_at += 1
                        frames.insert(insert_at, y2c_ac7.Frame(0, 0xE6, hl))
                tr.frames = frames

            tr.raw_bytes = None
            modified += 1
    if modified and _has_shared_streams(ac7_obj):
        _reindex_streams(ac7_obj)
    return modified


def shift_or_mirror_ac7_part(
    ac7_obj: y2c_ac7.Ac7,
    part_index: int,
    octave_shift: int = 0,
    mirror_octave: int = 0,
    elements: Optional[List[int]] = None,
) -> int:
    """Shift notes by octave(s) and/or add mirrored octave notes for a harmonic part."""
    if part_index < 2 or part_index >= y2c_ac7.MIXR_PARTS:
        raise ValueError("Octave shift/mirror applies only to harmonic parts (Bass, Chord 1-5).")
    if octave_shift == 0 and mirror_octave == 0:
        return 0
    meter = ac7_obj.meter or (4, 4)
    tpb = y2c_ac7.ticks_per_bar(*meter)
    modified = 0
    for el in ac7_obj.elements:
        if elements is not None and el.index not in elements:
            continue
        for tr in el.tracks:
            if tr.part != part_index or tr.in_drum_section:
                continue
            notes = tr.notes()
            if not notes:
                continue
            prefix = tr.prefix()
            ctrls = _extract_controllers(tr.frames)
            total_ticks = max(el.bars * tpb, tr.total_ticks())
            out_notes = []
            seen = set()
            for tick, dur, key, vel in notes:
                nk = key + 12 * int(octave_shift)
                if 12 <= nk <= 108:
                    pair = (tick, nk)
                    if pair not in seen:
                        seen.add(pair)
                        out_notes.append((tick, dur, nk, vel))
                else:
                    nk = max(12, min(108, nk))
                    pair = (tick, nk)
                    if pair not in seen:
                        seen.add(pair)
                        out_notes.append((tick, dur, nk, vel))
                if mirror_octave:
                    mk = nk + 12 * int(mirror_octave)
                    if 12 <= mk <= 108:
                        mpair = (tick, mk)
                        if mpair not in seen:
                            seen.add(mpair)
                            out_notes.append((tick, dur, mk, vel))
            tr.frames = y2c_ac7.encode_track(out_notes, prefix, total_ticks, is_drum=False, controllers=ctrls)
            tr.raw_bytes = None
            modified += 1
    if modified and _has_shared_streams(ac7_obj):
        _reindex_streams(ac7_obj)
    return modified


def merge_ac7_element(
    dst_ac7: y2c_ac7.Ac7,
    src_ac7: y2c_ac7.Ac7,
    src_element_idx: int,
    dst_element_idx: int,
) -> y2c_ac7.Ac7:
    """Copy one element (tracks + MIXR row) from src_ac7 into dst_ac7 (requires matching meter)."""
    if dst_ac7.meter != src_ac7.meter:
        dm = f"{dst_ac7.meter[0]}/{dst_ac7.meter[1]}" if dst_ac7.meter else "?"
        sm = f"{src_ac7.meter[0]}/{src_ac7.meter[1]}" if src_ac7.meter else "?"
        raise ValueError(f"Cannot merge elements with different time signatures ({dm} vs {sm}).")
    if not (0 <= src_element_idx < len(src_ac7.elements)):
        raise ValueError(f"Invalid source element index: {src_element_idx}")
    if not (0 <= dst_element_idx < len(dst_ac7.elements)):
        raise ValueError(f"Invalid destination element index: {dst_element_idx}")
    out = copy.deepcopy(dst_ac7)
    se = src_ac7.elements[src_element_idx]
    out.elements[dst_element_idx] = y2c_ac7.Element(
        index=dst_element_idx,
        raw=bytes(se.raw),
        bars=se.bars,
        codes=list(se.codes),
        tracks=[_clone_track_with_index(t) for t in se.tracks],
    )
    dst_lay = y2c_ac7.mixr_layout(out)
    src_lay = y2c_ac7.mixr_layout(src_ac7)
    if dst_lay is not None and src_lay is not None:
        d_base, d_cnt = dst_lay
        s_base, s_cnt = src_lay
        row_len = y2c_ac7.MIXR_PARTS * 6
        if dst_element_idx < (d_cnt // y2c_ac7.MIXR_PARTS) and src_element_idx < (s_cnt // y2c_ac7.MIXR_PARTS):
            new_mixr = bytearray(out.mixr)
            s_off = s_base + src_element_idx * row_len
            d_off = d_base + dst_element_idx * row_len
            new_mixr[d_off:d_off + row_len] = src_ac7.mixr[s_off:s_off + row_len]
            out.mixr = bytes(new_mixr)
    _reindex_streams(out)
    return out


def split_4var_ac7(
    ac7_obj: y2c_ac7.Ac7,
    target_model: str = CTX_700_800,
    overrides: Optional[dict] = None,
) -> Tuple[y2c_ac7.Ac7, y2c_ac7.Ac7]:
    """Split a 12-element 4-variation AC7 into two 2-variation-ready AC7 objects (A: V1/V2, B: V3/V4)."""
    spec = get_model_spec(target_model)
    max_len = spec["display_name_len"]
    base_name = (ac7_obj.name or "RHYTHM").strip()
    stem = base_name[:max(1, max_len - 1)].rstrip()

    part_a = adapt_variations_for_2var(ac7_obj, pair="v1_v2")
    part_b = adapt_variations_for_2var(ac7_obj, pair="v3_v4")

    remap_ac7_tones(part_a, target_model=target_model, overrides=overrides)
    remap_ac7_tones(part_b, target_model=target_model, overrides=overrides)

    edit_ac7_metadata(part_a, name=f"{stem}A", max_name_len=max_len)
    edit_ac7_metadata(part_b, name=f"{stem}B", max_name_len=max_len)
    return part_a, part_b
