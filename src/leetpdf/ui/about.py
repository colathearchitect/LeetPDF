# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fereastra About: versiune, drepturi de autor, licență, surse și dezinstalare."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout

from .. import COPYRIGHT, HOMEPAGE, __version__

TEXT = """LeetPDF is free software: you can use, share and change it under the terms of the GNU Affero General Public \
License, version 3 or later. It comes with ABSOLUTELY NO WARRANTY."""


def package() -> Path:
    """Folderul cu LICENSE.txt și licenses: lângă exe, iar din surse rădăcina proiectului."""
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[3]


class About(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("About LeetPDF")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(10)
        lay.addWidget(QLabel(f"LeetPDF {__version__}", objectName="h2"))
        lay.addWidget(QLabel(COPYRIGHT))
        lay.addWidget(QLabel(TEXT, wordWrap=True))
        links = [("Source code and downloads", HOMEPAGE)] if HOMEPAGE else []
        for name, url in links:
            t = QLabel(f'{name}: <a href="{url}">{url.removeprefix("https://")}</a>', openExternalLinks=True)
            lay.addWidget(t)
        if not HOMEPAGE:
            lay.addWidget(QLabel("The source code is in the source ZIP inside the LeetPDF folder.", wordWrap=True))
        row = QHBoxLayout()
        self.license = QPushButton("License")
        self.license.clicked.connect(lambda: self._show("LICENSE.txt", "LICENSE"))
        self.parts = QPushButton("Third-party licenses")
        self.parts.clicked.connect(lambda: self._show("licenses", "THIRD-PARTY.md"))
        self.remove = QPushButton("Uninstall\u2026")
        self.remove.clicked.connect(self.uninstall)
        close = QPushButton("Close", default=True)
        close.clicked.connect(self.accept)
        for b in (self.license, self.parts, self.remove):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            row.addWidget(b)
        row.addStretch()
        row.addWidget(close)
        lay.addSpacing(6)
        lay.addLayout(row)

    def _show(self, *names):
        for n in names:
            if (package() / n).exists():
                os.startfile(package() / n)
                return
        QMessageBox.warning(self, "LeetPDF", "The license files are missing from the LeetPDF folder.")

    def uninstall(self):
        box = QMessageBox(QMessageBox.Icon.Question, "Uninstall LeetPDF",
                          "Remove LeetPDF from this computer?\n\nIt closes, leaves the \"Open with\" list and deletes your LeetPDF "
                          "settings, stamps and history. Your PDF files are not touched.\n\nThen its folder opens, so you can delete it.",
                          QMessageBox.StandardButton.Cancel, self)
        yes = box.addButton("Uninstall", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is yes:
            self.accept()
            self.win.uninstall()
