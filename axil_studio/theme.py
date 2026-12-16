"""Colour tokens and the Qt style sheet.

Fusion is used on every platform so Windows and macOS render the same widgets;
the palette and style sheet below give it a flat, modern look. The mode is
"system" (follows the OS light/dark setting), "light" or "dark".
"""

import os

from PySide6.QtCore import QEvent, QObject, QSettings, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette
from PySide6.QtWidgets import QAbstractItemView, QApplication, QComboBox, QStyleFactory
from axil_studio.i18n import tr

# Colours follow the corporate palette: the blue (R0 G48 B135) and its 20 % tints,
# text in 90 % black, the orange support colour used only for rare highlights.
BLUE = "#003087"
BLUE_TINTS = {100: "#003087", 80: "#33599F", 60: "#6683B7", 40: "#99ACCF", 20: "#CCD6E7"}
ORANGE = "#F7931D"

LIGHT = {
    "bg": "#FFFFFF", "surface": "#FFFFFF", "surface2": "#F4F6F9", "sidebar": "#F7F8FA",
    "border": "#DDE2EA", "text": "#1A1A1A", "muted": "#5A6475", "accent": BLUE,
    "accent_hover": "#33599F", "accent_text": "#FFFFFF", "accent_soft": "#E9EDF5",
    "primary": BLUE, "primary_hover": "#33599F",
    "hover": "#EEF1F6", "selection": "#D6DFEE", "danger": "#C62828", "success": "#2E7D32",
    "warning": ORANGE, "highlight": ORANGE, "input": "#FFFFFF",
    # list rows: white with a faint second tone; lists are framed by a thin border
    "row": "#FFFFFF", "row_alt": "#F7F8FA", "list_bg": "#FFFFFF",
    # block colours (block diagram, memory strip): pastel fill / border / title per block kind
    "blk_ip": "#EAF2FE", "blk_ip_b": "#3B7DDD", "blk_ip_t": "#143A6E",
    "blk_ext": "#F2F4F7", "blk_ext_b": "#98A2B3", "blk_ext_t": "#344054",
    "blk_xbar": "#FFF6E5", "blk_xbar_b": "#D9822B", "blk_xbar_t": "#6B3A0A",
    "blk_master": "#F3EEFF", "blk_master_b": "#7C5CD6", "blk_master_t": "#3B2577",
    "blk_bridge": "#E8F7F4", "blk_bridge_b": "#1F9A8A", "blk_bridge_t": "#0E4A43",
    "diagram_bg": "#FFFFFF",
    # register access colours (Debug Bridge lists, pills) and status tints
    "acc_RW": "#1D5FCC", "acc_RO": "#1A7A43", "acc_WO": "#5A6475", "acc_PULSE": "#8A5F00", "acc_W1C": "#B4232A",
    "changed": "#B25E00", "op_read": "#6B4FBF", "watch_dot": "#2E7D32",
    "ok_bg": "#E8F3EA", "ok_b": "#9CCBA5", "ok_t": "#1E5B25",
    "err_bg": "#FBEAEA", "err_b": "#E3A3A3", "err_t": "#8E1C1C",
    "busy_bg": "#E5EAF3", "busy_b": "#99ACCF", "busy_t": "#003087",
    "stage_bg": "#FEF1E1", "bit_on": "#E5EAF3", "bit_off": "#C0C6D0",
    "warn_bg": "#FEF1E1", "warn_b": "#F2B96E", "warn_t": "#7A4100", "warn_dot": "#E07B00",
    "row_err": "#FBE9E9", "row_to": "#FEF6EC", "faint": "#8B95A1",
}
DARK = {   # black / graphite, not navy; the corporate blue stays on buttons and accents
    "bg": "#151518", "surface": "#151518", "surface2": "#1C1C20", "sidebar": "#111114",
    "border": "#2D2D33", "text": "#F2F2F4", "muted": "#9C9CA6", "accent": "#99ACCF",
    "accent_hover": "#CCD6E7", "accent_text": "#FFFFFF", "accent_soft": "#202634",
    "primary": "#1F4C9C", "primary_hover": "#33599F",
    "hover": "#232328", "selection": "#2C3A57", "danger": "#EF6B6B", "success": "#5CBF73",
    "warning": ORANGE, "highlight": ORANGE, "input": "#101013",
    "row": "#151518", "row_alt": "#1A1A1E", "list_bg": "#151518",
    "blk_ip": "#142640", "blk_ip_b": "#5B97EE", "blk_ip_t": "#C4DBFF",
    "blk_ext": "#22262E", "blk_ext_b": "#6B7485", "blk_ext_t": "#C9CFD9",
    "blk_xbar": "#33240F", "blk_xbar_b": "#E0973F", "blk_xbar_t": "#FFDDB0",
    "blk_master": "#251D3D", "blk_master_b": "#9C84EA", "blk_master_t": "#DCD0FF",
    "blk_bridge": "#10302C", "blk_bridge_b": "#3DB8A6", "blk_bridge_t": "#B5EDE4",
    "diagram_bg": "#151518",
    "acc_RW": "#7FAEF5", "acc_RO": "#6CCB8F", "acc_WO": "#A3ABB8", "acc_PULSE": "#E3B341", "acc_W1C": "#F08080",
    "changed": "#F2A33C", "op_read": "#B4A0F0", "watch_dot": "#5CBF73",
    "ok_bg": "#16271B", "ok_b": "#3F7A4E", "ok_t": "#A6DDB3",
    "err_bg": "#2E1616", "err_b": "#8A3A3A", "err_t": "#F2B0B0",
    "busy_bg": "#202634", "busy_b": "#4F6A9C", "busy_t": "#C3D2EE",
    "stage_bg": "#3A2B19", "bit_on": "#22304A", "bit_off": "#55555E",
    "warn_bg": "#33240F", "warn_b": "#A8762E", "warn_t": "#F2CB98", "warn_dot": "#F2A33C",
    "row_err": "#2E1616", "row_to": "#2B2214", "faint": "#7A7A84",
}
# Field-kind colours are their own signal colours (not the corporate palette, which is for
# menus and buttons): blue control, green status, amber pulse, red event flag, grey constant.
KIND_LIGHT = {"RW": "#3B82F6", "RO": "#22A55B", "PULSE": "#D99A00", "W1C": "#E5484D", "CONST": "#8B95A1",
              "W1S": "#3B82F6", "W1T": "#3B82F6", "RS": "#3B82F6", "W0C": "#E5484D", "RC": "#E5484D"}
KIND_DARK = KIND_LIGHT


def kind_color(kind):
    return (KIND_DARK if manager().dark else KIND_LIGHT).get(kind, BLUE)


def ink_on(hex_color):
    """Readable text colour on top of a fill."""
    c = QColor(hex_color)
    return "#0A1A3A" if (0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()) > 150 else "#FFFFFF"


# Calm, professional text faces: IBM Plex Sans when bundled (axil_studio/fonts) or installed,
# otherwise the platform UI font (Segoe UI on Windows, San Francisco on macOS).
UI_FONTS = ("IBM Plex Sans",)
MONO_FONTS = ("IBM Plex Mono",)
MODES = ("system", "light", "dark")
MODE_LABELS = {"system": tr("System"), "light": tr("Light"), "dark": tr("Dark")}

QSS = """
* {{ outline: none; }}
QWidget {{ color: {text}; font-size: 13px; {font_rule} }}
QMainWindow, QDialog, #Page, QStackedWidget > QWidget {{ background: {bg}; }}
QTabWidget QStackedWidget > QWidget {{ background: {surface}; }}   /* tab pages: white like their card */
QToolTip {{ background: {surface}; color: {text}; border: 1px solid {border}; padding: 4px 6px; }}

/* ---------------------------------------------------------------- sidebar */
#Sidebar {{ background: {sidebar}; border-right: 1px solid {border}; }}
#Brand {{ font-size: 16px; font-weight: 700; }}
#BrandSub {{ color: {muted}; font-size: 11px; }}
#NavButton {{
    text-align: left; padding: 8px 10px; border: none; border-radius: 8px;
    background: transparent; color: {muted}; font-weight: 500;
}}
#NavButton:hover {{ background: {hover}; color: {text}; }}
#NavButton:checked {{ background: {accent_soft}; color: {accent}; font-weight: 600; }}
#SidebarFooter {{ color: {muted}; font-size: 11px; }}

/* ---------------------------------------------------------------- text roles */
QLabel[role="title"] {{ font-size: 18px; font-weight: 600; }}
QLabel[role="subtitle"] {{ color: {muted}; font-size: 13px; }}
QLabel[role="section"] {{ color: {muted}; font-size: 11px; font-weight: 600; letter-spacing: 0.5px; }}
QLabel[role="muted"] {{ color: {muted}; }}
QLabel[role="cardTitle"] {{ font-size: 14px; font-weight: 600; }}
QLabel[role="barTitle"] {{ font-size: 14px; font-weight: 600; }}
QLabel[role="barContext"] {{ color: {muted}; font-size: 11px; }}
QLabel[role="mono"] {{ font-family: "{mono}"; }}
QLabel[role="notice"] {{ background: {busy_bg}; color: {busy_t}; border: 1px solid {busy_b}; border-radius: 5px;
    padding: 7px 10px; }}
QLabel[role="pill"] {{ border-radius: 9px; padding: 2px 9px; font-size: 11px; font-weight: 600;
    background: {surface2}; color: {muted}; border: 1px solid {border}; }}
QLabel[role="pill"][state="ok"] {{ background: transparent; color: {success}; border-color: {success}; }}
QLabel[role="pill"][state="err"] {{ background: transparent; color: {danger}; border-color: {danger}; }}
QLabel[role="pill"][state="accent"] {{ background: {accent_soft}; color: {accent}; border-color: {accent_soft}; }}
QLabel[role="pill"][state="off"] {{ background: transparent; color: {muted}; border-color: transparent; font-size: 12px; }}
QLabel[role="pill"][state="warn"] {{ background: transparent; color: {highlight}; border-color: {highlight}; }}

/* connection state box (Debug Bridge) and status strip */
#ConnBox {{ border: 1px solid {border}; border-radius: 6px; background: {surface2}; }}
#ConnBox[state="ok"] {{ background: {ok_bg}; border-color: {ok_b}; }}
#ConnBox[state="err"] {{ background: {err_bg}; border-color: {err_b}; }}
#ConnBox[state="busy"] {{ background: {busy_bg}; border-color: {busy_b}; }}
#ConnBox QLabel {{ background: transparent; color: {muted}; }}
#ConnBox[state="ok"] QLabel {{ color: {ok_t}; }}
#ConnBox[state="err"] QLabel {{ color: {err_t}; }}
#ConnBox[state="busy"] QLabel {{ color: {busy_t}; }}
#ConnBox QLabel#ConnState {{ font-weight: 700; }}
#StatusStrip {{ background: {surface2}; border: 1px solid {border}; border-radius: 6px; }}
#StatusStrip QLabel {{ color: {muted}; font-family: "{mono}"; font-size: 11px; padding: 3px 10px;
    border-right: 1px solid {border}; background: transparent; }}
#StatusStrip QLabel[state="ok"] {{ color: {ok_t}; }}
#StatusStrip QLabel[state="err"] {{ color: {err_t}; }}
#SumBox {{ border: 1px solid {border}; border-radius: 4px; background: {surface}; }}
#SumBox[accent="true"] {{ border-color: {accent}; }}
#SumBox QLabel {{ background: transparent; }}
#SumBox QLabel[role="sumHead"] {{ color: {muted}; font-size: 10px; font-weight: 600; }}
#SumBox[accent="true"] QLabel {{ color: {accent}; }}
#SumBox QLabel[role="sumDiff"] {{ color: {changed}; }}
#SumBox QLineEdit {{ border: none; background: transparent; padding: 0; color: {accent}; font-weight: 600; }}
QWidget[changed="true"] {{ background: {stage_bg}; border: 1px solid {highlight}; border-radius: 4px; }}
QWidget[changed="true"] QLineEdit, QWidget[changed="true"] QComboBox {{ border-color: {highlight}; background: {stage_bg}; }}
QWidget[changed="true"] QCheckBox {{ background: transparent; border: none; }}

/* ---------------------------------------------------------------- action bar */
#ActionBar {{ background: {surface}; border: 1px solid {border}; border-radius: 6px; }}
/* the tool bar on top of a page: full width, a line under it (like the start page, no box) */
#ActionBar[flat="true"] {{ border-width: 0 0 1px 0; border-radius: 0; }}
#ActionBar QPushButton {{ background: transparent; border-color: transparent; padding: 5px 10px; }}
#RowActions {{ background: transparent; }}
#RowAction {{ background: transparent; border: none; padding: 0; }}
#MoreButton {{ background: transparent; border: none; border-radius: 4px; padding: 0; }}
#MoreButton:hover {{ background: {hover}; }}
/* the main action in a bar keeps its colour (the rule above makes bar buttons flat) */
#ActionBar QPushButton[variant="primary"] {{ background: {primary}; border-color: {primary}; color: {accent_text}; }}
#ActionBar QPushButton[variant="primary"]:hover {{ background: {primary_hover}; border-color: {primary_hover}; }}
#ActionBar QPushButton[variant="primary"]:disabled {{ background: {accent_soft}; border-color: {accent_soft}; color: {muted}; }}
#ActionBar QPushButton:hover {{ background: {hover}; }}
/* outlined red: ends something (Debug Bridge: disconnect) */
QPushButton[variant="danger"], #ActionBar QPushButton[variant="danger"] {{ background: transparent; border: 1px solid {danger}; color: {danger}; }}
QPushButton[variant="danger"]:hover, #ActionBar QPushButton[variant="danger"]:hover {{ background: {err_bg}; border-color: {danger}; }}
QPushButton[variant="danger"]:disabled, #ActionBar QPushButton[variant="danger"]:disabled {{ border-style: dashed; color: {muted}; border-color: {border}; }}
#ActionSep {{ background: {border}; min-width: 1px; max-width: 1px; margin: 6px 6px; }}
#ActionBar[flat="true"] QPushButton {{ padding: 5px 9px; border-radius: 5px; }}

/* ---------------------------------------------------------------- cards */
#Card {{ background: {surface}; border: 1px solid {border}; border-radius: 6px; }}
#Card[hover="true"]:hover {{ border-color: {accent}; }}
/* bit fields not in a register yet: a dashed, tinted card so they never look like placed ones */
#IconTile {{ background: {accent_soft}; border-radius: 7px; }}
#Divider {{ background: {border}; max-height: 1px; min-height: 1px; border: none; }}

/* ---------------------------------------------------------------- hub (start page) */
#HubPage, #HubPage > QWidget {{ background: {surface}; }}
QLabel[role="hubHead"] {{ color: {muted}; font-size: 13px; font-weight: 600; }}
QLabel[role="hubName"] {{ color: {accent}; font-size: 14px; }}
QLabel[role="hubName"][current="true"] {{ color: {text}; font-weight: 600; }}
QLabel[role="hubPath"] {{ color: {muted}; font-family: "{mono}"; font-size: 11px; }}
QPushButton#HubTool {{ background: transparent; border: none; border-radius: 7px; padding: 0; text-align: left; }}
QPushButton#HubTool:hover {{ background: {hover}; }}
QPushButton#HubTool:focus {{ background: {accent_soft}; }}
QPushButton#HubLink {{ background: transparent; border: none; color: {accent}; padding: 5px 0; font-size: 14px; text-align: left; }}
QPushButton#HubLink:hover {{ text-decoration: underline; }}
QPushButton#HubRecent {{ background: transparent; border: none; border-radius: 6px; padding: 0; text-align: left; }}
QPushButton#HubRecent:hover {{ background: {hover}; }}
#HubTile {{ background: {accent_soft}; border-radius: 7px; }}
#HubProject {{ background: {surface2}; border: 1px dashed {border}; border-radius: 12px; }}
#HubProject[open="true"] {{ background: {surface}; border: 1px solid {border}; border-top: 4px solid {accent}; }}
#HubProjectTile {{ background: {accent_soft}; border-radius: 10px; }}
QLabel#HubProjectName {{ font-size: 20px; font-weight: 600; }}
QLineEdit#HubProjectEdit {{ font-size: 18px; font-weight: 600; padding: 2px 6px; }}
QLabel#HubToolInfo {{ font-size: 12px; color: {text}; }}
QLabel[role="hubKicker"] {{ color: {accent}; font-size: 11px; font-weight: 700; letter-spacing: 1px; }}

/* ---------------------------------------------------------------- buttons */
QPushButton, QToolButton {{
    background: {surface}; border: 1px solid {border}; border-radius: 5px;
    padding: 6px 12px; min-height: 18px;
}}
QPushButton:hover, QToolButton:hover {{ background: {hover}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {selection}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {muted}; background: {surface2}; }}
QPushButton[variant="primary"] {{ background: {primary}; border-color: {primary}; color: {accent_text}; font-weight: 600; }}
QPushButton[variant="primary"]:hover {{ background: {primary_hover}; border-color: {primary_hover}; }}
QPushButton[variant="primary"]:disabled {{ background: {accent_soft}; border-color: {accent_soft}; color: {muted}; }}
/* segmented choice (System Builder: Auto / Crossbar / Direct) */
QPushButton[segment] {{ border-radius: 0; padding: 6px 8px; }}
QPushButton[segment="first"] {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; }}
QPushButton[segment="last"] {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px; }}
QPushButton[segment]:checked {{ background: {primary}; border-color: {primary}; color: {accent_text}; font-weight: 600; }}
QPushButton[segment]:checked:disabled {{ background: {danger}; border-color: {danger}; color: {accent_text}; }}
/* secondary buttons: a light outline, so text-only ones never read as plain text; disabled ones fade out */
QPushButton[variant="ghost"], QToolButton[variant="ghost"] {{ background: transparent; border-color: {border}; }}
QPushButton[variant="ghost"]:hover, QToolButton[variant="ghost"]:hover {{ background: {hover}; border-color: {accent}; }}
QPushButton[variant="ghost"]:disabled, QToolButton[variant="ghost"]:disabled {{ background: transparent; border-style: dashed; color: {muted}; }}
QPushButton:disabled {{ border-style: dashed; }}
#ActionBar QPushButton:disabled {{ border-color: transparent; background: transparent; color: {muted}; }}
#DetachButton, #DetachButton:disabled {{ border-color: transparent; background: transparent; }}
#DetachButton:hover {{ background: {hover}; border-color: transparent; }}
#HelpButton {{ min-height: 0; padding: 0; border: 1px solid {border}; border-radius: 9px; background: transparent;
              color: {muted}; font-size: 11px; font-weight: 700; }}
#HelpButton:hover {{ color: {accent}; border-color: {accent}; background: {accent_soft}; }}
QPushButton[variant="link"] {{ background: transparent; border: none; color: {accent}; padding: 2px 0; }}
QPushButton[variant="link"]:hover {{ text-decoration: underline; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}

/* ---------------------------------------------------------------- inputs */
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {input}; border: 1px solid {border}; border-radius: 5px; padding: 5px 8px;
    selection-background-color: {selection}; selection-color: {text};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {accent}; }}
QLineEdit:read-only {{ background: {surface2}; }}
QLineEdit[mono="true"], QPlainTextEdit[mono="true"] {{ font-family: "{mono}"; }}
QComboBox QAbstractItemView {{
    background: {surface}; border: 1px solid {border}; selection-background-color: {selection};
    selection-color: {text}; padding: 4px;
}}
QComboBox {{ padding-right: 24px; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 22px; border: none; }}
QComboBox::down-arrow {{ image: url("{branch_open}"); width: 12px; height: 12px; }}
QComboBox::down-arrow:disabled {{ image: none; }}
QCheckBox {{ spacing: 7px; }}

/* ---------------------------------------------------------------- views */
QTreeView, QTableView, QListView {{
    background: {list_bg}; alternate-background-color: {row_alt}; border: 1px solid {border};
    border-radius: 4px; gridline-color: {border};
    selection-background-color: {selection}; selection-color: {text};
}}
QTreeView::item, QTableView::item, QListView::item {{ padding: 4px 2px; background: {row}; }}
QTreeView::item:alternate, QTableView::item:alternate, QListView::item:alternate {{ background: {row_alt}; }}
QTreeView::branch {{ background: {row}; }}
QTreeView::branch:alternate {{ background: {row_alt}; }}
QTreeView::branch:selected {{ background: {selection}; }}
QTreeView::branch:has-children:closed {{ image: url("{branch_closed}"); }}
QTreeView::branch:has-children:open {{ image: url("{branch_open}"); }}
QTreeView::item:hover, QListView::item:hover {{ background: {hover}; }}
QTreeView::item:selected, QTableView::item:selected, QListView::item:selected {{ background: {selection}; color: {text}; }}
QComboBox QAbstractItemView::item {{ background: {surface}; }}
QComboBox QAbstractItemView::item:selected {{ background: {selection}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{
    background: {surface2}; color: {muted}; border: none; border-bottom: 1px solid {border};
    padding: 6px 8px; font-size: 11px; font-weight: 600;
}}
QTableCornerButton::section {{ background: {surface2}; border: none; }}

QTabWidget::pane {{ border: 1px solid {border}; border-radius: 4px; background: {surface}; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {muted}; padding: 7px 14px; border: none;
    border-bottom: 2px solid transparent; }}
QTabBar::tab:hover {{ color: {text}; }}
QTabBar::tab:selected {{ color: {accent}; border-bottom-color: {accent}; font-weight: 600; }}

QSplitter::handle {{ background: transparent; }}
QSplitter::handle:horizontal {{ width: 8px; }}
QSplitter::handle:vertical {{ height: 8px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle {{ background: {border}; border-radius: 3px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QMenuBar {{ background: {surface}; border-bottom: 1px solid {border}; }}
QMenuBar::item {{ padding: 5px 10px; background: transparent; border-radius: 5px; }}
QMenuBar::item:selected {{ background: {hover}; }}
QMenu {{ background: {surface}; border: 1px solid {border}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 14px; border-radius: 5px; }}
QMenu::item:selected {{ background: {selection}; color: {text}; }}
QMenu::item:disabled {{ color: {muted}; }}
QMenu::separator {{ height: 1px; background: {border}; margin: 4px 6px; }}

QStatusBar {{ background: {surface2}; color: {muted}; border-top: 1px solid {border}; font-size: 12px; }}
QStatusBar::item {{ border: none; }}
"""


def ui_family():
    """First installed family of UI_FONTS; fonts dropped into axil_studio/fonts are loaded first."""
    import glob
    import os
    for path in glob.glob(os.path.join(os.path.dirname(__file__), "fonts", "*.[ot]tf")):
        QFontDatabase.addApplicationFont(path)
    families = set(QFontDatabase.families())
    system = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family()
    return next((f for f in UI_FONTS if f in families), system)


_UI_FAMILY = None


def mono_family():
    families = set(QFontDatabase.families())
    return next((f for f in MONO_FONTS if f in families),
                QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family())


def mono_font(point_delta=0):
    f = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    f.setFamily(mono_family())
    if point_delta:
        f.setPointSizeF(f.pointSizeF() + point_delta)
    return f


class ThemeManager(QObject):
    """Applies the palette + style sheet and re-applies it when the mode or OS scheme changes."""

    changed = Signal()

    def __init__(self, app: QApplication):
        super().__init__(app)
        self.app = app
        self.mode = QSettings().value("theme/mode", "system")
        if self.mode not in MODES:
            self.mode = "system"
        app.setStyle(QStyleFactory.create("Fusion"))
        app.installEventFilter(self)            # every list / table gets the same two-tone rows
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(lambda *_: self.mode == "system" and self.apply())
        self.apply()

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Polish and isinstance(obj, QAbstractItemView) \
                and not isinstance(obj.parent(), QComboBox) and not obj.property("plainRows"):
            w = obj.parentWidget()
            if not (w and w.inherits("QComboBoxPrivateContainer")) and not obj.alternatingRowColors():
                obj.setAlternatingRowColors(True)
        return False

    @property
    def dark(self):
        if self.mode == "system":
            hints = QGuiApplication.styleHints()
            return hasattr(hints, "colorScheme") and hints.colorScheme() == Qt.ColorScheme.Dark
        return self.mode == "dark"

    @property
    def tokens(self):
        return DARK if self.dark else LIGHT

    def color(self, name):
        return QColor(self.tokens[name])

    def set_mode(self, mode):
        self.mode = mode
        QSettings().setValue("theme/mode", mode)
        self.apply()

    def cycle(self):
        self.set_mode(MODES[(MODES.index(self.mode) + 1) % len(MODES)])

    def apply(self):
        t = self.tokens
        pal = QPalette()
        roles = {
            QPalette.ColorRole.Window: t["bg"], QPalette.ColorRole.WindowText: t["text"],
            QPalette.ColorRole.Base: t["input"], QPalette.ColorRole.AlternateBase: t["surface2"],
            QPalette.ColorRole.Text: t["text"], QPalette.ColorRole.Button: t["surface"],
            QPalette.ColorRole.ButtonText: t["text"], QPalette.ColorRole.Highlight: t["accent"],
            QPalette.ColorRole.HighlightedText: t["accent_text"], QPalette.ColorRole.ToolTipBase: t["surface"],
            QPalette.ColorRole.ToolTipText: t["text"], QPalette.ColorRole.PlaceholderText: t["muted"],
            QPalette.ColorRole.Link: t["accent"], QPalette.ColorRole.Mid: t["border"],
            QPalette.ColorRole.Light: t["surface"], QPalette.ColorRole.Dark: t["border"],
        }
        for role, value in roles.items():
            pal.setColor(role, QColor(value))
        for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
            pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(t["muted"]))
        self.app.setPalette(pal)
        font_rule = f'font-family: "{_UI_FAMILY}";' if _UI_FAMILY in UI_FONTS else ""   # else platform default
        closed, opened = _branch_arrows(t["muted"])
        self.app.setStyleSheet(QSS.format(mono=mono_family(), font_rule=font_rule, branch_closed=closed,
                                          branch_open=opened, **t))
        self.changed.emit()


_manager = None


def _branch_arrows(color):
    """Tree expand / collapse arrows as small SVG files (a style sheet that colours the branch
    area has to draw the arrows itself)."""
    import tempfile
    d = os.path.join(tempfile.gettempdir(), "axil_studio_style")
    os.makedirs(d, exist_ok=True)
    out = []
    for name, path in (("closed", "M6 4l4 4-4 4"), ("open", "M4 6l4 4 4-4")):
        f = os.path.join(d, f"branch_{name}_{color.lstrip('#')}.svg")
        if not os.path.exists(f):
            with open(f, "w") as fh:
                fh.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
                         f'<path d="{path}" fill="none" stroke="{color}" stroke-width="1.6" '
                         f'stroke-linecap="round" stroke-linejoin="round"/></svg>')
        out.append(f.replace(os.sep, "/"))
    return out


def block_colors(kind, t=None):
    """(fill, border, title) of a block kind in a diagram: ip, ext, xbar, master, bridge."""
    t = t or _manager.tokens
    return t[f"blk_{kind}"], t[f"blk_{kind}_b"], t[f"blk_{kind}_t"]


def mix(a, b, t):
    """Colour between a (t=0) and b (t=1) as #RRGGBB."""
    ca, cb = QColor(a), QColor(b)
    return QColor(round(ca.red() + (cb.red() - ca.red()) * t), round(ca.green() + (cb.green() - ca.green()) * t),
                  round(ca.blue() + (cb.blue() - ca.blue()) * t)).name()


def install(app: QApplication) -> ThemeManager:
    global _manager, _UI_FAMILY
    _UI_FAMILY = ui_family()
    font = QFont(_UI_FAMILY) if _UI_FAMILY in UI_FONTS else QFont(app.font())
    font.setPointSizeF(max(font.pointSizeF(), 10.0))
    app.setFont(font)
    _manager = ThemeManager(app)
    return _manager


def manager() -> ThemeManager:
    return _manager


def repolish(widget):
    """Re-evaluate the style sheet after a dynamic property change."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)
