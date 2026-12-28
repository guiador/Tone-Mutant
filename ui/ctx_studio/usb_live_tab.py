"""Tab 5: Non-blocking CT-X800 USB Live mixin and UsbWorker QThread for CT-X Studio."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from constants.constants import CTX_700_800
from services.ac7_service import inspect_ac7
from services.ctx_usb_midi_service import (
    MAX_RHYTHM_SLOTS,
    download_all_user_rhythms,
    read_live_mixer_16parts,
    upload_user_rhythm,
)
from ui.ctx_studio.common import (
    _set_a11y,
    configure_accessible_log,
    configure_accessible_table,
    default_usb_backup_dir,
)
from ui.i18n import tr

logger = logging.getLogger(__name__)


class UsbWorker(QThread):
    """Background worker for blocking CT-X800 USB-MIDI HBR/HBS and mixer transfers."""

    progress = Signal(str)
    slot_downloaded = Signal(int, dict)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, task_fn: Callable[["UsbWorker"], object], parent=None):
        super().__init__(parent)
        self._task_fn = task_fn
        self.cancel_event = threading.Event()

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            result = self._task_fn(self)
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        self.finished_ok.emit(result)


class UsbLiveTabMixin:
    def _build_usb_live_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)

        self._usb_worker: Optional[UsbWorker] = None
        self._usb_suspended_midi_svc = None

        top_btns = QHBoxLayout()
        self.usb_btn_read_all = QPushButton(tr("Read 10 Rhythms from CT-X800"))
        _set_a11y(
            self.usb_btn_read_all,
            tr("Read 10 user rhythms from CT-X800"),
            tr("Downloads all 10 User Rhythm slots (196–205) over USB-MIDI in read-only mode with CRC-32 checks."),
        )
        self.usb_btn_read_all.clicked.connect(self._usb_read_all_rhythms)

        self.usb_btn_backup_all = QPushButton(tr("Backup All 10 Slots to Folder..."))
        _set_a11y(
            self.usb_btn_backup_all,
            tr("Backup all 10 CT-X800 rhythm slots"),
            tr("Saves all 10 User Rhythms as .AC7 files plus a SHA-256 manifest JSON file."),
        )
        self.usb_btn_backup_all.clicked.connect(self._usb_backup_all_slots)

        self.usb_btn_mixer = QPushButton(tr("Read Live 16-Part Mixer"))
        _set_a11y(
            self.usb_btn_mixer,
            tr("Read live 16-part mixer"),
            tr("Reads tones, volume, and raw pan parameters (p236/p237) for all 16 live MIDI mixer blocks from the CT-X800."),
        )
        self.usb_btn_mixer.clicked.connect(self._usb_read_live_mixer)

        self.usb_btn_cancel = QPushButton(tr("Cancel USB Operation"))
        self.usb_btn_cancel.setEnabled(False)
        _set_a11y(
            self.usb_btn_cancel,
            tr("Cancel running USB operation"),
            tr("Requests cancellation of the active USB-MIDI transfer after the current slot completes."),
        )
        self.usb_btn_cancel.clicked.connect(self._usb_cancel_worker)

        top_btns.addWidget(self.usb_btn_read_all)
        top_btns.addWidget(self.usb_btn_backup_all)
        top_btns.addWidget(self.usb_btn_mixer)
        top_btns.addWidget(self.usb_btn_cancel)
        top_btns.addStretch(1)
        layout.addLayout(top_btns)

        lbl_slots = QLabel(tr("User rhythm slots (196–205):"))
        self.usb_table = QTableWidget(MAX_RHYTHM_SLOTS, 6)
        self.usb_table.setHorizontalHeaderLabels([
            tr("Slot"), tr("Internal name"), tr("Size (KB)"), tr("Elements"), tr("BPM"), tr("Status"),
        ])
        configure_accessible_table(self.usb_table, on_activate=self._usb_open_selected_in_editor)
        self.usb_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        for slot in range(MAX_RHYTHM_SLOTS):
            self.usb_table.setItem(slot, 0, QTableWidgetItem(f"{slot + 1} (#{196 + slot})"))
            self.usb_table.setItem(slot, 5, QTableWidgetItem(tr("Not read yet")))
        self.usb_table.selectRow(0)
        _set_a11y(
            self.usb_table,
            tr("CT-X800 USB user rhythms table"),
            tr("Lists the 10 internal User Rhythm slots (196–205). Use Up/Down arrows to choose a slot, Enter to open in the AC7 Editor, and Tab to move to the next control."),
        )
        lbl_slots.setBuddy(self.usb_table)
        layout.addWidget(lbl_slots)
        layout.addWidget(self.usb_table, 1)

        slot_actions = QHBoxLayout()
        self.usb_btn_open_slot = QPushButton(tr("Open Selected Slot in AC7 Editor"))
        _set_a11y(
            self.usb_btn_open_slot,
            tr("Open selected USB slot in AC7 editor"),
            tr("Loads the downloaded rhythm from the selected slot into the AC7 Editor tab."),
        )
        self.usb_btn_open_slot.clicked.connect(self._usb_open_selected_in_editor)

        self.usb_btn_upload_slot = QPushButton(tr("Upload AC7 to Selected Slot..."))
        _set_a11y(
            self.usb_btn_upload_slot,
            tr("Upload AC7 to selected CT-X800 slot"),
            tr("Asks for confirmation, backs up the existing slot with a timestamp, writes the AC7 over USB-MIDI, and verifies readback."),
        )
        self.usb_btn_upload_slot.clicked.connect(self._usb_upload_to_selected_slot)

        slot_actions.addWidget(self.usb_btn_open_slot)
        slot_actions.addWidget(self.usb_btn_upload_slot)
        slot_actions.addStretch(1)
        layout.addLayout(slot_actions)

        lbl_mixer = QLabel(tr("Live 16-part mixer snapshot:"))
        self.usb_mixer_text = configure_accessible_log(QPlainTextEdit())
        self.usb_mixer_text.setMaximumHeight(160)
        _set_a11y(
            self.usb_mixer_text,
            tr("Live 16-part mixer readout"),
            tr("Shows the CT-X800 live tone index, name, volume, and raw pan parameters (p236/p237) for blocks 0 through 15."),
        )
        lbl_mixer.setBuddy(self.usb_mixer_text)
        layout.addWidget(lbl_mixer)
        layout.addWidget(self.usb_mixer_text)
        return page

    def _set_usb_busy(self, busy: bool):
        for btn in (
            self.usb_btn_read_all,
            self.usb_btn_backup_all,
            self.usb_btn_mixer,
            self.usb_btn_upload_slot,
        ):
            btn.setEnabled(not busy)
        self.usb_btn_cancel.setEnabled(busy)

    def _suspend_parent_midi(self) -> Optional[str]:
        parent = self.parent()
        midi_svc = getattr(getattr(parent, "core", None), "midi_service", None)
        if midi_svc is not None and (
            getattr(midi_svc, "input_open", False) or getattr(midi_svc, "output_open", False)
        ):
            try:
                midi_svc.close_midi_ports()
                self._usb_suspended_midi_svc = midi_svc
            except Exception as exc:
                logger.warning("Failed to suspend main MIDI ports before USB operation: %s", exc)
                return str(exc)
        return None

    def _resume_parent_midi(self) -> Optional[str]:
        midi_svc = self._usb_suspended_midi_svc
        self._usb_suspended_midi_svc = None
        if midi_svc is None:
            return None
        try:
            midi_svc.open_midi_ports()
        except Exception as exc:
            logger.warning("Failed to reopen main MIDI ports after USB operation: %s", exc)
            return str(exc)
        return None

    def _start_usb_worker(
        self,
        task_fn: Callable[[UsbWorker], object],
        on_ok: Callable[[object], None],
        error_prefix: str,
        on_slot: Optional[Callable[[int, dict], None]] = None,
    ):
        if self._usb_worker is not None and self._usb_worker.isRunning():
            self._set_status(tr("A USB operation is already running."))
            return
        suspend_err = self._suspend_parent_midi()
        if suspend_err:
            self._set_status(tr("Warning: could not suspend main MIDI ports: {}").format(suspend_err))
        self._set_usb_busy(True)

        worker = UsbWorker(task_fn, self)
        self._usb_worker = worker
        worker.progress.connect(self._set_status)
        if on_slot is not None:
            worker.slot_downloaded.connect(on_slot)

        def _finish_cleanup() -> Optional[str]:
            self._set_usb_busy(False)
            self._usb_worker = None
            return self._resume_parent_midi()

        def _handle_ok(result):
            reopen_err = _finish_cleanup()
            on_ok(result)
            if reopen_err:
                self._set_status(
                    self.status_field.text()
                    + " "
                    + tr("Warning: could not reopen main MIDI ports: {}").format(reopen_err)
                )

        def _handle_fail(err_text: str):
            reopen_err = _finish_cleanup()
            msg = error_prefix.format(err_text)
            if reopen_err:
                msg += " " + tr("Warning: could not reopen main MIDI ports: {}").format(reopen_err)
            self._set_status(msg)

        worker.finished_ok.connect(_handle_ok)
        worker.failed.connect(_handle_fail)
        worker.start()

    def _usb_cancel_worker(self):
        if self._usb_worker is not None and self._usb_worker.isRunning():
            self._usb_worker.cancel()
            self._set_status(tr("Cancelling USB operation after current slot..."))

    def _usb_populate_slot_row(self, slot: int, dl: dict):
        rep = dl.get("report")
        if rep is not None:
            self.usb_table.setItem(slot, 1, QTableWidgetItem(rep.internal_name))
            self.usb_table.setItem(slot, 2, QTableWidgetItem(f"{dl['size_bytes'] / 1024:.1f}"))
            self.usb_table.setItem(slot, 3, QTableWidgetItem(str(rep.element_count)))
            self.usb_table.setItem(slot, 4, QTableWidgetItem(str(rep.tempo_bpm)))
            status = tr("CRC OK ({}/{})").format(dl["crc_ok"], dl["chunks"])
            if rep.warnings:
                status += " | " + rep.warnings[0]
            self.usb_table.setItem(slot, 5, QTableWidgetItem(status))
        else:
            self.usb_table.setItem(slot, 1, QTableWidgetItem("-"))
            self.usb_table.setItem(slot, 2, QTableWidgetItem(f"{dl['size_bytes'] / 1024:.1f}"))
            self.usb_table.setItem(slot, 3, QTableWidgetItem("-"))
            self.usb_table.setItem(slot, 4, QTableWidgetItem("-"))
            self.usb_table.setItem(slot, 5, QTableWidgetItem(dl.get("parse_error", tr("Empty / unreadable"))))

    def _usb_read_all_rhythms(self, after_read: Optional[Callable[[], None]] = None):
        self._set_status(tr("Reading 10 user rhythm slots from CT-X800..."))

        def _task(worker: UsbWorker):
            done = {"count": 0}

            def _progress(slot: int, dl: dict):
                done["count"] += 1
                worker.slot_downloaded.emit(slot, dl)
                worker.progress.emit(
                    tr("Read slot {cur}/{total} (#{num})...").format(
                        cur=done["count"], total=MAX_RHYTHM_SLOTS, num=196 + slot
                    )
                )

            return download_all_user_rhythms(progress_cb=_progress, cancel_event=worker.cancel_event), worker.cancel_event.is_set()

        def _on_slot(slot: int, dl: dict):
            self._usb_slots_data[slot] = dl
            self._usb_populate_slot_row(slot, dl)

        def _on_ok(payload):
            results, was_cancelled = payload
            for dl in results:
                slot = dl["slot"]
                self._usb_slots_data[slot] = dl
                self._usb_populate_slot_row(slot, dl)
            if was_cancelled:
                self._set_status(tr("USB read cancelled after {} slot(s).").format(len(results)))
                return
            self._set_status(tr("Read {} user rhythm slots from CT-X800.").format(len(results)))
            if after_read is not None:
                after_read()

        self._start_usb_worker(_task, _on_ok, tr("USB read error: {}"), on_slot=_on_slot)

    def _write_usb_backup_to_folder(self, dest: str):
        dest_p = Path(dest)
        dest_p.mkdir(parents=True, exist_ok=True)
        manifest = []
        for slot in sorted(self._usb_slots_data):
            dl = self._usb_slots_data[slot]
            raw = dl["raw_data"]
            rep = dl.get("report")
            clean = re.sub(r"[^A-Za-z0-9_-]+", "_", (rep.internal_name if rep else f"slot{slot}").strip()) or f"slot{slot}"
            out_file = dest_p / f"slot{slot}_{clean}.ac7"
            out_file.write_bytes(raw)
            manifest.append({
                "slot": slot,
                "rhythm_number": 196 + slot,
                "file": out_file.name,
                "size_bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "crc_ok": dl["crc_ok"],
                "chunks": dl["chunks"],
            })
        (dest_p / "sha256_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        self._set_status(tr("Backed up {} rhythm slots with SHA-256 manifest.").format(len(manifest)))

    def _usb_backup_all_slots(self):
        dest = QFileDialog.getExistingDirectory(self, tr("Select backup folder for CT-X800 rhythms"))
        if not dest:
            return
        if len(self._usb_slots_data) < MAX_RHYTHM_SLOTS:
            self._usb_read_all_rhythms(after_read=lambda: self._write_usb_backup_to_folder(dest))
            return
        self._write_usb_backup_to_folder(dest)

    def _usb_open_selected_in_editor(self):
        slot = self.usb_table.currentRow()
        dl = self._usb_slots_data.get(slot)
        if not dl or not dl.get("raw_data"):
            self._set_status(tr("Read the CT-X800 rhythms first."))
            return
        try:
            rep = inspect_ac7(dl["raw_data"], target_model=CTX_700_800)
        except Exception as exc:
            self._set_status(tr("Error opening AC7: {}").format(exc))
            return
        self._ac7_report = rep
        self.ac7_file_label.setText(f"CT-X800 Slot {slot + 1} (#{196 + slot})")
        self.ac7_name_edit.setText(rep.internal_name)
        if 20 <= rep.tempo_bpm <= 255:
            self.ac7_tempo_spin.setValue(rep.tempo_bpm)
        self._set_ac7_controls_enabled(True)
        self._refresh_ac7_parts_table()
        self.tabs.setCurrentIndex(1)
        self._set_status(tr("Opened CT-X800 slot {} in AC7 Editor.").format(slot + 1))

    def _usb_upload_to_selected_slot(self):
        slot = self.usb_table.currentRow()
        if not (0 <= slot < MAX_RHYTHM_SLOTS):
            self._set_status(tr("Select a slot (1–10) first."))
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Select AC7 file to upload"), "", tr("Casio Rhythm Files (*.ac7 *.AC7);;All Files (*)")
        )
        if not path:
            return
        backup_dir = default_usb_backup_dir()
        confirm = QMessageBox.question(
            self,
            tr("Confirm CT-X800 USB Upload"),
            tr("Overwrite CT-X800 slot {slot} (#{num}) with '{name}'? A timestamped backup of the current slot will be saved first to {backup}.").format(
                slot=slot + 1, num=196 + slot, name=Path(path).name, backup=str(backup_dir)
            ),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if confirm != QMessageBox.Yes:
            self._set_status(tr("Upload cancelled."))
            return
        ac7_bytes = Path(path).read_bytes()
        self._set_status(tr("Uploading '{name}' to slot {slot} (#{num})...").format(
            name=Path(path).name, slot=slot + 1, num=196 + slot
        ))

        def _task(_worker: UsbWorker):
            return upload_user_rhythm(slot, ac7_bytes, backup_dir=backup_dir, verify_readback=True)

        def _on_ok(res: dict):
            rep = inspect_ac7(ac7_bytes, target_model=CTX_700_800)
            self._usb_slots_data[slot] = {
                "slot": slot,
                "raw_data": ac7_bytes,
                "size_bytes": len(ac7_bytes),
                "crc_ok": res["sent_chunks"],
                "chunks": res["sent_chunks"],
                "report": rep,
            }
            self._usb_populate_slot_row(slot, self._usb_slots_data[slot])
            self._set_status(
                tr("Uploaded '{name}' to slot {slot} (#{num}) and verified readback.").format(
                    name=res["internal_name"], slot=slot + 1, num=196 + slot
                )
            )

        self._start_usb_worker(_task, _on_ok, tr("USB upload error: {}"))

    def _usb_read_live_mixer(self):
        self._set_status(tr("Reading live 16-part mixer from CT-X800..."))

        def _on_ok(rows):
            lines = []
            for r in rows:
                idx_txt = f"{r['tone_index']:03d}" if r["tone_index"] is not None else "---"
                p237 = r.get("pan_raw", r.get("pan"))
                p236 = r.get("p236_raw")
                lines.append(
                    tr("Block {blk:2d}: {idx} {tone} | Volume={vol} | p237 (raw)={p237} | p236 (raw)={p236}").format(
                        blk=r["block"],
                        idx=idx_txt,
                        tone=f"{r['tone_name']:<12s}",
                        vol=r["volume"],
                        p237=p237,
                        p236=p236,
                    )
                )
            self.usb_mixer_text.setPlainText("\n".join(lines))
            self._set_status(tr("Read live 16-part mixer from CT-X800."))

        self._start_usb_worker(lambda _w: read_live_mixer_16parts(), _on_ok, tr("Mixer read error: {}"))
