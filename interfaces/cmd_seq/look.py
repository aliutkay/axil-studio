"""Look of the IP interface: AXIL Studio sends its colour tokens (light / dark) with the hello
answer and on every theme change, so the interface looks like the rest of the tools. Small widget
helpers (card, pill, buttons) and the translation table are here too."""

import json
import os

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

HERE = os.path.dirname(os.path.abspath(__file__))
FALLBACK = {   # used until Studio's tokens arrive (light theme)
    "bg": "#F2F4F8", "surface": "#FFFFFF", "surface2": "#EEF1F7", "border": "#D3DAE6", "text": "#1A1A1A",
    "muted": "#5A6475", "accent": "#003087", "accent_text": "#FFFFFF", "accent_soft": "#E5EAF3",
    "primary": "#003087", "primary_hover": "#33599F", "hover": "#E6EAF2", "selection": "#CCD6E7",
    "danger": "#C62828", "success": "#2E7D32", "warning": "#F7931D", "input": "#FFFFFF",
    "row": "#F6F7FA", "row_alt": "#ECEFF5",
}
_tokens = dict(FALLBACK)
_texts = {}


# ---------------------------------------------------------------- translations
def use_language(lang):
    """Load texts_<lang>.json (English is the source language)."""
    global _texts
    _texts = {}
    path = os.path.join(HERE, f"texts_{lang}.json")
    if lang != "en" and os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            _texts = json.load(fh)


def tr(text):
    return _texts.get(text, text)


# ---------------------------------------------------------------- colours
def tokens():
    return _tokens


def color(name):
    return QColor(_tokens.get(name, FALLBACK.get(name, "#000000")))


def mono_font(delta=0):
    f = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    f.setPointSizeF(max(7.0, f.pointSizeF() + delta))
    return f


def apply(app, theme=None):
    """Style the application from Studio's theme ({"dark": bool, "tokens": {...}})."""
    global _tokens
    if theme and theme.get("tokens"):
        _tokens = dict(FALLBACK, **theme["tokens"])
    t = _tokens
    dark = QColor(t['bg']).lightness() < 128
    edge = QColor(t['border']).darker(108 if dark else 118).name()     # button border: a step stronger
    top = QColor(t['surface']).lighter(112).name() if dark else t['surface']
    low = QColor(t['surface2']).name()
    app.setStyleSheet(f"""
QWidget {{ color: {t['text']}; }}
QWidget#Page, QDialog {{ background: {t['bg']}; }}
QFrame#Card {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 10px; }}
QLabel[role="title"] {{ font-size: 15px; font-weight: 600; }}
QLabel[role="cardTitle"] {{ font-weight: 600; font-size: 13px; }}
QLabel[role="muted"] {{ color: {t['muted']}; }}
QLabel[role="mono"] {{ font-family: monospace; }}
QLabel[role="pill"] {{ border: 1px solid {t['border']}; border-radius: 9px; padding: 2px 9px; color: {t['muted']};
    font-size: 11px; font-weight: 600; }}
QLabel[role="pill"][state="ok"] {{ color: {t['success']}; border-color: {t['success']}; }}
QLabel[role="pill"][state="err"] {{ color: {t['danger']}; border-color: {t['danger']}; }}
QLabel[role="pill"][state="warn"] {{ color: {t['warning']}; border-color: {t['warning']}; }}
QLabel[role="pill"][state="accent"] {{ color: {t['accent']}; border-color: {t['accent']}; }}
QPushButton {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {top}, stop:1 {low});
    border: 1px solid {edge}; border-radius: 5px; padding: 5px 12px; font-weight: 500; }}
QPushButton:hover {{ background: {t['hover']}; border-color: {t['muted']}; }}
QPushButton:pressed {{ background: {t['selection']}; }}
QPushButton:disabled {{ color: {t['muted']}; background: {t['surface2']}; border-color: {t['border']}; }}
QPushButton[variant="go"] {{ background: {t['success']}; color: white; border-color: {t['success']}; font-weight: 600; }}
QPushButton[variant="go"]:hover {{ background: {QColor(t['success']).lighter(115).name()}; }}
QPushButton[variant="warn"] {{ background: {t['warning']}; color: #1A1A1A; border-color: {t['warning']}; font-weight: 600; }}
QPushButton[variant="warn"]:hover {{ background: {QColor(t['warning']).lighter(112).name()}; }}
QPushButton[variant="dangerText"] {{ color: {t['danger']}; }}
QPushButton[variant="dangerText"]:hover {{ border-color: {t['danger']}; }}
QPushButton[variant="dangerText"]:disabled {{ color: {t['muted']}; }}
QPushButton[variant="primary"] {{ background: {t['primary']}; color: {t['accent_text']}; border-color: {t['primary']};
    font-weight: 600; }}
QPushButton[variant="primary"]:hover {{ background: {t['primary_hover']}; }}
QPushButton[variant="primary"]:disabled {{ background: {t['border']}; border-color: {t['border']}; }}
QPushButton[variant="ghost"] {{ background: transparent; border-color: transparent; }}
QPushButton[variant="ghost"]:hover {{ background: {t['hover']}; border-color: {t['border']}; }}
QFrame#Toolbar {{ background: {t['surface']}; border-bottom: 1px solid {t['border']}; }}
QFrame#Toolbar QLabel[role="title"] {{ font-size: 13px; }}
QFrame#ViewGroup {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 7px; }}
QPushButton[view] {{ background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 4px 14px;
    color: {t['muted']}; font-weight: 500; }}
QPushButton[view]:hover {{ color: {t['text']}; }}
QPushButton[view]:checked {{ background: {t['surface']}; border-color: {edge}; color: {t['accent']}; font-weight: 600; }}
QPushButton:checked {{ background: {t['accent_soft']}; color: {t['accent']}; border-color: {t['accent']}; }}
QTableWidget#FlatTable, QListWidget#FlatTable {{ border: none; border-radius: 0; }}
QFrame#PanelHead[top="true"] {{ border-top: 1px solid {t['border']}; }}
QLabel#EditorStatus {{ background: {t['surface']}; border-top: 1px solid {t['border']}; }}
QLabel[role="pill"][state="neutral"] {{ color: {t['muted']}; border-color: {t['border']}; }}
QPushButton[tab] {{ background: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 0;
    padding: 6px 2px; margin-right: 12px; color: {t['muted']}; }}
QPushButton[tab]:hover {{ color: {t['text']}; }}
QPushButton[tab]:checked {{ color: {t['accent']}; border-bottom-color: {t['accent']}; font-weight: 600; }}
QFrame#StatusBar {{ background: {t['accent']}; }}
QFrame#StatusBar QLabel {{ color: {t['accent_text']}; font-size: 11px; }}
QFrame#StatusBar QLabel[state="ok"] {{ font-weight: 600; }}
QFrame#StatusBar QLabel[state="warn"], QFrame#StatusBar QLabel[state="err"] {{ color: #FFD27A; font-weight: 600; }}
QFrame#StatusBar QLabel[state="accent"] {{ font-weight: 700; }}
QFrame#PanelHead {{ background: {t['surface']}; border-bottom: 1px solid {t['border']}; }}
QFrame#PanelFoot {{ background: {t['surface']}; border-top: 1px solid {t['border']}; }}
QFrame#Panel {{ background: {t['surface']}; }}
QFrame#Side {{ background: {t['surface2']}; }}
QFrame#Floating {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 6px; }}
QSplitter#Flat::handle {{ background: {t['border']}; }}
QLabel[role="section"] {{ color: {t['muted']}; font-size: 10px; font-weight: 700; letter-spacing: 1px; }}
QLineEdit, QPlainTextEdit {{ background: {t['input']}; border: 1px solid {t['border']};
    border-radius: 6px; padding: 3px 6px; selection-background-color: {t['selection']}; selection-color: {t['text']}; }}
QComboBox QAbstractItemView {{ background: {t['surface']}; selection-background-color: {t['selection']}; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; padding: 7px 14px; color: {t['muted']}; border: none; }}
QTabBar::tab:selected {{ color: {t['accent']}; border-bottom: 2px solid {t['accent']}; font-weight: 600; }}
QTableWidget {{ background: {t['row']}; alternate-background-color: {t['row_alt']}; border: 1px solid {t['border']};
    border-radius: 6px; gridline-color: {t['border']}; }}
QHeaderView::section {{ background: {t['surface2']}; border: none; padding: 5px; color: {t['muted']}; font-weight: 600; }}
QCheckBox, QRadioButton {{ spacing: 6px; }}
QComboBox {{ background: {t['input']}; border: 1px solid {t['border']}; border-radius: 6px; padding: 3px 8px; }}
QToolButton {{ border: 1px solid transparent; border-radius: 6px; padding: 4px 8px; }}
QToolButton:hover {{ background: {t['hover']}; border-color: {t['border']}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QToolButton[variant="icon"] {{ font-size: 15px; padding: 2px 7px; }}
QToolButton[state="on"] {{ color: {t['accent']}; border-color: {t['border']}; background: {t['surface']}; font-weight: 600; }}
QToolButton[state="warn"] {{ color: {t['warning']}; border-color: {t['warning']}; background: {t['surface']}; font-weight: 600; }}
QPushButton[seg] {{ border-radius: 0; padding: 4px 10px; margin-left: -1px; }}
QPushButton[seg="first"] {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; margin-left: 0; }}
QPushButton[seg="last"] {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px; }}
QPushButton[seg]:checked {{ background: {t['accent_soft']}; color: {t['accent']}; font-weight: 600; }}
QPushButton[variant="danger"] {{ background: {t['danger']}; color: white; border-color: {t['danger']}; font-weight: 600; }}
QListWidget#Rail {{ background: transparent; alternate-background-color: transparent; border: none; outline: 0; }}
QListWidget#Rail::item {{ background: transparent; border-radius: 6px; padding-left: 4px; }}
QListWidget#Rail::item:hover {{ background: {t['hover']}; }}
QListWidget#Rail::item:selected {{ background: {t['accent_soft']}; color: {t['accent']}; font-weight: 600;
    border-left: 2px solid {t['accent']}; border-top-left-radius: 0; border-bottom-left-radius: 0; }}
QFrame#Banner {{ background: #FFF4E5; border: 1px solid {t['warning']}; border-radius: 8px; }}
QFrame#Banner[state="err"] {{ background: #FDECEC; border-color: {t['danger']}; }}
QFrame#Banner QLabel {{ color: #1A1A1A; }}
QFrame#Popup {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 10px; }}
QLabel#Toast {{ background: #1E2733; color: white; border-radius: 6px; padding: 6px 12px; }}
QTabWidget#Side::pane {{ border-top: 1px solid {t['border']}; }}
""")


def repolish(w):
    w.style().unpolish(w)
    w.style().polish(w)


# ---------------------------------------------------------------- widgets
def label(text="", role=None, wrap=False):
    w = QLabel(text)
    if role:
        w.setProperty("role", role)
    w.setWordWrap(wrap)
    return w


def button(text, variant=None, slot=None, tip=None):
    b = QPushButton(text)
    if variant:
        b.setProperty("variant", variant)
    if slot:
        b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class Card(QFrame):
    def __init__(self, title=None, subtitle=None, margins=16, spacing=10):
        super().__init__()
        self.setObjectName("Card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(margins, margins, margins, margins)
        self.lay.setSpacing(spacing)
        if title:
            self.lay.addWidget(label(title, "cardTitle"))
            if subtitle:
                self.lay.addWidget(label(subtitle, "muted", wrap=True))


class Pill(QLabel):
    def __init__(self, text="", state=""):
        super().__init__(text)
        self.setProperty("role", "pill")
        self.set(text, state)

    def set(self, text, state=""):
        self.setText(text)
        self.setProperty("state", state)
        self.setVisible(bool(text))
        repolish(self)


class StatusItem(QLabel):
    """A field of the status bar: text and a state (ok, warn, err, accent) for its look."""

    def set(self, text, state=""):
        self.setText(text)
        self.setProperty("state", state)
        self.setVisible(bool(text))
        repolish(self)


class Switch(QCheckBox):
    """An on / off switch (a check box drawn as a toggle), with its text on the right."""

    W, H = 30, 16

    def sizeHint(self):
        fm = self.fontMetrics()
        return QSize(self.W + (8 + fm.horizontalAdvance(self.text()) if self.text() else 0), max(self.H + 4, fm.height() + 4))

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = (self.height() - self.H) / 2
        on = self.isChecked()
        track = color("accent") if on else color("border")
        if not self.isEnabled():
            track.setAlpha(110)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, y, self.W, self.H), self.H / 2, self.H / 2)
        p.setBrush(QColor("white"))
        k = self.H - 4
        p.drawEllipse(QRectF((self.W - k - 2) if on else 2, y + 2, k, k))
        if self.text():
            p.setPen(color("text") if self.isEnabled() else color("muted"))
            p.drawText(QRectF(self.W + 8, 0, self.width() - self.W - 8, self.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        p.end()


def hline(*widgets, stretch=True):
    row = QHBoxLayout()
    row.setSpacing(8)
    for w in widgets:
        if isinstance(w, int):
            row.addSpacing(w)
        elif w == "stretch":
            row.addStretch(1)
        else:
            row.addWidget(w)
    if stretch:
        row.addStretch(1)
    return row


def confirm(parent, title, text, ok):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    yes = box.addButton(ok, QMessageBox.ButtonRole.AcceptRole)
    box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
    box.exec()
    return box.clickedButton() is yes


def bold(f: QFont):
    f.setBold(True)
    return f
