"""Shared accessibility, labeling, and translation helpers for CT-X Studio tabs."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QEvent, QObject, QStandardPaths, Qt
from PySide6.QtGui import QAccessible, QAccessibleValueChangeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QTableWidget,
    QWidget,
)

from ui.i18n import tr

logger = logging.getLogger(__name__)


def _set_a11y(widget, name: str, description: str):
    widget.setAccessibleName(name)
    widget.setAccessibleDescription(description)
    widget.setToolTip(description)
    return widget


def add_labeled_row(form: QFormLayout, label_text: str, field, buddy: QWidget) -> QLabel:
    """Add a QFormLayout row with an explicit QLabel buddy for screen-reader & Alt+key access."""
    lbl = QLabel(label_text)
    lbl.setBuddy(buddy)
    form.addRow(lbl, field)
    return lbl


class _TableEnterFilter(QObject):
    """Triggers a callback when Return/Enter is pressed on a focused QTableWidget."""

    def __init__(self, table: QTableWidget, on_activate: Callable[[], None]):
        super().__init__(table)
        self._on_activate = on_activate

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._on_activate()
            return True
        return super().eventFilter(obj, event)


def configure_accessible_table(
    table: QTableWidget,
    on_activate: Optional[Callable[[], None]] = None,
) -> QTableWidget:
    """Apply consistent keyboard & screen-reader defaults to a CT-X Studio QTableWidget."""
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setCornerButtonEnabled(False)
    table.setTabKeyNavigation(False)
    table.horizontalHeader().setFocusPolicy(Qt.NoFocus)
    table.verticalHeader().setFocusPolicy(Qt.NoFocus)
    if on_activate is not None:
        filt = _TableEnterFilter(table, on_activate)
        table.installEventFilter(filt)
        table._enter_filter = filt  # prevent GC
        table.cellDoubleClicked.connect(lambda _r, _c: on_activate())
    return table


def configure_accessible_log(edit: QPlainTextEdit) -> QPlainTextEdit:
    """Apply keyboard & screen-reader defaults so Tab leaves a read-only QPlainTextEdit."""
    edit.setReadOnly(True)
    edit.setTabChangesFocus(True)
    return edit


def announce_status_field(field: QLineEdit, message: str) -> None:
    """Update the read-only status QLineEdit and emit a Qt accessibility notification."""
    field.setText(message)
    field.setCursorPosition(0)
    try:
        event = QAccessibleValueChangeEvent(field, message)
        QAccessible.updateAccessibility(event)
    except Exception as exc:
        logger.debug("Accessibility update skipped: %s", exc)


def default_usb_backup_dir() -> Path:
    """Return a writable per-user backup folder for automatic pre-upload CT-X800 backups."""
    base = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    if base:
        return Path(base) / "ctx800_slot_backups"
    return Path.home() / "ToneMutant_CTX800_Backups"


def variation_mode_label(code: str) -> str:
    labels = {
        "v1_v2": tr("Keep / V1+V2 (2 variations)"),
        "v3_v4": tr("Use V3+V4 (2 variations)"),
        "v1_v4": tr("Use V1+V4 (2 variations)"),
        "split": tr("Split into 2 files (A+B)"),
        "all_4var": tr("Keep all 4 variations (CT-X3000/5000)"),
    }
    return labels.get(code, code)


def chord_fix_label(code: str) -> str:
    labels = {
        "casm-7th": tr("CASM native (Maj7 -> Casio 7th, recommended)"),
        "maj7-to-maj": tr("Convert CMaj7 to C major"),
        "maj7-drop": tr("Drop 7th note from CMaj7"),
        "none": tr("No chord correction"),
    }
    return labels.get(code, code)


def drum_map_label(code: str) -> str:
    labels = {
        "auto-kit": tr("Auto-kit per Yamaha kit (recommended)"),
        "yamaha-xg-ctx": tr("Yamaha XG -> Casio CT-X"),
        "yamaha-brush-ctx": tr("Yamaha Brush -> Casio BrushSet"),
        "yamaha-elec-dance-ctx": tr("Yamaha Electronic/Dance -> CT-X"),
        "yamaha-orch-ctx": tr("Yamaha Orchestra -> Casio Orch.Set"),
        "yamaha-latin-perc-ctx": tr("Latin Percussion (LatinSt1)"),
        "twokit-std-latin": tr("Standard + Latin (two-kit)"),
        "identity": tr("Identity (no remapping)"),
        "ctx-oriental": tr("CT-X Oriental"),
        "persian": tr("Persian"),
    }
    return labels.get(code, code)


def effect_profile_label(code: str) -> str:
    labels = {
        "auto": tr("Auto (Casio Stage #1, recommended)"),
        "none": tr("None (dry / keep template)"),
        "ballad": tr("Ballad (Warm Hall #2)"),
        "latin": tr("Latin / Cumbia (Stage #1)"),
        "rock": tr("Rock (Tight Room #5)"),
        "dance": tr("Dance / Electronic (Tight Room #5)"),
        "jazz": tr("Jazz (Stage #1)"),
        "pop": tr("Pop (Stage #1)"),
    }
    return labels.get(code, code)


def drum_quantize_label(code: str) -> str:
    labels = {
        "none": tr("No quantization (preserve groove)"),
        "1/16": tr("Quantize drums to 1/16"),
        "1/32": tr("Quantize drums to 1/32"),
    }
    return labels.get(code, code)


def category_label(cat: str) -> str:
    labels = {
        "ALL": tr("All categories"),
        "PIANO": tr("Piano"),
        "ELEC.PIANO": tr("Electric Piano"),
        "ORGAN": tr("Organ"),
        "GUITAR": tr("Guitar"),
        "BASS": tr("Bass"),
        "STRINGS": tr("Strings"),
        "BRASS": tr("Brass"),
        "REED": tr("Reed"),
        "PIPE": tr("Pipe"),
        "SYNTH": tr("Synth"),
        "SYNTH LEAD": tr("Synth Lead"),
        "SYNTH PAD": tr("Synth Pad"),
        "PAD/CHOIR": tr("Pad / Choir"),
        "ETHNIC": tr("Ethnic"),
        "GM TONES": tr("GM Tones"),
        "DRUM SET": tr("Drum Set"),
        "USER": tr("User Tones"),
        "OTHER": tr("Other"),
    }
    return labels.get(cat, cat)


def part_role_label(role: str) -> str:
    labels = {
        "perc": tr("Percussion"),
        "drum": tr("Drums"),
        "bass": tr("Bass"),
        "chord1": tr("Chord 1"),
        "chord2": tr("Chord 2"),
        "chord3": tr("Chord 3"),
        "chord4": tr("Chord 4"),
        "chord5": tr("Chord 5"),
    }
    return labels.get(role, role)


def part_status_label(status: str) -> str:
    labels = {
        "exact": tr("Exact"),
        "only_3000_5000": tr("CT-X3000/5000 only"),
        "user_tone": tr("User tone"),
        "legacy_unknown": tr("Unknown / legacy"),
    }
    return labels.get(status, status)
