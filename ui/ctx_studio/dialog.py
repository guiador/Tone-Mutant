"""Unified accessible Qt 6 CT-X Studio dialog."""
from __future__ import annotations

from typing import Dict, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from services.ac7_service import Ac7Report
from services.musicdat_service import MusicdatScanReport
from services.rbk_service import RbkBankModel
from ui.ctx_studio.ac7_tab import Ac7TabMixin
from ui.ctx_studio.common import _set_a11y, announce_status_field
from ui.ctx_studio.musicdat_tab import MusicdatTabMixin
from ui.ctx_studio.rbk_tab import RbkTabMixin
from ui.ctx_studio.sty_tab import StyTabMixin
from ui.ctx_studio.usb_live_tab import UsbLiveTabMixin
from ui.i18n import tr


class CtxStudioWindow(
    QDialog,
    MusicdatTabMixin,
    Ac7TabMixin,
    StyTabMixin,
    RbkTabMixin,
    UsbLiveTabMixin,
):
    """Unified, keyboard-navigable CT-X700/800/3000/5000 studio dialog."""

    def __init__(self, parent=None, initial_tab: int = 0):
        super().__init__(parent)
        self.setWindowTitle(tr("CT-X Studio — MUSICDAT, AC7, STY & RBK"))
        self.resize(980, 680)

        self._last_focus_widget: Optional[QWidget] = None
        self._scan_report: Optional[MusicdatScanReport] = None
        self._ac7_report: Optional[Ac7Report] = None
        self._rbk_model: Optional[RbkBankModel] = None
        self._current_part_index: int = 0
        self._usb_slots_data: Dict[int, dict] = {}

        layout = QVBoxLayout(self)

        self.tabs = QTabWidget(self)
        _set_a11y(
            self.tabs,
            tr("CT-X Studio sections"),
            tr("Switch between MUSICDAT library, AC7 editor, Yamaha STY converter, RBK mixer, and CT-X800 USB Live."),
        )
        self.tabs.addTab(self._build_musicdat_tab(), tr("MUSICDAT Library"))
        self.tabs.addTab(self._build_ac7_tab(), tr("AC7 Editor & Converter"))
        self.tabs.addTab(self._build_sty_tab(), tr("Yamaha STY to AC7"))
        self.tabs.addTab(self._build_rbk_tab(), tr("RBK Registration Mixer"))
        self.tabs.addTab(self._build_usb_live_tab(), tr("CT-X800 USB Live"))
        layout.addWidget(self.tabs, 1)

        # Read-only accessible status bar (F8 focuses, Escape returns focus)
        status_row = QHBoxLayout()
        self.status_label = QLabel(tr("Status:"))
        self.status_field = QLineEdit(tr("Ready"))
        self.status_field.setObjectName("ctx-studio-status")
        self.status_field.setReadOnly(True)
        _set_a11y(
            self.status_field,
            tr("Latest status message"),
            tr("F8 focuses this status message. Escape returns to the previous control. F6 cycles regions."),
        )
        self.status_label.setBuddy(self.status_field)
        status_row.addWidget(self.status_label)
        status_row.addWidget(self.status_field, 1)
        self.close_button = QPushButton(tr("Close"))
        _set_a11y(self.close_button, tr("Close CT-X Studio"), tr("Closes the CT-X Studio window."))
        self.close_button.clicked.connect(self.close)
        status_row.addWidget(self.close_button)
        layout.addLayout(status_row)

        self._init_keyboard_navigation()

        if 0 <= initial_tab < self.tabs.count():
            self.tabs.setCurrentIndex(initial_tab)

    def _init_keyboard_navigation(self):
        # Single Escape WindowShortcut so F8 -> Escape returns focus instead of closing the dialog.
        for shortcut, callback in (
            ("F6", lambda: self._focus_region(1)),
            ("Shift+F6", lambda: self._focus_region(-1)),
            ("F8", self._focus_status),
            ("Escape", self._handle_escape),
        ):
            action = QAction(self)
            action.setShortcut(shortcut)
            action.setShortcutContext(Qt.WindowShortcut)
            action.triggered.connect(callback)
            self.addAction(action)

    def _first_focusable_in_current_tab(self) -> QWidget:
        page = self.tabs.currentWidget()
        if page is None:
            return self.tabs.tabBar()
        for child in page.findChildren(QWidget):
            if (
                child.isVisible()
                and child.isEnabled()
                and child.focusPolicy() != Qt.NoFocus
                and child is not page
            ):
                return child
        return self.tabs.tabBar()

    def _focus_region(self, step: int):
        page = self.tabs.currentWidget()
        content_target = self._first_focusable_in_current_tab()
        regions = [self.tabs.tabBar(), content_target, self.status_field]
        focused = self.focusWidget() or QApplication.focusWidget()
        if focused is self.tabs.tabBar():
            current = 0
        elif focused is self.status_field or focused is self.close_button:
            current = 2
        elif page is not None and (focused is page or (focused is not None and page.isAncestorOf(focused))):
            current = 1
        else:
            current = -1
        target = regions[(current + step) % len(regions)]
        target.setFocus(Qt.ShortcutFocusReason)
        if target is self.status_field:
            self.status_field.selectAll()

    def _set_status(self, message: str):
        announce_status_field(self.status_field, message)

    def _focus_status(self):
        current = self.focusWidget() or QApplication.focusWidget()
        if current is not None and current is not self.status_field:
            self._last_focus_widget = current
        self.status_field.setFocus(Qt.ShortcutFocusReason)
        self.status_field.selectAll()

    def _handle_escape(self):
        if self.focusWidget() is self.status_field or self.status_field.hasFocus():
            target = self._last_focus_widget
            try:
                if target is not None and target.isVisible() and target.isEnabled():
                    target.setFocus(Qt.ShortcutFocusReason)
                    return
            except RuntimeError:
                pass
            self.tabs.tabBar().setFocus(Qt.ShortcutFocusReason)
            return
        self.close()

    def closeEvent(self, event):
        worker = getattr(self, "_usb_worker", None)
        if worker is not None and worker.isRunning():
            worker.cancel()
            worker.wait(5000)
        batch_worker = getattr(self, "_sty_batch_worker", None)
        if batch_worker is not None and batch_worker.isRunning():
            batch_worker.cancel()
            batch_worker.wait(5000)
        if getattr(self, "_usb_suspended_midi_svc", None) is not None:
            self._resume_parent_midi()
        super().closeEvent(event)
