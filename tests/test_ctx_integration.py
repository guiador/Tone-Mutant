"""Integration and accessibility tests for unified CT-X Studio services and UI.

No hardware MIDI devices are opened; MUSICDAT and reference test files are strictly read-only.
"""
from __future__ import annotations

import binascii
import os
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QEventLoop, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
)

from constants.constants import CTX_3000_5000, CTX_700_800, CTX_8000IN_9000IN
from services import ac7_service, ctx_tables, ctx_usb_midi_service, musicdat_service, rbk_service, sty_converter_service
from services.y2c import ac7 as y2c_ac7
from services.y2c.smf import Ev, write_smf
from tests.qt_helpers import synchronize_tone_with_synth
from ui.ctx_studio.usb_live_tab import UsbWorker
from ui.ctx_studio_window import CtxStudioWindow
from ui.i18n import tr
from ui.main_window import MainWindow

MUSICDAT_DIR = Path(r"c:\Users\Guillermo\OneDrive\Desktop\MUSICDAT")
REF_RBK_DIR = Path(r"c:\Users\Guillermo\Documents\Codex\Soporte\Referencia_CTX\casio-registrations\casio_rbk\tests")


def _build_synthetic_rbk(keyboard: str = "CT-X700", bank_size: int = 4, file_version: int = 0) -> bytes:
    """Build a minimal valid Casio .RBK file with Patch, Volume, and Pan atoms."""
    # Patch atom (0x10): 6 bytes (U1, U2, L pairs of (prog, bank))
    patch_val = struct.pack("<6B", 0, 1, 48, 0, 32, 0)  # StagePno, Strings, Acoustic Bass
    vol_val = struct.pack("<3B", 127, 90, 100)
    pan_val = struct.pack("<3B", 64, 64, 64)
    reg = (
        bytes([0x10, len(patch_val)]) + patch_val
        + bytes([0x11, len(vol_val)]) + vol_val
        + bytes([0x12, len(pan_val)]) + pan_val
        + bytes([0xFF, 0x00])
    )
    out = bytearray(keyboard.encode("ascii").ljust(16, b"\x00"))
    out += b"RBKH" + struct.pack("<I", file_version)
    for _ in range(bank_size):
        out += b"REGH" + struct.pack("<3I", file_version, binascii.crc32(reg), len(reg)) + reg + b"EODA"
    return bytes(out)


def _build_synthetic_sff1_sty(path: Path) -> Path:
    """Build a minimal valid Yamaha SFF1 .sty file with Main A/B, Fill In AA, and Ending A."""
    ppqn = 96
    bar = ppqn * 4
    evs = [
        Ev(0, "meta", meta=0x51, data=int(60_000_000 / 120).to_bytes(3, "big")),
        Ev(0, "meta", meta=0x58, data=bytes([4, 2, 24, 8])),
        Ev(0, "meta", meta=0x06, data=b"SFF1"),
        # Program changes: ch9 drum (kit 0), ch10 bass (33), ch11 chord1 (0)
        Ev(0, "cc", 9, 0, 127), Ev(0, "pc", 9, 0),
        Ev(0, "cc", 10, 0, 0), Ev(0, "pc", 10, 33),
        Ev(0, "cc", 11, 0, 0), Ev(0, "pc", 11, 0),
        # Main A (1 bar)
        Ev(0, "meta", meta=0x06, data=b"Main A"),
        Ev(0, "note_on", 9, 36, 100), Ev(24, "note_off", 9, 36, 0),
        Ev(0, "note_on", 10, 36, 95), Ev(96, "note_off", 10, 36, 0),
        Ev(0, "note_on", 11, 60, 80), Ev(192, "note_off", 11, 60, 0),
        Ev(0, "note_on", 11, 71, 75), Ev(96, "note_off", 11, 71, 0),  # CMaj7 B -> fix to C
        # Main B (1 bar)
        Ev(bar, "meta", meta=0x06, data=b"Main B"),
        Ev(bar, "note_on", 9, 38, 105), Ev(bar + 24, "note_off", 9, 38, 0),
        Ev(bar, "note_on", 10, 43, 95), Ev(bar + 96, "note_off", 10, 43, 0),
        # Fill In AA (1 bar)
        Ev(bar * 2, "meta", meta=0x06, data=b"Fill In AA"),
        Ev(bar * 2, "note_on", 9, 49, 110), Ev(bar * 2 + 48, "note_off", 9, 49, 0),
        # Ending A (1 bar)
        Ev(bar * 3, "meta", meta=0x06, data=b"Ending A"),
        Ev(bar * 3, "note_on", 11, 60, 90), Ev(bar * 3 + 192, "note_off", 11, 60, 0),
    ]
    write_smf(str(path), ppqn, [evs])
    return path


class CtxTablesTests(unittest.TestCase):
    def test_model_counts_and_exact_lookups(self):
        self.assertEqual(len(ctx_tables.get_instruments_for_model(CTX_700_800)), 600)
        self.assertEqual(len(ctx_tables.get_instruments_for_model(CTX_3000_5000)), 900)
        self.assertEqual(len(ctx_tables.get_instruments_for_model(CTX_8000IN_9000IN)), 900)
        self.assertEqual(ctx_tables.lookup_instrument(CTX_700_800, 1, 0).name, "StagePno")
        self.assertEqual(ctx_tables.lookup_instrument(CTX_3000_5000, 34, 46).name, "Harp 2")
        self.assertIsNone(ctx_tables.lookup_instrument(CTX_700_800, 34, 46))

    def test_remapping_rules_and_fallbacks(self):
        harp = ctx_tables.map_tone_to_model(34, 46, CTX_700_800)
        self.assertEqual(harp.status, "gm_program_match")
        self.assertEqual(harp.dst_program, 46)
        self.assertIsNotNone(ctx_tables.lookup_instrument(CTX_700_800, harp.dst_bank, harp.dst_program))

        drum = ctx_tables.map_tone_to_model(120, 75, CTX_700_800)
        self.assertEqual(drum.status, "drum_fallback")
        self.assertEqual((drum.dst_bank, drum.dst_program), (120, 0))

        user = ctx_tables.map_tone_to_model(65, 0, CTX_700_800)
        self.assertEqual(user.status, "user_tone_fallback")
        self.assertEqual((user.dst_bank, user.dst_program), (1, 0))

        legacy = ctx_tables.map_tone_to_model(5, 49, CTX_700_800)
        self.assertEqual(legacy.status, "legacy_fallback")
        self.assertEqual(legacy.dst_program, 49)

        ov = ctx_tables.map_tone_to_model(34, 46, CTX_700_800, overrides={"34:46": [1, 0]})
        self.assertEqual(ov.status, "override")
        self.assertEqual((ov.dst_bank, ov.dst_program), (1, 0))

    def test_overrides_io_csv_and_y2c_table(self):
        y2c_table = ctx_tables.build_y2c_tone_table(CTX_700_800)
        self.assertEqual(len(y2c_table), 600)
        with tempfile.TemporaryDirectory() as tmp:
            ov_path = Path(tmp) / "overrides.json"
            ctx_tables.save_overrides(ov_path, {"34:46": [0, 46]})
            loaded = ctx_tables.load_overrides(ov_path)
            self.assertEqual(loaded, {"34:46": [0, 46]})

            csv_path = Path(tmp) / "map.csv"
            rows = ctx_tables.export_mapping_table_csv(CTX_3000_5000, CTX_700_800, csv_path, overrides=loaded)
            self.assertEqual(rows, 900)
            content = csv_path.read_text(encoding="utf-8-sig")
            self.assertIn("Harp 2", content)


class Ac7AndMusicdatTests(unittest.TestCase):
    def test_sanitize_fat_filename(self):
        self.assertEqual(ac7_service.sanitize_fat_filename("2cumbiasur..ac7"), "2cumbiasur.AC7")
        self.assertEqual(ac7_service.sanitize_fat_filename("4sALA..ac7"), "4sALA.AC7")
        self.assertEqual(ac7_service.sanitize_fat_filename("bad:name*here?.ac7"), "bad_name_here_.AC7")

    @unittest.skipUnless(MUSICDAT_DIR.is_dir(), "MUSICDAT folder not present")
    def test_all_14_musicdat_files_roundtrip_byte_for_byte(self):
        files = sorted(p for p in MUSICDAT_DIR.iterdir() if p.suffix.lower() == ".ac7")
        self.assertEqual(len(files), 14)
        for p in files:
            with self.subTest(file=p.name):
                raw = p.read_bytes()
                parsed = y2c_ac7.parse(raw)
                rebuilt = y2c_ac7.build(parsed)
                self.assertEqual(rebuilt, raw, f"Round-trip mismatch on {p.name}")
                rep = ac7_service.inspect_ac7(p, target_model=CTX_700_800)
                self.assertIn(rep.element_count, (6, 12))
                self.assertFalse(rep.exceeds_64kb)

    @unittest.skipUnless(MUSICDAT_DIR.is_dir(), "MUSICDAT folder not present")
    def test_edit_remap_adapt_and_split_slow_ballad(self):
        src = MUSICDAT_DIR / "Slow Ballad 2 X700.AC7"
        a, _name, _raw = ac7_service.load_ac7(src)
        changes = ac7_service.remap_ac7_tones(a, target_model=CTX_700_800)
        self.assertTrue(any((c["src_bank"], c["src_program"]) == (34, 46) for c in changes))

        ac7_service.edit_ac7_metadata(a, name="SlowEdit", tempo=92, max_name_len=8)
        ac7_service.edit_ac7_part(a, part_index=1, volume=110, pan=64, reverb=20, chorus=5)
        self.assertEqual(a.name, "SlowEdit")
        self.assertEqual(a.tempo, 92)

        part_a, part_b = ac7_service.split_4var_ac7(a, target_model=CTX_700_800)
        bytes_a = y2c_ac7.build(part_a)
        bytes_b = y2c_ac7.build(part_b)
        self.assertLessEqual(len(bytes_a), ctx_tables.MAX_AC7_BYTES)
        self.assertLessEqual(len(bytes_b), ctx_tables.MAX_AC7_BYTES)
        rep_a = ac7_service.inspect_ac7(bytes_a, target_model=CTX_700_800)
        rep_b = ac7_service.inspect_ac7(bytes_b, target_model=CTX_700_800)
        self.assertTrue(rep_a.internal_name.endswith("A"))
        self.assertTrue(rep_b.internal_name.endswith("B"))
        self.assertTrue(all(p.status == "exact" for p in rep_a.parts))
        self.assertTrue(all(p.status == "exact" for p in rep_b.parts))

    @unittest.skipUnless(MUSICDAT_DIR.is_dir(), "MUSICDAT folder not present")
    def test_musicdat_scan_and_batch_export(self):
        scan = musicdat_service.scan_musicdat_folder(MUSICDAT_DIR, target_model=CTX_700_800)
        self.assertEqual(scan.ac7_count, 14)
        self.assertTrue(any("10 User Rhythms" in w for w in scan.warnings))
        with tempfile.TemporaryDirectory() as tmp:
            sample = [MUSICDAT_DIR / "2cumbiasur..ac7", MUSICDAT_DIR / "Slow Ballad 2 X700.AC7"]
            rep = musicdat_service.export_musicdat_batch(sample, tmp, target_model=CTX_700_800)
            self.assertEqual(rep.errors, [])
            self.assertEqual(len(rep.exported_files), 2)
            self.assertTrue((Path(tmp) / "2cumbiasur.AC7").is_file())
            self.assertGreater(rep.remapped_tones_count, 0)


class RbkServiceTests(unittest.TestCase):
    def test_synthetic_rbk_roundtrip_and_crc(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "BANK01.RBK"
            p.write_bytes(_build_synthetic_rbk("CT-X700", bank_size=4, file_version=0))
            model = rbk_service.load_rbk(p)
            self.assertEqual(model.keyboard, "CT-X700")
            self.assertEqual(len(model.slots), 4)
            model.slots[0].volumes["U1"] = 120
            model.slots[0].volumes["U2"] = 55
            model.slots[0].volumes["L"] = 80
            model.slots[0].pans["U1"] = 20
            out = Path(tmp) / "OUT.RBK"
            rbk_service.save_rbk(model, out)
            reloaded = rbk_service.load_rbk(out)
            self.assertEqual(reloaded.slots[0].volumes, {"U1": 120, "U2": 55, "L": 80})
            self.assertEqual(reloaded.slots[0].pans["U1"], 20)

    @unittest.skipUnless(REF_RBK_DIR.is_dir(), "Reference RBK test banks not present")
    def test_reference_ctx700_and_ctx3000_rbk_banks(self):
        for fname, expected_size in (("CT-X700 Testing Bank.RBK", 4), ("CT-X3000 Testing Bank.RBK", 8)):
            src = REF_RBK_DIR / fname
            if not src.is_file():
                continue
            model = rbk_service.load_rbk(src)
            self.assertEqual(len(model.slots), expected_size)
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / fname
                model.slots[0].volumes["U2"] = 42
                rbk_service.save_rbk(model, out)
                reloaded = rbk_service.load_rbk(out)
                self.assertEqual(reloaded.slots[0].volumes["U2"], 42)


class StyConverterTests(unittest.TestCase):
    @unittest.skipUnless(MUSICDAT_DIR.is_dir(), "MUSICDAT template AC7 not present")
    def test_convert_synthetic_sff1_sty_to_ctx800_ac7(self):
        with tempfile.TemporaryDirectory() as tmp:
            sty_path = _build_synthetic_sff1_sty(Path(tmp) / "TestPop.sty")
            tpl = MUSICDAT_DIR / "Cumbia 2 X700.AC7"
            out_path = Path(tmp) / "TestOut.AC7"
            mid_path = Path(tmp) / "TestOut.mid"

            info = sty_converter_service.inspect_yamaha_style(sty_path)
            self.assertEqual(info["tempo_bpm"], 120)
            self.assertEqual(info["meter"], "4/4")

            res = sty_converter_service.convert_yamaha_style(
                sty_path=sty_path,
                template_ac7_path=tpl,
                output_path=out_path,
                target_model=CTX_700_800,
                rhythm_name="TestPop1",
                variation_mode="v1_v2",
                chord_fix="maj7-to-maj",
                drum_map_name="twokit-std-latin",
                preview_midi_path=mid_path,
            )
            self.assertEqual(len(res.output_paths), 1)
            out_file = Path(res.output_paths[0])
            self.assertTrue(out_file.is_file())
            self.assertLessEqual(out_file.stat().st_size, ctx_tables.MAX_AC7_BYTES)
            rep = ac7_service.inspect_ac7(out_file, target_model=CTX_700_800)
            self.assertEqual(rep.internal_name, "TestPop1")
            self.assertEqual(rep.tempo_bpm, 120)
            self.assertTrue(all(p.status == "exact" for p in rep.parts))
            self.assertTrue(mid_path.read_bytes().startswith(b"MThd"))


class CtxStudioUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_studio_tabs_and_accessible_properties(self):
        dlg = CtxStudioWindow()
        try:
            self.assertEqual(dlg.tabs.count(), 5)
            widgets = []
            for cls_type in (QPushButton, QLineEdit, QComboBox, QSpinBox, QCheckBox, QTableWidget, QPlainTextEdit):
                widgets.extend(dlg.findChildren(cls_type))
            self.assertGreater(len(widgets), 30)
            for w in widgets:
                # Skip internal QLineEdit/buttons inside QSpinBox or QComboBox
                if isinstance(w.parent(), (QSpinBox, QComboBox)):
                    continue
                self.assertTrue(w.accessibleName().strip(), f"Missing accessibleName on {w!r}")
                self.assertTrue(w.accessibleDescription().strip(), f"Missing accessibleDescription on {w!r}")
        finally:
            dlg.close()

    def test_spanish_catalog_and_main_window_menu(self):
        prev = os.environ.get("TONE_MUTANT_LANGUAGE")
        os.environ["TONE_MUTANT_LANGUAGE"] = "es"
        patches = [
            patch("core.MidiService"),
            patch("core.TyrantMidiService"),
            patch("ui.gui_helper.GuiHelper.is_expert_mode_enabled", return_value=False),
            patch("core.Core.synchronize_tone_with_synth", new=synchronize_tone_with_synth),
        ]
        for p in patches:
            p.start()
        try:
            win = MainWindow()
            try:
                menu_titles = [a.text() for a in win.menuBar().actions()]
                self.assertIn(tr("&CT-X Studio"), menu_titles)
                self.assertEqual(tr("&CT-X Studio"), "&Estudio CT-X")
                self.assertEqual(win.central_widget.tab_widget.count(), 6)
            finally:
                win.close()
        finally:
            for p in reversed(patches):
                p.stop()
            if prev is None:
                os.environ.pop("TONE_MUTANT_LANGUAGE", None)
            else:
                os.environ["TONE_MUTANT_LANGUAGE"] = prev


class UsbMidiServiceTests(unittest.TestCase):
    def test_hbs_packet_roundtrip_and_crc32(self):
        payload = b"AC07" + bytes(range(124))
        pkt = ctx_usb_midi_service.build_hbs_packet(30, 1, 9, payload)
        self.assertEqual(pkt[0], 0xF0)
        self.assertEqual(pkt[-1], 0xF7)
        self.assertTrue(all(0 <= b < 0x80 for b in pkt[1:-1]))
        decoded, crc_ok = ctx_usb_midi_service.decode_hbr_chunk(pkt)
        self.assertTrue(crc_ok)
        self.assertEqual(decoded, payload)

    def test_validate_ac7_for_upload_rejects_bad_and_oversized(self):
        with self.assertRaises(ValueError):
            ctx_usb_midi_service.validate_ac7_for_upload(b"MThd\x00\x00\x00\x06")
        with self.assertRaises(ValueError):
            ctx_usb_midi_service.validate_ac7_for_upload(b"AC07" + b"\x00" * 70000)

    def test_mocked_upload_and_readback_flow(self):
        # Build a valid real AC7 payload from MUSICDAT if present, else skip
        src = MUSICDAT_DIR / "9bole.ac7"
        if not src.is_file():
            self.skipTest("MUSICDAT sample not present")
        ac7_bytes = src.read_bytes()

        class _FakePorts:
            def __init__(self):
                self.rx = []
                self.tx = []
                self.in_hbr = False
                self.hbr_idx = 0

            def send_message(self, msg):
                self.tx.append(list(msg))
                act = msg[5]
                if act == 0x08:  # SBS
                    self.in_hbr = (msg[6] == 0x02)
                    self.hbr_idx = 0
                    self.rx.append(list(ctx_usb_midi_service.DEVICE_HEADER) + [0x0A, 0, 0, 0, 0, 0xF7])
                elif act == 0x05:  # HBS write chunk ACK
                    self.rx.append(list(ctx_usb_midi_service.DEVICE_HEADER) + [0x0A, 30, 1, 9, 0, 0xF7])
                elif act == 0x04 or (act == 0x0A and self.in_hbr):
                    start = self.hbr_idx * 128
                    if start < len(ac7_bytes):
                        chunk = ac7_bytes[start:start + 128]
                        self.rx.append(ctx_usb_midi_service.build_hbs_packet(30, 1, 9, chunk))
                        self.hbr_idx += 1
                    else:
                        self.rx.append(ctx_usb_midi_service.build_ess_packet(30, 1, 9))
                        self.in_hbr = False

            def get_message(self):
                return self.rx.pop(0) if self.rx else None

        fake = _FakePorts()
        with patch("services.ctx_usb_midi_service.time.sleep"):
            res = ctx_usb_midi_service.upload_user_rhythm(9, ac7_bytes, verify_readback=True, ports=(fake, fake))
        self.assertTrue(res["readback_exact"])
        self.assertEqual(res["bytes_sent"], len(ac7_bytes))

    def test_consecutive_backups_use_unique_timestamps(self):
        src = MUSICDAT_DIR / "9bole.ac7"
        if not src.is_file():
            self.skipTest("MUSICDAT sample not present")
        ac7_bytes = src.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            bdir = Path(tmp) / "backups"
            fake_dl = {"slot": 9, "raw_data": ac7_bytes, "size_bytes": len(ac7_bytes), "sha256": "abc", "crc_ok": 1, "crc_fail": 0, "chunks": 1, "report": None}
            fake_tx = {"bytes_sent": len(ac7_bytes), "sent_chunks": 1, "sha256": "abc"}
            with (
                patch("services.ctx_usb_midi_service.download_user_rhythm", return_value=fake_dl),
                patch("services.ctx_usb_midi_service._hbs_upload_on_ports", return_value=fake_tx),
                patch("services.ctx_usb_midi_service.time.sleep"),
            ):
                r1 = ctx_usb_midi_service.upload_user_rhythm(9, ac7_bytes, backup_dir=bdir, verify_readback=False, ports=(object(), object()))
                r2 = ctx_usb_midi_service.upload_user_rhythm(9, ac7_bytes, backup_dir=bdir, verify_readback=False, ports=(object(), object()))
            self.assertNotEqual(r1["backup_path"], r2["backup_path"])
            self.assertTrue(Path(r1["backup_path"]).is_file())
            self.assertTrue(Path(r2["backup_path"]).is_file())

    def test_usb_worker_progress_and_cancel(self):
        events = []

        def _task(worker: UsbWorker):
            worker.progress.emit("step 1")
            worker.cancel_event.wait(2.0)
            return worker.cancel_event.is_set()

        w = UsbWorker(_task)
        loop = QEventLoop()
        results = []
        w.progress.connect(lambda m: (events.append(m), w.cancel()))
        w.finished_ok.connect(lambda r: (results.append(r), loop.quit()))
        w.failed.connect(lambda _e: loop.quit())
        w.start()
        loop.exec()
        w.wait(2000)
        self.assertEqual(events, ["step 1"])
        self.assertEqual(results, [True])

    def test_download_all_respects_cancel_event(self):
        cancel = threading.Event()
        calls = []

        def _fake_dl(slot, ports=None):
            calls.append(slot)
            if slot == 1:
                cancel.set()
            return {"slot": slot}

        with patch("services.ctx_usb_midi_service.download_user_rhythm", side_effect=_fake_dl):
            out = ctx_usb_midi_service.download_all_user_rhythms(ports=(object(), object()), cancel_event=cancel)
        self.assertEqual(calls, [0, 1])
        self.assertEqual(len(out), 2)


class CtxStudioAccessibilityRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_repo_does_not_contain_captured_user_rhythm(self):
        repo_root = Path(__file__).resolve().parents[1]
        self.assertFalse((repo_root / "captures" / "live_ctx800_slot0.ac7").exists())

    def test_escape_on_status_returns_focus_without_closing(self):
        dlg = CtxStudioWindow()
        try:
            dlg.show()
            QApplication.processEvents()
            dlg.musicdat_path.setFocus()
            QApplication.processEvents()
            dlg._focus_status()
            QApplication.processEvents()
            self.assertTrue(dlg.status_field.hasFocus())
            dlg._handle_escape()
            QApplication.processEvents()
            self.assertTrue(dlg.isVisible())
            self.assertTrue(dlg.musicdat_path.hasFocus())
            # Escape outside status bar closes dialog
            dlg._handle_escape()
            QApplication.processEvents()
            self.assertFalse(dlg.isVisible())
        finally:
            dlg.close()

    def test_f6_cycles_regions_and_all_labels_have_buddies_and_no_corner_buttons(self):
        dlg = CtxStudioWindow()
        try:
            dlg.show()
            QApplication.processEvents()
            # Every QLabel inside CtxStudioWindow must have a buddy
            orphans = [lbl.text() for lbl in dlg.findChildren(QLabel) if lbl.buddy() is None]
            self.assertEqual(orphans, [], f"Labels missing buddy: {orphans}")
            # Every QTableWidget must have corner button disabled
            tables = dlg.findChildren(QTableWidget)
            self.assertEqual(len(tables), 3)
            for t in tables:
                self.assertFalse(t.isCornerButtonEnabled())
            # F6 region cycling
            dlg.tabs.tabBar().setFocus()
            dlg._focus_region(1)
            self.assertTrue(dlg.tabs.currentWidget().isAncestorOf(dlg.focusWidget()))
            dlg._focus_region(1)
            self.assertIs(dlg.focusWidget(), dlg.status_field)
            dlg._focus_region(-1)
            self.assertTrue(dlg.tabs.currentWidget().isAncestorOf(dlg.focusWidget()))
        finally:
            dlg.close()

    def test_controls_disabled_until_files_loaded_and_spanish_combos(self):
        prev = os.environ.get("TONE_MUTANT_LANGUAGE")
        os.environ["TONE_MUTANT_LANGUAGE"] = "es"
        try:
            dlg = CtxStudioWindow()
            try:
                # Initially disabled without loaded files
                self.assertFalse(dlg.ac7_name_edit.isEnabled())
                self.assertFalse(dlg.ac7_btn_save.isEnabled())
                self.assertFalse(dlg.rbk_slot_combo.isEnabled())
                self.assertFalse(dlg.rbk_btn_save.isEnabled())
                # Spanish human labels while keeping exact itemData codes
                self.assertEqual(dlg.sty_var_combo.itemData(0), "v1_v2")
                self.assertNotEqual(dlg.sty_var_combo.itemText(0), "v1_v2")
                self.assertEqual(dlg.sty_chord_combo.itemData(0), "casm-7th")
                self.assertNotEqual(dlg.sty_chord_combo.itemText(0), "casm-7th")
                dm_idx = dlg.sty_drum_combo.findData("twokit-std-latin")
                self.assertGreaterEqual(dm_idx, 0)
                self.assertNotEqual(dlg.sty_drum_combo.itemText(dm_idx), "twokit-std-latin")
                self.assertEqual(dlg.ac7_category_combo.itemData(0), "ALL")
                self.assertEqual(dlg.ac7_category_combo.itemText(0), "Todas las categorías")

                # Enter key on musicdat_table activates open handler
                called = []
                dlg._open_selected_musicdat_entry = lambda: called.append(True)
                # Reinstall filter with our spy via configure_accessible_table helper
                dlg.musicdat_table.removeEventFilter(dlg.musicdat_table._enter_filter)
                from ui.ctx_studio.common import configure_accessible_table
                configure_accessible_table(dlg.musicdat_table, on_activate=lambda: called.append(True))
                ev = QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier)
                QApplication.sendEvent(dlg.musicdat_table, ev)
                self.assertEqual(called, [True])

                # Loading RBK enables controls
                with tempfile.TemporaryDirectory() as tmp:
                    rp = Path(tmp) / "test.rbk"
                    rp.write_bytes(_build_synthetic_rbk())
                    dlg.load_rbk_file(str(rp))
                self.assertTrue(dlg.rbk_slot_combo.isEnabled())
                self.assertTrue(dlg.rbk_btn_save.isEnabled())

                # Loading AC7 enables controls
                if MUSICDAT_DIR.is_dir():
                    dlg.load_ac7_file(str(MUSICDAT_DIR / "9bole.ac7"))
                    self.assertTrue(dlg.ac7_name_edit.isEnabled())
                    self.assertTrue(dlg.ac7_btn_save.isEnabled())
            finally:
                dlg.close()
        finally:
            if prev is None:
                os.environ.pop("TONE_MUTANT_LANGUAGE", None)
            else:
                os.environ["TONE_MUTANT_LANGUAGE"] = prev


class Psr463StyImprovementsTests(unittest.TestCase):
    def test_abbreviate_rhythm_name_rules_and_uniqueness(self):
        cases = [
            "Carnaval",
            "CarnavalPaitan",
            "Mariachi",
            "Mariachi2",
            "Marinera",
            "MarineraII",
            "Alegres D Perú",
            "Folk Rock Original",
            "Estilo¨A¨",
            "CumbiaSnJuanera",
        ]
        used = set()
        results = {}
        for raw in cases:
            short = ac7_service.abbreviate_rhythm_name(raw, max_len=8, used_names=used)
            self.assertTrue(short)
            self.assertLessEqual(len(short), 8)
            self.assertTrue(all(ord(c) < 128 for c in short))
            results[raw] = short
        # All 10 names must be distinct (case-insensitive)
        self.assertEqual(len({v.lower() for v in results.values()}), len(cases), f"Collisions: {results}")
        self.assertNotEqual(results["Carnaval"], results["CarnavalPaitan"])
        self.assertNotEqual(results["Mariachi"], results["Mariachi2"])
        self.assertNotEqual(results["Marinera"], results["MarineraII"])
        self.assertTrue(results["Mariachi2"].endswith("2"))
        self.assertTrue(results["MarineraII"].endswith("II"))

    def test_casm_ch1_8_recovery_root_normalization_and_intro_b_promotion(self):
        from services.y2c import convert, ir, yamaha

        def _make_ctab(src_ch, dest_ch, note_mute, src_root, ntr=0, name="Chord2"):
            b = bytearray(27)
            b[0] = src_ch
            b[1:9] = name.encode("ascii").ljust(8, b" ")
            b[9] = dest_ch
            b[11] = (note_mute >> 8) & 0xFF
            b[12] = note_mute & 0xFF
            b[18] = src_root
            b[19] = 2
            b[20] = ntr
            return yamaha.Ctab(section="Main A", src_channel=src_ch, name=name, raw=bytes(b), kind="Ctab")

        ppqn = 96
        bar = ppqn * 4
        evs = [
            Ev(0, "meta", meta=0x51, data=int(60_000_000 / 110).to_bytes(3, "big")),
            Ev(0, "meta", meta=0x58, data=bytes([4, 2, 24, 8])),
            Ev(0, "meta", meta=0x06, data=b"SFF1"),
            # Main A: ch 1 (0-based) maps to chord2 (dest 12), root=4 (E) -> shift -4 to C!
            # ch 2 (0-based) is mutually exclusive (note_mute=0x000F), must NOT be picked over all-roots ch 1.
            Ev(0, "meta", meta=0x06, data=b"Main A"),
            Ev(0, "note_on", 9, 36, 100), Ev(48, "note_off", 9, 36, 0),
            Ev(0, "note_on", 1, 64, 90), Ev(96, "note_off", 1, 64, 0),  # E4 -> C4 (60)
            Ev(0, "note_on", 2, 70, 90), Ev(96, "note_off", 2, 70, 0),  # decoy
            # Intro B only (no Intro A)
            Ev(bar, "meta", meta=0x06, data=b"Intro B"),
            Ev(bar, "note_on", 9, 38, 105), Ev(bar + 48, "note_off", 9, 38, 0),
            # Ending B only (no Ending A)
            Ev(bar * 2, "meta", meta=0x06, data=b"Ending B"),
            Ev(bar * 2, "note_on", 9, 49, 100), Ev(bar * 2 + 48, "note_off", 9, 49, 0),
        ]
        st = yamaha.Style(
            path="synth.sty",
            division=ppqn,
            events=evs,
            sections=[
                yamaha.Section("SFF1", 0, 0),
                yamaha.Section("Main A", 0, bar),
                yamaha.Section("Intro B", bar, bar * 2),
                yamaha.Section("Ending B", bar * 2, bar * 3),
            ],
            ctabs=[
                _make_ctab(1, 12, 0x0FFF, 4, ntr=0),
                _make_ctab(2, 12, 0x000F, 0, ntr=0),
            ],
            tempo_bpm=110.0,
            numerator=4,
            denominator=4,
            sff_version="SFF1",
        )
        r = ir.from_style(st, ppqn=96)
        self.assertIn("chord2", r.elements["Variation1"].parts)
        chord2_notes = [n.key for n in r.elements["Variation1"].parts["chord2"].notes]
        self.assertEqual(chord2_notes, [60])  # E4 shifted -4 semitones to C4, decoy excluded
        self.assertTrue(any("root shift -4" in n for n in r.casm_notes))

        promoted = sty_converter_service.promote_missing_core_elements(r)
        self.assertIn("Intro1", r.elements)
        self.assertIn("Ending1", r.elements)
        self.assertIn("Variation2", r.elements)
        self.assertTrue(any("Intro2 -> Intro1" in p for p in promoted))
        self.assertTrue(any("Ending2 -> Ending1" in p for p in promoted))

        # Per-element fold_to_free_parts test
        r.elements["Intro1"].parts["chord5"] = ir.Part("chord5", notes=[ir.Note(0, 24, 60, 90)])
        avail_by_el = {
            "Intro1": {"drum", "chord4"},
            "Variation1": {"drum", "chord2", "chord4", "chord5"},
        }
        moves = convert.fold_to_free_parts(r, avail_by_el)
        self.assertTrue(any(m[0] == "Intro1" and m[1] == "chord5" and m[2] == "chord4" for m in moves))

    @unittest.skipUnless((MUSICDAT_DIR / "Estilos Yamaha psr 463").is_dir(), "PSR-463 STY folder not present")
    def test_musicdat_subfolders_and_batch_psr463_conversion(self):
        sty_dir = MUSICDAT_DIR / "Estilos Yamaha psr 463"
        scan = musicdat_service.scan_musicdat_folder(
            MUSICDAT_DIR, target_model=CTX_700_800, include_subfolders=True, include_sty=True
        )
        self.assertGreaterEqual(scan.ac7_count, 14)
        self.assertEqual(scan.sty_count, 89)

        tpl = MUSICDAT_DIR / "Slow Ballad 2 X700.AC7"
        with tempfile.TemporaryDirectory() as tmp:
            batch = sty_converter_service.convert_yamaha_folder(
                sty_folder=sty_dir,
                template_ac7_path=tpl,
                output_dir=tmp,
                target_model=CTX_700_800,
                variation_mode="v1_v2",
                skip_duplicates=True,
            )
            self.assertEqual(batch.errors, [])
            self.assertEqual(len(batch.converted_files), 88)
            self.assertEqual(len(batch.skipped_duplicates), 1)
            self.assertEqual(batch.skipped_duplicates[0][0], "Joropo3.STY")
            names = [item["internal_name"].lower() for item in batch.converted_files]
            self.assertEqual(len(set(names)), 88)
            self.assertTrue(Path(batch.report_txt_path).is_file())
            self.assertTrue(Path(batch.report_json_path).is_file())

            # Verify Intro B promotion kept Intro1 populated on AguaMarina.STY
            agua_item = next(i for i in batch.converted_files if i["source"] == "AguaMarina.STY")
            self.assertTrue(any("Intro2 -> Intro1" in p for p in agua_item["promoted"]))
            agua_ac7 = y2c_ac7.parse((Path(tmp) / agua_item["outputs"][0]).read_bytes())
            intro_notes = sum(len(tr.notes()) for tr in agua_ac7.elements[0].tracks if tr.role != "control")
            self.assertGreater(intro_notes, 0)

            # Verify CASM ch 1-8 recovery happened on CanalYPoder.STY and Folk Rock Original.STY
            canal_item = next(i for i in batch.converted_files if i["source"] == "CanalYPoder.STY")
            self.assertTrue(len(canal_item["casm_notes"]) > 0)
            folk_item = next(i for i in batch.converted_files if i["source"] == "Folk Rock Original.STY")
            self.assertTrue(len(folk_item["casm_notes"]) > 0)

    @unittest.skipUnless((MUSICDAT_DIR / "Estilos Yamaha psr 463").is_dir(), "PSR-463 STY folder not present")
    def test_track_mapping_othr_starters_and_octave_folding_regression(self):
        # 1. Native template parses exact Casio nibble -> part mapping and preserves OTHR starter
        tpl = MUSICDAT_DIR / "Slow Ballad 2 X700.AC7"
        tpl_obj = y2c_ac7.parse(tpl.read_bytes())
        var1 = tpl_obj.elements[1]
        code_roles = {tr.code & 0x0F: tr.role for tr in var1.tracks}
        self.assertEqual(code_roles[0x0F], "perc")
        self.assertEqual(code_roles[0x00], "drum")
        self.assertEqual(code_roles[0x01], "bass")
        self.assertEqual(code_roles[0x02], "chord1")
        for tr in var1.tracks:
            if not tr.in_drum_section:
                self.assertIsNotNone(tr.starter)
                self.assertEqual(len(tr.starter), 3)

        # 2. Converted AguaMarina / CanalYPoder / HuaynoArpa must have valid starters, clean prefixes,
        #    0xE6 ceilings, and strictly folded melodic octaves (bass 28..60, chords 36..84).
        sty_dir = MUSICDAT_DIR / "Estilos Yamaha psr 463"
        with tempfile.TemporaryDirectory() as tmp:
            for fn in ("AguaMarina.STY", "CanalYPoder.STY", "HuaynoArpa.STY"):
                with self.subTest(style=fn):
                    res = sty_converter_service.convert_yamaha_style(
                        sty_path=sty_dir / fn,
                        template_ac7_path=tpl,
                        output_path=Path(tmp) / (Path(fn).stem + ".AC7"),
                        target_model=CTX_700_800,
                        variation_mode="v1_v2",
                    )
                    out_bytes = Path(res.output_paths[0]).read_bytes()
                    ac7_obj = y2c_ac7.parse(out_bytes)
                    self.assertEqual(y2c_ac7.build(ac7_obj), out_bytes)
                    for ei in range(6):
                        el = ac7_obj.elements[ei]
                        is_ie = el.role.startswith(("Intro", "Ending"))
                        for tr in el.tracks:
                            notes = tr.notes()
                            if not tr.in_drum_section:
                                self.assertIsNotNone(tr.starter)
                                self.assertEqual(len(tr.starter), 3)
                                conv, x2, x3 = tr.starter
                                self.assertTrue(0 <= conv <= 14)
                                inv = (x2 >> 2) & 0x03
                                self.assertIn(inv, (0, 1, 2))
                                lowest = x3 & 0x7F
                                self.assertEqual(lowest, 28 if tr.role == "bass" else 0)
                                if notes:
                                    lo, hi = (28, 60) if tr.role == "bass" else (36, 84)
                                    for _t, _d, key, _v in notes:
                                        self.assertGreaterEqual(key, lo)
                                        self.assertLessEqual(key, hi)
                                    self.assertIn((0xE6, hi), [(f.code, f.val) for f in tr.frames[:4]])
                            # No garbage 0xE1 forced-7th anywhere, and no leaked template pitch bends (0x8E)
                            self.assertFalse(any(f.code == 0xE1 for f in tr.frames))
                            if fn != "CanalYPoder.STY" or tr.in_drum_section:
                                self.assertFalse(any(f.code == 0x8E for f in tr.frames))

    @unittest.skipUnless((MUSICDAT_DIR / "Estilos Yamaha psr 463").is_dir(), "PSR-463 STY folder not present")
    def test_drum_kits_xg_map_casm_dedup_and_override_stripping(self):
        from services.y2c import convert, drummap, ir

        # 1. Verify official yamaha-xg-ctx map remappings and drops
        xg_path = sty_converter_service.MAPS_DIR / "yamaha-xg-ctx.json"
        self.assertTrue(xg_path.is_file())
        xg_map = drummap.DrumMap.load(str(xg_path), unmapped="keep")
        expected_remaps = {
            29: 38,
            30: 85,
            31: 38,
            32: 31,
            33: 35,
            34: 37,
            82: 82,
            12: None,
        }
        for src_key, dst_key in expected_remaps.items():
            self.assertEqual(xg_map.apply(src_key, "drum"), dst_key, f"Key {src_key} mismatch")
        self.assertEqual(sty_converter_service.available_drum_maps()[:2], ["auto-kit", "yamaha-xg-ctx"])

        sty_dir = MUSICDAT_DIR / "Estilos Yamaha psr 463"
        tpl_brush = MUSICDAT_DIR / "Slow Ballad 2 X700.AC7"
        tpl_easy = MUSICDAT_DIR / "Easy Ballad X700.AC7"

        with tempfile.TemporaryDirectory() as tmp:
            # 2. MIXR drum/perc kits set from Yamaha (never inheriting BrushSet P40 from Slow Ballad)
            res_polka = sty_converter_service.convert_yamaha_style(
                sty_path=sty_dir / "PolkaPerú.STY",
                template_ac7_path=tpl_brush,
                output_path=Path(tmp) / "PolkPeru.AC7",
                target_model=CTX_700_800,
                variation_mode="v1_v2",
                drum_map_name="yamaha-xg-ctx",
            )
            polka_ac7 = y2c_ac7.parse(Path(res_polka.output_paths[0]).read_bytes())
            for role_idx, role_name in ((0, "perc"), (1, "drum")):
                row = y2c_ac7.mixer_row(polka_ac7, 1, role_idx)
                self.assertEqual(row[1], 120, f"{role_name} must use bank 120")
                self.assertNotEqual(row[0], 40, f"{role_name} must not inherit BrushSet P40")

            # 3. twokit-std-latin explicitly sets perc=0/120 and drum=49/120
            res_two = sty_converter_service.convert_yamaha_style(
                sty_path=sty_dir / "PolkaPerú.STY",
                template_ac7_path=tpl_brush,
                output_path=Path(tmp) / "PolkTwo.AC7",
                target_model=CTX_700_800,
                variation_mode="v1_v2",
                drum_map_name="twokit-std-latin",
            )
            two_ac7 = y2c_ac7.parse(Path(res_two.output_paths[0]).read_bytes())
            self.assertEqual(y2c_ac7.mixer_row(two_ac7, 1, 0)[:2], (0, 120))
            self.assertEqual(y2c_ac7.mixer_row(two_ac7, 1, 1)[:2], (49, 120))

            # 4. Rosita de Esp..STY Variation1 must not duplicate chord2 onto chord5 via CASM fallback
            _st, r_rosita = convert.load(str(sty_dir / "Rosita de Esp..STY"))
            var1_parts = r_rosita.elements["Variation1"].parts
            self.assertIn("chord2", var1_parts)
            chord5 = var1_parts.get("chord5")
            self.assertEqual(len(chord5.notes) if chord5 else 0, 0)

            # 5. Easy Ballad X700.AC7 strips post-0xFE 0x31 atoms and round-trips byte-for-byte
            res_easy = sty_converter_service.convert_yamaha_style(
                sty_path=sty_dir / "PolkaPerú.STY",
                template_ac7_path=tpl_easy,
                output_path=Path(tmp) / "PolkEasy.AC7",
                target_model=CTX_700_800,
                variation_mode="v1_v2",
                drum_map_name="yamaha-xg-ctx",
            )
            easy_bytes = Path(res_easy.output_paths[0]).read_bytes()
            easy_ac7 = y2c_ac7.parse(easy_bytes)
            self.assertEqual(y2c_ac7.build(easy_ac7), easy_bytes)
            for el in easy_ac7.elements:
                raw = el.raw
                o = 6
                seen_fe = False
                while o < len(raw):
                    pid = raw[o]
                    if pid == 0xFF:
                        break
                    ln = raw[o + 1]
                    if pid == 0xFE:
                        seen_fe = True
                    elif seen_fe:
                        self.assertNotIn(pid, (0x31, 0x32, 0x33))
                    o += 2 + ln

            # 6. Morenada.STY has zero drum/perc notes below MIDI 27 after yamaha-xg-ctx remap
            res_more = sty_converter_service.convert_yamaha_style(
                sty_path=sty_dir / "Morenada.STY",
                template_ac7_path=tpl_brush,
                output_path=Path(tmp) / "Morenada.AC7",
                target_model=CTX_700_800,
                variation_mode="v1_v2",
                drum_map_name="yamaha-xg-ctx",
            )
            more_ac7 = y2c_ac7.parse(Path(res_more.output_paths[0]).read_bytes())
            for el in more_ac7.elements[:6]:
                for tr in el.tracks:
                    if tr.in_drum_section:
                        for _t, _d, key, _v in tr.notes():
                            self.assertGreaterEqual(key, 27, f"Stray drum note {key} in {el.role}/{tr.role}")

    @unittest.skipUnless((MUSICDAT_DIR / "Estilos Yamaha psr 463").is_dir(), "PSR-463 STY folder not present")
    def test_rhythmconv_upgrades_scratch_ac7_casm_chord_ff_delta_and_drum_oneshot(self):
        sty_dir = MUSICDAT_DIR / "Estilos Yamaha psr 463"
        tpl_easy = MUSICDAT_DIR / "Easy Ballad X700.AC7"

        def _assert_mixr_offsets_valid(raw: bytes):
            mixr_off = struct.unpack_from("<I", raw, 0x0C)[0]
            m_count = struct.unpack_from("<H", raw, mixr_off + 8)[0]
            m_base = 10 + 4 * m_count
            for i in range(m_count):
                ptr = struct.unpack_from("<I", raw, mixr_off + 10 + 4 * i)[0]
                self.assertEqual(ptr, mixr_off + m_base + 6 * i)

        with tempfile.TemporaryDirectory() as tmp:
            saw_ff = False
            for fn in ("Rosita de Esp..STY", "PolkaPerú.STY", "Morenada.STY"):
                with self.subTest(style=fn):
                    res = sty_converter_service.convert_yamaha_style(
                        sty_path=sty_dir / fn,
                        template_ac7_path=None,
                        output_path=Path(tmp) / (Path(fn).stem + "_scratch.AC7"),
                        target_model=CTX_700_800,
                        variation_mode="v1_v2",
                        chord_fix="casm-7th",
                        drum_map_name="yamaha-xg-ctx",
                    )
                    self.assertFalse(any("Dropped" in w for w in res.warnings))
                    self.assertFalse(any("Folded" in line for line in res.log_lines))
                    raw = Path(res.output_paths[0]).read_bytes()
                    obj = y2c_ac7.parse(raw)
                    self.assertEqual(len(obj.elements), 6)
                    self.assertEqual(len(obj.tracks_in("DRUM")), 12)
                    self.assertEqual(len(obj.tracks_in("OTHR")), 36)
                    self.assertEqual(struct.unpack_from("<H", obj.mixr, 8)[0], 48)
                    self.assertEqual(y2c_ac7.build(obj), raw)
                    _assert_mixr_offsets_valid(raw)

                    tpb = y2c_ac7.ticks_per_bar(*obj.meter)
                    for el in obj.elements:
                        for tr in el.tracks:
                            self.assertEqual(tr.total_ticks(), el.bars * tpb)
                            if tr.in_drum_section:
                                # One-shot DRUM/PERC: zero Note-Off frames
                                self.assertFalse(any(f.is_note and f.val == 0 for f in tr.frames))
                            if any(f.code == 0xFF and f.val > 0 for f in tr.frames):
                                saw_ff = True

                    if fn == "Rosita de Esp..STY":
                        var1 = obj.elements[1]
                        bass_s = var1.track("bass").starter
                        c1_s = var1.track("chord1").starter
                        c2_s = var1.track("chord2").starter
                        self.assertEqual(bass_s[0], 1)              # CASM Maj7 bass -> bass 7th
                        self.assertEqual(bass_s[1] >> 4, 4)         # high_key=3 -> break=4
                        self.assertEqual((bass_s[2] >> 7) & 1, 1)   # rtr=4 -> f_root=1
                        self.assertEqual(c1_s[0], 6)                # CASM Maj7 chord -> chord 7th
                        self.assertEqual(c1_s[1] >> 4, 8)           # high_key=7 -> break=8
                        self.assertEqual((c1_s[2] >> 7) & 1, 0)     # rtr=1 -> f_root=0
                        self.assertEqual(c2_s[0], 6)
                        self.assertEqual(c2_s[1] >> 4, 8)

            self.assertTrue(saw_ff, "Expected native 0xFF delta extension frames in converted styles")

            # Verify MIXR offset table is repatched cleanly when template ELMT shrinks (0x31 stripped)
            res_easy = sty_converter_service.convert_yamaha_style(
                sty_path=sty_dir / "PolkaPerú.STY",
                template_ac7_path=tpl_easy,
                output_path=Path(tmp) / "PolkEasy_repatched.AC7",
                target_model=CTX_700_800,
                variation_mode="v1_v2",
                chord_fix="casm-7th",
                drum_map_name="yamaha-xg-ctx",
            )
            easy_raw = Path(res_easy.output_paths[0]).read_bytes()
            _assert_mixr_offsets_valid(easy_raw)
            self.assertEqual(y2c_ac7.build(y2c_ac7.parse(easy_raw)), easy_raw)

    @unittest.skipUnless((MUSICDAT_DIR / "Estilos Yamaha psr 463").is_dir(), "PSR-463 STY folder not present")
    def test_per_element_mixr_volume_preserves_lambada_choir_balance(self):
        sty_path = MUSICDAT_DIR / "Estilos Yamaha psr 463" / "Lambada.STY"
        with tempfile.TemporaryDirectory() as tmp:
            res = sty_converter_service.convert_yamaha_style(
                sty_path=sty_path,
                template_ac7_path=None,
                output_path=Path(tmp) / "Lambada.AC7",
                target_model=CTX_700_800,
                rhythm_name="Lambada",
                variation_mode="v1_v2",
                chord_fix="casm-7th",
                drum_map_name="yamaha-xg-ctx",
            )
            obj = y2c_ac7.parse(Path(res.output_paths[0]).read_bytes())
            # chord2 (part 4) must retain each section's real CC 7 volume (not Ending B's 90 everywhere)
            self.assertEqual(y2c_ac7.mixer_row(obj, 1, 4)[2], 48)   # Variation1
            self.assertEqual(y2c_ac7.mixer_row(obj, 2, 4)[2], 43)   # Variation2
            self.assertEqual(y2c_ac7.mixer_row(obj, 3, 4)[2], 40)   # Fill1
            self.assertEqual(y2c_ac7.mixer_row(obj, 4, 4)[2], 45)   # Fill2
            self.assertEqual(y2c_ac7.mixer_row(obj, 5, 4)[2], 90)   # Ending1
            # chord1 (part 3) Main A omitted CC 7 -> inherits Variation2's explicit 88 (not default 100)
            self.assertEqual(y2c_ac7.mixer_row(obj, 1, 3)[2], 88)   # Variation1
            self.assertEqual(y2c_ac7.mixer_row(obj, 2, 3)[2], 88)   # Variation2
            self.assertEqual(y2c_ac7.mixer_row(obj, 3, 3)[2], 82)   # Fill1

    @unittest.skipUnless((MUSICDAT_DIR / "Estilos Yamaha psr 463").is_dir(), "PSR-463 STY folder not present")
    def test_angeles_negros_minor_chord_tables_and_arpeggio_preservation(self):
        sty_path = MUSICDAT_DIR / "Estilos Yamaha psr 463" / "AngelesNegros.STY"
        with tempfile.TemporaryDirectory() as tmp:
            res = sty_converter_service.convert_yamaha_style(
                sty_path=sty_path,
                template_ac7_path=None,
                output_path=Path(tmp) / "AngNegro.AC7",
                target_model=CTX_700_800,
                rhythm_name="AngNegro",
                variation_mode="v1_v2",
                chord_fix="casm-7th",
                drum_map_name="yamaha-xg-ctx",
            )
            obj = y2c_ac7.parse(Path(res.output_paths[0]).read_bytes())
            # Intro1 (0) and Ending1 (5): ntt=4 ("M-m Only (M)") must map to table 11 (intro n-minor), not 14
            for el_idx in (0, 5):
                el = obj.elements[el_idx]
                for role in ("bass", "chord1", "chord2", "chord3", "chord4"):
                    tr = el.track(role)
                    self.assertEqual(tr.starter[0], 11, f"{el.role}/{role} should use intro n-minor (11)")
            # Variation1 (1) and Variation2 (2): chord4 (Phrase1 organ, Maj7 ntt=1) must use table 8 (phrase)
            for el_idx in (1, 2):
                el = obj.elements[el_idx]
                self.assertEqual(el.track("chord4").starter[0], 8, f"{el.role}/chord4 should use phrase (8)")
            # Variation1 chord1 (gtr25, min7(11) ntt=2) shifts F->G instead of skipping F: all 39 notes preserved
            c1_notes = obj.elements[1].track("chord1").notes()
            self.assertEqual(len(c1_notes), 39)
            self.assertEqual({k % 12 for _t, _d, k, _v in c1_notes}, {4, 7, 10})

    def test_no_tab_focus_traps_on_desktop_tables_and_logs(self):
        from ui.drag_and_drop_table import DragAndDropTable
        from ui.file_table import FileTable

        dlg = CtxStudioWindow()
        try:
            tables = dlg.findChildren(QTableWidget)
            self.assertEqual(len(tables), 3)
            for t in tables:
                self.assertFalse(t.tabKeyNavigation(), f"Tab trap enabled on {t.accessibleName()}")
                self.assertFalse(t.isCornerButtonEnabled(), f"Corner button enabled on {t.accessibleName()}")
            logs = dlg.findChildren(QPlainTextEdit)
            self.assertGreaterEqual(len(logs), 3)
            for log in logs:
                self.assertTrue(log.tabChangesFocus(), f"Log traps Tab: {log.accessibleName()}")
            # Verify USB table has buddy label and single Tab escapes focus immediately
            self.assertTrue(any(lbl.buddy() is dlg.usb_table for lbl in dlg.findChildren(QLabel)))
        finally:
            dlg.close()

        ft = FileTable()
        dd = DragAndDropTable()
        try:
            self.assertFalse(ft.tabKeyNavigation())
            self.assertFalse(ft.isCornerButtonEnabled())
            self.assertFalse(dd.tabKeyNavigation())
            self.assertFalse(dd.isCornerButtonEnabled())
        finally:
            ft.close()
            dd.close()

        prev_exp = os.environ.get("TONE_MUTANT_LANGUAGE")
        os.environ["TONE_MUTANT_LANGUAGE"] = "es"
        patches = [
            patch("core.MidiService"),
            patch("core.TyrantMidiService"),
            patch("ui.gui_helper.GuiHelper.is_expert_mode_enabled", return_value=True),
            patch("core.Core.synchronize_tone_with_synth", new=synchronize_tone_with_synth),
        ]
        for p in patches:
            p.start()
        try:
            win = MainWindow()
            try:
                from ui.experimental_page import ExperimentalPage
                exp_pages = win.findChildren(ExperimentalPage)
                self.assertEqual(len(exp_pages), 1)
                self.assertFalse(exp_pages[0].table.tabKeyNavigation())
                self.assertFalse(exp_pages[0].table.isCornerButtonEnabled())
                self.assertTrue(exp_pages[0].result.tabChangesFocus())
            finally:
                win.close()
        finally:
            for p in reversed(patches):
                p.stop()
            if prev_exp is None:
                os.environ.pop("TONE_MUTANT_LANGUAGE", None)
            else:
                os.environ["TONE_MUTANT_LANGUAGE"] = prev_exp

    @unittest.skipUnless((MUSICDAT_DIR / "Estilos Yamaha psr 463").is_dir(), "PSR-463 STY folder not present")
    def test_drum_antibounce_and_quantize_16th(self):
        sty_dir = MUSICDAT_DIR / "Estilos Yamaha psr 463"
        with tempfile.TemporaryDirectory() as tmp:
            # 1. AngelesNegros.STY: default dedupe_window=4 removes double Side Stick (37) at 8-16ms
            res_ang = sty_converter_service.convert_yamaha_style(
                sty_path=sty_dir / "AngelesNegros.STY",
                template_ac7_path=None,
                output_path=Path(tmp) / "AngAnti.AC7",
                target_model=CTX_700_800,
                drum_dedupe_window=4,
            )
            ang = y2c_ac7.parse(Path(res_ang.output_paths[0]).read_bytes())
            for el_idx in (1, 3):  # Variation1, Fill1
                last_by_k = {}
                for t, _d, k, _v in ang.elements[el_idx].track("drum").notes():
                    if k in last_by_k:
                        self.assertGreater(t - last_by_k[k], 4, f"Double hit on key {k} at tick {t}")
                    last_by_k[k] = t

            # 2. Lambada.STY: dedupe_window=4 removes 10ms double Maracas (70), quantize=1/16 snaps all ticks to % 24 == 0
            res_lam = sty_converter_service.convert_yamaha_style(
                sty_path=sty_dir / "Lambada.STY",
                template_ac7_path=None,
                output_path=Path(tmp) / "LamQ.AC7",
                target_model=CTX_700_800,
                drum_dedupe_window=4,
                drum_quantize="1/16",
            )
            lam = y2c_ac7.parse(Path(res_lam.output_paths[0]).read_bytes())
            for el in lam.elements:
                for role in ("perc", "drum"):
                    for t, _d, _k, _v in el.track(role).notes():
                        self.assertEqual(t % 24, 0, f"Unquantized drum tick {t} in {el.role}/{role}")


class Ac7AndRbkEnhancementsTests(unittest.TestCase):
    def _make_12el_ac7(self, name="Base12", meter=(4, 4)):
        import struct
        base = y2c_ac7.build_scratch_ac7(name, 120, meter[0], meter[1])
        # Build a clean 12-element clone by duplicating elements 0..5 into 6..11
        tpb = y2c_ac7.ticks_per_bar(*meter)
        codes = [0x0F, 0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06]
        mcode, _ = y2c_ac7.meter_code(*meter)
        elements = []
        for e in range(12):
            bars = 1 if e in (3, 4, 9, 10) else (2 if e in (0, 5, 6, 11) else 4)
            p20 = b"".join(struct.pack("<H", (2 * e + p) | 0x8000) for p in range(2))
            p20 += b"".join(struct.pack("<H", (6 * e + p) | 0x8000) for p in range(6))
            p21 = b"".join(struct.pack("<H", (8 * e + p) | 0x8000) for p in range(8))
            el_body = (
                bytes([0x01, 0x01, mcode, 0x06, 0x01, bars, 0x07, 0x01, 8, 0x20, 16])
                + p20 + bytes([0x21, 16]) + p21 + bytes([0x22, 8]) + bytes(codes) + bytes([0xFF, 0x00])
            )
            el_raw = b"ELMT" + struct.pack("<H", 6 + len(el_body)) + el_body
            el = y2c_ac7.Element(e, el_raw, bars, list(codes))
            for p, c in enumerate(codes):
                in_drum = p < 2
                role = y2c_ac7.PART_ROLE[p]
                sidx = (2 * e + p) if in_drum else (6 * e + (p - 2))
                notes = []
                if p == 2:
                    notes = [(0, 96, 36 + e, 100), (96, 96, 43 + e, 100)]
                elif p == 3:
                    notes = [(0, 96, 60, 100), (192, 96, 64, 100)]
                frames = y2c_ac7.encode_track(
                    notes, y2c_ac7.clean_track_prefix(role, in_drum, bool(notes)),
                    bars * tpb, is_drum=in_drum
                )
                starter = None if in_drum else y2c_ac7.make_othr_starter(role, el.role)
                el.tracks.append(y2c_ac7.Track(c, frames, "DRUM" if in_drum else "OTHR", stream_idx=sidx, starter=starter))
            elements.append(el)
        common_size = 7 + 4 * 12 + len(base.file_params) + sum(len(el.raw) for el in elements)
        dir_head = b"\xff\xff\xff\x07" + struct.pack("<HB", common_size, 12)
        mixr_count = 12 * 8
        mixr_off = 0x1C + common_size
        mixr_base = 10 + 4 * mixr_count
        mixr = bytearray(b"MIXR" + struct.pack("<IH", mixr_base + 6 * mixr_count, mixr_count))
        for i in range(mixr_count):
            mixr += struct.pack("<I", mixr_off + mixr_base + 6 * i)
        for e in range(12):
            for p in range(8):
                mixr += bytes([p, 120 if p < 2 else 0, 100, 64, 40, 0])
        return y2c_ac7.Ac7(
            dir_head=dir_head, file_params=base.file_params, unused18=0xFFFFFFFF,
            base=0x1C, mixr=bytes(mixr), drum_head=b"DRUM\x00\x00\x00\x00",
            othr_head=b"OTHR\x00\x00\x00\x00", elements=elements
        )

    def test_ac7_oversized_elmt_and_shared_streams_roundtrip(self):
        import struct
        a = y2c_ac7.build_scratch_ac7("BugTest", 120, 4, 4)
        # Bug 1: append extra TLV bytes past hdr_ln in ELMT 2
        el2 = a.elements[2]
        stale_ln = len(el2.raw)
        extra = bytes([0x36, 0x04, 0x00, 0x09, 0x00, 0x02, 0xFF, 0x00])
        buf = bytearray(el2.raw[:-2] + extra)
        struct.pack_into("<H", buf, 4, stale_ln)  # intentionally stale
        el2.raw = bytes(buf)
        raw_bug1 = y2c_ac7.build(a)
        self.assertEqual(y2c_ac7.build(y2c_ac7.parse(raw_bug1)), raw_bug1)

        # Bug 2: share stream_idx 0 across two DRUM tracks and include an orphan stream
        b = y2c_ac7.build_scratch_ac7("ShareTst", 120, 4, 4)
        raw_b = y2c_ac7.build(b)
        pb = y2c_ac7.parse(raw_b)
        orphan = bytes([0x00, 0xE5, 0x00, 0x00, 0xFC, 0x00])
        pb.drum_streams.append(orphan)
        raw_with_orphan = y2c_ac7.build(pb)
        self.assertEqual(y2c_ac7.build(y2c_ac7.parse(raw_with_orphan)), raw_with_orphan)

    def test_swap_variation_blocks_is_reversible(self):
        a = self._make_12el_ac7()
        v1_before = a.elements[1].track("bass").notes()[0][2]
        v3_before = a.elements[7].track("bass").notes()[0][2]
        swapped = ac7_service.swap_variation_blocks(a)
        self.assertEqual(swapped.elements[1].track("bass").notes()[0][2], v3_before)
        self.assertEqual(swapped.elements[7].track("bass").notes()[0][2], v1_before)
        back = ac7_service.swap_variation_blocks(swapped)
        self.assertEqual(back.elements[1].track("bass").notes()[0][2], v1_before)
        self.assertEqual(back.elements[7].track("bass").notes()[0][2], v3_before)

    def test_inspect_ac7_dsp_dropout_eq_and_forced_stereo_audit(self):
        a = self._make_12el_ac7()
        # Find two real DSP tones from ctx800_tone_catalog
        dsp_tones = [t for t in ctx_tables.search_instruments(CTX_700_800) if t["dsp"]]
        self.assertGreaterEqual(len(dsp_tones), 3)
        t0, t1, t2 = dsp_tones[0], dsp_tones[1], dsp_tones[2]
        # Switch DSP tone on chord1 across variations (drop-out risk)
        y2c_ac7.set_tone(a, "chord1", t0["program"], bank=t0["bank"], elements={1})
        y2c_ac7.set_tone(a, "chord1", t1["program"], bank=t1["bank"], elements={2})
        # Add DSP tones on chord2 and chord3 (>2 total DSP parts)
        y2c_ac7.set_tone(a, "chord2", t1["program"], bank=t1["bank"])
        y2c_ac7.set_tone(a, "chord3", t2["program"], bank=t2["bank"])
        # Hard-pan a known Forced Stereo tone (Grand Piano B3:P0) on chord4
        y2c_ac7.set_tone(a, "chord4", 0, bank=3)
        y2c_ac7.set_mix(a, "chord4", pan=0)
        # Inject EQ tag 0x36 in el[0]
        el0 = a.elements[0]
        buf0 = bytearray(el0.raw[:-2] + bytes([0x36, 0x04, 0x00, 0x09, 0x00, 0x02, 0xFF, 0x00]))
        import struct
        struct.pack_into("<H", buf0, 4, len(buf0))
        el0.raw = bytes(buf0)

        rep = ac7_service.inspect_ac7(y2c_ac7.build(a), target_model=CTX_700_800)
        self.assertTrue(rep.has_eq_filters)
        self.assertIn("chord1", rep.dsp_dropout_parts)
        self.assertGreater(len(rep.dsp_tone_parts), 2)
        self.assertIn("chord4", rep.forced_stereo_panned_parts)

    def test_apply_ac7_fade_intro_and_ending_from_var1(self):
        a = self._make_12el_ac7()
        orig_end_bars = a.elements[5].bars
        faded = ac7_service.apply_ac7_fade(a, target="both", source="var1", repeats=2, min_vel_pct=15)
        self.assertEqual(a.elements[5].bars, orig_end_bars)  # original untouched
        self.assertEqual(faded.elements[0].bars, 8)
        self.assertEqual(faded.elements[5].bars, 8)
        intro_notes = faded.elements[0].track("chord1").notes()
        end_notes = faded.elements[5].track("chord1").notes()
        self.assertLess(intro_notes[0][3], intro_notes[-1][3])  # ramps up
        self.assertGreater(end_notes[0][3], end_notes[-1][3])   # ramps down

    def test_track_settings_octave_shift_and_mirror(self):
        a = self._make_12el_ac7()
        n = ac7_service.edit_ac7_track_settings(
            a, 3, chord_table=8, breakpoint_pc=5, inversion=1, retrigger=2,
            f_root=True, low_limit=36, high_limit=84
        )
        self.assertGreater(n, 0)
        cfg = ac7_service.get_ac7_track_settings(a, 3)
        self.assertEqual(cfg["chord_table"], 8)
        self.assertEqual(cfg["breakpoint"], 5)
        self.assertEqual(cfg["inversion"], 1)
        self.assertEqual(cfg["retrigger"], 2)
        self.assertTrue(cfg["f_root"])
        self.assertEqual(cfg["low_limit"], 36)
        self.assertEqual(cfg["high_limit"], 84)

        before_keys = {k for _t, _d, k, _v in a.elements[1].track("chord1").notes()}
        self.assertEqual(before_keys, {60, 64})
        m_cnt = ac7_service.shift_or_mirror_ac7_part(a, 3, octave_shift=1, mirror_octave=-1, elements=[1])
        self.assertEqual(m_cnt, 1)
        after_keys = {k for _t, _d, k, _v in a.elements[1].track("chord1").notes()}
        self.assertEqual(after_keys, {60, 64, 72, 76})

    def test_merge_ac7_element_and_meter_guard(self):
        a = self._make_12el_ac7("Dst", meter=(4, 4))
        b = self._make_12el_ac7("Src", meter=(4, 4))
        y2c_ac7.set_tone(b, "bass", 35, bank=0, elements={2})
        merged = ac7_service.merge_ac7_element(a, b, 2, 1)
        self.assertEqual(y2c_ac7.mixer_row(merged, 1, 2)[0], 35)
        c34 = self._make_12el_ac7("Bad", meter=(3, 4))
        with self.assertRaisesRegex(ValueError, "time signatures"):
            ac7_service.merge_ac7_element(a, c34, 1, 1)

    def test_rbk_utility_presets_and_forced_stereo_audit(self):
        from services import rbk_service
        src_rbk = MUSICDAT_DIR / "CT-X700 X800 Utility Banks" / "MIDICtr1.RBK"
        if not src_rbk.is_file():
            self.skipTest("Sample CT-X700 RBK not present")
        m = rbk_service.load_rbk(src_rbk)
        for key in rbk_service.RBK_UTILITY_PRESETS:
            warns = rbk_service.apply_utility_preset(m, key)
            self.assertIsInstance(warns, list)
        # Put Forced Stereo Grand Piano (B3:P0) on slot 1 U1 and hard-pan left -> must warn
        m.slots[0].patches["U1"] = (3, 0)
        m.slots[0].volumes["U1"] = 127
        m.slots[0].pans["U1"] = 0
        warns = rbk_service.audit_rbk_forced_stereo(m)
        self.assertTrue(any("Slot 1 U1" in w and "Forced Stereo" in w for w in warns))
        # Center pan -> warning clears
        m.slots[0].pans["U1"] = 64
        warns_center = rbk_service.audit_rbk_forced_stereo(m)
        self.assertFalse(any("Slot 1 U1" in w for w in warns_center))


class ThreeBlockPrecisionUpgradeTests(unittest.TestCase):
    def test_psr_voice_table_integrity_and_full_coverage(self):
        tbl = sty_converter_service.load_psr_voice_table()
        voices = tbl["voices"]
        gm_fb = tbl["gm_fallback_aix"]
        self.assertGreaterEqual(len(voices), 79)
        self.assertEqual(len(gm_fb), 128)
        for section in (voices, gm_fb):
            for k, pair in section.items():
                self.assertEqual(len(pair), 2, f"Bad entry {k}")
                inst = ctx_tables.lookup_instrument(CTX_700_800, int(pair[0]), int(pair[1]))
                self.assertIsNotNone(inst, f"Missing CT-X700/800 tone for {k}: {pair}")

        sty_dir = MUSICDAT_DIR / "Estilos Yamaha psr 463"
        if sty_dir.is_dir():
            from services import remap_table_service
            from services.y2c import convert as y2c_convert
            rt = remap_table_service.load_default_remap_table()
            matched = 0
            total = 0
            for sp in sorted(sty_dir.glob("*.sty")):
                _st, rhy = y2c_convert.load(str(sp))
                for el in rhy.elements.values():
                    for _role, part in el.parts.items():
                        if part.is_drum or not part.notes:
                            continue
                        total += 1
                        msb, lsb, prog = int(part.msb or 0), int(part.lsb or 0), int(part.tone or 0)
                        if (rt and rt.lookup(msb, lsb, prog) is not None) or f"{msb}:{lsb}:{prog}" in voices:
                            matched += 1
            self.assertEqual(matched, total, f"Unmatched PSR-463 voices remain: {total - matched}/{total}")

    def test_enforce_dsp_budget_unifies_and_caps_at_two(self):
        from services.y2c import ir
        dsp_tones = [t for t in ctx_tables.search_instruments(CTX_700_800) if t["dsp"]]
        self.assertGreaterEqual(len(dsp_tones), 4)
        t0, t1, t2, t3 = dsp_tones[0], dsp_tones[1], dsp_tones[2], dsp_tones[3]

        rhy = ir.Rhythm(name="DspTest", tempo_bpm=120, numerator=4, denominator=4)
        el1 = ir.Element(name="Variation1", bars=4)
        el2 = ir.Element(name="Variation2", bars=4)
        for role, tone, ncount in (
            ("chord1", t0, 12), ("chord2", t1, 10), ("chord3", t2, 6), ("chord4", t3, 2)
        ):
            p1 = ir.Part(role=role, notes=[ir.Note(i * 24, 24, 60, 100) for i in range(ncount)])
            p1.casio_tone = (tone["program"], tone["bank"])
            el1.parts[role] = p1
        # Switch chord1 to a DIFFERENT DSP tone in Variation2 (drop-out risk)
        p2 = ir.Part(role="chord1", notes=[ir.Note(0, 24, 60, 100)])
        p2.casio_tone = (t1["program"], t1["bank"])
        el2.parts["chord1"] = p2
        rhy.elements = {"Variation1": el1, "Variation2": el2}

        log = []
        sty_converter_service._enforce_dsp_budget(rhy, CTX_700_800, log)
        # chord1 must be unified across Variation1 and Variation2
        self.assertEqual(el1.parts["chord1"].casio_tone, el2.parts["chord1"].casio_tone)
        # Total DSP roles must be <= 2
        dsp_roles = set()
        for el in rhy.elements.values():
            for role, p in el.parts.items():
                if p.casio_tone and ctx_tables.is_dsp_tone(p.casio_tone[1], p.casio_tone[0]):
                    dsp_roles.add(role)
        self.assertLessEqual(len(dsp_roles), 2)

    def test_auto_kit_mapping_latin_promotion_and_effect_profiles(self):
        # Expanded Yamaha MSB 127 & 126 drum kit map
        self.assertEqual(sty_converter_service.map_yamaha_drum_kit(127, 0, 80, CTX_700_800)[1], 1)
        self.assertEqual(sty_converter_service.map_yamaha_drum_kit(126, 0, 40, CTX_700_800)[1], 49)
        self.assertEqual(sty_converter_service.map_yamaha_drum_kit(127, 0, 40, CTX_700_800)[1], 40)
        self.assertEqual(sty_converter_service.map_yamaha_drum_kit(127, 0, 48, CTX_700_800)[1], 48)
        self.assertEqual(sty_converter_service.map_yamaha_drum_kit(127, 0, 24, CTX_700_800)[1], 24)

        # Auto-kit Latin promotion on perc
        from services.y2c import ir
        rhy = ir.Rhythm(name="LatPerc", tempo_bpm=105, numerator=4, denominator=4)
        el = ir.Element(name="Variation1", bars=1)
        perc_notes = [ir.Note(i * 24, 12, k, 100) for i, k in enumerate([60, 61, 62, 63, 64, 69, 70, 75])]
        p_perc = ir.Part(role="perc", msb=127, lsb=0, tone=0, notes=perc_notes)
        el.parts["perc"] = p_perc
        rhy.elements["Variation1"] = el
        log = []
        kits = sty_converter_service._apply_auto_kit_drums(rhy, CTX_700_800, 4, log)
        self.assertEqual(kits["perc"][1], 49)  # LatinSt1

        # Effect profiles inject valid 73-byte header TLV and roundtrip byte-exact
        for prof_name in ("auto", "ballad", "latin", "rock", "dance", "jazz", "pop"):
            a = y2c_ac7.build_scratch_ac7("EffTest", 120, 4, 4)
            plog = []
            sty_converter_service._apply_effect_profile(a, prof_name, plog)
            raw = y2c_ac7.build(a)
            self.assertEqual(y2c_ac7.build(y2c_ac7.parse(raw)), raw, f"Roundtrip failed for profile {prof_name}")
            rep = ac7_service.inspect_ac7(raw, target_model=CTX_700_800)
            self.assertTrue(rep.has_header_dsp, f"has_header_dsp false for profile {prof_name}")


if __name__ == "__main__":
    unittest.main()
