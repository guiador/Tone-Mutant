"""Tab 2: AC7 Editor & Converter mixin for CT-X Studio."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from constants.constants import CTX_700_800
from services.ac7_service import (
    adapt_variations_for_2var,
    edit_ac7_metadata,
    edit_ac7_part,
    inspect_ac7,
    remap_ac7_tones,
    sanitize_fat_filename,
    save_ac7,
    split_4var_ac7,
    unlock_fixed_tracks,
)
from services.ctx_tables import (
    MODEL_CHOICES,
    export_mapping_table_csv,
    get_categories_for_model,
    get_model_spec,
    search_instruments,
)
from ui.ctx_studio.common import (
    _set_a11y,
    add_labeled_row,
    category_label,
    configure_accessible_table,
    part_role_label,
    part_status_label,
)
from ui.i18n import tr


class Ac7TabMixin:
    def _build_ac7_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)

        file_row = QHBoxLayout()
        btn_open = QPushButton(tr("Open AC7..."))
        _set_a11y(btn_open, tr("Open AC7 file"), tr("Load a Casio AC7 rhythm file for editing or conversion."))
        btn_open.clicked.connect(self._browse_open_ac7)

        lbl_model = QLabel(tr("Target model:"))
        self.ac7_target_model = QComboBox()
        for m in MODEL_CHOICES:
            self.ac7_target_model.addItem(m, m)
        _set_a11y(
            self.ac7_target_model,
            tr("AC7 target CT-X model"),
            tr("Select the target CT-X keyboard model for tone compatibility and catalogs."),
        )
        self.ac7_target_model.currentIndexChanged.connect(self._on_ac7_target_model_changed)
        lbl_model.setBuddy(self.ac7_target_model)

        self.ac7_file_label = QLineEdit()
        self.ac7_file_label.setReadOnly(True)
        _set_a11y(self.ac7_file_label, tr("Loaded AC7 file"), tr("Path of the currently loaded AC7 rhythm file."))

        file_row.addWidget(btn_open)
        file_row.addWidget(self.ac7_file_label, 1)
        file_row.addWidget(lbl_model)
        file_row.addWidget(self.ac7_target_model)
        layout.addLayout(file_row)

        meta_row = QHBoxLayout()
        lbl_name = QLabel(tr("Internal name:"))
        self.ac7_name_edit = QLineEdit()
        self.ac7_name_edit.setMaxLength(12)
        _set_a11y(
            self.ac7_name_edit,
            tr("Rhythm internal name"),
            tr("Name stored inside the AC7 file (CT-X700/800 displays up to 8 characters)."),
        )
        lbl_name.setBuddy(self.ac7_name_edit)

        lbl_tempo = QLabel(tr("Tempo (BPM):"))
        self.ac7_tempo_spin = QSpinBox()
        self.ac7_tempo_spin.setRange(20, 255)
        self.ac7_tempo_spin.setValue(120)
        _set_a11y(
            self.ac7_tempo_spin,
            tr("Rhythm tempo in BPM"),
            tr("Tempo stored in the AC7 file header TLV 0x02 (20–255). Some converted files carry a fixed template value."),
        )
        lbl_tempo.setBuddy(self.ac7_tempo_spin)

        lbl_var = QLabel(tr("Variations:"))
        self.ac7_var_combo = QComboBox()
        self.ac7_var_combo.addItem(tr("Keep / V1+V2"), "v1_v2")
        self.ac7_var_combo.addItem(tr("Use V3+V4"), "v3_v4")
        self.ac7_var_combo.addItem(tr("Use V1+V4"), "v1_v4")
        self.ac7_var_combo.addItem(tr("Split into 2 files (A+B)"), "split")
        _set_a11y(
            self.ac7_var_combo,
            tr("Variation adaptation mode"),
            tr("Choose how 4-variation rhythms are adapted for 2-variation keyboards like the CT-X800."),
        )
        lbl_var.setBuddy(self.ac7_var_combo)

        meta_row.addWidget(lbl_name)
        meta_row.addWidget(self.ac7_name_edit, 1)
        meta_row.addWidget(lbl_tempo)
        meta_row.addWidget(self.ac7_tempo_spin)
        meta_row.addWidget(lbl_var)
        meta_row.addWidget(self.ac7_var_combo)
        layout.addLayout(meta_row)

        lbl_parts = QLabel(tr("AC7 accompaniment parts:"))
        self.ac7_parts_table = QTableWidget(0, 7)
        self.ac7_parts_table.setHorizontalHeaderLabels([
            tr("Part"), tr("Tone (Bank:Prog)"), tr("Status"),
            tr("Volume"), tr("Pan"), tr("Reverb"), tr("Chorus"),
        ])
        configure_accessible_table(self.ac7_parts_table)
        self.ac7_parts_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        _set_a11y(
            self.ac7_parts_table,
            tr("AC7 parts and mixer table"),
            tr("Shows all 8 accompaniment parts with tone, compatibility, volume, pan, reverb, and chorus. Use Up/Down arrows to select a part and Tab to move to the next control."),
        )
        self.ac7_parts_table.itemSelectionChanged.connect(self._on_ac7_part_selected)
        lbl_parts.setBuddy(self.ac7_parts_table)
        layout.addWidget(lbl_parts)
        layout.addWidget(self.ac7_parts_table, 1)

        editor_form = QFormLayout()
        filter_row = QHBoxLayout()
        lbl_cat = QLabel(tr("Category:"))
        self.ac7_category_combo = QComboBox()
        _set_a11y(
            self.ac7_category_combo,
            tr("Tone category filter"),
            tr("Filter replacement tones by instrument category."),
        )
        self.ac7_category_combo.currentIndexChanged.connect(self._populate_ac7_tone_combo)
        lbl_cat.setBuddy(self.ac7_category_combo)

        lbl_search = QLabel(tr("Search:"))
        self.ac7_tone_search = QLineEdit()
        self.ac7_tone_search.setPlaceholderText(tr("Filter by name, number, or bank..."))
        _set_a11y(
            self.ac7_tone_search,
            tr("Tone search filter"),
            tr("Type text to narrow down tones by full name, number, or bank/program."),
        )
        self.ac7_tone_search.textChanged.connect(self._populate_ac7_tone_combo)
        lbl_search.setBuddy(self.ac7_tone_search)

        filter_row.addWidget(lbl_cat)
        filter_row.addWidget(self.ac7_category_combo)
        filter_row.addWidget(lbl_search)
        filter_row.addWidget(self.ac7_tone_search, 1)
        add_labeled_row(editor_form, tr("Filter tones:"), filter_row, self.ac7_category_combo)

        part_controls = QHBoxLayout()
        self.ac7_tone_combo = QComboBox()
        _set_a11y(
            self.ac7_tone_combo,
            tr("Replacement tone"),
            tr("Choose a tone from the selected target CT-X model catalog for the selected part."),
        )
        self._populate_ac7_categories()
        self._populate_ac7_tone_combo()

        lbl_vol = QLabel(tr("Vol:"))
        self.ac7_vol_spin = QSpinBox()
        self.ac7_vol_spin.setRange(0, 127)
        _set_a11y(self.ac7_vol_spin, tr("Part volume"), tr("Mixer volume (0–127) for the selected AC7 part."))
        lbl_vol.setBuddy(self.ac7_vol_spin)

        lbl_pan = QLabel(tr("Pan:"))
        self.ac7_pan_spin = QSpinBox()
        self.ac7_pan_spin.setRange(0, 127)
        _set_a11y(self.ac7_pan_spin, tr("Part pan"), tr("Mixer pan (0–127; 64 is center) for the selected AC7 part."))
        lbl_pan.setBuddy(self.ac7_pan_spin)

        lbl_rev = QLabel(tr("Rev:"))
        self.ac7_rev_spin = QSpinBox()
        self.ac7_rev_spin.setRange(0, 127)
        _set_a11y(self.ac7_rev_spin, tr("Part reverb"), tr("Reverb send (0–127) for the selected AC7 part."))
        lbl_rev.setBuddy(self.ac7_rev_spin)

        lbl_cho = QLabel(tr("Cho:"))
        self.ac7_cho_spin = QSpinBox()
        self.ac7_cho_spin.setRange(0, 127)
        _set_a11y(self.ac7_cho_spin, tr("Part chorus"), tr("Chorus send (0–127) for the selected AC7 part."))
        lbl_cho.setBuddy(self.ac7_cho_spin)

        self.ac7_btn_apply_part = QPushButton(tr("Apply Part"))
        _set_a11y(
            self.ac7_btn_apply_part,
            tr("Apply part changes"),
            tr("Applies tone and mixer settings to the selected part across elements."),
        )
        self.ac7_btn_apply_part.clicked.connect(self._apply_ac7_part)

        part_controls.addWidget(self.ac7_tone_combo, 1)
        part_controls.addWidget(lbl_vol)
        part_controls.addWidget(self.ac7_vol_spin)
        part_controls.addWidget(lbl_pan)
        part_controls.addWidget(self.ac7_pan_spin)
        part_controls.addWidget(lbl_rev)
        part_controls.addWidget(self.ac7_rev_spin)
        part_controls.addWidget(lbl_cho)
        part_controls.addWidget(self.ac7_cho_spin)
        part_controls.addWidget(self.ac7_btn_apply_part)
        add_labeled_row(editor_form, tr("Selected part:"), part_controls, self.ac7_tone_combo)
        layout.addLayout(editor_form)

        actions = QHBoxLayout()
        self.ac7_btn_remap = QPushButton(tr("Auto-Remap Incompatible Tones"))
        _set_a11y(
            self.ac7_btn_remap,
            tr("Auto-remap incompatible tones"),
            tr("Replaces any tones missing on the target CT-X model with the closest compatible match."),
        )
        self.ac7_btn_remap.clicked.connect(self._remap_current_ac7)

        self.ac7_btn_unlock = QPushButton(tr("Unlock Fixed Tracks"))
        _set_a11y(
            self.ac7_btn_unlock,
            tr("Unlock fixed AC7 tracks"),
            tr("Removes factory track-lock events (0xE4) from decoded 3-byte tracks so they can be edited."),
        )
        self.ac7_btn_unlock.clicked.connect(self._unlock_current_ac7)

        btn_csv = QPushButton(tr("Export Tone Table (CSV)"))
        _set_a11y(
            btn_csv,
            tr("Export tone mapping table as CSV"),
            tr("Exports the full cross-model tone mapping table as a spreadsheet-ready CSV file."),
        )
        btn_csv.clicked.connect(self._export_tone_csv)

        self.ac7_btn_save = QPushButton(tr("Save AC7 As..."))
        _set_a11y(
            self.ac7_btn_save,
            tr("Save AC7 file"),
            tr("Writes the edited/converted AC7 file (or A+B split files) to disk."),
        )
        self.ac7_btn_save.clicked.connect(self._save_current_ac7)

        actions.addWidget(self.ac7_btn_remap)
        actions.addWidget(self.ac7_btn_unlock)
        actions.addWidget(btn_csv)
        actions.addWidget(self.ac7_btn_save)
        actions.addStretch(1)
        layout.addLayout(actions)

        self._set_ac7_controls_enabled(False)
        return page

    def _set_ac7_controls_enabled(self, enabled: bool):
        for w in (
            self.ac7_name_edit,
            self.ac7_tempo_spin,
            self.ac7_var_combo,
            self.ac7_tone_combo,
            self.ac7_vol_spin,
            self.ac7_pan_spin,
            self.ac7_rev_spin,
            self.ac7_cho_spin,
            self.ac7_btn_apply_part,
            self.ac7_btn_remap,
            self.ac7_btn_unlock,
            self.ac7_btn_save,
        ):
            w.setEnabled(enabled)

    def _on_ac7_target_model_changed(self):
        self._populate_ac7_categories()
        self._populate_ac7_tone_combo()

    def _populate_ac7_categories(self):
        if not hasattr(self, "ac7_category_combo"):
            return
        model = self.ac7_target_model.currentData() or CTX_700_800
        self.ac7_category_combo.blockSignals(True)
        self.ac7_category_combo.clear()
        for cat in get_categories_for_model(model):
            self.ac7_category_combo.addItem(category_label(cat), cat)
        self.ac7_category_combo.blockSignals(False)

    def _populate_ac7_tone_combo(self):
        model = self.ac7_target_model.currentData() or CTX_700_800
        cat = self.ac7_category_combo.currentData() if hasattr(self, "ac7_category_combo") else "ALL"
        query = self.ac7_tone_search.text() if hasattr(self, "ac7_tone_search") else ""
        self.ac7_tone_combo.blockSignals(True)
        prev_data = self.ac7_tone_combo.currentData()
        self.ac7_tone_combo.clear()
        for item in search_instruments(model, query=query, category=cat or "ALL"):
            dsp_tag = " [DSP]" if item["dsp"] else ""
            label = f"{item['id']:03d} - {item['full_name']} (B{item['bank']}:P{item['program']}){dsp_tag}"
            self.ac7_tone_combo.addItem(label, (item["bank"], item["program"]))
        if prev_data is not None:
            idx = self.ac7_tone_combo.findData(prev_data)
            if idx >= 0:
                self.ac7_tone_combo.setCurrentIndex(idx)
        self.ac7_tone_combo.blockSignals(False)

    def _browse_open_ac7(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Open AC7 file"), "", tr("Casio Rhythm Files (*.ac7 *.AC7);;All Files (*)")
        )
        if path:
            self.load_ac7_file(path)

    def load_ac7_file(self, path: str):
        model = self.ac7_target_model.currentData() or CTX_700_800
        try:
            rep = inspect_ac7(path, target_model=model)
        except Exception as exc:
            self._set_status(tr("Error opening AC7: {}").format(exc))
            return
        self._ac7_report = rep
        self.ac7_file_label.setText(str(path))
        self.ac7_name_edit.setText(rep.internal_name)
        if 20 <= rep.tempo_bpm <= 255:
            self.ac7_tempo_spin.setValue(rep.tempo_bpm)
        self._set_ac7_controls_enabled(True)
        self._refresh_ac7_parts_table()
        msg = tr("Loaded AC7 '{name}' ({el} elements, {kb:.1f} KB).").format(
            name=rep.internal_name, el=rep.element_count, kb=rep.size_bytes / 1024
        )
        if rep.warnings:
            msg += " " + rep.warnings[0]
        self._set_status(msg)

    def _refresh_ac7_parts_table(self):
        if not self._ac7_report:
            return
        parts = self._ac7_report.parts
        self.ac7_parts_table.setRowCount(len(parts))
        for row, p in enumerate(parts):
            vals = [
                f"{p.part_index + 1} ({part_role_label(p.role)})",
                f"{p.tone_name} (B{p.bank}:P{p.program})",
                part_status_label(p.status),
                str(p.volume),
                str(p.pan),
                str(p.reverb),
                str(p.chorus),
            ]
            for col, text in enumerate(vals):
                self.ac7_parts_table.setItem(row, col, QTableWidgetItem(text))
        if parts:
            self.ac7_parts_table.selectRow(min(self._current_part_index, len(parts) - 1))

    def _on_ac7_part_selected(self):
        if not self._ac7_report:
            return
        row = self.ac7_parts_table.currentRow()
        if not (0 <= row < len(self._ac7_report.parts)):
            return
        p = self._ac7_report.parts[row]
        self._current_part_index = row
        self.ac7_vol_spin.setValue(p.volume)
        self.ac7_pan_spin.setValue(p.pan)
        self.ac7_rev_spin.setValue(p.reverb)
        self.ac7_cho_spin.setValue(p.chorus)
        idx = self.ac7_tone_combo.findData((p.bank, p.program))
        if idx >= 0:
            self.ac7_tone_combo.setCurrentIndex(idx)

    def _apply_ac7_part(self):
        if not self._ac7_report or self._ac7_report.ac7_obj is None:
            self._set_status(tr("Open an AC7 file first."))
            return
        row = self.ac7_parts_table.currentRow()
        if not (0 <= row < len(self._ac7_report.parts)):
            return
        part_idx = self._ac7_report.parts[row].part_index
        tone_data = self.ac7_tone_combo.currentData()
        bank, prog = tone_data if tone_data else (None, None)
        edit_ac7_part(
            self._ac7_report.ac7_obj,
            part_index=part_idx,
            bank=bank,
            program=prog,
            volume=self.ac7_vol_spin.value(),
            pan=self.ac7_pan_spin.value(),
            reverb=self.ac7_rev_spin.value(),
            chorus=self.ac7_cho_spin.value(),
        )
        from services.y2c import ac7 as y2c_ac7
        model = self.ac7_target_model.currentData() or CTX_700_800
        self._ac7_report = inspect_ac7(y2c_ac7.build(self._ac7_report.ac7_obj), target_model=model)
        self._refresh_ac7_parts_table()
        self._set_status(tr("Updated part {} settings.").format(part_idx + 1))

    def _remap_current_ac7(self):
        if not self._ac7_report or self._ac7_report.ac7_obj is None:
            self._set_status(tr("Open an AC7 file first."))
            return
        model = self.ac7_target_model.currentData() or CTX_700_800
        changes = remap_ac7_tones(self._ac7_report.ac7_obj, target_model=model)
        from services.y2c import ac7 as y2c_ac7
        self._ac7_report = inspect_ac7(y2c_ac7.build(self._ac7_report.ac7_obj), target_model=model)
        self._refresh_ac7_parts_table()
        self._set_status(tr("Remapped {} MIXR tone entries for {}.").format(len(changes), model))

    def _unlock_current_ac7(self):
        if not self._ac7_report or self._ac7_report.ac7_obj is None:
            self._set_status(tr("Open an AC7 file first."))
            return
        count = unlock_fixed_tracks(self._ac7_report.ac7_obj)
        if count:
            from services.y2c import ac7 as y2c_ac7
            model = self.ac7_target_model.currentData() or CTX_700_800
            self._ac7_report = inspect_ac7(y2c_ac7.build(self._ac7_report.ac7_obj), target_model=model)
            self._refresh_ac7_parts_table()
        self._set_status(tr("Unlocked {} track(s).").format(count))

    def _export_tone_csv(self):
        target = self.ac7_target_model.currentData() or CTX_700_800
        src = MODEL_CHOICES[1] if target == MODEL_CHOICES[0] else MODEL_CHOICES[0]
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Export Tone Mapping Table (CSV)"), "ctx_tone_map.csv", tr("CSV Files (*.csv)")
        )
        if not path:
            return
        count = export_mapping_table_csv(src, target, path)
        self._set_status(tr("Exported {} tone mapping rows to CSV.").format(count))

    def _save_current_ac7(self):
        if not self._ac7_report or self._ac7_report.ac7_obj is None:
            self._set_status(tr("Open an AC7 file first."))
            return
        model = self.ac7_target_model.currentData() or CTX_700_800
        spec = get_model_spec(model)
        edit_ac7_metadata(
            self._ac7_report.ac7_obj,
            name=self.ac7_name_edit.text(),
            tempo=self.ac7_tempo_spin.value(),
            max_name_len=spec["display_name_len"],
        )
        suggested = sanitize_fat_filename(self.ac7_name_edit.text() or "RHYTHM")
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Save AC7 file"), suggested, tr("Casio Rhythm Files (*.AC7 *.ac7)")
        )
        if not path:
            return
        var_mode = self.ac7_var_combo.currentData() or "v1_v2"
        if var_mode == "split" and len(self._ac7_report.ac7_obj.elements) >= 12:
            p = Path(path)
            part_a, part_b = split_4var_ac7(self._ac7_report.ac7_obj, target_model=model)
            path_a = p.with_name(sanitize_fat_filename(f"{p.stem[:20]}_A.AC7"))
            path_b = p.with_name(sanitize_fat_filename(f"{p.stem[:20]}_B.AC7"))
            save_ac7(part_a, path_a)
            save_ac7(part_b, path_b)
            self._set_status(tr("Saved split files: {} and {}.").format(path_a.name, path_b.name))
        else:
            obj = adapt_variations_for_2var(self._ac7_report.ac7_obj, pair=var_mode)
            save_ac7(obj, path)
            self._set_status(tr("Saved AC7 file: {}.").format(Path(path).name))
