"""Intermediate rhythm representation, shared by both sides of the converter."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from . import yamaha
from .smf import Ev

# Casio rhythm parts, in the order the CT-X mixer shows them.
CASIO_PARTS = ["drum", "perc", "bass", "chord1", "chord2",
               "chord3", "chord4", "chord5"]

# CT-X accomp part -> MIDI channel (0-based).  Verified against the
# CT-X3000/5000 MIDI Implementation, section 1.3.2, part table: parts 09-16
# are Accomp Percussion, Drum, Bass, Chord1..Chord5 on channels 9-16.
# This is the same channel layout Yamaha styles use, so the mapping below is
# a straight channel-for-channel pass-through.
CTX_ACCOMP_CHANNELS = {
    "perc": 8, "drum": 9, "bass": 10, "chord1": 11,
    "chord2": 12, "chord3": 13, "chord4": 14, "chord5": 15,
}

# Layout for the preview MIDI.  "gm" puts both drum parts on channel 10 so a
# normal MIDI player auditions them as drums; "ctx" mirrors the keyboard.
# Note the CT-X accomp parts are transmit-only -- the MIDI Implementation
# lists no receive channel for port A -- so neither layout can drive the
# accompaniment engine from outside.
MIDI_LAYOUTS = {
    "gm": {"drum": 9, "perc": 9, "bass": 0, "chord1": 1, "chord2": 2,
           "chord3": 3, "chord4": 4, "chord5": 5},
    "ctx": CTX_ACCOMP_CHANNELS,
}

# Yamaha style part -> Casio part
PART_MAP = {
    "rhythm_main": "drum",
    "rhythm_sub":  "perc",
    "bass":        "bass",
    "chord1":      "chord1",
    "chord2":      "chord2",
    "pad":         "chord3",
    "phrase1":     "chord4",
    "phrase2":     "chord5",
}

# Yamaha section marker -> Casio rhythm element
ELEMENT_MAP = {
    "Intro A": "Intro1", "Intro B": "Intro2",
    "Intro C": "Intro3", "Intro D": "Intro4",
    "Main A": "Variation1", "Main B": "Variation2",
    "Main C": "Variation3", "Main D": "Variation4",
    "Fill In AA": "Fill1", "Fill In BB": "Fill2",
    "Fill In CC": "Fill3", "Fill In DD": "Fill4",
    "Fill In BA": "Fill1", "Fill In AB": "Fill2",
    "Ending A": "Ending1", "Ending B": "Ending2",
    "Ending C": "Ending3", "Ending D": "Ending4",
}

ELEMENT_ORDER = ["Variation1", "Variation2", "Variation3", "Variation4",
                 "Fill1", "Fill2", "Fill3", "Fill4",
                 "Intro1", "Intro2", "Intro3", "Intro4",
                 "Ending1", "Ending2", "Ending3", "Ending4"]

# CT-X5000 front panel drives 6 elements; the rest are reachable only from
# a rhythm that stores them, so keep this list for the --minimal preset.
CTX_CORE_ELEMENTS = ["Variation1", "Variation2", "Fill1", "Fill2",
                     "Intro1", "Ending1"]


@dataclass
class Note:
    tick: int
    dur: int
    key: int
    vel: int


@dataclass
class Part:
    role: str
    tone: int = 0            # GM program (0-based); drums use kit number
    casio_tone: tuple = None  # (program, bank) once tonemap has chosen one
    casio_name: str = ""      # what Casio calls that tone, for reporting
    msb: int = 0
    lsb: int = 0
    volume: int = 100
    pan: int = 64
    volume_explicit: bool = False
    pan_explicit: bool = False
    reverb: int = 40
    chorus: int = 0
    notes: list = field(default_factory=list)
    controllers: list = field(default_factory=list)   # [(tick, casio_code, value)]
    casm_source_chord: Optional[int] = None
    casm_ntr: Optional[int] = None
    casm_ntt: Optional[int] = None
    casm_high_key: Optional[int] = None
    casm_retrigger: Optional[int] = None
    casm_low_limit: int = 0
    casm_high_limit: int = 127
    casio_chord_table: Optional[int] = None
    casio_break: Optional[int] = None
    casio_inversion: Optional[int] = None
    casio_retrigger: Optional[int] = None
    casio_froot: Optional[int] = None

    @property
    def is_drum(self):
        return self.role in ("drum", "perc")


@dataclass
class Element:
    name: str
    bars: int
    parts: dict = field(default_factory=dict)   # role -> Part

    @property
    def length_ticks_key(self):
        return self.bars


@dataclass
class Rhythm:
    name: str = "RHYTHM"
    tempo_bpm: float = 120.0
    numerator: int = 4
    denominator: int = 4
    ppqn: int = 96
    elements: dict = field(default_factory=dict)   # name -> Element
    casm_notes: list = field(default_factory=list)

    @property
    def ticks_per_bar(self):
        return int(self.ppqn * 4 * self.numerator / self.denominator)


def _pair_notes(events):
    """Turn note_on/note_off pairs into (channel -> [Note])."""
    out, open_notes = {}, {}
    for e in events:
        if e.kind == "note_on":
            open_notes.setdefault((e.ch, e.a), []).append((e.tick, e.b))
        elif e.kind == "note_off":
            stack = open_notes.get((e.ch, e.a))
            if not stack:
                continue
            start, vel = stack.pop(0)
            out.setdefault(e.ch, []).append(
                Note(start, max(1, e.tick - start), e.a, vel))
    # notes never released: give them a short default length
    for (ch, key), stack in open_notes.items():
        for start, vel in stack:
            out.setdefault(ch, []).append(Note(start, 24, key, vel))
    for ch in out:
        out[ch].sort(key=lambda n: (n.tick, n.key))
    return out


_CC_FIELD = {0: "msb", 32: "lsb", 7: "volume", 10: "pan",
             91: "reverb", 93: "chorus"}


def _mixer(setup_evs):
    """channel -> dict of tone/volume/pan/reverb/chorus from a run of events."""
    m = {}
    for e in setup_evs:
        d = m.setdefault(e.ch, {})
        if e.kind == "pc":
            d["tone"] = e.a
        elif e.kind == "cc" and e.a in _CC_FIELD:
            d[_CC_FIELD[e.a]] = e.b
    return m


def mixer_at(style: yamaha.Style, before):
    """Each channel's voice and mix as of a tick, by replaying every change.

    Reading only the SInt block, as this did, is wrong for most styles.  SInt
    is an initialise: Bandari 05's sets all sixteen channels to bank 0/113
    program 0, a grand piano, and the voices the style actually plays are
    sent again at the START OF EACH SECTION -- bass program 33, chord1 51,
    chord3 50, chord5 3 for its Main B, and a different set for Main D.
    Taking SInt alone therefore reported every melodic part in every style as
    a grand piano, and the tone mapping faithfully gave them all one.

    Replaying in order is also what a sequencer does, so a section that does
    not re-send a program keeps the one in force, which is what the style
    means by leaving it out.
    """
    return _mixer([e for e in style.events
                   if e.kind in ("pc", "cc") and e.tick < before])


def from_style(
    style: yamaha.Style,
    ppqn=96,
    elements=None,
    use_casm: bool = True,
    normalize_casm_root: bool = True,
) -> Rhythm:
    """Convert a parsed Yamaha style into the neutral Rhythm IR."""
    import os

    r = Rhythm(name=os.path.splitext(os.path.basename(style.path))[0][:12].upper(),
               tempo_bpm=style.tempo_bpm,
               numerator=style.numerator,
               denominator=style.denominator,
               ppqn=ppqn)

    scale = ppqn / style.division
    notes_by_ch = _pair_notes(style.events)
    ctrl_by_ch: dict = {}
    for e in style.events:
        if e.kind == "cc" and e.a in (1, 11, 71, 74):
            ctrl_by_ch.setdefault(e.ch, []).append(e)
        elif e.kind == "pb":
            ctrl_by_ch.setdefault(e.ch, []).append(e)
    tpb = style.ticks_per_bar

    # Index CASM CTAB entries by (section_name, dest_channel)
    ctabs_by_sec_dest: dict = {}
    if use_casm:
        for ct in style.ctabs:
            ctabs_by_sec_dest.setdefault((ct.section, ct.dest_channel), []).append(ct)

    logged_casm: set = set()

    for sec in yamaha.musical_sections(style):
        elem_name = ELEMENT_MAP.get(sec.name)
        if elem_name is None or (elements and elem_name not in elements):
            continue
        bars = max(1, round((sec.end - sec.start) / tpb))
        mix = mixer_at(style, sec.end)
        el = Element(elem_name, bars)
        limit = sec.start + bars * tpb
        # First pass: resolve CASM routing per destination channel so a source channel
        # routed to one Casio part is not reused as a direct fallback by another part.
        resolved = {}
        claimed_by_casm: set[int] = set()
        for dest_ch, role in yamaha.YAMAHA_CHANNELS.items():
            chosen = None
            src_from_casm = None
            if use_casm:
                cands = list(ctabs_by_sec_dest.get((sec.name, dest_ch), ()))
                if not cands:
                    cands = list(ctabs_by_sec_dest.get(("?", dest_ch), ()))
                with_notes = []
                for ct in cands:
                    ch_notes = [n for n in notes_by_ch.get(ct.src_channel, []) if sec.start <= n.tick < limit]
                    if ch_notes:
                        rank = (
                            1 if ct.note_mute == 0x0FFF else 0,
                            bin(ct.note_mute).count("1"),
                            1 if ct.source_root == 0 else 0,
                            1 if ct.src_channel == dest_ch else 0,
                            len(ch_notes),
                        )
                        with_notes.append((rank, ct, ch_notes))
                if with_notes:
                    with_notes.sort(key=lambda item: item[0], reverse=True)
                    _rank, chosen, src_from_casm = with_notes[0]
                    claimed_by_casm.add(chosen.src_channel)
            resolved[dest_ch] = (role, chosen, src_from_casm)

        for dest_ch, role in yamaha.YAMAHA_CHANNELS.items():
            role, chosen, src_from_casm = resolved[dest_ch]
            src_ch = dest_ch
            root_shift = 0
            if chosen is not None and src_from_casm is not None:
                src = src_from_casm
                src_ch = chosen.src_channel
                if (
                    normalize_casm_root
                    and dest_ch >= 10
                    and chosen.ntr == 0
                    and 1 <= chosen.source_root <= 11
                ):
                    r_val = chosen.source_root
                    root_shift = -r_val if r_val <= 6 else (12 - r_val)
            elif dest_ch in claimed_by_casm:
                src = []
            else:
                src = [n for n in notes_by_ch.get(dest_ch, []) if sec.start <= n.tick < limit]

            if not src:
                continue

            p = Part(PART_MAP[role])
            cfg = mix.get(src_ch) or mix.get(dest_ch, {})
            for k in ("tone", "msb", "lsb", "volume", "pan", "reverb", "chorus"):
                if k in cfg:
                    setattr(p, k, cfg[k])
            p.volume_explicit = "volume" in cfg
            p.pan_explicit = "pan" in cfg
            for n in src:
                t = round((n.tick - sec.start) * scale)
                d = max(1, round(min(n.dur, limit - n.tick) * scale))
                key = max(0, min(127, n.key + root_shift))
                p.notes.append(Note(t, d, key, n.vel))
            if chosen is not None and chosen.kind == "Ctab":
                p.casm_source_chord = chosen.source_chord
                p.casm_ntr = chosen.ntr
                p.casm_ntt = chosen.ntt
                p.casm_high_key = chosen.high_key
                p.casm_low_limit = chosen.low_limit
                p.casm_high_limit = chosen.high_limit
                p.casm_retrigger = chosen.retrigger
            if not p.is_drum:
                last_by_code: dict = {}
                for e in ctrl_by_ch.get(src_ch, ()):
                    if not (sec.start <= e.tick < limit):
                        continue
                    t = round((e.tick - sec.start) * scale)
                    if e.kind == "cc":
                        code = {1: 0xB0, 11: 0xB5, 74: 0xBA, 71: 0xBB}[e.a]
                        val = e.b & 0x7F
                    else:
                        code = 0x8E
                        v = max(-128, min(127, int((e.b * 128 + e.a - 8192) / 64)))
                        val = (256 + v) & 0xFF if v < 0 else v & 0xFF
                    if last_by_code.get(code) == val:
                        continue
                    if p.controllers and p.controllers[-1][0] == t and p.controllers[-1][1] == code:
                        p.controllers[-1] = (t, code, val)
                    else:
                        p.controllers.append((t, code, val))
                    last_by_code[code] = val
            el.parts[p.role] = p

            if (src_ch != dest_ch or root_shift != 0) and (elem_name, p.role) not in logged_casm:
                logged_casm.add((elem_name, p.role))
                r.casm_notes.append(
                    f"CASM {elem_name}/{p.role}: src ch {src_ch + 1} -> ch {dest_ch + 1}, root shift {root_shift:+d}"
                )
        if el.parts:
            r.elements[elem_name] = el
    return r


def to_midi_events(r: Rhythm, element: str, layout="gm"):
    """Render one element back to MIDI events, for auditioning a conversion."""
    el = r.elements[element]
    chan = MIDI_LAYOUTS[layout]
    evs = [Ev(0, "meta", meta=0x51,
              data=int(60_000_000 / r.tempo_bpm).to_bytes(3, "big"))]
    for role, p in el.parts.items():
        ch = chan[role]
        if not p.is_drum:
            evs.append(Ev(0, "pc", ch, p.tone))
        evs.append(Ev(0, "cc", ch, 7, p.volume))
        evs.append(Ev(0, "cc", ch, 10, p.pan))
        for n in p.notes:
            evs.append(Ev(n.tick, "note_on", ch, n.key, n.vel))
            evs.append(Ev(n.tick + n.dur, "note_off", ch, n.key, 0))
    return evs
