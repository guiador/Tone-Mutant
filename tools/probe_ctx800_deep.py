"""Deep READ-ONLY hardware probe for Casio CT-X800 over USB-MIDI.

Strictly read-only: NEVER sends IPS writes (action=0x01), HBS uploads (action=0x05),
program changes (0xC0), control changes (0xB0), or note messages (0x90/0x80).
Only sends:
  - Universal Device Inquiry (F0 7E 7F 06 01 F7)
  - Casio IPR read (action=0x00)
  - Casio HBR read session: SBS(HBR) (0x08 0x02), HBR (0x04), ACK (0x0A), EBS (0x0E)
"""
from __future__ import annotations

import argparse
import binascii
from datetime import datetime, timezone
import json
from pathlib import Path
import struct
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from constants.constants import CTX_700_800
from services import ac7_service, ctx_tables, rbk_service
from services.ac7maker_engine.internal.midi7bit import midi_7bit_to_8bit
from services.y2c import ac7 as y2c_ac7

DEVICE_HEADER = [0xF0, 0x44, 0x19, 0x01, 0x7F]
DEVICE_INQUIRY = [0xF0, 0x7E, 0x7F, 0x06, 0x01, 0xF7]
ALLOWED_READ_ACTIONS = frozenset({0x00, 0x04, 0x08, 0x0A, 0x0E})
FORBIDDEN_WRITE_ACTIONS = frozenset({0x01, 0x03, 0x05})


def pair7(value: int) -> list[int]:
    if not 0 <= value <= 16383:
        raise ValueError(f"Expected 14-bit value 0..16383, got {value}")
    return [value & 0x7F, (value >> 7) & 0x7F]


def assert_read_only(packet: list[int]) -> None:
    if packet == DEVICE_INQUIRY:
        return
    if len(packet) < 8 or packet[0] != 0xF0 or packet[-1] != 0xF7 or packet[:5] != DEVICE_HEADER:
        raise ValueError(f"Invalid read-only SysEx framing: {bytes(packet[:8]).hex(' ')}")
    if any(not (0 <= b < 0x80) for b in packet[1:-1]):
        raise ValueError("SysEx payload contains non-7-bit byte")
    action = packet[5]
    if action in FORBIDDEN_WRITE_ACTIONS or action not in ALLOWED_READ_ACTIONS:
        raise RuntimeError(f"Refusing non-read-only SysEx action 0x{action:02X}")
    if action == 0x08 and (len(packet) < 8 or packet[6] != 0x02):
        raise RuntimeError("Only SBS(HBR) subcommand 0x02 (read) is allowed")


def ipr_packet(category: int, memory: int, parameter_set: int, block0: int, parameter: int, length: int = 1) -> list[int]:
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
    assert_read_only(pkt)
    return pkt


def hbr_sbs_packet() -> list[int]:
    pkt = DEVICE_HEADER + [0x08, 0x02, 0xF7]
    assert_read_only(pkt)
    return pkt


def hbr_request_packet(category: int, memory: int, parameter_set: int) -> list[int]:
    pkt = DEVICE_HEADER + [0x04, category & 0x7F, memory & 0x7F] + pair7(parameter_set) + [0xF7]
    assert_read_only(pkt)
    return pkt


def hbr_ack_packet(category: int, memory: int, parameter_set: int) -> list[int]:
    pkt = DEVICE_HEADER + [0x0A, category & 0x7F, memory & 0x7F] + pair7(parameter_set) + [0xF7]
    assert_read_only(pkt)
    return pkt


def hbr_ebs_packet(category: int, memory: int, parameter_set: int) -> list[int]:
    pkt = DEVICE_HEADER + [0x0E, category & 0x7F, memory & 0x7F] + pair7(parameter_set) + [0xF7]
    assert_read_only(pkt)
    return pkt


def decode_hbr_chunk(msg: list[int]) -> tuple[bytes, bool | None]:
    """Decode one Casio HBR action=0x05 chunk into raw 8-bit bytes and optional CRC match."""
    # Format matching ac7maker: F0 44 19 01 7F 05 cat mem psetL psetH lenL lenH <7-bit data+crc> F7
    if len(msg) < 18 or msg[:5] != DEVICE_HEADER or msg[5] != 0x05 or msg[-1] != 0xF7:
        return b"", None
    declared_len = msg[10] + 128 * msg[11]
    body_7bit = bytes(msg[12:-1])
    # Last 5 bytes are 7-bit-encoded 4-byte CRC32 (matches ac7maker upload format)
    if len(body_7bit) > 5:
        data_7 = body_7bit[:-5]
        crc_7 = body_7bit[-5:]
        try:
            data_8 = midi_7bit_to_8bit(data_7)
            crc_8 = midi_7bit_to_8bit(crc_7)
            if len(data_8) == declared_len and len(crc_8) == 4:
                expected = struct.unpack("<I", crc_8)[0]
                calc = binascii.crc32(bytes(msg[1:-1][:-5]))
                return data_8, (calc == expected)
        except Exception:
            pass
    # Fallback: decode entire body
    try:
        raw = midi_7bit_to_8bit(body_7bit)
        return raw[:declared_len], None
    except Exception:
        return b"", None


class _SimMidi:
    def __init__(self):
        self.sent = []

    def send_message(self, pkt: list[int]) -> None:
        assert_read_only(pkt)
        self.sent.append(pkt)

    def get_message(self):
        return None


def _drain_in(midi_in, max_time: float = 0.08) -> list[list[int]]:
    drained = []
    deadline = time.monotonic() + max_time
    while time.monotonic() < deadline:
        m = midi_in.get_message()
        if m is None:
            time.sleep(0.005)
        else:
            drained.append(list(m))
    return drained


def _send_ipr_and_wait(midi_in, midi_out, pkt: list[int], timeout: float, simulate: bool) -> dict | None:
    assert_read_only(pkt)
    midi_out.send_message(pkt)
    if simulate:
        return None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        m = midi_in.get_message()
        if m is None:
            time.sleep(0.003)
            continue
        msg = list(m)
        if len(msg) >= 8 and msg[:5] == DEVICE_HEADER and msg[-1] == 0xF7:
            action = msg[5]
            if action == 0x01 and len(msg) >= 26:
                cat, mem = msg[6], msg[7]
                pset = msg[8] + 128 * msg[9]
                blk = msg[16] + 128 * msg[17]
                param = msg[18] + 128 * msg[19]
                # Match requested coordinates
                if (cat, mem, pset, blk, param) == (
                    pkt[6], pkt[7], pkt[8] + 128 * pkt[9],
                    pkt[16] + 128 * pkt[17], pkt[18] + 128 * pkt[19]
                ):
                    return {"kind": "ipr_reply", "action": 1, "data": msg[24:-1], "hex": bytes(msg).hex(" ").upper()}
            else:
                return {"kind": f"action_0x{action:02X}", "action": action, "hex": bytes(msg).hex(" ").upper()}
    return None


def _hbr_download(midi_in, midi_out, cat: int, mem: int, pset: int, simulate: bool, max_packets: int = 1200) -> dict:
    res = {
        "category": cat,
        "memory": mem,
        "parameter_set": pset,
        "sbs_reply": None,
        "chunks": 0,
        "crc_ok": 0,
        "crc_fail": 0,
        "bytes_len": 0,
        "magic_hex": "",
        "got_ess": False,
        "raw_data": b"",
        "events": [],
    }
    if simulate:
        assert_read_only(hbr_sbs_packet())
        assert_read_only(hbr_request_packet(cat, mem, pset))
        assert_read_only(hbr_ack_packet(cat, mem, pset))
        assert_read_only(hbr_ebs_packet(cat, mem, pset))
        res["events"].append("simulated")
        return res

    _drain_in(midi_in, 0.1)
    # 1. SBS(HBR read)
    sbs = hbr_sbs_packet()
    assert_read_only(sbs)
    midi_out.send_message(sbs)
    deadline = time.monotonic() + 1.0
    got_sbs_ack = False
    while time.monotonic() < deadline:
        m = midi_in.get_message()
        if m is None:
            time.sleep(0.005)
            continue
        msg = list(m)
        if msg[:5] == DEVICE_HEADER and msg[-1] == 0xF7:
            res["sbs_reply"] = bytes(msg).hex(" ").upper()
            if msg[5] == 0x0A:
                got_sbs_ack = True
                break
            if msg[5] == 0x0F:
                res["events"].append(f"SBS NAK: {res['sbs_reply']}")
                return res
    if not got_sbs_ack:
        res["events"].append("SBS timeout")
        return res

    # 2. HBR request
    req = hbr_request_packet(cat, mem, pset)
    assert_read_only(req)
    midi_out.send_message(req)

    buf = bytearray()
    try:
        for _ in range(max_packets):
            deadline = time.monotonic() + 1.2
            got_pkt = False
            while time.monotonic() < deadline:
                m = midi_in.get_message()
                if m is None:
                    time.sleep(0.003)
                    continue
                msg = list(m)
                if msg[:5] != DEVICE_HEADER or msg[-1] != 0xF7:
                    continue
                action = msg[5]
                if action == 0x05:
                    chunk, crc_state = decode_hbr_chunk(msg)
                    buf.extend(chunk)
                    res["chunks"] += 1
                    if crc_state is True:
                        res["crc_ok"] += 1
                    elif crc_state is False:
                        res["crc_fail"] += 1
                    ack = hbr_ack_packet(cat, mem, pset)
                    assert_read_only(ack)
                    midi_out.send_message(ack)
                    got_pkt = True
                    break
                elif action == 0x0D:
                    res["got_ess"] = True
                    res["events"].append("ESS received")
                    got_pkt = True
                    break
                elif action == 0x0F:
                    res["events"].append(f"NAK: {bytes(msg).hex(' ').upper()}")
                    got_pkt = True
                    break
                else:
                    res["events"].append(f"msg action=0x{action:02X}: {bytes(msg).hex(' ').upper()}")
            if res["got_ess"] or not got_pkt or any(e.startswith("NAK") for e in res["events"]):
                break
            if len(buf) > 131072:
                res["events"].append("Safety cap 131072 bytes reached")
                break
    finally:
        ebs = hbr_ebs_packet(cat, mem, pset)
        assert_read_only(ebs)
        midi_out.send_message(ebs)
        time.sleep(0.15)
        _drain_in(midi_in, 0.1)

    res["raw_data"] = bytes(buf)
    res["bytes_len"] = len(buf)
    res["magic_hex"] = bytes(buf[:16]).hex(" ").upper()
    return res


def run_deep_probe(output_path: str | Path, simulate: bool = False) -> dict:
    report = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "simulate-read-only" if simulate else "hardware-read-only",
        "phases": {},
    }
    midi_in = midi_out = None
    try:
        if simulate:
            midi_in = midi_out = _SimMidi()
            report["selected_input"] = "SIMULATED"
            report["selected_output"] = "SIMULATED"
        else:
            import rtmidi2
            midi_in, midi_out = rtmidi2.MidiIn(), rtmidi2.MidiOut()
            ins = [(i, n) for i, n in enumerate(midi_in.ports) if "CASIO USB-MIDI" in n.upper()]
            outs = [(i, n) for i, n in enumerate(midi_out.ports) if "CASIO USB-MIDI" in n.upper()]
            if len(ins) != 1 or len(outs) != 1:
                raise RuntimeError(f"Expected 1 CASIO USB-MIDI pair; in={midi_in.ports} out={midi_out.ports}")
            midi_in.open_port(ins[0][0])
            midi_in.ignore_types(midi_sysex=False, midi_time=True, midi_sense=True)
            midi_out.open_port(outs[0][0])
            report["selected_input"] = ins[0][1]
            report["selected_output"] = outs[0][1]

        # Phase A: Universal Device Inquiry
        print("[Phase A] Universal Device Inquiry...", flush=True)
        _drain_in(midi_in, 0.05) if not simulate else None
        assert_read_only(DEVICE_INQUIRY)
        midi_out.send_message(DEVICE_INQUIRY)
        inq_replies = []
        if not simulate:
            deadline = time.monotonic() + 0.6
            while time.monotonic() < deadline:
                m = midi_in.get_message()
                if m is None:
                    time.sleep(0.01)
                    continue
                inq_replies.append(bytes(m).hex(" ").upper())
        report["phases"]["A_device_inquiry"] = inq_replies
        print(f"  replies: {inq_replies}", flush=True)

        # Phase B: Category & Memory Area Discovery
        print("[Phase B] Category/Memory discovery (cat=0..35)...", flush=True)
        active_cat_mem = []
        extra_mem_cats = {0, 1, 2, 3, 4, 20, 30, 31, 32}
        for cat in range(36):
            mems = (0, 1, 2, 3) if cat in extra_mem_cats else (1, 3)
            for mem in mems:
                pkt = ipr_packet(cat, mem, 0, 0, 0, 1)
                rep = _send_ipr_and_wait(midi_in, midi_out, pkt, timeout=0.09, simulate=simulate)
                if rep is not None:
                    active_cat_mem.append({"cat": cat, "mem": mem, "kind": rep["kind"], "data": rep.get("data"), "hex": rep["hex"]})
                    print(f"  ACTIVE cat={cat:2d} mem={mem} -> {rep['kind']} data={rep.get('data')}", flush=True)
        report["phases"]["B_category_memory"] = active_cat_mem

        # Phase C: cat=2, mem=3 deep parameter sweep (0..255) + 16-part mixer
        print("[Phase C] Scanning cat=2 mem=3 params 0..255...", flush=True)
        cat2_params = []
        for param in range(256):
            pkt = ipr_packet(2, 3, 0, 0, param, 1)
            rep = _send_ipr_and_wait(midi_in, midi_out, pkt, timeout=0.07, simulate=simulate)
            if rep is not None and rep["kind"] == "ipr_reply":
                cat2_params.append({"param": param, "data": rep["data"]})
        print(f"  cat=2 mem=3 responding params: {len(cat2_params)} -> {[x['param'] for x in cat2_params]}", flush=True)

        mixer_16 = []
        for blk in range(16):
            row = {"block": blk}
            for param, label in ((228, "tone"), (234, "volume"), (237, "pan")):
                pkt = ipr_packet(2, 3, 0, blk, param, 1)
                rep = _send_ipr_and_wait(midi_in, midi_out, pkt, timeout=0.12, simulate=simulate)
                if rep is not None and rep["kind"] == "ipr_reply":
                    data = rep["data"]
                    if label == "tone" and len(data) == 2:
                        prog, bank = data[0], data[1]
                        inst = ctx_tables.lookup_instrument(CTX_700_800, bank, prog)
                        row["tone_pair"] = [bank, prog]
                        row["tone_name"] = inst.name if inst else f"Unknown(B{bank}:P{prog})"
                    elif data:
                        row[label] = data[0]
            if len(row) > 1:
                mixer_16.append(row)
        print(f"  16-part mixer rows decoded: {len(mixer_16)}", flush=True)
        for r in mixer_16[:8]:
            print(f"    blk={r['block']:2d}: {r.get('tone_name','-'):12s} {r.get('tone_pair')} vol={r.get('volume')} pan={r.get('pan')}", flush=True)
        report["phases"]["C_system_mixer"] = {"params_blk0": cat2_params, "mixer_16parts": mixer_16}

        # Phase D: cat=3, mem=3 multi-parameter_set (0..3)
        print("[Phase D] Checking cat=3 mem=3 parameter_set 0..3...", flush=True)
        pset_results = []
        for pset in range(4):
            entry = {"parameter_set": pset}
            for param, label, ln in ((0, "name", 16), (43, "octave", 1), (44, "output_route", 1), (45, "volume", 1), (85, "dsp1_mod", 1)):
                pkt = ipr_packet(3, 3, pset, 0, param, ln)
                rep = _send_ipr_and_wait(midi_in, midi_out, pkt, timeout=0.15, simulate=simulate)
                if rep is not None and rep["kind"] == "ipr_reply":
                    if label == "name":
                        entry[label] = bytes(rep["data"]).decode("ascii", "replace")
                    else:
                        entry[label] = rep["data"]
            pset_results.append(entry)
            print(f"  pset={pset}: {entry}", flush=True)
        report["phases"]["D_live_tone_psets"] = pset_results

        # Phase E: Read-only HBR downloads (User Rhythms cat=30 slots 0..9, then cat=31, 32)
        print("[Phase E] Read-only HBR User Rhythms (cat=30, mem=1, slots 0..9)...", flush=True)
        rhythm_hbr = []
        captures_dir = Path(output_path).parent
        captures_dir.mkdir(parents=True, exist_ok=True)
        saved_first_ac7 = False
        for slot in range(10):
            dl = _hbr_download(midi_in, midi_out, 30, 1, slot, simulate=simulate)
            raw = dl.pop("raw_data", b"")
            if raw[:4] == b"AC07":
                try:
                    parsed = y2c_ac7.parse(raw)
                    rt = (y2c_ac7.build(parsed) == raw)
                    rep_ac7 = ac7_service.inspect_ac7(raw, target_model=CTX_700_800)
                    dl["ac7_parsed"] = True
                    dl["ac7_exact_rt"] = rt
                    dl["ac7_name"] = rep_ac7.internal_name
                    dl["ac7_elements"] = rep_ac7.element_count
                    dl["ac7_tempo"] = rep_ac7.tempo_bpm
                    dl["ac7_warnings"] = rep_ac7.warnings
                    if not saved_first_ac7 and not simulate:
                        live_path = captures_dir / f"live_ctx800_slot{slot}.ac7"
                        live_path.write_bytes(raw)
                        dl["saved_to"] = str(live_path)
                        saved_first_ac7 = True
                except Exception as exc:
                    dl["ac7_parsed"] = False
                    dl["ac7_error"] = str(exc)
            rhythm_hbr.append(dl)
            print(
                f"  slot={slot}: bytes={dl['bytes_len']} chunks={dl['chunks']} crc_ok={dl['crc_ok']} "
                f"ess={dl['got_ess']} name={dl.get('ac7_name', '-')} rt={dl.get('ac7_exact_rt', '-')} {dl['events']}",
                flush=True,
            )
            if not simulate and dl["sbs_reply"] is None and slot == 0:
                print("  SBS did not ACK; skipping remaining slots.", flush=True)
                break

        reg_hbr = []
        for cat in (31, 32):
            print(f"[Phase E] Read-only HBR Registration probe (cat={cat}, mem=1, set=0)...", flush=True)
            dl = _hbr_download(midi_in, midi_out, cat, 1, 0, simulate=simulate, max_packets=300)
            raw = dl.pop("raw_data", b"")
            if b"RBKH" in raw[:32] and not simulate:
                live_rbk = captures_dir / f"live_ctx800_cat{cat}_bank0.rbk"
                live_rbk.write_bytes(raw)
                dl["saved_to"] = str(live_rbk)
                try:
                    m = rbk_service.load_rbk(live_rbk)
                    dl["rbk_parsed"] = True
                    dl["rbk_keyboard"] = m.keyboard
                    dl["rbk_slots"] = len(m.slots)
                except Exception as exc:
                    dl["rbk_parsed"] = False
                    dl["rbk_error"] = str(exc)
            reg_hbr.append(dl)
            print(f"  cat={cat}: bytes={dl['bytes_len']} chunks={dl['chunks']} ess={dl['got_ess']} magic={dl['magic_hex']} {dl['events']}", flush=True)

        # Quick post-probe sanity check on CT-X800
        print("[Sanity Check] Confirming CT-X800 still answers cat=3 mem=3 p=45...", flush=True)
        sc = _send_ipr_and_wait(midi_in, midi_out, ipr_packet(3, 3, 0, 0, 45, 1), timeout=0.6, simulate=simulate)
        report["post_probe_sanity"] = sc
        print(f"  sanity: {sc}", flush=True)

        report["phases"]["E_hbr_rhythms"] = rhythm_hbr
        report["phases"]["E_hbr_registrations"] = reg_hbr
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
    parser.add_argument("--output", default="captures/ctx800-deep-readonly-20261228.json")
    parser.add_argument("--simulate", action="store_true")
    args = parser.parse_args()
    run_deep_probe(args.output, simulate=args.simulate)
    print(f"Saved: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
