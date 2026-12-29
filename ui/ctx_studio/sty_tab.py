"""Tab 3: Yamaha STY / MIDI / JSON to AC7 Converter mixin for CT-X Studio."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from constants.constants import CTX_700_800
from services.ac7_service import abbreviate_rhythm_name, sanitize_fat_filename
from services.ctx_tables import MODEL_CHOICES, get_model_spec
from services.midi_to_ac7_service import (
    compile_json_project_to_ac7,
    compile_midi_files_to_ac7,
)
from services.sty_converter_service import (
    CHORD_FIX_CHOICES,
    DRUM_QUANTIZE_CHOICES,
    EFFECT_PROFILE_CHOICES,
    VARIATION_MODES,
    available_drum_maps,
    convert_yamaha_folder,
    convert_yamaha_style,
    inspect_yamaha_style,
)
from ui.ctx_studio.common import (
    _set_a11y,
    add_labeled_row,
    chord_fix_label,
    configure_accessible_log,
    drum_map_label,
    drum_quantize_label,
    effect_profile_label,
    variation_mode_label,
)
from ui.i18n import tr


class StyBatchWorker(QThread):
    """Background worker for batch Yamaha .STY folder conversion."""

    progress = Signal(str)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, kwargs: dict, parent=None):
        super().__init__(parent)
        self._kwargs = dict(kwargs)
        self.cancel_event = threading.Event()

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            def _progress(idx: int, total: int, name: str):
                self.progress.emit(tr("Converting {cur}/{total}: {name}...").format(cur=idx, total=total, name=name))

            res = convert_yamaha_folder(
                progress_cb=_progress,
                cancel_event=self.cancel_event,
                **self._kwargs,
            )
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        self.finished_ok.emit(res)


class StyTabMixin:
    def _build_sty_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        self._sty_batch_worker: Optional[StyBatchWorker] = None
        form = QFormLayout()

        sty_row = QHBoxLayout()
        self.sty_path_edit = QLineEdit()
        _set_a11y(
            self.sty_path_edit,
            tr("Yamaha style file path"),
            tr("Path to a Yamaha .sty, .prs, .bcs, or .pcs style file."),
        )
        btn_sty = QPushButton(tr("Browse STY..."))
        _set_a11y(btn_sty, tr("Browse Yamaha style file"), tr("Select a Yamaha style file to inspect or convert."))
        btn_sty.clicked.connect(self._browse_sty_file)
        btn_inspect = QPushButton(tr("Inspect"))
        _set_a11y(btn_inspect, tr("Inspect Yamaha style"), tr("Shows sections, tempo, meter, and chord tables."))
        btn_inspect.clicked.connect(self._inspect_sty_file)
        sty_row.addWidget(self.sty_path_edit, 1)
        sty_row.addWidget(btn_sty)
        sty_row.addWidget(btn_inspect)
        add_labeled_row(form, tr("Yamaha style:"), sty_row, self.sty_path_edit)

        tpl_row = QHBoxLayout()
        self.sty_template_edit = QLineEdit()
        self.sty_template_edit.setPlaceholderText(
            tr("Optional for CT-X700/800 (leave blank to build 8-part AC7 from scratch)")
        )
        _set_a11y(
            self.sty_template_edit,
            tr("Template AC7 file path"),
            tr("Optional CT-X AC7 container template; leave blank on CT-X700/800 to build an 8-part AC7 from scratch."),
        )
        btn_tpl = QPushButton(tr("Browse Template..."))
        _set_a11y(btn_tpl, tr("Browse template AC7"), tr("Select an existing AC7 rhythm file as container template."))
        btn_tpl.clicked.connect(self._browse_template_ac7)
        tpl_row.addWidget(self.sty_template_edit, 1)
        tpl_row.addWidget(btn_tpl)
        add_labeled_row(form, tr("Template AC7:"), tpl_row, self.sty_template_edit)

        self.sty_model_combo = QComboBox()
        for m in MODEL_CHOICES:
            self.sty_model_combo.addItem(m, m)
        _set_a11y(
            self.sty_model_combo,
            tr("Target CT-X model for conversion"),
            tr("Controls tone catalog, 2 vs 4 variations, and name length."),
        )
        add_labeled_row(form, tr("Target model:"), self.sty_model_combo, self.sty_model_combo)

        self.sty_name_edit = QLineEdit()
        self.sty_name_edit.setMaxLength(12)
        _set_a11y(self.sty_name_edit, tr("Output rhythm name"), tr("Internal rhythm name displayed on the keyboard."))
        add_labeled_row(form, tr("Rhythm name:"), self.sty_name_edit, self.sty_name_edit)

        self.sty_var_combo = QComboBox()
        for mode in VARIATION_MODES:
            self.sty_var_combo.addItem(variation_mode_label(mode), mode)
        _set_a11y(
            self.sty_var_combo,
            tr("Variation mode"),
            tr("Select V1+V2, V3+V4, V1+V4, split into A+B, or keep all 4 variations."),
        )
        add_labeled_row(form, tr("Variation mode:"), self.sty_var_combo, self.sty_var_combo)

        self.sty_chord_combo = QComboBox()
        for cf in CHORD_FIX_CHOICES:
            self.sty_chord_combo.addItem(chord_fix_label(cf), cf)
        default_cf_idx = self.sty_chord_combo.findData("casm-7th")
        if default_cf_idx >= 0:
            self.sty_chord_combo.setCurrentIndex(default_cf_idx)
        _set_a11y(
            self.sty_chord_combo,
            tr("Source chord fix"),
            tr("Uses CASM chord tables (recommended) or adjusts Yamaha CMaj7 chord notes to Casio C major."),
        )
        add_labeled_row(form, tr("Chord fix:"), self.sty_chord_combo, self.sty_chord_combo)

        self.sty_drum_combo = QComboBox()
        for dm in available_drum_maps():
            self.sty_drum_combo.addItem(drum_map_label(dm), dm)
        default_dm_idx = self.sty_drum_combo.findData("auto-kit")
        if default_dm_idx >= 0:
            self.sty_drum_combo.setCurrentIndex(default_dm_idx)
        _set_a11y(
            self.sty_drum_combo,
            tr("Drum map"),
            tr("Select auto-kit (recommended) or a specific drum note mapping table for percussion and drums."),
        )
        add_labeled_row(form, tr("Drum map:"), self.sty_drum_combo, self.sty_drum_combo)

        self.sty_effect_combo = QComboBox()
        for ep in EFFECT_PROFILE_CHOICES:
            self.sty_effect_combo.addItem(effect_profile_label(ep), ep)
        default_ep_idx = self.sty_effect_combo.findData("auto")
        if default_ep_idx >= 0:
            self.sty_effect_combo.setCurrentIndex(default_ep_idx)
        _set_a11y(
            self.sty_effect_combo,
            tr("Casio effect profile"),
            tr("Applies hardware-verified CT-X header Master Reverb/Chorus/Delay settings and genre MIXR sends."),
        )
        add_labeled_row(form, tr("Effect profile:"), self.sty_effect_combo, self.sty_effect_combo)

        self.sty_drum_quant_combo = QComboBox()
        for q in DRUM_QUANTIZE_CHOICES:
            self.sty_drum_quant_combo.addItem(drum_quantize_label(q), q)
        _set_a11y(
            self.sty_drum_quant_combo,
            tr("Drum quantization"),
            tr("Optionally snaps drum hits to a 1/16 or 1/32 grid to tighten unquantized styles."),
        )
        add_labeled_row(form, tr("Drum timing:"), self.sty_drum_quant_combo, self.sty_drum_quant_combo)

        self.sty_transpose_spin = QSpinBox()
        self.sty_transpose_spin.setRange(-12, 12)
        self.sty_transpose_spin.setValue(0)
        _set_a11y(
            self.sty_transpose_spin,
            tr("Transpose semitones"),
            tr("Shifts melodic accompaniment tracks between -12 and +12 semitones."),
        )
        add_labeled_row(form, tr("Transpose:"), self.sty_transpose_spin, self.sty_transpose_spin)

        self.sty_community_remap_chk = QCheckBox(tr("Use AC7Editor community remap table (octave/velocity)"))
        self.sty_community_remap_chk.setChecked(True)
        _set_a11y(
            self.sty_community_remap_chk,
            tr("Use community remap table"),
            tr("Applies AC7Editor remap.txt voice, octave shift, velocity boost, and MegaVoice zone filtering."),
        )
        form.addRow("", self.sty_community_remap_chk)

        self.sty_dsp_budget_chk = QCheckBox(tr("Enforce CT-X 2-DSP hardware limit (prevent drop-out)"))
        self.sty_dsp_budget_chk.setChecked(True)
        _set_a11y(
            self.sty_dsp_budget_chk,
            tr("Enforce 2-DSP hardware limit"),
            tr("Unifies DSP tones per part across variations and downgrades excess DSP parts beyond 2 to non-DSP tones."),
        )
        form.addRow("", self.sty_dsp_budget_chk)

        self.sty_preview_mid_chk = QCheckBox(tr("Also export preview MIDI (.mid)"))
        _set_a11y(
            self.sty_preview_mid_chk,
            tr("Export preview MIDI"),
            tr("Writes a Standard MIDI preview file alongside the converted AC7."),
        )
        form.addRow("", self.sty_preview_mid_chk)
        layout.addLayout(form)

        sty_btn_row = QHBoxLayout()
        btn_convert = QPushButton(tr("Convert to AC7..."))
        _set_a11y(
            btn_convert,
            tr("Convert Yamaha style to AC7"),
            tr("Runs the conversion and saves the resulting AC7 file(s)."),
        )
        btn_convert.clicked.connect(self._run_sty_conversion)

        btn_json_ac7 = QPushButton(tr("Compile ac7maker JSON to AC7..."))
        _set_a11y(
            btn_json_ac7,
            tr("Compile ac7maker JSON project"),
            tr("Compiles an ac7maker JSON definition and its MIDI files directly into AC7 without needing a template."),
        )
        btn_json_ac7.clicked.connect(self._compile_json_to_ac7)

        btn_mid_ac7 = QPushButton(tr("Compile MIDI Variation to AC7..."))
        _set_a11y(
            btn_mid_ac7,
            tr("Compile single MIDI variation to AC7"),
            tr("Builds an AC7 rhythm directly from a Standard MIDI file using channels 9–16 without a template."),
        )
        btn_mid_ac7.clicked.connect(self._compile_midi_to_ac7)

        self.sty_btn_batch = QPushButton(tr("Convert STY Folder (Batch)..."))
        _set_a11y(
            self.sty_btn_batch,
            tr("Batch convert Yamaha style folder"),
            tr("Converts all .STY files in a folder to uniquely named .AC7 files in an output folder with a report."),
        )
        self.sty_btn_batch.clicked.connect(self._run_sty_batch_conversion)

        self.sty_btn_cancel = QPushButton(tr("Cancel Batch"))
        self.sty_btn_cancel.setEnabled(False)
        _set_a11y(
            self.sty_btn_cancel,
            tr("Cancel batch conversion"),
            tr("Stops the running batch STY conversion after the current file finishes."),
        )
        self.sty_btn_cancel.clicked.connect(self._cancel_sty_batch)

        sty_btn_row.addWidget(btn_convert)
        sty_btn_row.addWidget(self.sty_btn_batch)
        sty_btn_row.addWidget(self.sty_btn_cancel)
        sty_btn_row.addWidget(btn_json_ac7)
        sty_btn_row.addWidget(btn_mid_ac7)
        sty_btn_row.addStretch(1)
        layout.addLayout(sty_btn_row)

        lbl_log = QLabel(tr("Inspection and conversion log:"))
        self.sty_log = configure_accessible_log(QPlainTextEdit())
        _set_a11y(
            self.sty_log,
            tr("STY conversion log"),
            tr("Displays inspected style sections, mappings, warnings, and saved file paths."),
        )
        lbl_log.setBuddy(self.sty_log)
        layout.addWidget(lbl_log)
        layout.addWidget(self.sty_log, 1)
        return page

    def _browse_sty_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Select Yamaha style file"), "", tr("Yamaha Styles (*.sty *.prs *.bcs *.pcs);;All Files (*)")
        )
        if path:
            self.sty_path_edit.setText(path)
            if not self.sty_name_edit.text().strip():
                model = self.sty_model_combo.currentData() or CTX_700_800
                max_len = get_model_spec(model)["display_name_len"]
                self.sty_name_edit.setText(abbreviate_rhythm_name(Path(path).stem, max_len=max_len))
            self._inspect_sty_file()

    def _browse_template_ac7(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Select template AC7 file"), "", tr("Casio Rhythm Files (*.ac7 *.AC7);;All Files (*)")
        )
        if path:
            self.sty_template_edit.setText(path)

    def _inspect_sty_file(self):
        sty = self.sty_path_edit.text().strip()
        if not sty:
            self._set_status(tr("Select a Yamaha style file first."))
            return
        try:
            info = inspect_yamaha_style(sty)
        except Exception as exc:
            self._set_status(tr("Style inspect error: {}").format(exc))
            return
        lines = [info["description"]]
        if info["warnings"]:
            lines.append("")
            warn_prefix = tr("Warning:")
            lines.extend(f"{warn_prefix} {w}" for w in info["warnings"])
        self.sty_log.setPlainText("\n".join(lines))
        self._set_status(tr("Inspected style: {} ({} BPM, {}).").format(info["format"], info["tempo_bpm"], info["meter"]))

    def _run_sty_conversion(self):
        sty = self.sty_path_edit.text().strip()
        tpl = self.sty_template_edit.text().strip()
        var_mode = self.sty_var_combo.currentData() or "v1_v2"
        if not sty:
            self._set_status(tr("Select a Yamaha style file first."))
            return
        if not tpl and var_mode in ("all_4var", "split"):
            self._set_status(tr("Select a 12-element template AC7 file for 4-variation or split mode."))
            return
        suggested = sanitize_fat_filename(self.sty_name_edit.text().strip() or Path(sty).stem)
        out_path, _ = QFileDialog.getSaveFileName(
            self, tr("Save converted AC7 file"), suggested, tr("Casio Rhythm Files (*.AC7 *.ac7)")
        )
        if not out_path:
            return
        preview_mid = str(Path(out_path).with_suffix(".mid")) if self.sty_preview_mid_chk.isChecked() else None
        try:
            res = convert_yamaha_style(
                sty_path=sty,
                template_ac7_path=tpl or None,
                output_path=out_path,
                target_model=self.sty_model_combo.currentData() or CTX_700_800,
                rhythm_name=self.sty_name_edit.text().strip() or None,
                variation_mode=var_mode,
                chord_fix=self.sty_chord_combo.currentData() or "casm-7th",
                drum_map_name=self.sty_drum_combo.currentData() or "auto-kit",
                drum_quantize=self.sty_drum_quant_combo.currentData() or "none",
                transpose=self.sty_transpose_spin.value(),
                preview_midi_path=preview_mid,
                use_community_remap=self.sty_community_remap_chk.isChecked(),
                effect_profile=self.sty_effect_combo.currentData() or "auto",
                enforce_dsp_budget=self.sty_dsp_budget_chk.isChecked(),
            )
        except Exception as exc:
            self._set_status(tr("Conversion error: {}").format(exc))
            self.sty_log.setPlainText(str(exc))
            return
        lines = list(res.log_lines)
        if res.warnings:
            lines.append("")
            warn_prefix = tr("Warning:")
            lines.extend(f"{warn_prefix} {w}" for w in res.warnings)
        self.sty_log.setPlainText("\n".join(lines))
        self._set_status(tr("Converted successfully ({} output file(s)).").format(len(res.output_paths)))

    def _compile_json_to_ac7(self):
        jp, _ = QFileDialog.getOpenFileName(
            self, tr("Select ac7maker JSON project"), "", tr("JSON Files (*.json);;All Files (*)")
        )
        if not jp:
            return
        suggested = sanitize_fat_filename(Path(jp).stem)
        out_path, _ = QFileDialog.getSaveFileName(
            self, tr("Save compiled AC7 file"), suggested, tr("Casio Rhythm Files (*.AC7 *.ac7)")
        )
        if not out_path:
            return
        model = self.sty_model_combo.currentData() or CTX_700_800
        try:
            res = compile_json_project_to_ac7(jp, out_path, target_model=model)
        except Exception as exc:
            self._set_status(tr("Compilation error: {}").format(exc))
            self.sty_log.setPlainText(str(exc))
            return
        warn_prefix = tr("Warning:")
        lines = [
            tr("Compiled: {path} ({size} bytes, {el} elements)").format(
                path=res["output_path"], size=res["size_bytes"], el=res["element_count"]
            ),
            tr("Remapped tones: {count}").format(count=res["remapped_tones_count"]),
        ]
        lines.extend(f"{warn_prefix} {w}" for w in res["warnings"])
        self.sty_log.setPlainText("\n".join(lines))
        self._set_status(tr("Compiled AC7 successfully: {}.").format(Path(res["output_path"]).name))

    def _compile_midi_to_ac7(self):
        mp, _ = QFileDialog.getOpenFileName(
            self, tr("Select MIDI file (channels 9–16)"), "", tr("MIDI Files (*.mid *.midi);;All Files (*)")
        )
        if not mp:
            return
        name = self.sty_name_edit.text().strip() or Path(mp).stem[:8]
        suggested = sanitize_fat_filename(name)
        out_path, _ = QFileDialog.getSaveFileName(
            self, tr("Save compiled AC7 file"), suggested, tr("Casio Rhythm Files (*.AC7 *.ac7)")
        )
        if not out_path:
            return
        model = self.sty_model_combo.currentData() or CTX_700_800
        try:
            res = compile_midi_files_to_ac7(
                rhythm_name=name,
                tempo_bpm=120,
                element_midi_map={"Variation 1": mp},
                output_ac7_path=out_path,
                target_model=model,
            )
        except Exception as exc:
            self._set_status(tr("Compilation error: {}").format(exc))
            self.sty_log.setPlainText(str(exc))
            return
        warn_prefix = tr("Warning:")
        lines = [
            tr("Compiled from MIDI: {path} ({size} bytes, {el} elements)").format(
                path=res["output_path"], size=res["size_bytes"], el=res["element_count"]
            ),
            tr("Remapped tones: {count}").format(count=res["remapped_tones_count"]),
        ]
        lines.extend(f"{warn_prefix} {w}" for w in res["warnings"])
        self.sty_log.setPlainText("\n".join(lines))
        self._set_status(tr("Compiled AC7 successfully: {}.").format(Path(res["output_path"]).name))

    def _run_sty_batch_conversion(self):
        if self._sty_batch_worker is not None and self._sty_batch_worker.isRunning():
            self._set_status(tr("A batch conversion is already running."))
            return
        tpl = self.sty_template_edit.text().strip()
        var_mode = self.sty_var_combo.currentData() or "v1_v2"
        if not tpl and var_mode in ("all_4var", "split"):
            self._set_status(tr("Select a 12-element template AC7 file for 4-variation or split mode."))
            return
        src_folder = QFileDialog.getExistingDirectory(self, tr("Select folder with Yamaha style files"))
        if not src_folder:
            return
        out_folder = QFileDialog.getExistingDirectory(self, tr("Select output folder for converted AC7 files"))
        if not out_folder:
            return
        kwargs = {
            "sty_folder": src_folder,
            "template_ac7_path": tpl or None,
            "output_dir": out_folder,
            "target_model": self.sty_model_combo.currentData() or CTX_700_800,
            "variation_mode": var_mode,
            "chord_fix": self.sty_chord_combo.currentData() or "casm-7th",
            "drum_map_name": self.sty_drum_combo.currentData() or "auto-kit",
            "drum_quantize": self.sty_drum_quant_combo.currentData() or "none",
            "transpose": self.sty_transpose_spin.value(),
            "use_community_remap": self.sty_community_remap_chk.isChecked(),
            "effect_profile": self.sty_effect_combo.currentData() or "auto",
            "enforce_dsp_budget": self.sty_dsp_budget_chk.isChecked(),
            "export_preview_midi": self.sty_preview_mid_chk.isChecked(),
            "skip_duplicates": True,
        }
        self.sty_btn_batch.setEnabled(False)
        self.sty_btn_cancel.setEnabled(True)
        self._set_status(tr("Starting batch STY conversion..."))

        worker = StyBatchWorker(kwargs, self)
        self._sty_batch_worker = worker
        worker.progress.connect(self._set_status)

        def _cleanup():
            self.sty_btn_batch.setEnabled(True)
            self.sty_btn_cancel.setEnabled(False)
            self._sty_batch_worker = None

        def _on_ok(batch):
            _cleanup()
            if batch.report_txt_path and Path(batch.report_txt_path).is_file():
                self.sty_log.setPlainText(Path(batch.report_txt_path).read_text(encoding="utf-8"))
            self._set_status(
                tr("Batch finished: {ok} converted, {dup} duplicate(s) skipped, {err} error(s).").format(
                    ok=len(batch.converted_files),
                    dup=len(batch.skipped_duplicates),
                    err=len(batch.errors),
                )
            )

        def _on_fail(err_text: str):
            _cleanup()
            self.sty_log.setPlainText(err_text)
            self._set_status(tr("Batch conversion error: {}").format(err_text))

        worker.finished_ok.connect(_on_ok)
        worker.failed.connect(_on_fail)
        worker.start()

    def _cancel_sty_batch(self):
        if self._sty_batch_worker is not None and self._sty_batch_worker.isRunning():
            self._sty_batch_worker.cancel()
            self._set_status(tr("Cancelling batch conversion after current file..."))
