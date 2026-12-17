"""Painted widgets of the IP editor (owner-approved prototype screens, 2026-12-17).

Step rail, choice rows, stat tiles, chips, segmented buttons, the problem list, a tab strip and the port
schematic. They draw themselves from the theme tokens so light and dark both follow the prototype.
"""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from axil_studio import theme

# role colours (text, fill, border): AXI clock/reset, register field, memory, pin, constant/open, unassigned
_ROLE_LIGHT = {"axi": ("#5B3FB5", "#F0ECFB", "#D9CFF5"), "reg": ("#1D5FCC", "#ECF2FD", "#C9D8F3"),
               "mem": ("#0F7C86", "#E6F5F6", "#B5DEE2"), "pin": ("#1A7A43", "#E8F5EE", "#C3E3D0"),
               "dim": ("#5A6475", "#F1F3F6", "#DDE2EA"), "none": ("#9A5200", "#FEF1E1", "#F2B96E")}
_ROLE_DARK = {"axi": ("#B9A6F2", "#251D3D", "#4A3A80"), "reg": ("#8DB4F5", "#17243D", "#2F4C80"),
              "mem": ("#7CCFD6", "#0F2A2D", "#24585E"), "pin": ("#8FD3AA", "#12281B", "#2D5A3E"),
              "dim": ("#A3A9B4", "#1F2228", "#3A3F48"), "none": ("#F2B36A", "#33240F", "#7A5524")}
# problem rows: (text, fill, rule)
_TAG_LIGHT = {"ERROR": ("#9B1C1C", "#FDF3F3", "#F5D5D5"), "WARN": ("#8A4B00", "#FFF8EE", "#F6E3C6"),
              "INFO": ("#3A4250", "#F7F8FA", "#E3E7EE"), "OK": ("#1A5C35", "#EEF7F1", "#D7EBDD")}
_TAG_DARK = {"ERROR": ("#F2B0B0", "#2E1616", "#4A2323"), "WARN": ("#F2CB98", "#33240F", "#4A3618"),
             "INFO": ("#C9CFD9", "#1C1C20", "#2D2D33"), "OK": ("#A6DDB3", "#16271B", "#25402C")}
# step badges: (text, fill)
_BADGE_LIGHT = {"ok": ("#1A7A43", "#E8F5EE"), "warn": ("#9A5200", "#FEF1E1"), "off": ("#8B95A1", "#EEF1F6"),
                "todo": ("#003087", "#E6EBF4")}
_BADGE_DARK = {"ok": ("#8FD3AA", "#12281B"), "warn": ("#F2B36A", "#33240F"), "off": ("#7A7A84", "#232328"),
               "todo": ("#C3D2EE", "#202634")}


def role_colors(kind):
    return (_ROLE_DARK if theme.manager().dark else _ROLE_LIGHT)[kind]


def _tok(name):
    return QColor(theme.manager().tokens[name])


def _ui(px, bold=False, weight=None):
    f = QFont()
    f.setPixelSize(px)
    if weight is not None:
        f.setWeight(weight)
    elif bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


def _mono(px, bold=False):
    f = QFont(theme.mono_font())
    f.setPixelSize(px)
    if bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


def mono_css(px, weight=None):
    """Style sheet text for a mono label (the app style sheet sets every widget's font, so a label's
    own font has to come from a style sheet too)."""
    fam = theme.mono_font().family()
    return f"font-family: '{fam}'; font-size: {px}px;" + (f" font-weight: {weight};" if weight else "")


def caption(text):
    """The prototype's small upper-case caption (10 px, letter spaced)."""
    lb = QLabel(text.upper())
    lb.setProperty("role", "section")
    lb.setStyleSheet("font-size: 10px; font-weight: 600; letter-spacing: 0.7px;")
    return lb


def heading(text):
    lb = QLabel(text)
    lb.setStyleSheet("font-size: 17px; font-weight: 600;")
    return lb


def mono_label(text="", muted=True, px=12, weight=None):
    lb = QLabel(text)
    lb.setFont(_mono(px))
    if muted:
        lb.setProperty("role", "muted")
    lb.setStyleSheet(mono_css(px, weight) + (f" color: {theme.manager().tokens['muted']};" if muted else ""))
    return lb


class Box(QFrame):
    """A bordered, rounded panel (the prototype's cards)."""

    def __init__(self, margins=16, spacing=10, fill="surface", vertical=True):
        super().__init__()
        self.setObjectName("ProtoBox")
        self._fill = fill
        self.lay = (QVBoxLayout if vertical else QHBoxLayout)(self)
        if isinstance(margins, int):
            margins = (margins,) * 4
        self.lay.setContentsMargins(*margins)
        self.lay.setSpacing(spacing)
        self.retint()

    def retint(self):
        t = theme.manager().tokens
        self.setStyleSheet(f"#ProtoBox {{ background: {t[self._fill]}; border: 1px solid {t['border']}; "
                           f"border-radius: 8px; }}")


# ============================================================================ step rail
class StepRail(QWidget):
    """The prototype's step list: caption, then a row per step with a badge (number, ✓ or !), name and a
    mono sub line."""
    picked = Signal(int)
    ROW = 46

    def __init__(self, title):
        super().__init__()
        self.setObjectName("StepRail")
        self.setFixedWidth(196)
        self.title = title
        self.items = []         # [(name, sub, state)]  state: ok / warn / todo / off
        self.tips = []
        self.current = 0
        self.setMouseTracking(True)
        self._hover = -1

    def set_steps(self, items, tips=None):
        self.items = list(items)
        self.tips = list(tips or [""] * len(self.items))
        self.update()

    def set_current(self, k):
        self.current = k
        self.update()

    def currentRow(self):
        return self.current

    def count(self):
        return len(self.items)

    def _row_rect(self, k):
        return QRectF(8, 38 + k * (self.ROW + 2), self.width() - 16, self.ROW)

    def _at(self, pos):
        for k in range(len(self.items)):
            if self._row_rect(k).contains(QPointF(pos)):
                return k
        return -1

    def mouseMoveEvent(self, ev):
        k = self._at(ev.position().toPoint())
        if k != self._hover:
            self._hover = k
            self.setToolTip(self.tips[k] if 0 <= k < len(self.tips) else "")
            self.update()

    def leaveEvent(self, _ev):
        self._hover = -1
        self.update()

    def mousePressEvent(self, ev):
        k = self._at(ev.position().toPoint())
        if k >= 0:
            self.picked.emit(k)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = theme.manager().tokens
        p.fillRect(self.rect(), QColor(t["sidebar"]))
        p.setPen(QColor(t["border"]))
        p.drawLine(self.width() - 1, 0, self.width() - 1, self.height())
        p.setPen(QColor(t["muted"]))
        f = _ui(10, True)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.7)
        p.setFont(f)
        p.drawText(QRectF(16, 14, self.width() - 24, 16), Qt.AlignmentFlag.AlignVCenter, self.title.upper())
        badges = _BADGE_DARK if theme.manager().dark else _BADGE_LIGHT
        for k, (name, sub, state) in enumerate(self.items):
            r = self._row_rect(k)
            on = k == self.current
            if on or k == self._hover:
                p.setPen(QPen(QColor(t["selection"] if on else t["border"]), 1))
                p.setBrush(QColor(t["surface"] if on else t["hover"]))
                p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
            fg, bg = badges[state]
            b = QRectF(r.left() + 8, r.center().y() - 11, 22, 22)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(bg))
            p.drawRoundedRect(b, 5, 5)
            badge = "✓" if state == "ok" and not on else "!" if state == "warn" else str(k + 1)
            p.setPen(QColor(fg))
            p.setFont(_mono(11, True))
            p.drawText(b, Qt.AlignmentFlag.AlignCenter, badge)
            x = b.right() + 10
            p.setPen(QColor(t["faint" if state == "off" else "text"]))
            p.setFont(_ui(13, weight=QFont.Weight.Medium))
            if sub:
                p.drawText(QRectF(x, r.top() + 6, r.right() - x - 4, 18), Qt.AlignmentFlag.AlignVCenter, name)
                p.setPen(QColor(t["muted"]))
                p.setFont(_mono(11))
                fm = QFontMetrics(p.font())
                p.drawText(QRectF(x, r.top() + 24, r.right() - x - 4, 16), Qt.AlignmentFlag.AlignVCenter,
                           fm.elidedText(sub, Qt.TextElideMode.ElideRight, int(r.right() - x - 4)))
            else:
                p.drawText(QRectF(x, r.top(), r.right() - x - 4, r.height()), Qt.AlignmentFlag.AlignVCenter, name)


# ============================================================================ choice row
class ChoiceRow(QAbstractButton):
    """A bordered row with a radio dot, a label and a mono note on the right (Generate, port roles)."""

    def __init__(self, text, note="", small=False):
        super().__init__()
        self.setText(text)
        self.note = note
        self.small = small
        self.setCheckable(True)
        self.setAutoExclusive(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(260, 30 if self.small else 36)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = theme.manager().tokens
        on = self.isChecked()
        en = self.isEnabled()
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(t["accent" if on else "border"]), 1))
        p.setBrush(QColor(t["accent_soft"] if on else t["surface"]))
        p.drawRoundedRect(r, 6, 6)
        cx, cy = r.left() + 10 + 5.5, r.center().y()
        if on:
            p.setPen(QPen(QColor(t["accent"]), 3.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), 3.75, 3.75)
        else:
            p.setPen(QPen(QColor(t["faint"]), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), 4.75, 4.75)
        p.setPen(QColor(t["text" if en else "faint"]))
        p.setFont(_ui(12 if self.small else 13))
        x = cx + 15
        nw = 0
        if self.note:
            p.setFont(_mono(10 if self.small else 11))
            nw = QFontMetrics(p.font()).horizontalAdvance(self.note)
            p.setPen(QColor(t["muted" if en else "faint"]))
            p.drawText(QRectF(r.right() - 10 - nw, r.top(), nw, r.height()), Qt.AlignmentFlag.AlignVCenter, self.note)
            p.setFont(_ui(12 if self.small else 13))
            p.setPen(QColor(t["text" if en else "faint"]))
        p.drawText(QRectF(x, r.top(), r.right() - x - nw - 16, r.height()), Qt.AlignmentFlag.AlignVCenter, self.text())


# ============================================================================ tiles, chips, segments
class StatTile(QFrame):
    def __init__(self, key, value="", big=True):
        super().__init__()
        self.setObjectName("StatTile")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(11, 9, 11, 9)
        lay.setSpacing(2)
        self.k = QLabel(key)
        self.k.setProperty("role", "muted")
        self.k.setStyleSheet("font-size: 11px;")
        self.v = QLabel(value)
        self.v.setStyleSheet(mono_css(18 if big else 14, 500))
        lay.addWidget(self.k)
        lay.addWidget(self.v)
        self.retint()

    def set(self, value, key=None):
        self.v.setText(str(value))
        if key is not None:
            self.k.setText(key)

    def retint(self):
        t = theme.manager().tokens
        self.setStyleSheet(f"#StatTile {{ background: {t['surface2']}; border-radius: 6px; }}")


def tile_row(keys, big=True):
    """A row of stat tiles; returns (layout, {key: tile})."""
    row = QHBoxLayout()
    row.setSpacing(8)
    tiles = {}
    for k in keys:
        tiles[k] = StatTile(k, "", big)
        row.addWidget(tiles[k], 1)
    return row, tiles


class Chip(QLabel):
    def __init__(self, text="", kind="dim"):
        super().__init__(text)
        self.set(text, kind)

    def set(self, text, kind="dim"):
        self.setText(text)
        fg, bg, bd = role_colors(kind)
        self.setStyleSheet(f"QLabel {{ color: {fg}; background: {bg}; border: 1px solid {bd}; border-radius: 10px; "
                           f"padding: 1px 9px; {mono_css(11)} }}")


class Segmented(QWidget):
    """Joined buttons, one of them on (Schematic / Table, generic binding)."""
    changed = Signal(str)

    def __init__(self, options, small=False):
        super().__init__()
        self.options = list(options)       # [(key, label)]
        self.value = self.options[0][0]
        self.small = small
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._w = []

    def set_value(self, key):
        self.value = key
        self.update()

    def _widths(self):
        fm = QFontMetrics(_ui(12))
        return [fm.horizontalAdvance(lbl) + 20 for _k, lbl in self.options]

    def sizeHint(self):
        return QSize(sum(self._widths()) + 2, 26 if self.small else 28)

    def minimumSizeHint(self):
        return self.sizeHint()

    def mousePressEvent(self, ev):
        x = 1
        for (k, _l), w in zip(self.options, self._widths()):
            if x <= ev.position().x() < x + w:
                if self.isEnabled() and k != self.value:
                    self.value = k
                    self.update()
                    self.changed.emit(k)
                return
            x += w

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = theme.manager().tokens
        h = self.sizeHint().height()
        r = QRectF(0.5, 0.5, sum(self._widths()) + 1, h - 1)
        path = QPainterPath()
        path.addRoundedRect(r, 6, 6)
        p.setClipPath(path)
        p.fillRect(r, QColor(t["surface"]))
        x = 1
        p.setFont(_ui(12))
        for k, (key, lbl) in enumerate(self.options):
            w = self._widths()[k]
            seg = QRectF(x, 0, w, h)
            if key == self.value:
                p.fillRect(seg, QColor(t["primary"] if self.isEnabled() else t["faint"]))
                p.setPen(QColor(t["accent_text"]))
            else:
                p.setPen(QColor(t["text" if self.isEnabled() else "faint"]))
            p.drawText(seg, Qt.AlignmentFlag.AlignCenter, lbl)
            if k:
                p.setPen(QColor(t["border"]))
                p.drawLine(QPointF(x, 0), QPointF(x, h))
            x += w
        p.setClipping(False)
        p.setPen(QPen(QColor(t["border"]), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 6, 6)


# ============================================================================ problems, tabs
class ProblemList(QWidget):
    """Rows of (tag, object, text) coloured by tag: OK, ERROR, WARN, INFO."""
    ROW = 30

    def __init__(self):
        super().__init__()
        self.rows = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_rows(self, rows):
        self.rows = list(rows)
        self.setFixedHeight(max(1, len(self.rows)) * self.ROW + 2)
        self.setToolTip("")
        self.update()

    def texts(self):
        return [f"{a}  {b}  {c}" for a, b, c in self.rows]

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = theme.manager().tokens
        tags = _TAG_DARK if theme.manager().dark else _TAG_LIGHT
        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(outer, 8, 8)
        p.setClipPath(path)
        p.fillRect(outer, QColor(t["surface"]))
        f, fb = _mono(12), _mono(12, True)
        for k, (tag, obj, text) in enumerate(self.rows):
            fg, bg, rule = tags.get(tag, tags["INFO"])
            r = QRectF(0, 1 + k * self.ROW, self.width(), self.ROW)
            p.fillRect(r, QColor(bg))
            p.setPen(QColor(rule))
            p.drawLine(QPointF(0, r.bottom()), QPointF(self.width(), r.bottom()))
            p.setPen(QColor(fg))
            p.setFont(fb)
            p.drawText(QRectF(14, r.top(), 60, r.height()), Qt.AlignmentFlag.AlignVCenter, tag)
            p.setFont(f)
            fm = QFontMetrics(f)
            ow = max(160, min(fm.horizontalAdvance(obj) + 12, 360))
            p.drawText(QRectF(82, r.top(), ow, r.height()), Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(obj, Qt.TextElideMode.ElideRight, ow - 8))
            x = 82 + ow + 12
            p.drawText(QRectF(x, r.top(), self.width() - x - 10, r.height()), Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(text, Qt.TextElideMode.ElideRight, int(self.width() - x - 10)))
        p.setClipping(False)
        p.setPen(QPen(QColor(t["border"]), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(outer, 8, 8)


class TabStrip(QWidget):
    """The prototype's file tabs: mono labels on a grey band, the open one white."""
    changed = Signal(int)

    def __init__(self):
        super().__init__()
        self.labels = []
        self.current = 0
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_tabs(self, labels):
        self.labels = list(labels)
        self.current = min(self.current, max(0, len(self.labels) - 1))
        self.update()

    def count(self):
        return len(self.labels)

    def tabText(self, k):
        return self.labels[k]

    def _rects(self):
        fm = QFontMetrics(_mono(12))
        out, x = [], 8
        for lb in self.labels:
            w = fm.horizontalAdvance(lb) + 24
            out.append(QRectF(x, 6, w, self.height() - 6))
            x += w + 2
        return out

    def mousePressEvent(self, ev):
        for k, r in enumerate(self._rects()):
            if r.contains(ev.position()) and k != self.current:
                self.current = k
                self.update()
                self.changed.emit(k)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = theme.manager().tokens
        p.fillRect(self.rect(), QColor(t["surface2"]))
        p.setPen(QColor(t["border"]))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        p.setFont(_mono(12))
        for k, r in enumerate(self._rects()):
            if k == self.current:
                path = QPainterPath()
                path.moveTo(r.left(), r.bottom() + 1)
                path.lineTo(r.left(), r.top() + 6)
                path.quadTo(r.left(), r.top(), r.left() + 6, r.top())
                path.lineTo(r.right() - 6, r.top())
                path.quadTo(r.right(), r.top(), r.right(), r.top() + 6)
                path.lineTo(r.right(), r.bottom() + 1)
                p.setBrush(QColor(t["surface"]))
                p.setPen(QPen(QColor(t["border"]), 1))
                p.drawPath(path)
            p.setPen(QColor(t["text"]))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.labels[k])


# ============================================================================ port schematic
class Schematic(QWidget):
    """Every core as a box with its ports; each port has a coloured chip saying where it goes.
    cores: [{"inst", "note", "ent", "gen", "ins": [row], "outs": [row]}]
    row: {"key", "name", "wtag", "tag", "to", "kind", "wide"}"""
    picked = Signal(str)
    PITCH, BOX_W, TOP = 30, 290, 40

    def __init__(self):
        super().__init__()
        self.cores = []
        self.sel = None
        self._hits = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)

    def set_data(self, cores, sel=None):
        self.cores = cores
        self.sel = sel
        self.setFixedHeight(self._height())
        self.update()

    def select(self, key):
        self.sel = key
        self.update()

    def _core_h(self, c):
        n = max(len(c["ins"]), len(c["outs"]), 1)
        return 20 + 36 + 3 + n * self.PITCH + 8

    def _height(self):
        if not self.cores:
            return 60
        return 14 + sum(self._core_h(c) for c in self.cores) + 22 * (len(self.cores) - 1) + 14 + 34

    def mousePressEvent(self, ev):
        for r, key in self._hits:
            if r.contains(ev.position()):
                self.sel = key
                self.update()
                self.picked.emit(key)
                return

    def mouseMoveEvent(self, ev):
        on = any(r.contains(ev.position()) for r, _k in self._hits)
        self.setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ArrowCursor)

    def _chip(self, p, r, row, on):
        fg, bg, bd = role_colors(row["kind"])
        t = theme.manager().tokens
        if on:
            p.setPen(QPen(QColor(t["selection"]), 4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), 6, 6)
        pen = QPen(QColor(t["accent"] if on else bd), 1)
        if row["kind"] == "none":
            pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(QColor(bg))
        p.drawRoundedRect(r, 5, 5)
        f9 = _mono(9, True)
        tw = QFontMetrics(f9).horizontalAdvance(row["tag"]) + 8
        tag = QRectF(r.left() + 3, r.center().y() - 7, tw, 14)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(fg))
        p.drawRoundedRect(tag, 6, 6)
        p.setPen(QColor(t["surface"]))
        p.setFont(f9)
        p.drawText(tag, Qt.AlignmentFlag.AlignCenter, row["tag"])
        p.setPen(QColor(fg))
        f = _mono(11)
        p.setFont(f)
        room = r.right() - tag.right() - 12
        p.drawText(QRectF(tag.right() + 6, r.top(), room, r.height()), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(f).elidedText(row["to"], Qt.TextElideMode.ElideRight, int(room)))

    def _chip_w(self, row, room=250):
        f9, f = _mono(9, True), _mono(11)
        return min(250, room, 3 + QFontMetrics(f9).horizontalAdvance(row["tag"]) + 8 + 6
                   + QFontMetrics(f).horizontalAdvance(row["to"]) + 10)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = theme.manager().tokens
        self._hits = []
        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(t["border"]), 1))
        p.setBrush(QColor(t["row_alt"]))
        p.drawRoundedRect(outer, 8, 8)
        W = self.width() - 28
        side = (W - self.BOX_W) / 2
        y = 14.0
        for c in self.cores:
            p.setFont(_mono(12, True))
            p.setPen(QColor(t["text"]))
            fm = QFontMetrics(p.font())
            p.drawText(QPointF(14, y + 13), c["inst"])
            p.setFont(_mono(11))
            p.setPen(QColor(t["muted"]))
            p.drawText(QPointF(14 + fm.horizontalAdvance(c["inst"]) + 10, y + 13), c["note"])
            top = y + 20
            n = max(len(c["ins"]), len(c["outs"]), 1)
            box = QRectF(14 + side, top, self.BOX_W, 36 + 3 + n * self.PITCH + 8)
            p.setPen(QPen(QColor(t["text"]).lighter(140) if theme.manager().dark else QColor("#3A4250"), 1.5))
            p.setBrush(QColor(t["surface"]))
            p.drawRoundedRect(box, 8, 8)
            p.setPen(QColor(t["border"]))
            p.drawLine(QPointF(box.left() + 1, box.top() + 36), QPointF(box.right() - 1, box.top() + 36))
            p.setFont(_mono(12, True))
            p.setPen(QColor(t["text"]))
            ew = QFontMetrics(p.font()).horizontalAdvance(c["ent"])
            gw = QFontMetrics(_mono(10)).horizontalAdvance(c["gen"]) if c["gen"] else 0
            x0 = box.center().x() - (ew + (gw + 10 if gw else 0)) / 2
            p.drawText(QRectF(x0, box.top(), ew + 2, 36), Qt.AlignmentFlag.AlignVCenter, c["ent"])
            if gw:
                p.setFont(_mono(10))
                p.setPen(QColor(t["muted"]))
                p.drawText(QRectF(x0 + ew + 10, box.top(), gw + 2, 36), Qt.AlignmentFlag.AlignVCenter, c["gen"])
            for side_k, rows in (("in", c["ins"]), ("out", c["outs"])):
                for k, row in enumerate(rows):
                    cy = top + self.TOP + k * self.PITCH + 13
                    on = row["key"] == self.sel
                    fg = role_colors(row["kind"])[0]
                    # wire and chip outside the box
                    wire_w = 34
                    if side_k == "in":
                        wx1 = box.left()
                        wx0 = wx1 - wire_w
                        cw = self._chip_w(row, wx0 - 18)
                        chip = QRectF(wx0 - cw, cy - 12, cw, 24)
                    else:
                        wx0 = box.right()
                        wx1 = wx0 + wire_w
                        cw = self._chip_w(row, self.width() - 18 - wx1)
                        chip = QRectF(wx1, cy - 12, cw, 24)
                    p.setPen(QPen(QColor(fg), 3 if row["wide"] else 1.5))
                    p.drawLine(QPointF(wx0, cy), QPointF(wx1, cy))
                    self._chip(p, chip, row, on)
                    self._hits.append((chip, row["key"]))
                    # label inside the box
                    half = self.BOX_W / 2
                    lab = QRectF(box.left() if side_k == "in" else box.left() + half, cy - 13, half, 26)
                    if on:
                        p.fillRect(lab.adjusted(1, 0, -1, 0), QColor(t["accent_soft"]))
                    self._hits.append((lab, row["key"]))
                    f = _mono(11, on)
                    fm = QFontMetrics(f)
                    fw = _mono(10)
                    ww = QFontMetrics(fw).horizontalAdvance(row["wtag"]) if row["wtag"] else 0
                    tri = QPolygonF()
                    if side_k == "in":
                        x = lab.left() + 8
                        tri.append(QPointF(x, cy - 4))
                        tri.append(QPointF(x + 5, cy))
                        tri.append(QPointF(x, cy + 4))
                        p.setPen(Qt.PenStyle.NoPen)
                        p.setBrush(QColor(fg))
                        p.drawPolygon(tri)
                        x += 10
                        p.setFont(f)
                        p.setPen(QColor(t["text"]))
                        p.drawText(QPointF(x, cy + 4), row["name"])
                        if ww:
                            p.setFont(fw)
                            p.setPen(QColor(t["faint"]))
                            p.drawText(QPointF(x + fm.horizontalAdvance(row["name"]) + 5, cy + 4), row["wtag"])
                    else:
                        x = lab.right() - 8
                        tri.append(QPointF(x - 5, cy - 4))
                        tri.append(QPointF(x, cy))
                        tri.append(QPointF(x - 5, cy + 4))
                        p.setPen(Qt.PenStyle.NoPen)
                        p.setBrush(QColor(fg))
                        p.drawPolygon(tri)
                        x -= 10
                        p.setFont(f)
                        p.setPen(QColor(t["text"]))
                        nw = fm.horizontalAdvance(row["name"])
                        p.drawText(QPointF(x - nw, cy + 4), row["name"])
                        if ww:
                            p.setFont(fw)
                            p.setPen(QColor(t["faint"]))
                            p.drawText(QPointF(x - nw - 5 - ww, cy + 4), row["wtag"])
            y = top + box.height() + 22
        # legend
        ly = self.height() - 34
        p.setPen(QColor(t["border"]))
        p.drawLine(QPointF(14, ly), QPointF(self.width() - 14, ly))
        x = 14.0
        p.setFont(_ui(11))
        fm = QFontMetrics(p.font())
        for text, kind in LEGEND:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(role_colors(kind)[0]))
            p.drawRoundedRect(QRectF(x, ly + 13, 9, 9), 4, 4)
            p.setPen(QColor(t["muted"]))
            p.drawText(QPointF(x + 15, ly + 21.5), text)
            x += 15 + fm.horizontalAdvance(text) + 14


LEGEND = []      # filled by ip_editor with translated texts: [(text, kind)]
