"""Tab 2: AC7 Editor & Converter mixin for CT-X Studio."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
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
    apply_ac7_fade,
    edit_ac7_metadata,
    edit_ac7_part,
    edit_ac7_track_settings,
    get_ac7_track_settings,
    inspect_ac7,
    load_ac7,
    merge_ac7_element,
    remap_ac7_tones,
    sanitize_fat_filename,
    save_ac7,
    shift_or_mirror_ac7_part,
    split_4var_ac7,
    swap_variation_blocks,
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

        diag_row = QHBoxLayout()
        lbl_diag = QLabel(tr("Diagnostics:"))
        self.ac7_diag_label = QLineEdit()
        self.ac7_diag_label.setReadOnly(True)
        _set_a11y(
            self.ac7_diag_label,
            tr("AC7 diagnostics summary"),
            tr("Reports DSP drop-out risks, EQ filters, drum overrides, Forced Stereo panning, and compatibility warnings."),
        )
        lbl_diag.setBuddy(self.ac7_diag_label)
        self.ac7_btn_diag_details = QPushButton(tr("Details..."))
        _set_a11y(
            self.ac7_btn_diag_details,
            tr("Show AC7 diagnostics details"),
            tr("Opens a dialog listing all warnings and structural details found in the loaded AC7 file."),
        )
        self.ac7_btn_diag_details.clicked.connect(self._show_ac7_diagnostics)
        diag_row.addWidget(lbl_diag)
        diag_row.addWidget(self.ac7_diag_label, 1)
        diag_row.addWidget(self.ac7_btn_diag_details)
        layout.addLayout(diag_row)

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

        adv_actions = QHBoxLayout()
        self.ac7_btn_swap = QPushButton(tr("Swap V3/V4 <-> V1/V2"))
        _set_a11y(
            self.ac7_btn_swap,
            tr("Swap variation blocks"),
            tr("Swaps Variations/Fills 3 and 4 into block 1 so 2-variation keyboards like CT-X700/800 can play them."),
        )
        self.ac7_btn_swap.clicked.connect(self._swap_ac7_blocks)

        self.ac7_btn_fade = QPushButton(tr("Fade Intro/Ending..."))
        _set_a11y(
            self.ac7_btn_fade,
            tr("Create Intro/Ending fade"),
            tr("Applies velocity Fade-In to Intro and/or Fade-Out to Ending, optionally replacing them with repeated variations."),
        )
        self.ac7_btn_fade.clicked.connect(self._open_ac7_fade_dialog)

        self.ac7_btn_track = QPushButton(tr("Track Settings & Octave..."))
        _set_a11y(
            self.ac7_btn_track,
            tr("Track chord limits and octave tools"),
            tr("Edit chord table, Breakpoint, Inversion, Retrigger, F-Root, Low/High note limits, octave shift, or octave mirror for the selected harmonic part."),
        )
        self.ac7_btn_track.clicked.connect(self._open_ac7_track_dialog)

        self.ac7_btn_merge = QPushButton(tr("Merge Variation..."))
        _set_a11y(
            self.ac7_btn_merge,
            tr("Merge variation from another AC7"),
            tr("Copies one element (tracks and mixer row) from another AC7 file with the same time signature."),
        )
        self.ac7_btn_merge.clicked.connect(self._open_ac7_merge_dialog)

        adv_actions.addWidget(self.ac7_btn_swap)
        adv_actions.addWidget(self.ac7_btn_fade)
        adv_actions.addWidget(self.ac7_btn_track)
        adv_actions.addWidget(self.ac7_btn_merge)
        adv_actions.addStretch(1)
        layout.addLayout(adv_actions)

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
            self.ac7_btn_diag_details,
            self.ac7_btn_fade,
            self.ac7_btn_track,
            self.ac7_btn_merge,
        ):
            w.setEnabled(enabled)
        has_12 = bool(enabled and self._ac7_report and self._ac7_report.element_count >= 12)
        self.ac7_btn_swap.setEnabled(has_12)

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
        self._refresh_ac7_diagnostics()
        msg = tr("Loaded AC7 '{name}' ({el} elements, {kb:.1f} KB).").format(
            name=rep.internal_name, el=rep.element_count, kb=rep.size_bytes / 1024
        )
        if rep.warnings:
            msg += " " + rep.warnings[0]
        self._set_status(msg)

    def _refresh_ac7_diagnostics(self):
        rep = self._ac7_report
        if not rep or not hasattr(self, "ac7_diag_label"):
            return
        flags = []
        if rep.has_header_dsp:
            flags.append(tr("Header DSP"))
        if rep.has_eq_filters:
            flags.append(tr("EQ filters"))
        if rep.has_drum_overrides:
            flags.append(tr("Drum overrides"))
        if rep.dsp_dropout_parts:
            flags.append(tr("DSP drop-out: {}").format(", ".join(rep.dsp_dropout_parts)))
        if rep.forced_stereo_panned_parts:
            flags.append(tr("Forced stereo panned: {}").format(", ".join(rep.forced_stereo_panned_parts)))
        if rep.warnings and not rep.dsp_dropout_parts and not rep.forced_stereo_panned_parts:
            flags.append(tr("{} warning(s)").format(len(rep.warnings)))
        self.ac7_diag_label.setText(" | ".join(flags) if flags else tr("OK (no issues detected)"))
        self.ac7_btn_swap.setEnabled(rep.element_count >= 12)

    def _show_ac7_diagnostics(self):
        rep = self._ac7_report
        if not rep:
            return
        lines = [
            tr("Name: {name} | Tempo: {tempo} BPM | Meter: {meter} | Elements: {el} | Size: {kb:.1f} KB").format(
                name=rep.internal_name, tempo=rep.tempo_bpm, meter=rep.time_signature,
                el=rep.element_count, kb=rep.size_bytes / 1024,
            ),
            tr("Header DSP: {h} | EQ filters: {eq} | Drum overrides: {do}").format(
                h=tr("Yes") if rep.has_header_dsp else tr("No"),
                eq=tr("Yes") if rep.has_eq_filters else tr("No"),
                do=tr("Yes") if rep.has_drum_overrides else tr("No"),
            ),
            tr("Parts using DSP tones: {}").format(", ".join(rep.dsp_tone_parts) if rep.dsp_tone_parts else tr("None")),
        ]
        if rep.warnings:
            lines.append("")
            lines.append(tr("Warnings:"))
            for w in rep.warnings:
                lines.append(f"- {w}")
        else:
            lines.append("")
            lines.append(tr("No warnings detected."))
        QMessageBox.information(self, tr("AC7 Diagnostics"), "\n".join(lines))

    def _reload_ac7_obj(self, ac7_obj):
        from services.y2c import ac7 as y2c_ac7
        model = self.ac7_target_model.currentData() or CTX_700_800
        self._ac7_report = inspect_ac7(y2c_ac7.build(ac7_obj), target_model=model)
        self._refresh_ac7_parts_table()
        self._refresh_ac7_diagnostics()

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

    def _swap_ac7_blocks(self):
        if not self._ac7_report or self._ac7_report.ac7_obj is None:
            return
        try:
            swapped = swap_variation_blocks(self._ac7_report.ac7_obj)
        except Exception as exc:
            self._set_status(tr("Error swapping blocks: {}").format(exc))
            return
        self._reload_ac7_obj(swapped)
        self._set_status(tr("Swapped variation blocks (V3/V4 <-> V1/V2)."))

    def _open_ac7_fade_dialog(self):
        if not self._ac7_report or self._ac7_report.ac7_obj is None:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Fade Intro/Ending"))
        form = QFormLayout(dlg)

        target_cb = QComboBox(dlg)
        target_cb.addItem(tr("Ending (Fade-Out)"), "ending")
        target_cb.addItem(tr("Intro (Fade-In)"), "intro")
        target_cb.addItem(tr("Both (Intro + Ending)"), "both")
        _set_a11y(target_cb, tr("Fade target"), tr("Choose whether to apply fade to Intro, Ending, or both."))
        add_labeled_row(form, tr("Target:"), target_cb, target_cb)

        src_cb = QComboBox(dlg)
        src_cb.addItem(tr("Existing Intro/Ending"), "self")
        src_cb.addItem(tr("Copy from Variation 1"), "var1")
        src_cb.addItem(tr("Copy from Variation 2"), "var2")
        _set_a11y(src_cb, tr("Fade source"), tr("Keep existing tracks or replace Intro/Ending with a repeated variation."))
        add_labeled_row(form, tr("Source:"), src_cb, src_cb)

        reps_sp = QSpinBox(dlg)
        reps_sp.setRange(1, 4)
        reps_sp.setValue(2)
        _set_a11y(reps_sp, tr("Variation repeats"), tr("Number of times to repeat Variation 1 or 2 when used as source."))
        add_labeled_row(form, tr("Repeats:"), reps_sp, reps_sp)

        min_sp = QSpinBox(dlg)
        min_sp.setRange(5, 80)
        min_sp.setValue(12)
        min_sp.setSuffix("%")
        _set_a11y(min_sp, tr("Minimum velocity percent"), tr("Lowest velocity percentage at the start of fade-in or end of fade-out."))
        add_labeled_row(form, tr("Min velocity:"), min_sp, min_sp)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dlg)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            faded = apply_ac7_fade(
                self._ac7_report.ac7_obj,
                target=target_cb.currentData(),
                source=src_cb.currentData(),
                repeats=reps_sp.value(),
                min_vel_pct=min_sp.value(),
            )
        except Exception as exc:
            self._set_status(tr("Error applying fade: {}").format(exc))
            return
        suggested = sanitize_fat_filename(f"{(self._ac7_report.internal_name or 'RHYTHM')[:18]}_fade.AC7")
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Save Faded AC7 Copy"), suggested, tr("Casio Rhythm Files (*.AC7 *.ac7)")
        )
        if not path:
            return
        save_ac7(faded, path)
        self._set_status(tr("Saved faded AC7 copy: {}.").format(Path(path).name))

    def _open_ac7_track_dialog(self):
        if not self._ac7_report or self._ac7_report.ac7_obj is None:
            return
        row = self.ac7_parts_table.currentRow()
        if not (0 <= row < len(self._ac7_report.parts)):
            return
        part_idx = self._ac7_report.parts[row].part_index
        if part_idx < 2:
            self._set_status(tr("Select a harmonic part (Bass or Chord 1-5) for chord/limit and octave tools."))
            return
        cur = get_ac7_track_settings(self._ac7_report.ac7_obj, part_idx)
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Track Settings & Octave ({})").format(part_role_label(self._ac7_report.parts[row].role)))
        form = QFormLayout(dlg)

        note_names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
        tbl_sp = QSpinBox(dlg)
        tbl_sp.setRange(0, 14)
        tbl_sp.setValue(cur["chord_table"])
        _set_a11y(tbl_sp, tr("Chord conversion table"), tr("Casio OTHR chord table index (0..14)."))
        add_labeled_row(form, tr("Chord table (0-14):"), tbl_sp, tbl_sp)

        brk_cb = QComboBox(dlg)
        for i, nm in enumerate(note_names):
            brk_cb.addItem(f"{nm} ({i})", i)
        brk_cb.setCurrentIndex(min(11, cur["breakpoint"]))
        _set_a11y(brk_cb, tr("Breakpoint note"), tr("Note where accompaniment drops down an octave."))
        add_labeled_row(form, tr("Breakpoint:"), brk_cb, brk_cb)

        inv_cb = QComboBox(dlg)
        inv_cb.addItem(tr("Off (0)"), 0)
        inv_cb.addItem(tr("On (1)"), 1)
        inv_cb.addItem(tr("On 2 (2)"), 2)
        inv_cb.setCurrentIndex(min(2, cur["inversion"]))
        _set_a11y(inv_cb, tr("Inversion"), tr("Casio chord inversion mode."))
        add_labeled_row(form, tr("Inversion:"), inv_cb, inv_cb)

        ret_sp = QSpinBox(dlg)
        ret_sp.setRange(0, 3)
        ret_sp.setValue(cur["retrigger"])
        _set_a11y(ret_sp, tr("Retrigger"), tr("Casio note retrigger setting (0..3)."))
        add_labeled_row(form, tr("Retrigger (0-3):"), ret_sp, ret_sp)

        froot_chk = QCheckBox(tr("Force root note (F-Root)"), dlg)
        froot_chk.setChecked(cur["f_root"])
        _set_a11y(froot_chk, tr("Force root note"), tr("Forces the track to play the chord root note when changing chords."))
        form.addRow(froot_chk)

        low_sp = QSpinBox(dlg)
        low_sp.setRange(0, 127)
        low_sp.setValue(cur["low_limit"])
        _set_a11y(low_sp, tr("Low note limit"), tr("MIDI note below which notes transpose up by an octave (0..127)."))
        add_labeled_row(form, tr("Low limit (MIDI):"), low_sp, low_sp)

        high_sp = QSpinBox(dlg)
        high_sp.setRange(0, 127)
        high_sp.setValue(cur["high_limit"])
        _set_a11y(high_sp, tr("High note limit"), tr("MIDI note above which notes transpose down (0 removes 0xE6 frame)."))
        add_labeled_row(form, tr("High limit (MIDI, 0=off):"), high_sp, high_sp)

        oct_sp = QSpinBox(dlg)
        oct_sp.setRange(-2, 2)
        oct_sp.setValue(0)
        _set_a11y(oct_sp, tr("Octave shift"), tr("Shift existing notes in this part by -2 to +2 octaves."))
        add_labeled_row(form, tr("Octave shift:"), oct_sp, oct_sp)

        mir_cb = QComboBox(dlg)
        for val, lbl in ((0, tr("Off")), (-2, "-2"), (-1, "-1"), (1, "+1"), (2, "+2")):
            mir_cb.addItem(lbl, val)
        _set_a11y(mir_cb, tr("Mirror octave"), tr("Add duplicate octave-doubled notes (e.g., 12-string guitar effect)."))
        add_labeled_row(form, tr("Mirror octave:"), mir_cb, mir_cb)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dlg)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec() != QDialog.Accepted:
            return
        n_set = edit_ac7_track_settings(
            self._ac7_report.ac7_obj,
            part_idx,
            chord_table=tbl_sp.value(),
            breakpoint_pc=brk_cb.currentData(),
            inversion=inv_cb.currentData(),
            retrigger=ret_sp.value(),
            f_root=froot_chk.isChecked(),
            low_limit=low_sp.value(),
            high_limit=high_sp.value(),
        )
        n_oct = 0
        if oct_sp.value() != 0 or mir_cb.currentData() != 0:
            n_oct = shift_or_mirror_ac7_part(
                self._ac7_report.ac7_obj,
                part_idx,
                octave_shift=oct_sp.value(),
                mirror_octave=mir_cb.currentData(),
            )
        self._reload_ac7_obj(self._ac7_report.ac7_obj)
        self._set_status(tr("Updated {} track(s) (octave transformed: {}).").format(n_set, n_oct))

    def _open_ac7_merge_dialog(self):
        if not self._ac7_report or self._ac7_report.ac7_obj is None:
            return
        src_path, _ = QFileDialog.getOpenFileName(
            self, tr("Select source AC7 to merge from"), "", tr("Casio Rhythm Files (*.ac7 *.AC7);;All Files (*)")
        )
        if not src_path:
            return
        try:
            src_obj, _fn, _raw = load_ac7(src_path)
        except Exception as exc:
            self._set_status(tr("Error opening source AC7: {}").format(exc))
            return
        dst_obj = self._ac7_report.ac7_obj
        if dst_obj.meter != src_obj.meter:
            self._set_status(tr("Cannot merge: different time signatures ({} vs {}).").format(dst_obj.meter, src_obj.meter))
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Merge Variation"))
        form = QFormLayout(dlg)

        src_cb = QComboBox(dlg)
        for el in src_obj.elements:
            src_cb.addItem(f"{el.index + 1}: {el.role} ({el.bars} bars)", el.index)
        _set_a11y(src_cb, tr("Source element"), tr("Choose the element to copy from the source AC7 file."))
        add_labeled_row(form, tr("Source element:"), src_cb, src_cb)

        dst_cb = QComboBox(dlg)
        for el in dst_obj.elements:
            dst_cb.addItem(f"{el.index + 1}: {el.role} ({el.bars} bars)", el.index)
        _set_a11y(dst_cb, tr("Destination element"), tr("Choose which element to overwrite in the current AC7 file."))
        add_labeled_row(form, tr("Destination element:"), dst_cb, dst_cb)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dlg)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            merged = merge_ac7_element(dst_obj, src_obj, src_cb.currentData(), dst_cb.currentData())
        except Exception as exc:
            self._set_status(tr("Error merging variation: {}").format(exc))
            return
        self._reload_ac7_obj(merged)
        self._set_status(tr("Merged element {} into {}.").format(src_cb.currentText(), dst_cb.currentText()))
