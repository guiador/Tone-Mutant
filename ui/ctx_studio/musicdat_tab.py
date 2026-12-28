"""Tab 1: MUSICDAT Library mixin for CT-X Studio."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from constants.constants import CTX_700_800
from services.ac7_service import abbreviate_rhythm_name
from services.ctx_tables import MODEL_CHOICES, get_model_spec
from services.musicdat_service import export_musicdat_batch, scan_musicdat_folder
from ui.ctx_studio.common import _set_a11y, configure_accessible_log, configure_accessible_table
from ui.i18n import tr


class MusicdatTabMixin:
    def _build_musicdat_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)

        top = QHBoxLayout()
        lbl_folder = QLabel(tr("MUSICDAT folder:"))
        self.musicdat_path = QLineEdit()
        _set_a11y(
            self.musicdat_path,
            tr("MUSICDAT folder path"),
            tr("Path to a MUSICDAT folder containing AC7 rhythm or RBK registration files."),
        )
        lbl_folder.setBuddy(self.musicdat_path)

        btn_browse = QPushButton(tr("Browse..."))
        _set_a11y(btn_browse, tr("Browse MUSICDAT folder"), tr("Choose a MUSICDAT folder to inspect."))
        btn_browse.clicked.connect(self._browse_musicdat_folder)

        lbl_model = QLabel(tr("Target model:"))
        self.musicdat_model = QComboBox()
        for m in MODEL_CHOICES:
            self.musicdat_model.addItem(m, m)
        _set_a11y(
            self.musicdat_model,
            tr("Target CT-X model"),
            tr("Select the keyboard model used to validate compatibility and tone mapping."),
        )
        lbl_model.setBuddy(self.musicdat_model)

        btn_scan = QPushButton(tr("Scan"))
        _set_a11y(btn_scan, tr("Scan MUSICDAT folder"), tr("Read and validate AC7 and RBK files in the folder."))
        btn_scan.clicked.connect(self.scan_selected_musicdat)

        top.addWidget(lbl_folder)
        top.addWidget(self.musicdat_path, 1)
        top.addWidget(btn_browse)
        top.addWidget(lbl_model)
        top.addWidget(self.musicdat_model)
        top.addWidget(btn_scan)
        layout.addLayout(top)

        self.musicdat_include_subfolders_chk = QCheckBox(tr("Include subfolders and Yamaha styles (.STY)"))
        _set_a11y(
            self.musicdat_include_subfolders_chk,
            tr("Include subfolders and Yamaha styles"),
            tr("Also scans nested folders and lists Yamaha .STY/.PRS/.BCS/.PCS files alongside AC7 and RBK files."),
        )
        layout.addWidget(self.musicdat_include_subfolders_chk)

        lbl_files = QLabel(tr("Scanned files:"))
        self.musicdat_table = QTableWidget(0, 6)
        self.musicdat_table.setHorizontalHeaderLabels([
            tr("Filename"), tr("Type"), tr("Size (KB)"), tr("Elements"), tr("BPM"), tr("Status"),
        ])
        configure_accessible_table(self.musicdat_table, on_activate=self._open_selected_musicdat_entry)
        self.musicdat_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.musicdat_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        _set_a11y(
            self.musicdat_table,
            tr("MUSICDAT files table"),
            tr("Lists AC7 and RBK files found in the folder. Use Up/Down arrows to browse, Enter to open, and Tab to move to the next control."),
        )
        self.musicdat_table.itemSelectionChanged.connect(self._on_musicdat_row_selected)
        lbl_files.setBuddy(self.musicdat_table)
        layout.addWidget(lbl_files)
        layout.addWidget(self.musicdat_table, 1)

        lbl_details = QLabel(tr("Selected file details:"))
        self.musicdat_details = configure_accessible_log(QPlainTextEdit())
        self.musicdat_details.setMaximumHeight(130)
        _set_a11y(
            self.musicdat_details,
            tr("MUSICDAT file details"),
            tr("Shows detailed warnings and metadata for the selected AC7 or RBK file."),
        )
        lbl_details.setBuddy(self.musicdat_details)
        layout.addWidget(lbl_details)
        layout.addWidget(self.musicdat_details)

        actions = QHBoxLayout()
        btn_open_editor = QPushButton(tr("Open in Editor"))
        _set_a11y(
            btn_open_editor,
            tr("Open selected file in editor"),
            tr("Loads the selected AC7 file into the AC7 Editor tab or RBK file into the RBK Mixer tab."),
        )
        btn_open_editor.clicked.connect(self._open_selected_musicdat_entry)

        btn_export_set = QPushButton(tr("Export Converted Set for Target Model..."))
        _set_a11y(
            btn_export_set,
            tr("Export converted MUSICDAT set"),
            tr("Saves clean, tone-remapped AC7 copies to a destination folder without altering source files."),
        )
        btn_export_set.clicked.connect(self._export_musicdat_set)

        actions.addWidget(btn_open_editor)
        actions.addWidget(btn_export_set)
        actions.addStretch(1)
        layout.addLayout(actions)
        return page

    def _browse_musicdat_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Select MUSICDAT folder"), self.musicdat_path.text())
        if folder:
            self.musicdat_path.setText(folder)
            self.scan_selected_musicdat()

    def scan_selected_musicdat(self):
        folder = self.musicdat_path.text().strip()
        if not folder:
            self._set_status(tr("Select a MUSICDAT folder first."))
            return
        model = self.musicdat_model.currentData() or CTX_700_800
        include_extra = self.musicdat_include_subfolders_chk.isChecked()
        try:
            report = scan_musicdat_folder(
                folder,
                target_model=model,
                include_subfolders=include_extra,
                include_sty=include_extra,
            )
        except Exception as exc:
            self._set_status(tr("Scan error: {}").format(exc))
            return
        self._scan_report = report
        self.musicdat_table.setRowCount(len(report.entries))
        for row, entry in enumerate(report.entries):
            status_text = tr("OK") if not entry.warnings and not entry.error else "; ".join(entry.warnings)
            vals = [
                entry.filename,
                entry.kind,
                f"{entry.size_bytes / 1024:.1f}",
                str(entry.element_count) if entry.kind in ("AC7", "STY") else "-",
                str(entry.tempo_bpm) if entry.kind in ("AC7", "STY") else "-",
                status_text,
            ]
            for col, text in enumerate(vals):
                self.musicdat_table.setItem(row, col, QTableWidgetItem(text))
        if report.entries:
            self.musicdat_table.selectRow(0)
        if report.sty_count:
            summary = tr("Scanned {ac7} AC7, {rbk} RBK, and {sty} STY files.").format(
                ac7=report.ac7_count, rbk=report.rbk_count, sty=report.sty_count
            )
        else:
            summary = tr("Scanned {ac7} AC7 and {rbk} RBK files.").format(ac7=report.ac7_count, rbk=report.rbk_count)
        if report.warnings:
            summary += " " + " ".join(report.warnings)
        self._set_status(summary)

    def _on_musicdat_row_selected(self):
        if not self._scan_report:
            return
        row = self.musicdat_table.currentRow()
        if not (0 <= row < len(self._scan_report.entries)):
            return
        entry = self._scan_report.entries[row]
        lines = [
            f"{tr('Filename')}: {entry.filename}",
            f"{tr('Type')}: {entry.kind} | {tr('Size (KB)')}: {entry.size_bytes / 1024:.2f} KB ({entry.size_bytes} B)",
        ]
        if entry.internal_name:
            lines.append(f"{tr('Internal name')}: {entry.internal_name}")
        if entry.ac7_report:
            lines.append(f"{tr('Time signature')}: {entry.ac7_report.time_signature} | BPM: {entry.tempo_bpm}")
        if entry.warnings:
            lines.append(tr("Warnings:"))
            lines.extend(f"- {w}" for w in entry.warnings)
        if self._scan_report.warnings:
            lines.append(tr("Folder warnings:"))
            lines.extend(f"- {w}" for w in self._scan_report.warnings)
        self.musicdat_details.setPlainText("\n".join(lines))

    def _open_selected_musicdat_entry(self):
        if not self._scan_report:
            return
        row = self.musicdat_table.currentRow()
        if not (0 <= row < len(self._scan_report.entries)):
            return
        entry = self._scan_report.entries[row]
        model = self.musicdat_model.currentData() or CTX_700_800
        if entry.kind == "AC7":
            idx = self.ac7_target_model.findData(model)
            if idx >= 0:
                self.ac7_target_model.setCurrentIndex(idx)
            self.load_ac7_file(entry.path)
            self.tabs.setCurrentIndex(1)
        elif entry.kind == "RBK":
            self.load_rbk_file(entry.path)
            self.tabs.setCurrentIndex(3)
        elif entry.kind == "STY":
            idx = self.sty_model_combo.findData(model)
            if idx >= 0:
                self.sty_model_combo.setCurrentIndex(idx)
            self.sty_path_edit.setText(entry.path)
            max_len = get_model_spec(model)["display_name_len"]
            self.sty_name_edit.setText(abbreviate_rhythm_name(Path(entry.path).stem, max_len=max_len))
            self._inspect_sty_file()
            self.tabs.setCurrentIndex(2)

    def _export_musicdat_set(self):
        if not self._scan_report:
            self._set_status(tr("Scan a MUSICDAT folder before exporting."))
            return
        ac7_paths = [e.path for e in self._scan_report.entries if e.kind == "AC7" and not e.error]
        if not ac7_paths:
            self._set_status(tr("No valid AC7 files to export."))
            return
        dest = QFileDialog.getExistingDirectory(self, tr("Select destination folder for converted AC7 files"))
        if not dest:
            return
        model = self.musicdat_model.currentData() or CTX_700_800
        rep = export_musicdat_batch(ac7_paths, dest, target_model=model, remap_tones=True, clean_names=True)
        msg = tr("Exported {count} AC7 files ({remaps} tone records remapped).").format(
            count=len(rep.exported_files), remaps=rep.remapped_tones_count
        )
        if rep.errors:
            msg += " " + tr("Errors: {}").format("; ".join(rep.errors[:3]))
        self._set_status(msg)
