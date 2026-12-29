"""Corpus stress tests for AC7 (300+ real files), STY, remap.txt, ac7maker, and probe safety."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from constants.constants import CTX_700_800
from services import ac7_service, ctx_tables, midi_to_ac7_service, remap_table_service, sty_converter_service
from services.y2c import ac7 as y2c_ac7
from services.y2c.smf import Ev, write_smf
from tools import probe_ctx800_deep, probe_ctx800_extended

REF_DIR = Path(r"c:\Users\Guillermo\Documents\Codex\Soporte\Referencia_CTX")
CORPUS_DIR = REF_DIR / "ac7parser" / "testfiles"
AC7MAKER_EX_DIR = REF_DIR / "ac7maker" / "examples"
REAL_STY = REF_DIR / "docs" / "sty_samples" / "working demo sty.sty"
MUSICDAT_DIR = Path(r"c:\Users\Guillermo\OneDrive\Desktop\MUSICDAT")


class CatalogAndRemapTests(unittest.TestCase):
    def test_ctx800_rich_catalog_categories_and_search(self):
        cats = ctx_tables.get_categories_for_model(CTX_700_800)
        self.assertIn("ALL", cats)
        self.assertIn("PIANO", cats)
        drums = ctx_tables.search_instruments(CTX_700_800, drums_only=True)
        self.assertEqual(len(drums), 36)
        pianos = ctx_tables.search_instruments(CTX_700_800, query="stage", category="PIANO")
        self.assertTrue(any(p["bank"] == 1 and p["program"] == 0 for p in pianos))

    def test_ac7editor_remap_table_parsing_and_velocity_boost(self):
        rt = remap_table_service.load_default_remap_table()
        self.assertIsNotNone(rt)
        self.assertGreater(len(rt), 300)
        # Standard entry: 0:1:1=1:0
        e = rt.lookup(0, 1, 1)
        self.assertIsNotNone(e)
        self.assertEqual((e.dst_bank, e.dst_prog), (1, 0))
        # Velocity gap-closing formula: 47 with 50% -> 87
        self.assertEqual(remap_table_service.apply_velocity_boost(47, 50), 87)
        # MegaVoice entry: 8:0:0=8:24, ...
        mv = rt.lookup(8, 0, 0)
        self.assertIsNotNone(mv)
        self.assertTrue(mv.is_megavoice)
        self.assertEqual(mv.max_note_velocity, 95)


class TrackUnlockAndDiagnosticsTests(unittest.TestCase):
    def test_legacy_format_error_messages(self):
        with self.assertRaisesRegex(ValueError, "ACZF"):
            y2c_ac7.parse(b"ACZF\x00\x00\x00\x00")
        with self.assertRaisesRegex(ValueError, "MIDI"):
            y2c_ac7.parse(b"MThd\x00\x00\x00\x06")
        with self.assertRaisesRegex(ValueError, "CKF"):
            y2c_ac7.parse(b"CKF\x00\x00\x00\x00")

    def test_unlock_fixed_tracks_removes_0xe4_and_inserts_0xe5(self):
        tr = y2c_ac7.Track(
            code=0x01,
            frames=[y2c_ac7.Frame(0, 0xE4, 0), y2c_ac7.Frame(0, 36, 100), y2c_ac7.Frame(24, 0xFC, 0)],
            section="DRUM",
        )
        el = y2c_ac7.Element(index=0, raw=b"", bars=1, codes=[0x01], tracks=[tr])
        a = y2c_ac7.Ac7(elements=[el])
        count = ac7_service.unlock_fixed_tracks(a)
        self.assertEqual(count, 1)
        self.assertEqual(tr.frames[0].code, 0xE5)
        self.assertFalse(any(f.code == 0xE4 for f in tr.frames))
        self.assertIsNone(tr.raw_bytes)


class MidiToAc7CompilerTests(unittest.TestCase):
    def test_compile_single_midi_variation_without_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            mid = Path(tmp) / "var1.mid"
            evs = [
                Ev(0, "meta", meta=0x51, data=int(60_000_000 / 120).to_bytes(3, "big")),
                Ev(0, "meta", meta=0x58, data=bytes([4, 2, 24, 8])),
                Ev(0, "note_on", 9, 36, 100), Ev(48, "note_off", 9, 36, 0),
                Ev(96, "note_on", 9, 38, 110), Ev(144, "note_off", 9, 38, 0),
                Ev(0, "note_on", 10, 36, 95), Ev(192, "note_off", 10, 36, 0),
                Ev(384, "note_on", 10, 43, 0),  # ensure full bar
            ]
            write_smf(str(mid), 96, [evs])
            out = Path(tmp) / "FromMidi.AC7"
            res = midi_to_ac7_service.compile_midi_files_to_ac7(
                rhythm_name="MidTest1",
                tempo_bpm=120,
                element_midi_map={"Variation 1": mid},
                output_ac7_path=out,
                target_model=CTX_700_800,
            )
            self.assertTrue(Path(res["output_path"]).is_file())
            self.assertLessEqual(res["size_bytes"], ctx_tables.MAX_AC7_BYTES)
            rep = ac7_service.inspect_ac7(res["output_path"], target_model=CTX_700_800)
            self.assertTrue(all(p.status == "exact" for p in rep.parts))

    @unittest.skipUnless(AC7MAKER_EX_DIR.is_dir(), "ac7maker examples not present")
    def test_compile_all_ac7maker_json_examples(self):
        with tempfile.TemporaryDirectory() as tmp:
            examples = sorted(AC7MAKER_EX_DIR.glob("example-*.json"))
            self.assertGreaterEqual(len(examples), 3)
            for jf in examples:
                with self.subTest(example=jf.name):
                    res = midi_to_ac7_service.compile_json_project_to_ac7(
                        jf, Path(tmp) / f"{jf.stem}.AC7", target_model=CTX_700_800
                    )
                    self.assertTrue(Path(res["output_path"]).is_file())
                    self.assertLessEqual(res["size_bytes"], ctx_tables.MAX_AC7_BYTES)
                    rep = ac7_service.inspect_ac7(res["output_path"], target_model=CTX_700_800)
                    self.assertTrue(all(p.status == "exact" for p in rep.parts))


class CorpusStressTests(unittest.TestCase):
    @unittest.skipUnless(CORPUS_DIR.is_dir(), "ac7parser testfiles corpus not present")
    def test_full_ac7_corpus_roundtrip_remap_and_split(self):
        ac7_files = sorted(
            p for p in CORPUS_DIR.rglob("*") if p.is_file() and p.suffix.lower() == ".ac7"
        )
        self.assertGreaterEqual(len(ac7_files), 290)
        parsed = rt_ok = remap_ok = split_ok = aczf = 0
        for p in ac7_files:
            raw = p.read_bytes()
            if raw[:4] == b"ACZF":
                with self.assertRaisesRegex(ValueError, "ACZF"):
                    y2c_ac7.parse(raw)
                aczf += 1
                continue
            a = y2c_ac7.parse(raw)
            parsed += 1
            self.assertEqual(y2c_ac7.build(a), raw, f"Round-trip failed for {p}")
            rt_ok += 1
            ac7_service.remap_ac7_tones(a, target_model=CTX_700_800)
            rep = ac7_service.inspect_ac7(y2c_ac7.build(a), target_model=CTX_700_800)
            self.assertTrue(all(pt.status == "exact" for pt in rep.parts), f"Bad tone in {p}")
            remap_ok += 1
            if len(a.elements) >= 12:
                pa, pb = ac7_service.split_4var_ac7(a, target_model=CTX_700_800)
                y2c_ac7.parse(y2c_ac7.build(pa))
                y2c_ac7.parse(y2c_ac7.build(pb))
                split_ok += 1
        self.assertEqual(aczf, 1)
        self.assertEqual(parsed, rt_ok)
        self.assertEqual(parsed, remap_ok)
        self.assertGreater(split_ok, 100)

    @unittest.skipUnless(REAL_STY.is_file() and MUSICDAT_DIR.is_dir(), "Real STY or MUSICDAT template not present")
    def test_real_yamaha_sff2_style_conversion(self):
        tpl = MUSICDAT_DIR / "Cumbia 2 X700.AC7"
        with tempfile.TemporaryDirectory() as tmp:
            res = sty_converter_service.convert_yamaha_style(
                sty_path=REAL_STY,
                template_ac7_path=tpl,
                output_path=Path(tmp) / "RealDemo.AC7",
                target_model=CTX_700_800,
                rhythm_name="RealDemo",
                variation_mode="split",
                use_community_remap=True,
                preview_midi_path=Path(tmp) / "RealDemo.mid",
            )
            self.assertEqual(len(res.output_paths), 2)
            for out_p in res.output_paths:
                rep = ac7_service.inspect_ac7(out_p, target_model=CTX_700_800)
                self.assertLessEqual(rep.size_bytes, ctx_tables.MAX_AC7_BYTES)
                self.assertTrue(all(pt.status == "exact" for pt in rep.parts))


class ExtendedProbeSafetyTests(unittest.TestCase):
    def test_probe_plan_is_strictly_read_only_and_simulates(self):
        plan = probe_ctx800_extended.build_probe_plan()
        self.assertGreater(len(plan), 10)
        for step in plan:
            pkt = step["packet"]
            self.assertEqual(pkt[0], 0xF0)
            self.assertEqual(pkt[-1], 0xF7)
            self.assertNotIn(pkt[5], probe_ctx800_extended.FORBIDDEN_WRITE_ACTIONS)
            self.assertIn(pkt[5], probe_ctx800_extended.ALLOWED_READ_ACTIONS)
            self.assertTrue(all(0 <= b < 0x80 for b in pkt[1:-1]))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "probe.json"
            rep = probe_ctx800_extended.run_probe(out, simulate=True)
            loaded = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(loaded["mode"], "simulate-read-only")
            self.assertEqual(len(loaded["results"]), len(plan))

    def test_deep_probe_guard_blocks_writes_and_simulates(self):
        # Must reject IPS write (0x01) and HBS upload (0x05)
        with self.assertRaises(RuntimeError):
            probe_ctx800_deep.assert_read_only([0xF0, 0x44, 0x19, 0x01, 0x7F, 0x01, 0x03, 0xF7])
        with self.assertRaises(RuntimeError):
            probe_ctx800_deep.assert_read_only([0xF0, 0x44, 0x19, 0x01, 0x7F, 0x05, 0x1E, 0xF7])
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "deep_sim.json"
            probe_ctx800_deep.run_deep_probe(out, simulate=True)
            loaded = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(loaded["mode"], "simulate-read-only")
            self.assertIn("E_hbr_rhythms", loaded["phases"])


class MusicdatSubfoldersRoundtripTests(unittest.TestCase):
    @unittest.skipUnless((MUSICDAT_DIR / "CT-X700 Rhythm Archive").is_dir(), "MUSICDAT archive not present")
    def test_musicdat_archive_and_expansion_248_roundtrip(self):
        total = 0
        for sub in ("CT-X700 Rhythm Archive", "CT-X700 Rhythm Expansion Pack"):
            files = sorted((MUSICDAT_DIR / sub).rglob("*.ac7"))
            self.assertGreater(len(files), 0, sub)
            for p in files:
                raw = p.read_bytes()
                parsed = y2c_ac7.parse(raw)
                rebuilt = y2c_ac7.build(parsed)
                self.assertEqual(rebuilt, raw, f"Roundtrip mismatch on {p}")
                total += 1
        self.assertGreaterEqual(total, 248)

    @unittest.skipUnless((MUSICDAT_DIR / "CT-X700 X800 Utility Banks").is_dir(), "MUSICDAT utility banks not present")
    def test_musicdat_utility_rbk_roundtrip_and_presets(self):
        from services import rbk_service
        rbk_files = sorted((MUSICDAT_DIR / "CT-X700 X800 Utility Banks").glob("*.RBK"))
        self.assertEqual(len(rbk_files), 5)
        with tempfile.TemporaryDirectory() as tmp:
            for p in rbk_files:
                raw = p.read_bytes()
                model = rbk_service.load_rbk(p)
                out = Path(tmp) / p.name
                rbk_service.save_rbk(model, out)
                self.assertEqual(out.read_bytes(), raw, f"RBK roundtrip mismatch on {p.name}")


if __name__ == "__main__":
    unittest.main()
