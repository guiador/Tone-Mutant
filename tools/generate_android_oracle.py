"""Cross-language golden vectors, produced by the unmodified Python desktop engine.
No keyboard is opened; read_current_tone is supplied with deterministic synthetic replies.
"""
import copy
import json
from pathlib import Path
import random
import sys
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from constants import constants as c
from constants.enums import ParameterType
from models.tone import Tone
from services.tyrant_midi_service import TyrantMidiService as Tyrant
from services.midi_service import MidiService
from utils.utils import encode_value_by_type, decode_param_value


def generate():
    tone = Tone()
    tone.configure_model(c.CTX_3000_5000)
    groups = [("main", tone.main_parameter_list), ("advanced", tone.advanced_parameter_list)]
    groups += [(str(m.id), m.dsp_parameter_list) for m in c.ALL_DSP_MODULES]
    vectors = []
    for group, params in groups:
        for source in params:
            p = copy.deepcopy(source)
            if p.type == ParameterType.SPECIAL_DELAY_KNOB:
                continue
            values = range(len(p.choices)) if p.type == ParameterType.COMBO else range(p.choices[0], p.choices[1]+1)
            encoded, decoded = [], []
            for v in values:
                p.value = v
                wire = encode_value_by_type(p)
                encoded.append(wire)
                decoded.append(decode_param_value(wire, p))
            vectors.append({"group": group, "name": p.name, "min": values.start,
                            "encoded": encoded, "decoded": decoded})
    limits = {41: 2, 42: 4, 43: 8, 44: 2, 55: 2, 59: 16, 66: 16,
              80: 16, 81: 2, 82: 2, 83: 2, 85: 16384, 86: 2,
              88: 2, 89: 4, 90: 2, 91: 2, 92: 8, 94: 4, 95: 2, 96: 2, 99: 2,
              100: 2**32, 101: 2**32, 106: 2**32, 109: 2,
              113: 16, 114: 2, 115: 2, 116: 4, 117: 16, 118: 64, 119: 64, 120: 16, 121: 2, 122: 8}
    def value(p, block):
        if p == 87:
            return bytes((p+block+i) % 128 for i in range(15))
        limit = limits.get(p, 16384 if p in [2, 6, 7, 10, 11, 12, 13, 17, 18, 19, 20,
                                             22, 26, 27, 30, 31, 32, 33, 37, 38, 39, 40] else 256)
        return (p * 177 + block * 17 + 3) % limit
    def get_single(_midi, p, **kw):
        return value(p, kw.get("block0", 0))
    service = Tyrant()
    data = []
    for p in Tyrant.PARAM_LIST:
        if p in (0, 84):
            continue
        for block in range(Tyrant.block_count_for_parameter(p)):
            v = value(p, block)
            if isinstance(v, bytes):
                raw = v
            else:
                count = max(1, (v.bit_length()+6)//7)
                raw = bytes((v >> (7*i)) & 127 for i in range(count))
            data.append({"parameter": p, "block": block, "data": list(raw)})
    with patch.object(MidiService, "get_instance", return_value=SimpleNamespace(provide_midi_ports=lambda: (SimpleNamespace(set_callback=lambda _: None), None))), patch.object(service, "get_single_parameter", side_effect=get_single):
        assembled = service.read_current_tone("Android")
    rng = random.Random(20261022)
    bulk = []
    for length in (0,1,2,6,7,8,127,128,129,456):
        raw = bytes(rng.randrange(256) for _ in range(length))
        bulk.append({"raw": list(raw), "packed": list(service.midi_8bit_to_7bit(raw))})
    packets = []
    for tx in (False, True):
        for parameter, block, index, length in [(20,5,0,1),(87,3,0,14),(202,0,128,129),(16383,16383,16383,16384)]:
            raw = b'\x00\x01' if tx else b''
            packet=service.make_packet(tx=tx,category=3,memory=3,parameter_set=129,block=[0,0,0,block],parameter=parameter,index=index,length=length,data=raw)
            packets.append({"tx":tx,"parameter":parameter,"block":block,"index":index,"length":length,"data":list(raw),"packet":list(packet)})
    result={"parameters":vectors,"raw_parameters":data,"assembled":list(assembled),"wrapped":list(service.wrap_tone_file(assembled)),"packing":bulk,"packets":packets,
            "bulk_packet":list(service.make_packet(command=5,category=3,memory=1,parameter_set=99,length=128,data=bytes(range(128)))),
            "attack_decode":[decode_param_value(n,tone.main_parameter_list[0]) for n in range(16384)]}
    target=ROOT/"android/app/src/test/resources/oracle.json"
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(result,separators=(",",":"))+"\n",encoding="utf-8")
    print(f"Oracle: {len(vectors)} parameters, {sum(len(v['encoded']) for v in vectors)} values, {len(data)} synthetic replies")


if __name__ == "__main__":
    generate()
