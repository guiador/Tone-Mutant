"""Live Casio CT-X800 USB-MIDI service (HBR read, HBS write with backup & readback verify, live mixer).

Zero Qt imports. Uses midi7bit (GPL-3.0, from michgz/ac7maker) and services.ac7_service / ctx_tables.
Always validates payloads before writing, supports an optional MIDI port suspend/resume hook
so it never collides with Tone-Mutant's active MidiService connection.
"""
from __future__ import annotations

import binascii
import hashlib
import logging
import struct
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from constants.constants import CTX_700_800
from services import ac7_service, ctx_tables
from services.ac7maker_engine.internal.midi7bit import midi_7bit_to_8bit, midi_8bit_to_7bit
from services.y2c import ac7 as y2c_ac7

logger = logging.getLogger(__name__)

DEVICE_HEADER = (0xF0, 0x44, 0x19, 0x01, 0x7F)
RHYTHM_CATEGORY = 30
USER_MEMORY = 1
SYSTEM_CATEGORY = 2
LIVE_MEMORY = 3
MAX_RHYTHM_SLOTS = 10
MAX_AC7_BYTES = ctx_tables.MAX_AC7_BYTES
HBS_CHUNK_SIZE = 0x80  # 128 raw bytes per packet (matches Casio / ac7maker)


def pair7(value: int) -> List[int]:
    if not 0 <= value <= 16383:
        raise ValueError(f"Expected 14-bit value 0..16383, got {value}")
    return [value & 0x7F, (value >> 7) & 0x7F]


def build_ipr_packet(category: int, memory: int, pset: int, block0: int, param: int, length: int = 1) -> List[int]:
    return (
        list(DEVICE_HEADER)
        + [0x00, category & 0x7F, memory & 0x7F]
        + pair7(pset)
        + [0, 0, 0, 0, 0, 0]
        + pair7(block0)
        + pair7(param)
        + [0, 0]
        + pair7(length - 1)
        + [0xF7]
    )


def build_sbs_packet(for_write: bool = False) -> List[int]:
    return list(DEVICE_HEADER) + [0x08, 0x03 if for_write else 0x02, 0xF7]


def build_hbr_packet(category: int, memory: int, pset: int) -> List[int]:
    return list(DEVICE_HEADER) + [0x04, category & 0x7F, memory & 0x7F] + pair7(pset) + [0xF7]


def build_ack_packet(category: int, memory: int, pset: int) -> List[int]:
    return list(DEVICE_HEADER) + [0x0A, category & 0x7F, memory & 0x7F] + pair7(pset) + [0xF7]


def build_ess_packet(category: int, memory: int, pset: int) -> List[int]:
    return list(DEVICE_HEADER) + [0x0D, category & 0x7F, memory & 0x7F] + pair7(pset) + [0xF7]


def build_ebs_packet(category: int, memory: int, pset: int) -> List[int]:
    return list(DEVICE_HEADER) + [0x0E, category & 0x7F, memory & 0x7F] + pair7(pset) + [0xF7]


def build_hbs_packet(category: int, memory: int, pset: int, chunk: bytes) -> List[int]:
    if not chunk or len(chunk) > HBS_CHUNK_SIZE:
        raise ValueError(f"HBS chunk must be 1..{HBS_CHUNK_SIZE} bytes, got {len(chunk)}")
    body = bytearray(DEVICE_HEADER)
    body.extend([0x05, category & 0x7F, memory & 0x7F])
    body.extend(pair7(pset))
    body.extend(pair7(len(chunk)))
    body.extend(midi_8bit_to_7bit(chunk))
    crc_val = binascii.crc32(bytes(body[1:]))
    body.extend(midi_8bit_to_7bit(struct.pack("<I", crc_val)))
    body.append(0xF7)
    return list(body)


def decode_hbr_chunk(msg: Sequence[int]) -> Tuple[bytes, Optional[bool]]:
    """Decode one Casio HBR action=0x05 chunk into (raw_8bit_bytes, crc_ok_or_None)."""
    if len(msg) < 18 or tuple(msg[:5]) != DEVICE_HEADER or msg[5] != 0x05 or msg[-1] != 0xF7:
        return b"", None
    declared_len = msg[10] + 128 * msg[11]
    body_7bit = bytes(msg[12:-1])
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
        except Exception as exc:
            logger.debug("CRC decode failed for HBR chunk: %s", exc)
    try:
        raw = midi_7bit_to_8bit(body_7bit)
        return raw[:declared_len], None
    except Exception as exc:
        logger.debug("Raw 7-bit decode failed for HBR chunk: %s", exc)
        return b"", None


def list_casio_ports() -> Tuple[List[str], List[str]]:
    import rtmidi2
    mi, mo = rtmidi2.MidiIn(), rtmidi2.MidiOut()
    ins = [n for n in mi.ports if "CASIO USB-MIDI" in n.upper()]
    outs = [n for n in mo.ports if "CASIO USB-MIDI" in n.upper()]
    return ins, outs


def _open_casio_ports():
    import rtmidi2
    mi, mo = rtmidi2.MidiIn(), rtmidi2.MidiOut()
    ins = [(i, n) for i, n in enumerate(mi.ports) if "CASIO USB-MIDI" in n.upper()]
    outs = [(i, n) for i, n in enumerate(mo.ports) if "CASIO USB-MIDI" in n.upper()]
    if len(ins) != 1 or len(outs) != 1:
        raise RuntimeError(
            f"Expected exactly 1 CASIO USB-MIDI input/output pair; found in={mi.ports}, out={mo.ports}"
        )
    mi.open_port(ins[0][0])
    mi.ignore_types(midi_sysex=False, midi_time=True, midi_sense=True)
    mo.open_port(outs[0][0])
    return mi, mo


def _drain(midi_in, duration: float = 0.08) -> None:
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        if midi_in.get_message() is None:
            time.sleep(0.005)


def _wait_for_ack(midi_in, timeout: float = 2.0) -> Tuple[bool, Optional[bytes]]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        m = midi_in.get_message()
        if m is None:
            time.sleep(0.003)
            continue
        if len(m) >= 7 and tuple(m[:5]) == DEVICE_HEADER and m[-1] == 0xF7:
            if m[5] == 0x0A:
                return True, bytes(m)
            if m[5] == 0x0F:
                return False, bytes(m)
    return False, None


def _hbr_download_on_ports(
    midi_in,
    midi_out,
    category: int,
    memory: int,
    param_set: int,
    max_packets: int = 1500,
    timeout: float = 1.5,
) -> dict:
    _drain(midi_in, 0.08)
    midi_out.send_message(build_sbs_packet(for_write=False))
    ok, sbs_reply = _wait_for_ack(midi_in, timeout=timeout)
    if not ok:
        raise RuntimeError(f"SBS(HBR) rejected or timed out (reply={sbs_reply.hex(' ').upper() if sbs_reply else None})")

    buf = bytearray()
    chunks = crc_ok = crc_fail = 0
    got_ess = False
    try:
        midi_out.send_message(build_hbr_packet(category, memory, param_set))
        for _ in range(max_packets):
            deadline = time.monotonic() + timeout
            got_pkt = False
            while time.monotonic() < deadline:
                m = midi_in.get_message()
                if m is None:
                    time.sleep(0.003)
                    continue
                if len(m) < 7 or tuple(m[:5]) != DEVICE_HEADER or m[-1] != 0xF7:
                    continue
                action = m[5]
                if action == 0x05:
                    chunk, crc_state = decode_hbr_chunk(m)
                    buf.extend(chunk)
                    chunks += 1
                    if crc_state is True:
                        crc_ok += 1
                    elif crc_state is False:
                        crc_fail += 1
                    midi_out.send_message(build_ack_packet(category, memory, param_set))
                    got_pkt = True
                    break
                if action == 0x0D:
                    got_ess = True
                    got_pkt = True
                    break
                if action == 0x0F:
                    raise RuntimeError(f"CT-X800 returned NAK during HBR: {bytes(m).hex(' ').upper()}")
            if got_ess or not got_pkt:
                break
            if len(buf) > 262144:
                break
    finally:
        midi_out.send_message(build_ebs_packet(category, memory, param_set))
        time.sleep(0.12)
        _drain(midi_in, 0.08)

    raw = bytes(buf)
    return {
        "category": category,
        "memory": memory,
        "param_set": param_set,
        "raw_data": raw,
        "size_bytes": len(raw),
        "chunks": chunks,
        "crc_ok": crc_ok,
        "crc_fail": crc_fail,
        "got_ess": got_ess,
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def _hbs_upload_on_ports(
    midi_in,
    midi_out,
    category: int,
    memory: int,
    param_set: int,
    data: bytes,
    timeout: float = 3.0,
) -> dict:
    _drain(midi_in, 0.1)
    midi_out.send_message(build_sbs_packet(for_write=True))
    ok, sbs_reply = _wait_for_ack(midi_in, timeout=timeout)
    if not ok:
        raise RuntimeError(f"SBS(HBS) rejected or timed out (reply={sbs_reply.hex(' ').upper() if sbs_reply else None})")

    sent_chunks = 0
    try:
        for offset in range(0, len(data), HBS_CHUNK_SIZE):
            chunk = data[offset:offset + HBS_CHUNK_SIZE]
            pkt = build_hbs_packet(category, memory, param_set, chunk)
            midi_out.send_message(pkt)
            ack_ok, ack_reply = _wait_for_ack(midi_in, timeout=timeout)
            if not ack_ok:
                raise RuntimeError(
                    f"HBS chunk {sent_chunks} (offset {offset}) rejected/timed out "
                    f"(reply={ack_reply.hex(' ').upper() if ack_reply else None})"
                )
            sent_chunks += 1
        midi_out.send_message(build_ess_packet(category, memory, param_set))
        time.sleep(0.25)
    finally:
        midi_out.send_message(build_ebs_packet(category, memory, param_set))
        time.sleep(0.25)
        _drain(midi_in, 0.1)

    return {"sent_chunks": sent_chunks, "bytes_sent": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def validate_ac7_for_upload(ac7_bytes: bytes) -> ac7_service.Ac7Report:
    if ac7_bytes[:4] != b"AC07":
        raise ValueError(f"Refusing upload: not an AC07 rhythm (magic={ac7_bytes[:4]!r})")
    if len(ac7_bytes) > MAX_AC7_BYTES:
        raise ValueError(f"Refusing upload: AC7 size {len(ac7_bytes)} exceeds 64 KB limit ({MAX_AC7_BYTES})")
    # Ensure full parse + round-trip sanity before writing to hardware
    parsed = y2c_ac7.parse(ac7_bytes)
    _ = y2c_ac7.build(parsed)
    return ac7_service.inspect_ac7(ac7_bytes, target_model=CTX_700_800)


def download_hbr(
    category: int,
    memory: int = USER_MEMORY,
    param_set: int = 0,
    max_packets: int = 1500,
    timeout: float = 1.5,
    ports=None,
) -> dict:
    owns = ports is None
    mi, mo = _open_casio_ports() if owns else ports
    try:
        return _hbr_download_on_ports(mi, mo, category, memory, param_set, max_packets=max_packets, timeout=timeout)
    finally:
        if owns:
            mi.close_port()
            mo.close_port()


def download_user_rhythm(slot: int, ports=None, timeout: float = 1.5) -> dict:
    if not 0 <= int(slot) < MAX_RHYTHM_SLOTS:
        raise ValueError(f"CT-X800 User Rhythm slot must be 0..9, got {slot}")
    dl = download_hbr(RHYTHM_CATEGORY, USER_MEMORY, int(slot), max_packets=1500, timeout=timeout, ports=ports)
    dl["slot"] = int(slot)
    dl["rhythm_number"] = 196 + int(slot)
    raw = dl["raw_data"]
    if raw[:4] == b"AC07":
        try:
            dl["report"] = ac7_service.inspect_ac7(raw, target_model=CTX_700_800)
        except Exception as exc:
            dl["report"] = None
            dl["parse_error"] = str(exc)
    else:
        dl["report"] = None
    return dl


def download_all_user_rhythms(
    slots: Sequence[int] = tuple(range(MAX_RHYTHM_SLOTS)),
    progress_cb: Optional[Callable[[int, dict], None]] = None,
    ports=None,
    cancel_event: Optional[threading.Event] = None,
) -> List[dict]:
    owns = ports is None
    mi, mo = _open_casio_ports() if owns else ports
    out: List[dict] = []
    try:
        for slot in slots:
            if cancel_event is not None and cancel_event.is_set():
                break
            dl = download_user_rhythm(slot, ports=(mi, mo))
            out.append(dl)
            if progress_cb is not None:
                progress_cb(slot, dl)
    finally:
        if owns:
            mi.close_port()
            mo.close_port()
    return out


def upload_user_rhythm(
    slot: int,
    ac7_bytes: bytes,
    backup_dir: Optional[str | Path] = None,
    verify_readback: bool = True,
    ports=None,
    timeout: float = 3.0,
) -> dict:
    if not 0 <= int(slot) < MAX_RHYTHM_SLOTS:
        raise ValueError(f"CT-X800 User Rhythm slot must be 0..9, got {slot}")
    report = validate_ac7_for_upload(ac7_bytes)

    owns = ports is None
    mi, mo = _open_casio_ports() if owns else ports
    backup_path = None
    try:
        if backup_dir is not None:
            bdir = Path(backup_dir)
            bdir.mkdir(parents=True, exist_ok=True)
            prev = download_user_rhythm(slot, ports=(mi, mo))
            prev_name = prev["report"].internal_name if prev.get("report") else f"slot{slot}"
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            safe_name = ac7_service.sanitize_fat_filename(f"backup_slot{slot}_{stamp}_{prev_name}", max_base=64)
            bp = bdir / safe_name
            bp.write_bytes(prev["raw_data"])
            backup_path = str(bp)

        tx = _hbs_upload_on_ports(mi, mo, RHYTHM_CATEGORY, USER_MEMORY, int(slot), ac7_bytes, timeout=timeout)
        readback_exact = None
        readback_sha = None
        if verify_readback:
            time.sleep(0.2)
            rb = download_user_rhythm(slot, ports=(mi, mo))
            readback_exact = (rb["raw_data"] == ac7_bytes)
            readback_sha = rb["sha256"]
            if rb["crc_fail"] != 0 or not readback_exact:
                raise RuntimeError(
                    f"Readback verification failed on slot {slot}: "
                    f"expected {len(ac7_bytes)}B ({tx['sha256'][:12]}), "
                    f"got {rb['size_bytes']}B ({readback_sha[:12]}), crc_fail={rb['crc_fail']}"
                )
        return {
            "slot": int(slot),
            "rhythm_number": 196 + int(slot),
            "internal_name": report.internal_name,
            "bytes_sent": tx["bytes_sent"],
            "sent_chunks": tx["sent_chunks"],
            "sha256": tx["sha256"],
            "backup_path": backup_path,
            "readback_exact": readback_exact,
            "readback_sha256": readback_sha,
        }
    finally:
        if owns:
            mi.close_port()
            mo.close_port()


def read_live_mixer_16parts(ports=None, timeout: float = 0.25) -> List[dict]:
    """Read CT-X800 live 16-part mixer (cat=2, mem=3, blk=0..15, p=228/234/236/237)."""
    owns = ports is None
    mi, mo = _open_casio_ports() if owns else ports
    rows: List[dict] = []
    try:
        _drain(mi, 0.05)
        for blk in range(16):
            row: dict = {
                "block": blk,
                "tone_index": None,
                "tone_name": "-",
                "volume": None,
                "pan": None,
                "pan_raw": None,
                "p236_raw": None,
            }
            for param, label in ((228, "tone"), (234, "volume"), (236, "p236_raw"), (237, "pan")):
                pkt = build_ipr_packet(SYSTEM_CATEGORY, LIVE_MEMORY, 0, blk, param, 1)
                mo.send_message(pkt)
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    m = mi.get_message()
                    if m is None:
                        time.sleep(0.003)
                        continue
                    if (len(m) >= 26 and tuple(m[:5]) == DEVICE_HEADER and m[5] == 0x01
                            and m[6] == SYSTEM_CATEGORY and m[7] == LIVE_MEMORY
                            and (m[16] + 128 * m[17]) == blk
                            and (m[18] + 128 * m[19]) == param):
                        data = m[24:-1]
                        if label == "tone" and len(data) == 2:
                            val14 = data[0] + 128 * data[1]
                            row["tone_index"] = val14 + 1
                            inst = next(
                                (i for i in ctx_tables.get_instruments_for_model(CTX_700_800) if i.id == val14 + 1),
                                None,
                            )
                            row["tone_name"] = inst.name if inst else f"Tone #{val14 + 1}"
                        elif data:
                            val = int(data[0])
                            row[label] = val
                            if label == "pan":
                                row["pan_raw"] = val
                        break
            rows.append(row)
    finally:
        if owns:
            mi.close_port()
            mo.close_port()
    return rows
