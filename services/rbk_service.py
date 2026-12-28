"""Pure-Python Casio Registration Bank (.RBK) service wrapping casio_rbk (LGPL-2.1)."""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

from constants.constants import CTX_3000_5000, CTX_700_800
from services.casio_rbk import Part, REGISTRATION_FORMATS, RegistrationBank
from services.ctx_tables import lookup_instrument


@dataclass
class RbkSlotData:
    index: int
    volumes: Dict[str, int]           # keys: "U1", "U2", "L"
    pans: Dict[str, int]              # keys: "U1", "U2", "L"
    patches: Dict[str, Tuple[int, int]]  # keys: "U1", "U2", "L" -> (bank, program)
    patch_names: Dict[str, str]
    mono_compatible: Dict[str, bool]  # keys: "u1", "u2", "l"


@dataclass
class RbkBankModel:
    path: str
    keyboard: str
    bank_size: int
    slots: List[RbkSlotData] = field(default_factory=list)
    _bank: RegistrationBank | None = None

    @property
    def tone_model(self) -> str:
        if self.keyboard in ("CT-X3000", "CT-X5000"):
            return CTX_3000_5000
        return CTX_700_800


def _resolve_patch_name(tone_model: str, bank: int, program: int) -> str:
    inst = lookup_instrument(tone_model, bank, program)
    if inst is not None:
        return inst.name
    return f"B{bank}:P{program}"


def load_rbk(path: str | Path) -> RbkBankModel:
    p = Path(path)
    with open(p, "rb") as f:
        bank = RegistrationBank.readFile(f)
    fmt = REGISTRATION_FORMATS.get(bank.keyboard, {"bank_size": len(bank.registrations)})
    tone_model = CTX_3000_5000 if bank.keyboard in ("CT-X3000", "CT-X5000") else CTX_700_800
    slots: List[RbkSlotData] = []
    for idx, reg in enumerate(bank):
        u1_v, u2_v, l_v = reg.getVolumes()
        u1_p, u2_p, l_p = reg.getPans()
        p_u1, b_u1 = reg.getPatchBank(Part.U1)
        p_u2, b_u2 = reg.getPatchBank(Part.U2)
        p_l, b_l = reg.getPatchBank(Part.L)
        mono = reg.isMonoCompatible()
        slots.append(RbkSlotData(
            index=idx,
            volumes={"U1": int(u1_v), "U2": int(u2_v), "L": int(l_v)},
            pans={"U1": int(u1_p), "U2": int(u2_p), "L": int(l_p)},
            patches={"U1": (int(b_u1), int(p_u1)), "U2": (int(b_u2), int(p_u2)), "L": (int(b_l), int(p_l))},
            patch_names={
                "U1": _resolve_patch_name(tone_model, b_u1, p_u1),
                "U2": _resolve_patch_name(tone_model, b_u2, p_u2),
                "L": _resolve_patch_name(tone_model, b_l, p_l),
            },
            mono_compatible={k: bool(v) for k, v in mono.items()},
        ))
    return RbkBankModel(
        path=str(p),
        keyboard=bank.keyboard,
        bank_size=fmt["bank_size"],
        slots=slots,
        _bank=bank,
    )


def _clamp_midi(value: int) -> int:
    return max(0, min(127, int(value)))


def save_rbk(bank_model: RbkBankModel, output_path: str | Path) -> Path:
    if bank_model._bank is None:
        raise ValueError("RbkBankModel has no underlying RegistrationBank loaded")
    bank = bank_model._bank
    for slot in bank_model.slots:
        reg = bank[slot.index]
        reg.setVolumes(
            _clamp_midi(slot.volumes["U1"]),
            _clamp_midi(slot.volumes["U2"]),
            _clamp_midi(slot.volumes["L"]),
        )
        reg.setPans(
            _clamp_midi(slot.pans["U1"]),
            _clamp_midi(slot.pans["U2"]),
            _clamp_midi(slot.pans["L"]),
        )
        for key, part in (("U1", Part.U1), ("U2", Part.U2), ("L", Part.L)):
            b, pr = slot.patches[key]
            reg.setPatchBank(part, _clamp_midi(pr), _clamp_midi(b))

    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".rbk_", suffix=".tmp", dir=str(dest.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            bank.writeFile(f)
        os.replace(tmp_name, dest)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
    bank_model.path = str(dest)
    return dest
