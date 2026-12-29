"""Tab 4: RBK Registration Mixer mixin for CT-X Studio."""
from __future__ import annotations

from pathlib import Path
from typing import Dict

from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from services.ctx_tables import get_instruments_for_model
from services.rbk_service import (
    RBK_UTILITY_PRESETS,
    apply_utility_preset,
    audit_rbk_forced_stereo,
    load_rbk,
    refresh_slot_mono_compatibility,
    save_rbk,
)
from ui.ctx_studio.common import _set_a11y, add_labeled_row
from ui.i18n import tr


class RbkTabMixin:
    def _build_rbk_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)

        top = QHBoxLayout()
        btn_open = QPushButton(tr("Open RBK..."))
        _set_a11y(btn_open, tr("Open RBK registration bank"), tr("Load a Casio .RBK registration bank file."))
        btn_open.clicked.connect(self._browse_open_rbk)

        self.rbk_info_label = QLineEdit()
        self.rbk_info_label.setReadOnly(True)
        _set_a11y(
            self.rbk_info_label,
            tr("Loaded RBK bank info"),
            tr("Shows loaded RBK file path and detected keyboard model."),
        )

        lbl_slot = QLabel(tr("Slot:"))
        self.rbk_slot_combo = QComboBox()
        _set_a11y(
            self.rbk_slot_combo,
            tr("Registration slot"),
            tr("Choose which registration slot inside the bank to edit."),
        )
        self.rbk_slot_combo.currentIndexChanged.connect(self._load_rbk_slot_to_ui)
        lbl_slot.setBuddy(self.rbk_slot_combo)

        top.addWidget(btn_open)
        top.addWidget(self.rbk_info_label, 1)
        top.addWidget(lbl_slot)
        top.addWidget(self.rbk_slot_combo)
        layout.addLayout(top)

        self.rbk_controls: Dict[str, dict] = {}
        form = QFormLayout()
        for part_key, title in (("U1", tr("Upper 1 (Main)")), ("U2", tr("Upper 2 (Layer)")), ("L", tr("Lower (Split)"))):
            row_layout = QHBoxLayout()
            tone_cb = QComboBox()
            _set_a11y(tone_cb, tr("{} tone").format(title), tr("Select the tone assigned to this registration layer."))

            lbl_v = QLabel(tr("Volume:"))
            vol_sp = QSpinBox()
            vol_sp.setRange(0, 127)
            _set_a11y(vol_sp, tr("{} volume").format(title), tr("Layer volume balance (0–127) stored in the RBK file."))
            lbl_v.setBuddy(vol_sp)

            lbl_p = QLabel(tr("Pan:"))
            pan_sp = QSpinBox()
            pan_sp.setRange(0, 127)
            _set_a11y(pan_sp, tr("{} pan").format(title), tr("Stereo pan (0–127; 64 is center) stored in the RBK file."))
            lbl_p.setBuddy(pan_sp)

            lbl_mono = QLabel(tr("Mono:"))
            mono_edit = QLineEdit("-")
            mono_edit.setReadOnly(True)
            mono_edit.setMaximumWidth(120)
            _set_a11y(
                mono_edit,
                tr("{} mono compatibility").format(title),
                tr("Indicates whether this tone is mono-compatible when panned."),
            )
            lbl_mono.setBuddy(mono_edit)

            vol_sp.valueChanged.connect(lambda v, k=part_key: self._update_rbk_slot_value(k, "volume", v))
            pan_sp.valueChanged.connect(lambda v, k=part_key: self._update_rbk_slot_value(k, "pan", v))
            tone_cb.currentIndexChanged.connect(lambda _i, k=part_key: self._update_rbk_slot_tone(k))

            row_layout.addWidget(tone_cb, 1)
            row_layout.addWidget(lbl_v)
            row_layout.addWidget(vol_sp)
            row_layout.addWidget(lbl_p)
            row_layout.addWidget(pan_sp)
            row_layout.addWidget(lbl_mono)
            row_layout.addWidget(mono_edit)
            add_labeled_row(form, title + ":", row_layout, tone_cb)

            self.rbk_controls[part_key] = {
                "tone": tone_cb,
                "volume": vol_sp,
                "pan": pan_sp,
                "mono": mono_edit,
            }
        layout.addLayout(form)

        preset_row = QHBoxLayout()
        lbl_preset = QLabel(tr("Utility preset:"))
        self.rbk_preset_combo = QComboBox()
        for key, info in RBK_UTILITY_PRESETS.items():
            self.rbk_preset_combo.addItem(tr(info["label"]), key)
        _set_a11y(
            self.rbk_preset_combo,
            tr("RBK utility bank preset"),
            tr("Choose one of the 5 CT-X700/800 MIDI Control or Panning Utility Bank layouts."),
        )
        lbl_preset.setBuddy(self.rbk_preset_combo)

        self.rbk_btn_apply_preset = QPushButton(tr("Apply Utility Preset"))
        _set_a11y(
            self.rbk_btn_apply_preset,
            tr("Apply utility preset"),
            tr("Applies the selected MIDI Control or Panning preset to the first 4 registration slots."),
        )
        self.rbk_btn_apply_preset.clicked.connect(self._apply_rbk_preset)

        preset_row.addWidget(lbl_preset)
        preset_row.addWidget(self.rbk_preset_combo, 1)
        preset_row.addWidget(self.rbk_btn_apply_preset)
        layout.addLayout(preset_row)

        warn_row = QHBoxLayout()
        lbl_warn = QLabel(tr("Forced stereo warnings:"))
        self.rbk_warning_edit = QLineEdit()
        self.rbk_warning_edit.setReadOnly(True)
        _set_a11y(
            self.rbk_warning_edit,
            tr("Forced stereo panning warnings"),
            tr("Warns when an active non-centered registration layer uses an AiX forced-stereo tone that ignores hard panning."),
        )
        lbl_warn.setBuddy(self.rbk_warning_edit)
        warn_row.addWidget(lbl_warn)
        warn_row.addWidget(self.rbk_warning_edit, 1)
        layout.addLayout(warn_row)

        actions = QHBoxLayout()
        self.rbk_btn_save = QPushButton(tr("Save RBK As..."))
        _set_a11y(
            self.rbk_btn_save,
            tr("Save RBK registration bank"),
            tr("Recalculates CRC-32 and writes the updated RBK file safely."),
        )
        self.rbk_btn_save.clicked.connect(self._save_rbk_file)
        actions.addWidget(self.rbk_btn_save)
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addStretch(1)

        self._set_rbk_controls_enabled(False)
        return page

    def _set_rbk_controls_enabled(self, enabled: bool):
        self.rbk_slot_combo.setEnabled(enabled)
        self.rbk_btn_save.setEnabled(enabled)
        self.rbk_preset_combo.setEnabled(enabled)
        self.rbk_btn_apply_preset.setEnabled(enabled)
        for ctrl in self.rbk_controls.values():
            ctrl["tone"].setEnabled(enabled)
            ctrl["volume"].setEnabled(enabled)
            ctrl["pan"].setEnabled(enabled)
            ctrl["mono"].setEnabled(enabled)

    def _browse_open_rbk(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Open RBK file"), "", tr("Casio Registration Banks (*.rbk *.RBK);;All Files (*)")
        )
        if path:
            self.load_rbk_file(path)

    def load_rbk_file(self, path: str):
        try:
            model = load_rbk(path)
        except Exception as exc:
            self._set_status(tr("Error opening RBK: {}").format(exc))
            return
        self._rbk_model = model
        self.rbk_info_label.setText(f"{path} ({model.keyboard}, {model.bank_size} slots)")

        instruments = get_instruments_for_model(model.tone_model)
        for ctrl in self.rbk_controls.values():
            cb: QComboBox = ctrl["tone"]
            cb.blockSignals(True)
            cb.clear()
            for inst in instruments:
                cb.addItem(f"{inst.id:03d} - {inst.name} (B{inst.bank}:P{inst.program})", (inst.bank, inst.program))
            cb.blockSignals(False)

        self.rbk_slot_combo.blockSignals(True)
        self.rbk_slot_combo.clear()
        for slot in model.slots:
            self.rbk_slot_combo.addItem(tr("Slot {}").format(slot.index + 1), slot.index)
        self.rbk_slot_combo.blockSignals(False)
        self._set_rbk_controls_enabled(True)
        if model.slots:
            self._load_rbk_slot_to_ui(0)
        self._refresh_rbk_warnings()
        self._set_status(tr("Loaded RBK bank for {} ({} slots).").format(model.keyboard, len(model.slots)))

    def _refresh_rbk_warnings(self):
        if not self._rbk_model or not hasattr(self, "rbk_warning_edit"):
            return
        warns = audit_rbk_forced_stereo(self._rbk_model)
        self.rbk_warning_edit.setText(" | ".join(warns) if warns else tr("None (OK)"))

    def _load_rbk_slot_to_ui(self, _index: int):
        if not self._rbk_model:
            return
        slot_idx = self.rbk_slot_combo.currentData()
        if slot_idx is None or not (0 <= slot_idx < len(self._rbk_model.slots)):
            return
        slot = self._rbk_model.slots[slot_idx]
        for key, ctrl in self.rbk_controls.items():
            ctrl["volume"].blockSignals(True)
            ctrl["pan"].blockSignals(True)
            ctrl["tone"].blockSignals(True)
            ctrl["volume"].setValue(slot.volumes[key])
            ctrl["pan"].setValue(slot.pans[key])
            idx = ctrl["tone"].findData(slot.patches[key])
            if idx >= 0:
                ctrl["tone"].setCurrentIndex(idx)
            mono_ok = slot.mono_compatible.get(key.lower(), True)
            ctrl["mono"].setText(tr("OK") if mono_ok else tr("Forced stereo"))
            ctrl["volume"].blockSignals(False)
            ctrl["pan"].blockSignals(False)
            ctrl["tone"].blockSignals(False)

    def _update_rbk_slot_value(self, part_key: str, field: str, value: int):
        if not self._rbk_model:
            return
        slot_idx = self.rbk_slot_combo.currentData()
        if slot_idx is None or not (0 <= slot_idx < len(self._rbk_model.slots)):
            return
        slot = self._rbk_model.slots[slot_idx]
        if field == "volume":
            slot.volumes[part_key] = int(value)
        elif field == "pan":
            slot.pans[part_key] = int(value)
        self._refresh_rbk_warnings()

    def _update_rbk_slot_tone(self, part_key: str):
        if not self._rbk_model:
            return
        slot_idx = self.rbk_slot_combo.currentData()
        if slot_idx is None or not (0 <= slot_idx < len(self._rbk_model.slots)):
            return
        data = self.rbk_controls[part_key]["tone"].currentData()
        if data:
            self._rbk_model.slots[slot_idx].patches[part_key] = (int(data[0]), int(data[1]))
            mono = refresh_slot_mono_compatibility(self._rbk_model, slot_idx)
            mono_ok = mono.get(part_key.lower(), True)
            self.rbk_controls[part_key]["mono"].setText(tr("OK") if mono_ok else tr("Forced stereo"))
            self._refresh_rbk_warnings()

    def _apply_rbk_preset(self):
        if not self._rbk_model:
            return
        preset_key = self.rbk_preset_combo.currentData()
        if not preset_key:
            return
        try:
            warns = apply_utility_preset(self._rbk_model, preset_key)
        except Exception as exc:
            self._set_status(tr("Error applying utility preset: {}").format(exc))
            return
        self._load_rbk_slot_to_ui(self.rbk_slot_combo.currentIndex())
        self._refresh_rbk_warnings()
        msg = tr("Applied utility preset '{}'.").format(self.rbk_preset_combo.currentText())
        if warns:
            msg += " " + tr("{} forced-stereo warning(s).").format(len(warns))
        self._set_status(msg)

    def _save_rbk_file(self):
        if not self._rbk_model:
            self._set_status(tr("Open an RBK file first."))
            return
        suggested = Path(self._rbk_model.path).name
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Save RBK file"), suggested, tr("Casio Registration Banks (*.RBK *.rbk)")
        )
        if not path:
            return
        try:
            saved = save_rbk(self._rbk_model, path)
        except Exception as exc:
            self._set_status(tr("Error saving RBK: {}").format(exc))
            return
        self._set_status(tr("Saved RBK file: {}.").format(saved.name))
