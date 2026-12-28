"""Extended READ-ONLY diagnostic probe for Casio CT-X800 over USB-MIDI.

Strictly read-only: NEVER sends IPS writes (action=0x01), HBS uploads (action=0x05),
program changes, or note messages. Use --simulate to dry-run without hardware.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time

DEVICE_HEADER = [0xF0, 0x44, 0x19, 0x01, 0x7F]
ALLOWED_READ_ACTIONS = frozenset({0x00, 0x04, 0x08, 0x0A, 0x0E})
FORBIDDEN_WRITE_ACTIONS = frozenset({0x01, 0x03, 0x05})


def pair7(value: int) -> list[int]:
    if not 0 <= value <= 16383:
        raise ValueError(f"Expected 14-bit value 0..16383, got {value}")
    return [value & 0x7F, (value >> 7) & 0x7F]


def ipr_packet(category: int, memory: int, parameter_set: int, block0: int, parameter: int, length: int = 1) -> list[int]:
    """Build a Casio Individual Parameter Request (action=0x00, strictly read-only)."""
    if not 1 <= length <= 24:
        raise ValueError("IPR read length must be 1..24")
    pkt = (
        DEVICE_HEADER
        + [0x00, category & 0x7F, memory & 0x7F]
        + pair7(parameter_set)
        + [0, 0, 0, 0, 0, 0]
        + pair7(block0)
        + pair7(parameter)
        + [0, 0]
        + pair7(length - 1)
        + [0xF7]
    )
    _assert_read_only(pkt)
    return pkt


def hbr_sbs_packet() -> list[int]:
    """Start Bulk Session for READ (command=0x08, sub_command=0x02)."""
    pkt = DEVICE_HEADER + [0x08, 0x02, 0xF7]
    _assert_read_only(pkt)
    return pkt


def hbr_request_packet(category: int, memory: int, parameter_set: int) -> list[int]:
    """High-speed Bulk Read request (command=0x04, strictly read-only)."""
    pkt = DEVICE_HEADER + [0x04, category & 0x7F, memory & 0x7F] + pair7(parameter_set) + [0xF7]
    _assert_read_only(pkt)
    return pkt


def hbr_ebs_packet(category: int, memory: int, parameter_set: int) -> list[int]:
    """End Bulk Session packet (command=0x0E)."""
    pkt = DEVICE_HEADER + [0x0E, category & 0x7F, memory & 0x7F] + pair7(parameter_set) + [0xF7]
    _assert_read_only(pkt)
    return pkt


def _assert_read_only(packet: list[int]) -> None:
    if packet[0] != 0xF0 or packet[-1] != 0xF7 or packet[:5] != DEVICE_HEADER:
        raise ValueError("Invalid Casio SysEx packet framing")
    if any(not (0 <= b < 0x80) for b in packet[1:-1]):
        raise ValueError("SysEx payload contains non-7-bit byte")
    action = packet[5]
    if action in FORBIDDEN_WRITE_ACTIONS or action not in ALLOWED_READ_ACTIONS:
        raise RuntimeError(f"Refusing non-read-only SysEx action 0x{action:02X}")


def parse_reply(message) -> dict | None:
    msg = list(message)
    if len(msg) < 8 or msg[:5] != DEVICE_HEADER or msg[-1] != 0xF7:
        return None
    if any(not (0 <= b < 0x80) for b in msg[1:-1]):
        return None
    action = msg[5]
    if action == 0x01 and len(msg) >= 26:
        return {
            "kind": "ipr_reply",
            "category": msg[6],
            "memory": msg[7],
            "parameter_set": msg[8] + 128 * msg[9],
            "block": msg[16] + 128 * msg[17],
            "parameter": msg[18] + 128 * msg[19],
            "data": msg[24:-1],
        }
    return {"kind": f"action_0x{action:02X}", "action": action, "length": len(msg), "raw_hex": bytes(msg).hex(" ").upper()}


def build_probe_plan() -> list[dict]:
    """Return finite, strictly read-only probe plan for CT-X800."""
    steps: list[dict] = [
        {"group": "sanity_tone", "name": "Tone Name (cat=3,mem=3,p=0)", "packet": ipr_packet(3, 3, 0, 0, 0, 16), "timeout": 0.6},
        {"group": "sanity_tone", "name": "Tone Volume (cat=3,mem=3,p=45)", "packet": ipr_packet(3, 3, 0, 0, 45, 1), "timeout": 0.6},
    ]
    # System/Mixer probes (cat=2, mem=3)
    for param in list(range(0, 11)) + [228, 234, 237]:
        block_range = range(4) if param in (228, 234, 237) else (0,)
        for blk in block_range:
            steps.append({
                "group": "system_mixer",
                "name": f"Sys/Mixer cat=2 mem=3 blk={blk} p={param}",
                "packet": ipr_packet(2, 3, 0, blk, param, 1),
                "timeout": 0.4,
            })
    # Read-only HBR probes for User Rhythms (cat=30, mem=1) and Registrations (cat=31/32, mem=1)
    for cat, label in ((30, "User Rhythm slot 0"), (31, "Registration cat=31 slot 0"), (32, "Registration cat=32 slot 0")):
        steps.append({
            "group": "bulk_read_probe",
            "name": f"HBR {label} (cat={cat}, mem=1, set=0)",
            "packet": hbr_request_packet(cat, 1, 0),
            "hbr_meta": (cat, 1, 0),
            "timeout": 1.5,
        })
    return steps


class _SimulatedMidi:
    """In-memory fake MIDI transport for safe --simulate testing."""

    def send_message(self, packet: list[int]) -> None:
        _assert_read_only(packet)

    def get_message(self):
        return None


def run_probe(output_path: str | Path, simulate: bool = False) -> dict:
    plan = build_probe_plan()
    report = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "simulate-read-only" if simulate else "hardware-read-only",
        "device_header_hex": bytes(DEVICE_HEADER).hex(" ").upper(),
        "requests_planned": len(plan),
        "results": [],
    }

    midi_in = midi_out = None
    try:
        if simulate:
            midi_in = midi_out = _SimulatedMidi()
            report["selected_input"] = "SIMULATED"
            report["selected_output"] = "SIMULATED"
        else:
            import rtmidi2
            midi_in, midi_out = rtmidi2.MidiIn(), rtmidi2.MidiOut()
            ins = [(i, n) for i, n in enumerate(midi_in.ports) if "CASIO USB-MIDI" in n.upper()]
            outs = [(i, n) for i, n in enumerate(midi_out.ports) if "CASIO USB-MIDI" in n.upper()]
            if len(ins) != 1 or len(outs) != 1:
                raise RuntimeError(
                    f"Expected exactly 1 CASIO USB-MIDI input & output; found in={midi_in.ports}, out={midi_out.ports}"
                )
            midi_in.open_port(ins[0][0])
            midi_in.ignore_types(midi_sysex=False, midi_time=True, midi_sense=True)
            midi_out.open_port(outs[0][0])
            report["selected_input"] = ins[0][1]
            report["selected_output"] = outs[0][1]

        for step in plan:
            pkt = step["packet"]
            _assert_read_only(pkt)
            entry = {
                "group": step["group"],
                "name": step["name"],
                "request_hex": bytes(pkt).hex(" ").upper(),
                "replies": [],
            }
            if step.get("hbr_meta") and not simulate:
                sbs = hbr_sbs_packet()
                midi_out.send_message(sbs)
                time.sleep(0.15)
            midi_out.send_message(pkt)
            if not simulate:
                deadline = time.monotonic() + step["timeout"]
                while time.monotonic() < deadline:
                    msg = midi_in.get_message()
                    if msg is None:
                        time.sleep(0.01)
                        continue
                    parsed = parse_reply(msg)
                    entry["replies"].append(parsed or {"raw_hex": bytes(msg).hex(" ").upper()})
                    if step.get("hbr_meta"):
                        # Record first response chunk / ACK and end session cleanly without modifying data
                        if parsed and parsed.get("action") in (0x08, 0x05, 0x06, 0x07, 0x0D):
                            break
                    elif parsed and parsed.get("kind") == "ipr_reply":
                        break
                if step.get("hbr_meta"):
                    cat, mem, pset = step["hbr_meta"]
                    midi_out.send_message(hbr_ebs_packet(cat, mem, pset))
                    time.sleep(0.1)
                time.sleep(0.05)
            else:
                entry["replies"].append({"kind": "simulated_no_hardware"})
            report["results"].append(entry)
    finally:
        if not simulate and midi_in is not None:
            midi_in.close_port()
        if not simulate and midi_out is not None:
            midi_out.close_port()
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="captures/ctx800-extended-readonly.json")
    parser.add_argument("--simulate", action="store_true", help="Run safely without opening MIDI hardware")
    args = parser.parse_args()
    rep = run_probe(args.output, simulate=args.simulate)
    print(f"Probe complete ({rep['mode']}): {len(rep['results'])} requests -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
