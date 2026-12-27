# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Culori, stil și pictograme pentru tema deschisă și cea întunecată."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QPainter, QPalette, QPixmap

from ..core import paths

LIGHT = dict(bg="#eceaf8", surface="#ffffff", text="#17152b", muted="#5b5876", line="#d9d6ea", accent="#5a3df5",
             accent2="#4a2ee0", soft="rgba(90,61,245,34)", hover="rgba(70,55,150,20)", off="#a5a1bd", on="#ffffff",
             card="rgba(255,255,255,120)", card2="rgba(255,255,255,190)", edge="rgba(255,255,255,215)",
             field="rgba(255,255,255,130)", field2="#ffffff", fline="rgba(80,70,140,46)", toast="rgba(28,24,56,226)",
             thumb="#ffffff", grip="rgba(60,50,120,90)", title="#efe6f4", glass=158, sheen=95, rim=255, shadow=5,
             blobs=((.08, .02, .55, "#ffc9b8"), (.55, -.1, .45, "#f7bfe0"), (1.0, .25, .5, "#bfc6ff"),
                    (.1, .95, .5, "#c9c0ff"), (.8, 1.05, .5, "#ffd3cf")))
DARK = dict(bg="#0e0c1c", surface="#1b1830", text="#f0eefb", muted="#a7a2c4", line="#35304f", accent="#a493ff",
            accent2="#b8abff", soft="rgba(164,147,255,52)", hover="rgba(255,255,255,24)", off="#777197", on="#17102f",
            card="rgba(255,255,255,18)", card2="rgba(255,255,255,34)", edge="rgba(255,255,255,46)",
            field="rgba(0,0,0,70)", field2="rgba(0,0,0,120)", fline="rgba(255,255,255,40)", toast="rgba(240,238,251,232)",
            thumb="#2a2642", grip="rgba(255,255,255,80)", title="#2a1630", glass=214, sheen=16, rim=110, shadow=9,
            blobs=((.05, .0, .5, "#5a2145"), (.6, -.1, .45, "#3b1d66"), (1.0, .35, .5, "#1d2c78"),
                   (.15, 1.0, .5, "#2a1c74"), (.85, 1.05, .45, "#55203f")))

QSS = """
QWidget {{ font-family: 'Segoe UI Variable Text','Segoe UI'; font-size: 10pt; }}
#home, #homeArea, #panel, #panelArea {{ background: transparent; border: 0; }}
QDialog {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {title}, stop:1 {bg}); }}
#bar QToolButton {{ border: 0; border-radius: 10px; padding: 7px; color: {text}; background: transparent; }}
#bar QToolButton:hover {{ background: {hover}; }}
#bar QToolButton:checked {{ background: {soft}; }}
#bar QToolButton:disabled {{ color: {off}; }}
#bar QToolButton::menu-indicator {{ image: none; }}
#bar QLabel {{ color: {text}; background: transparent; }}
#sep {{ background: {fline}; }}
#field {{ background: {field}; color: {text}; border: 1px solid {fline}; border-radius: 13px; padding: 4px 11px; }}
#field:focus {{ border: 1px solid {accent}; background: {field2}; }}
#tool {{ text-align: left; padding: 8px 10px; border: 0; border-radius: 11px; background: transparent; color: {text}; }}
#tool:hover {{ background: {hover}; }}
#tool:checked {{ background: {soft}; color: {accent}; font-weight: 600; }}
#tool:disabled {{ color: {off}; }}
#group {{ color: {muted}; font-size: 8.5pt; font-weight: 600; padding: 12px 10px 4px 10px; background: transparent; }}
#note, #muted {{ color: {muted}; font-size: 9pt; background: transparent; }}
#h1 {{ color: {text}; font-size: 25pt; font-weight: 600; font-family: 'Segoe UI Variable Display','Segoe UI'; }}
#h2 {{ color: {text}; font-size: 12pt; font-weight: 600; }}
#primary {{ background: {accent}; color: {on}; border: 1px solid rgba(255,255,255,70); border-radius: 16px;
            padding: 8px 20px; font-weight: 600; }}
#primary:hover {{ background: {accent2}; }}
#primary:disabled {{ background: {line}; color: {off}; }}
#ghost {{ background: transparent; color: {muted}; border: 0; border-radius: 14px; padding: 7px 14px; }}
#ghost:hover {{ background: {hover}; color: {text}; }}
#card {{ background: {card}; border: 1px solid {edge}; border-radius: 20px; text-align: left; }}
#card:hover {{ background: {card2}; border: 1px solid {accent}; }}
#banner {{ background: {card}; border: 1px solid {edge}; border-radius: 20px; }}
#banner QLabel {{ background: transparent; }}
#cardTitle {{ color: {text}; font-weight: 600; font-size: 10.5pt; background: transparent; }}
#cardText {{ color: {muted}; font-size: 9pt; background: transparent; }}
#version {{ color: {muted}; font-size: 8pt; background: transparent; }}
#recent {{ background: transparent; border: 0; border-radius: 12px; text-align: left; padding: 9px 12px; color: {text}; }}
#recent:hover {{ background: {card2}; }}
#thumbs {{ background: transparent; border: 0; color: {muted}; outline: 0; }}
#thumbs::item {{ border-radius: 12px; padding: 4px; }}
#thumbs::item:hover {{ background: {hover}; }}
#thumbs::item:selected {{ background: {soft}; color: {accent}; }}
#brand {{ font-size: 16px; font-weight: 600; background: transparent; }}
#fullbar {{ background: rgba(28,24,48,225); border: 1px solid rgba(255,255,255,60); border-radius: 22px; }}
#fullbar QLabel {{ color: #ffffff; background: transparent; }}
#fullbar QToolButton {{ border: 0; border-radius: 14px; padding: 8px 12px; background: transparent; color: #ffffff; }}
#fullbar QToolButton:hover {{ background: rgba(255,255,255,40); }}
#toast {{ background: {toast}; border: 1px solid rgba(255,255,255,60); border-radius: 20px; }}
#toast QLabel {{ color: {surface}; background: transparent; }}
#toast QPushButton {{ color: {surface}; background: transparent; border: 0; font-weight: 600; padding: 2px 6px; }}
#toast QProgressBar {{ background: {muted}; border: 0; border-radius: 3px; max-height: 6px; }}
#toast QProgressBar::chunk {{ background: {accent}; border-radius: 3px; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle {{ background: {grip}; border-radius: 4px; margin: 2px; min-height: 36px; min-width: 36px; }}
QScrollBar::handle:hover {{ background: {muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QToolTip {{ background: {surface}; color: {text}; border: 1px solid {line}; padding: 4px; }}
"""


class Theme:
    def __init__(self):
        self.choice = paths.load_json("setari.json", {}).get("tema", "auto")
        self.bound: list = []   # (obiect, cod, rol) de recolorat la schimbarea temei
        self.c = LIGHT

    @property
    def dark(self):
        return self.c is DARK

    def apply(self, app):
        hints = QGuiApplication.styleHints()
        hints.setColorScheme({"dark": Qt.ColorScheme.Dark, "light": Qt.ColorScheme.Light}.get(
            self.choice, Qt.ColorScheme.Unknown))
        self.c = DARK if hints.colorScheme() == Qt.ColorScheme.Dark else LIGHT
        c, p, R = self.c, QPalette(), QPalette.ColorRole
        for role, key in ((R.Window, "bg"), (R.Base, "surface"), (R.AlternateBase, "bg"), (R.Button, "surface"),
                          (R.Text, "text"), (R.WindowText, "text"), (R.ButtonText, "text"), (R.ToolTipBase, "surface"),
                          (R.ToolTipText, "text"), (R.Highlight, "accent"), (R.HighlightedText, "on"),
                          (R.PlaceholderText, "muted"), (R.Accent, "accent")):
            p.setColor(role, QColor(c[key]))
        for role in (R.Text, R.WindowText, R.ButtonText):
            p.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["off"]))
        app.setPalette(p)
        app.setStyleSheet(QSS.format(**c))
        for obj, code, role in self.bound:
            obj.setIcon(self.icon(code, role))

    def toggle(self, app):
        self.choice = "light" if self.dark else "dark"
        paths.save_json("setari.json", {**paths.load_json("setari.json", {}), "tema": self.choice})
        self.apply(app)

    def bind(self, obj, code, role="text"):
        self.bound.append((obj, code, role))
        obj.setIcon(self.icon(code, role))
        return obj

    def pixmap(self, code, color, size=20, dpr=2.0) -> QPixmap:
        """Pictogramele Windows 11 (Fluent), desenate din fontul sistemului."""
        fam = "Segoe Fluent Icons" if "Segoe Fluent Icons" in QFontDatabase.families() else "Segoe MDL2 Assets"
        pm = QPixmap(int(size * dpr), int(size * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        f = QFont(fam)
        f.setPixelSize(int(size * 0.9))
        p.setFont(f)
        p.setPen(QColor(color))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, chr(code))
        p.end()
        return pm

    def icon(self, code, role="text") -> QIcon:
        ic = QIcon(self.pixmap(code, self.c[role]))
        ic.addPixmap(self.pixmap(code, self.c["off"]), QIcon.Mode.Disabled)
        return ic


theme = Theme()
