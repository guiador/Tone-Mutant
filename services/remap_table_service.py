"""Parser for AC7Editor's community Yamaha/GM -> Casio voice remap table.

Supports both regular mappings (`msb:lsb:prog=bank:prog[,octave[,vel_pct]]`)
and MegaVoice velocity-zone mappings (`8:lsb:prog=bank:prog, lo:hi=lo2:hi2 [...]`).
Default table vendored from AC7Editor (casiorexx, SourceForge).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


def _resolve_remap_path() -> Path:
    try:
        from utils.utils import resource_path
        p = Path(resource_path("constants/ac7editor_remap.txt"))
        if p.exists():
            return p
    except Exception as exc:
        logger.debug("Fallback remap path resolution: %s", exc)
    return Path(__file__).resolve().parents[1] / "constants" / "ac7editor_remap.txt"


DEFAULT_REMAP_PATH = _resolve_remap_path()

_STD_RE = re.compile(
    r"^(\d+):(\d+):(\d+)\s*=\s*(\d+):(\d+)(?:\s*,\s*(-?\d+))?(?:\s*,\s*(\d+))?$"
)
_MEGA_HEAD_RE = re.compile(r"^(\d+):(\d+):(\d+)\s*=\s*(\d+):(\d+)\s*,")
_MEGA_MAIN_ZONE_RE = re.compile(r"(\d+):(\d+)\s*=\s*(\d+):(\d+)")


@dataclass(frozen=True)
class RemapEntry:
    src_msb: int
    src_lsb: int
    src_prog: int
    dst_bank: int
    dst_prog: int
    octave_shift: int = 0
    velocity_boost_pct: int = 0
    is_megavoice: bool = False
    max_note_velocity: Optional[int] = None
    comment: str = ""


def apply_velocity_boost(velocity: int, pct: int) -> int:
    """AC7Editor gap-closing formula: v + round((127 - v) * pct / 100)."""
    v = max(0, min(127, int(velocity)))
    if not pct:
        return v
    pct_clamped = max(0, min(100, int(pct)))
    return max(0, min(127, v + round((127 - v) * pct_clamped / 100.0)))


class RemapTable:
    def __init__(self, entries: List[RemapEntry]):
        self.entries = entries
        self._exact: Dict[Tuple[int, int, int], RemapEntry] = {}
        for entry in entries:
            key = (entry.src_msb, entry.src_lsb, entry.src_prog)
            # Per remap.txt spec: first entry wins
            self._exact.setdefault(key, entry)

    def __len__(self) -> int:
        return len(self.entries)

    def lookup(self, msb: int, lsb: int, prog: int) -> Optional[RemapEntry]:
        msb, lsb, prog = int(msb), int(lsb), int(prog)
        hit = self._exact.get((msb, lsb, prog))
        if hit is not None:
            return hit
        # Fall back to LSB=0 for same MSB/program if non-MegaVoice
        if msb != 8 and lsb != 0:
            hit = self._exact.get((msb, 0, prog))
            if hit is not None:
                return hit
        # Fall back to plain GM bank 0:0:prog only when source is bank 0
        if msb == 0 and lsb != 0:
            return self._exact.get((0, 0, prog))
        return None

    @classmethod
    def from_file(cls, path: str | Path) -> "RemapTable":
        text = Path(path).read_text(encoding="latin-1", errors="replace")
        return cls.from_text(text)

    @classmethod
    def from_text(cls, text: str) -> "RemapTable":
        entries: List[RemapEntry] = []
        for raw_line in text.splitlines():
            if "//" in raw_line:
                body, comment = raw_line.split("//", 1)
                comment = comment.strip()
            else:
                body, comment = raw_line, ""
            line = body.strip()
            if not line:
                continue
            m = _STD_RE.match(line)
            if m:
                sm, sl, sp, db, dp, oct_s, vel_s = m.groups()
                entries.append(RemapEntry(
                    src_msb=int(sm),
                    src_lsb=int(sl),
                    src_prog=int(sp),
                    dst_bank=int(db),
                    dst_prog=int(dp),
                    octave_shift=int(oct_s) if oct_s is not None else 0,
                    velocity_boost_pct=int(vel_s) if vel_s is not None else 0,
                    is_megavoice=False,
                    comment=comment,
                ))
                continue
            mh = _MEGA_HEAD_RE.match(line)
            if mh:
                sm, sl, sp, db, dp = (int(x) for x in mh.groups())
                rest = line[mh.end():]
                first_zone = _MEGA_MAIN_ZONE_RE.search(rest)
                max_vel = int(first_zone.group(2)) if first_zone else None
                entries.append(RemapEntry(
                    src_msb=sm,
                    src_lsb=sl,
                    src_prog=sp,
                    dst_bank=db,
                    dst_prog=dp,
                    is_megavoice=True,
                    max_note_velocity=max_vel,
                    comment=comment,
                ))
        return cls(entries)


def load_default_remap_table() -> Optional[RemapTable]:
    if not DEFAULT_REMAP_PATH.is_file():
        return None
    return RemapTable.from_file(DEFAULT_REMAP_PATH)
