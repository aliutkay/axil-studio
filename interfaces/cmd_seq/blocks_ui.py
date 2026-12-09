"""Block editor of the cmd_seq interface: a palette of blocks (the sequencer's own instructions and
blocks made from the project's register maps), a canvas where they are snapped together, and the
assembler program generated from them (blocks.py).

Drag blocks from the palette onto the canvas; a block snaps under another one or into the mouth of a
C block when it is dropped near it. Dragging a block takes the blocks under it along; dropping it on
the palette deletes it. Click an input to change it (white: type, coloured: choose from a menu).
Ctrl+click or a rectangle drawn on the empty canvas selects several blocks; Ctrl+C / X / V / D,
Delete and Ctrl+/ (disable) work on the selection. The middle button (or Space + drag) pans.
"""

import html
import json
import os
import re

import asm2blocks as C
import asm_editor
import blocks as B
import look
import seq_core as S
import seqasm as A
import valfmt as V
from look import tr
from PySide6.QtCore import QEvent, QMimeData, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDrag,
    QFont,
    QFontMetricsF,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QCompleter,
    QFileDialog,
    QFrame,
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

MIME = "application/x-cmdseq-blocks"
CLIP_MIME = "application/x-cmdseq-blocks-clip"
PAD, ROW, SLOT, GAP = 9, 38, 24, 6
NX, NW, NH = 14, 16, 5                 # notch: x, width, depth
ARM, FOOT, MOUTH, HAT = 16, 20, 26, 18
SNAP_DIST = 34
MENU_SLOTS = ("reg", "creg", "cmp", "eq", "alu", "ev", "addr", "field", "flag")
FILTER = "cmd_seq block program (*.seqblocks.json);;All files (*)"
OPEN_FILTER = "Block program or assembler program (*.seqblocks.json *.s *.asm);;All files (*)"

# the dragged stack (drags never leave this process)
DRAG = {}
# the project map of the open sequencer (inputs show the data types of its register map)
CTX = {"pmap": None, "names": set()}


def is_menu(b, key):
    """The input is chosen from a menu (dark pill): register / operator menus, and field values
    of type bool or with value meanings."""
    return B.kind_of(b, key) in MENU_SLOTS or B.value_menu(b, key, CTX["pmap"])


def block_font():
    f = QFont()
    f.setPointSizeF(max(9.0, f.pointSizeF()))
    f.setWeight(QFont.Weight.DemiBold)
    return f


# ================================================================ geometry
class Geo:
    """Layout of one block in its own coordinates: rows (y, height, segments), mouths
    (y, height, inner stack), width and height (without the tab under it)."""

    def __init__(self):
        self.rows, self.mouths, self.w, self.h = [], [], 0.0, 0.0


class Layout:
    """Measures blocks; one per drawing pass (results are cached by block id)."""

    def __init__(self, fm):
        self.fm = fm
        self.cache = {}

    def text_w(self, text):
        return self.fm.horizontalAdvance(text)

    def slot_text(self, b, key):
        v = B.display(b, key)
        if key.startswith("f:") and v == B.KEEP:
            return tr("keep")
        t = B.kind_of(b, key)
        if t == "creg" and v == B.AUTO:
            return tr("auto")
        return v or " "

    @staticmethod
    def tag_text(b, key):
        """The data type tag of a value input ("" for a register, a name or a menu)."""
        if not B.is_typed(b, key) or is_menu(b, key):
            return ""
        v = str(b.params.get(key, "")).strip()
        if B.is_reg(v) or v in CTX["names"] or (key.startswith("f:") and v == B.KEEP):
            return ""
        n, _e = B.literal_value(b, key, CTX["pmap"], CTX["names"])
        if n is None and v and not _e and not V.is_literal(v):
            fmt = B.slot_type(b, key, CTX["pmap"])[0]
            if fmt != "enum":
                return ""                                 # a name of the assembler
        return B.type_label(b, key, CTX["pmap"]) or " "      # any notation: only the ▾

    def row(self, b, text):
        segs, x = [], PAD
        for part in re.split(r"(\{[\w:]+\})", text):
            m = re.fullmatch(r"\{([\w:]+)\}", part)
            if m:
                key = m.group(1)
                t = self.slot_text(b, key)
                menu = is_menu(b, key)
                tag = self.tag_text(b, key)
                tw = (self.text_w(tag) * 0.85 + 18 if tag.strip() else 16) if tag else 0
                w = self.text_w(t) + (26 if menu else 16) + tw
                segs.append(("slot", x, w, t, key, (tag, tw) if tag else None))
                x += w + GAP
            else:
                t = part.strip()
                if t:
                    w = self.text_w(t)
                    segs.append(("text", x, w, t, None, None))
                    x += w + GAP
        return segs, x - GAP + PAD

    def stack_w(self, blocks):
        w = 0
        for b in blocks:
            g = self.measure(b)
            w = max(w, g.w, *[ARM + self.stack_w(inner) for _y, _h, inner in g.mouths] or [0])
        return w

    def stack_h(self, blocks):
        return sum(self.measure(b).h for b in blocks)

    def measure(self, b):
        g = self.cache.get(b.id)
        if g:
            return g
        g = Geo()
        sp = b.spec
        y = HAT if sp.is_hat else 0
        w = 120 if sp.is_hat else NX + NW + 2 * PAD
        rows = sp.rows
        inner = b.mouths()
        if b.kind == "p_writef":
            return self._measure_fields(b, g, w)
        for i, text in enumerate(rows):
            if sp.mouths and i == len(rows) - 1:
                g.rows.append((y, FOOT, []))
                y += FOOT
                continue
            segs, rw = self.row(b, tr(text) if text else "")
            g.rows.append((y, ROW, segs))
            w = max(w, rw)
            y += ROW
            if i < sp.mouths:
                mh = max(MOUTH, self.stack_h(inner[i]))
                g.mouths.append((y, mh, inner[i]))
                y += mh
        g.w, g.h = max(w, ARM + NX + NW + 40 if sp.mouths else w), y
        self.cache[b.id] = g
        return g


    def _measure_fields(self, b, g, w):
        """'write fields of REG': the header row, then one row per bit field (name, value)."""
        head, hw = self.row(b, tr(b.spec.rows[0]))
        r = CTX["pmap"].registers.get(b.params.get("addr", "")) if CTX["pmap"] else None
        word = B.fields_word(b, CTX["pmap"], CTX["names"])
        if word is not None:
            t = f"= 0x{word >> 16:04X}_{word & 0xFFFF:04X}"
            tw = self.text_w(t)
            head.append(("note", hw - PAD + GAP, tw, t, None, None))
            hw += tw + GAP
        g.rows.append((0, ROW, head))
        y, w = ROW, max(w, hw)
        fields = B.writef_fields(r)
        nw = max([self.text_w(f.name) for f in fields] or [0])
        for f in fields:
            segs, rw = self.row(b, "{f:" + f.name + "}")
            segs = [("label", PAD + 10, nw, f.name, None, None)] + [
                (k, x + 10 + nw + GAP, sw, t, key, tag) for k, x, sw, t, key, tag in segs]
            g.rows.append((y, ROW - 8, segs))
            w = max(w, rw + 10 + nw + GAP)
            y += ROW - 8
        g.w, g.h = w, y + (6 if fields else 0)
        self.cache[b.id] = g
        return g


def block_path(b, g):
    """The outline: notch on top (no notch on hats), a tab under it (none under caps), mouths."""
    p = QPainterPath()
    w, h = g.w, g.h
    if b.spec.is_hat:
        p.moveTo(0, HAT)
        p.cubicTo(22, -HAT * 0.35, 78, -HAT * 0.35, 100, HAT)
        p.lineTo(w - 4, HAT)
        p.quadTo(w, HAT, w, HAT + 4)
    else:
        p.moveTo(0, 4)
        p.quadTo(0, 0, 4, 0)
        p.lineTo(NX, 0)
        p.lineTo(NX + 4, NH)
        p.lineTo(NX + NW - 4, NH)
        p.lineTo(NX + NW, 0)
        p.lineTo(w - 4, 0)
        p.quadTo(w, 0, w, 4)
    for my, mh, _ in g.mouths:
        p.lineTo(w, my)
        p.lineTo(ARM + NX + NW, my)
        p.lineTo(ARM + NX + NW - 4, my + NH)
        p.lineTo(ARM + NX + 4, my + NH)
        p.lineTo(ARM + NX, my)
        p.lineTo(ARM + 4, my)
        p.quadTo(ARM, my, ARM, my + 4)
        p.lineTo(ARM, my + mh - 4)
        p.quadTo(ARM, my + mh, ARM + 4, my + mh)
        p.lineTo(ARM + NX, my + mh)
        p.lineTo(ARM + NX + 4, my + mh + NH)
        p.lineTo(ARM + NX + NW - 4, my + mh + NH)
        p.lineTo(ARM + NX + NW, my + mh)
        p.lineTo(w - 4, my + mh)
        p.quadTo(w, my + mh, w, my + mh + 4)
    p.lineTo(w, h - 4)
    p.quadTo(w, h, w - 4, h)
    if not b.spec.is_cap:
        p.lineTo(NX + NW, h)
        p.lineTo(NX + NW - 4, h + NH)
        p.lineTo(NX + 4, h + NH)
        p.lineTo(NX, h)
    p.lineTo(4, h)
    p.quadTo(0, h, 0, h - 4)
    p.closeSubpath()
    return p


class BlockItem(QGraphicsItem):
    def __init__(self, block, geo, font):
        super().__init__()
        self.block, self.geo, self.font = block, geo, font
        self.path = block_path(block, geo)
        self.color = QColor("#A3ACB9" if B.is_off(block) else B.CAT_COLOR.get(block.spec.cat, "#888888"))
        self.active = False
        self.tag = ""
        self.error = ""
        self.selected = False
        tip = tr(block.spec.tip) if block.spec.tip else ""
        if B.is_off(block):
            tip = tr("Disabled: not in the program (Ctrl+/ enables it)") + ("\n\n" + tip if tip else "")
        self.setToolTip(tip)

    def boundingRect(self):
        return self.path.boundingRect().adjusted(-4, -4, 4 + (110 if self.tag else 0), 4)

    def shape(self):
        return self.path

    def set_error(self, text):
        self.error = text
        tip = tr(self.block.spec.tip) if self.block.spec.tip else ""
        self.setToolTip(("✖ " + text + ("\n\n" + tip if tip else "")) if text else tip)
        self.update()

    def paint(self, painter, _opt, _w=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = self.color.darker(125)
        painter.setBrush(self.color)
        if self.active:
            painter.setPen(QPen(QColor("#FFD500"), 4))
        elif self.error:
            painter.setPen(QPen(QColor("#E53935"), 2.5))
        elif self.selected:
            painter.setPen(QPen(dark.darker(140), 2, Qt.PenStyle.DashLine))
        else:
            painter.setPen(QPen(dark, 1))
        painter.drawPath(self.path)
        if self.active and self.tag:
            tf = QFont(self.font)
            tf.setPointSizeF(self.font.pointSizeF() * 0.8)
            painter.setFont(tf)
            w = QFontMetricsF(tf).horizontalAdvance(self.tag) + 12
            top = self.geo.rows[0][0] if self.geo.rows else 0
            h0 = self.geo.rows[0][1] if self.geo.rows else 24
            r = QRectF(self.path.boundingRect().right() + 8, top + h0 / 2 - 9, w, 18)
            painter.setPen(QPen(QColor("#E0B400"), 1))
            painter.setBrush(QColor("#FFF3BF"))
            painter.drawRoundedRect(r, 3, 3)
            painter.setPen(QColor("#6B4F00"))
            painter.drawText(r, Qt.AlignmentFlag.AlignCenter, self.tag)
        painter.setFont(self.font)
        small = QFont(self.font)
        small.setPointSizeF(self.font.pointSizeF() * 0.8)
        small.setWeight(QFont.Weight.Normal)
        for y, h, segs in self.geo.rows:
            cy = y + h / 2
            for kind, x, w, text, key, tag in segs:
                if kind in ("text", "label", "note"):
                    painter.setPen(QColor(255, 255, 255, 200) if kind == "note" else QColor("white"))
                    painter.setFont(small if kind != "text" else self.font)
                    painter.drawText(QRectF(x, y, w + 2, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
                    painter.setFont(self.font)
                    continue
                r = QRectF(x, cy - SLOT / 2, w, SLOT)
                menu = is_menu(self.block, key)
                keep = key.startswith("f:") and str(self.block.params.get(key, "")).strip() == B.KEEP
                if keep:
                    painter.setBrush(self.color.lighter(115))
                    painter.setPen(QPen(QColor("white"), 1, Qt.PenStyle.DashLine))
                    painter.drawRoundedRect(r, 5, 5)
                    painter.setPen(QColor("white"))
                    painter.drawText(r.adjusted(8, 0, -16 if menu else -8, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
                    painter.drawText(r.adjusted(0, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "▾")
                elif menu:
                    painter.setBrush(dark)
                    painter.setPen(QPen(dark.darker(115), 1))
                    painter.drawRoundedRect(r, 5, 5)
                    painter.setPen(QColor("white"))
                    painter.drawText(r.adjusted(8, 0, -16, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
                    painter.drawText(r.adjusted(0, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "▾")
                else:
                    painter.setBrush(QColor("white"))
                    painter.setPen(QPen(dark, 1))
                    painter.drawRoundedRect(r, SLOT / 2, SLOT / 2)
                    tw = tag[1] if tag else 0
                    painter.setPen(QColor("#1E2733"))
                    painter.drawText(r.adjusted(0, 0, -tw, 0), Qt.AlignmentFlag.AlignCenter, text)
                if tag:
                    tr_ = QRectF(r.right() - tag[1] - 2, r.top() + 3, tag[1] - 1, r.height() - 6)
                    painter.setBrush(QColor(self.color.lighter(160)))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawRoundedRect(tr_, 4, 4)
                    painter.setPen(dark.darker(150))
                    painter.setFont(small)
                    painter.drawText(tr_, Qt.AlignmentFlag.AlignCenter, (tag[0] + " ▾").strip())
                    painter.setFont(self.font)

    def slot_rect(self, key):
        for y, h, segs in self.geo.rows:
            for kind, x, w, _t, k, tag in segs:
                if kind == "slot" and k == key:
                    return QRectF(x, y + h / 2 - SLOT / 2, w - (tag[1] if tag else 0), SLOT)
        return None

    def slot_at(self, pos):
        """(input, part) under a point: part "tag" on the data type tag, else "value"."""
        for y, h, segs in self.geo.rows:
            for kind, x, w, _t, key, tag in segs:
                r = QRectF(x, y + h / 2 - SLOT / 2, w, SLOT)
                if kind == "slot" and r.contains(pos):
                    if tag and pos.x() >= r.right() - tag[1] - 2:
                        return key, "tag"
                    return key, "value"
        return None, None


def draw_stack(scene, layout, blocks, x, y, font, items=None, targets=None, lst=None, opacity=1.0):
    """Add the items of a stack at (x, y); collect drop targets (x, y, list, index)."""
    lst = blocks if lst is None else lst
    for i, b in enumerate(blocks):
        if targets is not None:
            targets.append(("at", x, y, lst, i))
        g = layout.measure(b)
        it = BlockItem(b, g, font)
        it.setPos(x, y)
        it.setOpacity(opacity)
        scene.addItem(it)
        if items is not None:
            items[b.id] = it
        for my, _mh, inner in g.mouths:
            draw_stack(scene, layout, inner, x + ARM, y + my, font, items, targets, inner, opacity)
        y += g.h
    if targets is not None:
        targets.append(("at", x, y, lst, len(blocks)))
    return y


def stack_pixmap(blocks, font, scale=1.0):
    scene = QGraphicsScene()
    layout = Layout(QFontMetricsF(font))
    draw_stack(scene, layout, blocks, 0, 0, font)
    rect = scene.itemsBoundingRect()
    pix = QPixmap(max(1, int(rect.width() * scale)), max(1, int(rect.height() * scale)))
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setOpacity(0.85)
    scene.render(p, QRectF(0, 0, pix.width(), pix.height()), rect)
    p.end()
    return pix, rect, layout.stack_h(blocks)


# ================================================================ canvas
class Canvas(QGraphicsView):
    changed = Signal()
    zoomed = Signal(float)

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.ws = B.Workspace()
        self.scene_ = QGraphicsScene(self)
        self.setScene(self.scene_)
        self.setAcceptDrops(True)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.font_ = block_font()
        self.items_, self.targets = {}, []
        self.selected = None               # the block clicked last
        self.sel = set()                   # every selected block
        self.active = None
        self.active_tag = ""
        self.errors = {}
        self._press = None
        self._pan = None
        self._marker = None
        self._editor = None
        self._band = None                  # (start scene point, rectangle item) while selecting
        self._space = False
        self._mouse = None                 # last mouse position in the scene (paste goes there)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)

    # ---- drawing
    def set_workspace(self, ws):
        self.ws = ws
        self.selected = None
        self.sel = set()
        self._rect = None
        self.render()
        self.show_blocks()

    def show_blocks(self):
        """Scroll so that the blocks start at the top left of the view."""
        r = self.scene_.itemsBoundingRect()
        if r.isNull():
            return
        vw = self.viewport().width() / self.transform().m11()
        vh = self.viewport().height() / self.transform().m11()
        self.centerOn(r.left() - 30 + vw / 2, r.top() - 30 + vh / 2)

    def showEvent(self, e):
        super().showEvent(e)
        if not getattr(self, "_shown", False):
            self._shown = True
            self.show_blocks()

    def render(self):
        self._close_editor(commit=False)
        self.scene_.clear()
        self._marker = None
        self.items_, self.targets = {}, []
        layout = Layout(QFontMetricsF(self.font_))
        for s in self.ws.scripts:
            loose = s.hat is None
            if s.blocks and not s.blocks[0].spec.is_hat:
                self.targets.append(("above", s.x, s.y, s.blocks, 0))
            draw_stack(self.scene_, layout, s.blocks, s.x, s.y, self.font_, self.items_, self.targets,
                       opacity=0.55 if loose else 1.0)
        self.layout_ = layout
        self.sel &= set(self.items_)
        for bid, it in self.items_.items():
            it.selected = bid in self.sel
            it.active = bid == self.active
            if it.active and self.active_tag:
                it.prepareGeometryChange()
                it.tag = self.active_tag
            if bid in self.errors:
                it.set_error(self.errors[bid])
        r = self.scene_.itemsBoundingRect().adjusted(-400, -300, 1200, 900).united(QRectF(-200, -200, 1800, 1400))
        self._rect = r if getattr(self, "_rect", None) is None else self._rect.united(r)   # only grows: no jumps
        self.scene_.setSceneRect(self._rect)

    def drawBackground(self, painter, rect):
        t = look.tokens()
        painter.fillRect(rect, QColor(t.get("surface", "#FFFFFF")))
        painter.setPen(QPen(QColor(t.get("border", "#D3DAE6")), 1.6))
        step = 24
        x0 = int(rect.left()) - int(rect.left()) % step
        y0 = int(rect.top()) - int(rect.top()) % step
        y = y0
        while y < rect.bottom():
            x = x0
            while x < rect.right():
                painter.drawPoint(x, y)
                x += step
            y += step

    def set_active(self, bid, tag="", follow=False):
        """The block of the instruction at the PC: a yellow outline and a tag (PC 5); `follow`
        scrolls it into view."""
        if bid == self.active and tag == self.active_tag:
            return
        self.active_tag = tag
        for k in (self.active, bid):
            it = self.items_.get(k)
            if it:
                it.prepareGeometryChange()
                it.active = k == bid
                it.tag = tag if k == bid else ""
                it.update()
        moved = bid != self.active
        self.active = bid
        if follow and moved and bid in self.items_:
            self.ensureVisible(self.items_[bid], 60, 60)

    def set_errors(self, errs):
        self.errors = dict(errs)
        for bid, it in self.items_.items():
            it.set_error(self.errors.get(bid, ""))

    def select(self, bid, center=False, add=False):
        """Select one block (add: toggle it in the selection)."""
        if add and bid is not None:
            self.sel ^= {bid}
            self.selected = bid if bid in self.sel else next(iter(self.sel), None)
        else:
            self.selected = bid
            self.sel = {bid} if bid is not None else set()
        self._paint_selection()
        if center and bid in self.items_:
            self.centerOn(self.items_[bid])

    def select_many(self, ids):
        self.sel = set(ids)
        self.selected = next(iter(self.sel), None) if self.selected not in self.sel else self.selected
        self._paint_selection()

    def _paint_selection(self):
        for k, it in self.items_.items():
            if it.selected != (k in self.sel):
                it.selected = k in self.sel
                it.update()

    # ---- mouse
    def _block_at(self, pos):
        for it in self.items(pos.toPoint()):
            if isinstance(it, BlockItem):
                return it
        return None

    def mousePressEvent(self, e):
        self._close_editor()
        self.setFocus()
        pan = e.button() == Qt.MouseButton.MiddleButton or (e.button() == Qt.MouseButton.LeftButton and self._space)
        if pan:
            self._pan = e.position()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if e.button() == Qt.MouseButton.LeftButton:
            it = self._block_at(e.position())
            ctrl = bool(e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
            if it:
                if ctrl:
                    self.select(it.block.id, add=True)
                    return
                self._press = (it, e.position(), self.mapToScene(e.position().toPoint()))
                if it.block.id not in self.sel:
                    self.select(it.block.id)
                return
            if not ctrl:
                self.select(None)
            sp = self.mapToScene(e.position().toPoint())
            rect = self.scene_.addRect(QRectF(sp, sp), QPen(look.color("accent"), 1, Qt.PenStyle.DashLine),
                                       QBrush(QColor(0, 48, 135, 25)))
            rect.setZValue(2000)
            self._band = (sp, rect, set(self.sel))
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        self._mouse = self.mapToScene(e.position().toPoint())
        if self._press:
            it, p0, sp = self._press
            if (e.position() - p0).manhattanLength() >= 6:
                self._press = None
                self.start_drag(it, sp)
            return
        if self._pan is not None:
            d = e.position() - self._pan
            self._pan = e.position()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - int(d.x()))
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - int(d.y()))
            return
        if self._band:
            sp, rect, base = self._band
            r = QRectF(sp, self._mouse).normalized()
            rect.setRect(r)
            self.select_many(base | {bid for bid, it in self.items_.items()
                                     if r.intersects(it.sceneBoundingRect())})
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._press:
            it, _p0, sp = self._press
            self._press = None
            key, part = it.slot_at(it.mapFromScene(sp))
            if key and part == "tag":
                self.edit_type(it.block, key)
            elif key:
                self.edit_slot(it.block, key)
            else:
                self.select(it.block.id)
            return
        if self._pan is not None:
            self._pan = None
            self.viewport().unsetCursor()
            return
        if self._band:
            self.scene_.removeItem(self._band[1])
            self._band = None
            return
        super().mouseReleaseEvent(e)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1.15 if e.angleDelta().y() > 0 else 1 / 1.15)
            return
        super().wheelEvent(e)

    def zoom(self, f):
        s = self.transform().m11() * f
        if 0.3 <= s <= 3:
            self.scale(f, f)
            self.zoomed.emit(s)

    def set_zoom(self, s):
        self.zoom(max(0.3, min(3.0, s)) / self.transform().m11())

    def fit(self):
        """Every block in view (never larger than 100 %)."""
        r = self.scene_.itemsBoundingRect().adjusted(-30, -30, 30, 30)
        if r.isEmpty():
            return
        vp = self.viewport().rect()
        self.set_zoom(min(1.0, vp.width() / r.width(), vp.height() / r.height()))
        self.centerOn(r.center())

    def keyPressEvent(self, e):
        if self._editor:
            super().keyPressEvent(e)
            return
        K, M = Qt.Key, Qt.KeyboardModifier
        ctrl = bool(e.modifiers() & M.ControlModifier)
        SK = QKeySequence.StandardKey
        if e.key() == K.Key_Space and not e.isAutoRepeat():
            self._space = True
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        elif e.matches(SK.Copy):
            self.copy()
        elif e.matches(SK.Cut):
            self.cut()
        elif e.matches(SK.Paste):
            self.paste()
        elif e.matches(SK.SelectAll):
            self.select_many(b.id for b in self.ws.blocks())
        elif ctrl and e.key() == K.Key_D:
            self.duplicate()
        elif ctrl and e.key() in (K.Key_Slash, K.Key_Comma):
            self.toggle_disabled()
        elif e.key() in (K.Key_Delete, K.Key_Backspace) and self.sel:
            self.delete_selection()
        elif e.key() == K.Key_Escape:
            self.select(None)
        else:
            super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key.Key_Space and not e.isAutoRepeat():
            self._space = False
            self.viewport().unsetCursor()
            return
        super().keyReleaseEvent(e)

    # ---- selection: copy, paste, delete, disable
    def top_selection(self):
        """The selected blocks in program order, without those inside another selected block."""
        out = []

        def walk(lst, inside):
            for b in lst:
                pick = b.id in self.sel and not inside
                if pick:
                    out.append(b)
                for m in b.mouths():
                    walk(m, inside or pick)
        for s in self.ws.scripts:
            walk(s.blocks, False)
        return out

    def copy(self):
        blocks = self.top_selection()
        if not blocks:
            return 0
        mime = QMimeData()
        mime.setData(CLIP_MIME, json.dumps([b.to_dict() for b in blocks]).encode())
        mime.setText("\n".join(B.block_text(b, tr) for b in blocks))
        QApplication.clipboard().setMimeData(mime)
        self.owner.notify(tr("{0} block(s) copied").format(len(blocks)))
        return len(blocks)

    def cut(self):
        if self.copy():
            self.delete_selection()

    @staticmethod
    def clipboard_blocks():
        mime = QApplication.clipboard().mimeData()
        if mime is None or not mime.hasFormat(CLIP_MIME):
            return []
        try:
            return [B.Block.from_dict(d) for d in json.loads(bytes(mime.data(CLIP_MIME)).decode())]
        except (ValueError, KeyError, TypeError):
            return []

    def paste(self, blocks=None, at=None):
        """Paste under the selected block when it fits there, else as a new stack at the mouse."""
        stack = blocks if blocks is not None else self.clipboard_blocks()
        if not stack:
            return False
        stack = [b if not (b.spec.is_hat and b.kind == "start") else B.Block("sub") for b in stack]
        where = self.ws.find(self.selected) if self.selected is not None and at is None else None
        if where and not stack[0].spec.is_hat:
            lst, i = where
            if self.ws.insert(stack, lst, i + 1):
                return self._pasted(stack)
        if at is None:
            at = self._mouse if self._mouse is not None and self.viewport().rect().contains(
                self.mapFromScene(self._mouse)) else self.mapToScene(self.viewport().rect().center())
            if where:
                it = self.items_.get(self.selected)
                at = it.sceneBoundingRect().topRight() + QPointF(30, 0) if it else at
        if len(stack) > 1 and any(b.spec.is_hat for b in stack[1:]) or any(b.spec.is_cap for b in stack[:-1]):
            y = at.y()
            for b in stack:
                self.ws.add_script([b], at.x(), y)
                y += 60
        else:
            self.ws.add_script(stack, at.x(), at.y())
        return self._pasted(stack)

    def _pasted(self, stack):
        self.render()
        self.select_many(b.id for b in stack)
        self.selected = stack[0].id
        self.changed.emit()
        self.owner.notify(tr("{0} block(s) pasted").format(len(stack)))
        return True

    def duplicate(self, b=None):
        blocks = [b] if b is not None else self.top_selection()
        if not blocks:
            return
        if b is not None:
            self.select(b.id)
        self.selected = blocks[-1].id
        self.paste([x.copy() for x in blocks])

    def delete_selection(self):
        for b in self.top_selection():
            self.ws.delete(b.id)
        self.sel, self.selected = set(), None
        self.render()
        self.changed.emit()

    def toggle_disabled(self, blocks=None):
        blocks = blocks or self.top_selection()
        if not blocks:
            return
        off = not all(B.is_off(b) for b in blocks)
        for b in blocks:
            if off:
                b.params[B.OFF] = True
            else:
                b.params.pop(B.OFF, None)
        self.render()
        self.changed.emit()

    def copy_assembly(self):
        """The generated lines of the selected blocks, as text."""
        ids = {x.id for b in self.top_selection() for x in b.walk()}
        prog = self.owner.prog
        lines = [t for t, bid in (prog.lines if prog else []) if bid in ids]
        if not lines:
            self.owner.notify(tr("These blocks are not in the program (not under a start or subroutine block)"))
            return
        QApplication.clipboard().setText("\n".join(lines) + "\n")
        self.owner.notify(tr("{0} assembler line(s) copied").format(len(lines)))

    def split_fields(self, b):
        where = self.ws.find(b.id)
        new = B.split_fields(b, CTX["pmap"])
        if not where or not new:
            return
        lst, i = where
        lst[i:i + 1] = new
        self.render()
        self.select_many(x.id for x in new)
        self.changed.emit()

    # ---- drag and drop
    def start_drag(self, it, scene_pos):
        b = it.block
        lst, i = self.ws.find(b.id)
        script = self.ws.script_of(lst)
        whole = script is not None and i == 0
        restore = (lst, i, (script.x, script.y) if whole else None)
        top_left = it.scenePos()
        stack = self.ws.detach(b.id)
        self.render()
        hot = scene_pos - top_left
        ok = self.run_drag(stack, hot, "canvas")
        if not ok:
            lst, i, xy = restore
            if xy:
                self.ws.add_script(stack, *xy)
            else:
                lst[i:i] = stack
        DRAG.pop("stack", None)
        self.render()
        self.changed.emit()

    def run_drag(self, stack, hot, source):
        """QDrag with the stack; True when someone took it (canvas or palette)."""
        z = self.transform().m11() if source == "canvas" else 1.0
        pix, _rect, h = stack_pixmap(stack, self.font_, z)
        DRAG.update(stack=stack, hot=hot, height=h, source=source)
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(MIME, b"1")
        drag.setMimeData(mime)
        drag.setPixmap(pix)
        drag.setHotSpot((hot * z).toPoint())
        return drag.exec(Qt.DropAction.MoveAction) != Qt.DropAction.IgnoreAction

    def find_target(self, stack, top_left, height):
        if not stack or stack[0].spec.is_hat:
            return None
        best, best_d = None, SNAP_DIST
        for t in self.targets:
            kind, x, y, lst, i = t
            if kind == "above":
                if stack[-1].spec.is_cap:
                    continue
                d = (QPointF(x, y - height) - top_left).manhattanLength()
            else:
                if not self.ws.can_insert(stack, lst, i):
                    continue
                d = (QPointF(x, y) - top_left).manhattanLength()
            if d < best_d:
                best, best_d = t, d
        return best

    def drop_stack(self, stack, top_left, height):
        """Put a dragged stack down: snapped to the nearest place, else a new script."""
        t = self.find_target(stack, top_left, height)
        if t is None:
            self.ws.add_script(stack, top_left.x(), top_left.y())
        elif t[0] == "above":
            _k, x, y, lst, _i = t
            script = self.ws.script_of(lst)
            lst[0:0] = stack
            script.x, script.y = x, y - height
        else:
            _k, _x, _y, lst, i = t
            self.ws.insert(stack, lst, i)
        self.select(stack[0].id)
        self.selected = stack[0].id

    def _drag_ok(self, e):
        return e.mimeData().hasFormat(MIME) and DRAG.get("stack")

    def dragEnterEvent(self, e):
        if self._drag_ok(e):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if not self._drag_ok(e):
            e.ignore()
            return
        e.acceptProposedAction()
        top_left = self.mapToScene(e.position().toPoint()) - DRAG["hot"]
        t = self.find_target(DRAG["stack"], top_left, DRAG["height"])
        self._show_marker(t)

    def dragLeaveEvent(self, e):
        self._show_marker(None)

    def dropEvent(self, e):
        if not self._drag_ok(e):
            e.ignore()
            return
        self._show_marker(None)
        top_left = self.mapToScene(e.position().toPoint()) - DRAG["hot"]
        self.drop_stack(DRAG["stack"], top_left, DRAG["height"])
        DRAG.pop("stack", None)
        e.setDropAction(Qt.DropAction.MoveAction)
        e.accept()
        self.render()
        self.changed.emit()

    def _show_marker(self, t):
        if self._marker is not None:
            self.scene_.removeItem(self._marker)
            self._marker = None
        if t is None:
            return
        kind, x, y, _lst, _i = t
        y = y - 3 if kind == "above" else y
        self._marker = self.scene_.addRect(QRectF(x, y - 3, 160, 6), QPen(Qt.PenStyle.NoPen), QBrush(QColor(0, 0, 0, 90)))
        self._marker.setZValue(1000)

    # ---- inputs
    def edit_slot(self, b, key):
        kind = B.kind_of(b, key)
        it = self.items_.get(b.id)
        if it is None:
            return
        rect = it.slot_rect(key)
        vr = self.mapFromScene(it.mapToScene(rect)).boundingRect()
        if kind in MENU_SLOTS or (kind == "fval" and self.owner.has_value_menu(b, key)):
            menu = self.owner.slot_menu(b, key, self)
            if menu is None:
                return
            act = menu.exec(self.viewport().mapToGlobal(vr.bottomLeft()))
            if act is not None and act.data() is not None:
                if act.data() == "__text__":
                    self.text_editor(b, key, vr)
                    return
                if isinstance(act.data(), tuple):
                    B.set_type(b, key, act.data()[1] or None, CTX["pmap"], CTX["names"])
                    self.render()
                    self.changed.emit()
                    return
                self.set_param(b, key, act.data())
            return
        self.text_editor(b, key, vr)

    def edit_type(self, b, key):
        it = self.items_.get(b.id)
        if it is None:
            return
        rect = it.slot_rect(key)
        vr = self.mapFromScene(it.mapToScene(rect)).boundingRect()
        menu = self.owner.type_menu(b, key, self)
        act = menu.exec(self.viewport().mapToGlobal(vr.bottomRight()))
        if act is not None and act.data() is not None:
            B.set_type(b, key, act.data() or None, CTX["pmap"], CTX["names"])
            self.render()
            self.changed.emit()

    def arrange(self):
        """Scripts side by side from the left (after a conversion)."""
        layout = Layout(QFontMetricsF(self.font_))
        x = 40
        for s in self.ws.scripts:
            s.x, s.y = x, 40
            x += layout.stack_w(s.blocks) + 70
        self.render()
        self.show_blocks()

    def text_editor(self, b, key, vr):
        self._close_editor()
        ed = QLineEdit(self.viewport())
        ed.setText(str(b.params.get(key, "")))
        ed.setGeometry(vr.adjusted(-2, -2, 60, 2))
        ed.setFont(self.font_)
        words = self.owner.completions(b, key)
        if words:
            comp = QCompleter(words, ed)
            comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            ed.setCompleter(comp)
        ed.selectAll()
        ed.show()
        ed.setFocus()
        self._editor = (ed, b, key)
        ed.returnPressed.connect(lambda: self._close_editor(True))
        ed.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if self._editor and obj is self._editor[0]:
            if ev.type() == ev.Type.KeyPress and ev.key() == Qt.Key.Key_Escape:
                self._close_editor(commit=False)
                return True
            if ev.type() == ev.Type.FocusOut:
                comp = obj.completer()
                if not (comp and comp.popup().isVisible()):
                    self._close_editor(True)
        return super().eventFilter(obj, ev)

    def _close_editor(self, commit=True):
        if not self._editor:
            return
        ed, b, key = self._editor
        self._editor = None
        text = ed.text().strip()
        ed.removeEventFilter(self)
        ed.hide()
        ed.deleteLater()
        if commit and text != str(b.params.get(key, "")):
            self.set_param(b, key, text)

    def set_param(self, b, key, value):
        b.params[key] = value
        if b.kind == "p_writef" and key == "addr":
            B.fill_fields(b, CTX["pmap"])
        self.render()
        self.changed.emit()

    # ---- context menu
    def contextMenuEvent(self, e):
        it = self._block_at(QPointF(e.pos()))
        self._mouse = self.mapToScene(e.pos())
        menu = QMenu(self)
        SK = QKeySequence.StandardKey

        def act(text, slot, keys=None, enabled=True):
            a = menu.addAction(text, slot)
            if keys is not None:
                a.setShortcut(QKeySequence(keys))
                a.setShortcutVisibleInContextMenu(True)
            a.setEnabled(enabled)
            return a
        paste_ok = bool(self.clipboard_blocks())
        if it:
            b = it.block
            if b.id not in self.sel:
                self.select(b.id)
            many = len(self.top_selection()) > 1
            act(tr("Copy"), self.copy, SK.Copy)
            act(tr("Cut"), self.cut, SK.Cut)
            act(tr("Paste below"), self.paste, SK.Paste, paste_ok)
            act(tr("Duplicate"), self.duplicate, "Ctrl+D")
            menu.addSeparator()
            act(tr("Copy as assembly"), self.copy_assembly)
            if b.kind == "p_writef" and not many:
                act(tr("Split into single field writes"), lambda: self.split_fields(b))
            if "cnt" in b.spec.slots and not many:
                sub = menu.addMenu(tr("Counter register"))
                cur = str(b.params.get("cnt", B.AUTO))
                for r in [B.AUTO] + B.USER_REGS:
                    a = sub.addAction(tr("auto") if r == B.AUTO else r, lambda r=r: self.set_param(b, "cnt", r))
                    a.setCheckable(True)
                    a.setChecked(r == cur)
            act(tr("Enable") if all(B.is_off(x) for x in self.top_selection()) else tr("Disable"),
                self.toggle_disabled, "Ctrl+/")
            menu.addSeparator()
            act(tr("Delete"), self.delete_selection, SK.Delete)
        else:
            act(tr("Paste"), lambda: self.paste(at=self._mouse), SK.Paste, paste_ok)
            act(tr("Select all"), lambda: self.select_many(x.id for x in self.ws.blocks()), SK.SelectAll)
            act(tr("Clean up blocks"), self.clean_up)
            menu.addSeparator()
            act(tr("Zoom in"), lambda: self.zoom(1.2))
            act(tr("Zoom out"), lambda: self.zoom(1 / 1.2))
            act(tr("Actual size"), self.resetTransform)
        menu.exec(e.globalPos())

    def _delete(self, b):
        self.ws.delete(b.id)
        self.render()
        self.changed.emit()

    def clean_up(self):
        y = 40
        layout = Layout(QFontMetricsF(self.font_))
        for s in sorted(self.ws.scripts, key=lambda s: (s.hat is None, s.hat is not None and s.hat.kind != "start", s.y)):
            s.x, s.y = 40, y
            y += layout.stack_h(s.blocks) + 40
        self.render()
        self.changed.emit()


# ================================================================ palette
class Palette(QGraphicsView):
    def __init__(self, canvas):
        super().__init__()
        self.canvas = canvas
        self.scene_ = QGraphicsScene(self)
        self.setScene(self.scene_)
        self.setAcceptDrops(True)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.font_ = block_font()
        self.sections = {}
        self._press = None
        self.items_ = []
        self.groups = []
        self.folded = set()
        self.pal = []
        self.titles = True
        self.empty = ""

    def fill(self, pal, empty="", titles=True):
        """pal: [(category, items)] (blocks.palette); a register row ("sub", text, tip, name)
        folds its blocks in and out when clicked. `titles`: a heading over each category."""
        self.pal, self.empty, self.titles = pal, empty, titles
        self.scene_.clear()
        self.sections, self.items_, self.groups = {}, [], []
        layout = Layout(QFontMetricsF(self.font_))
        titles = {c: t for c, t, _ in B.CATEGORIES}
        y = 10
        hf = QFont(self.font_)
        hf.setPointSizeF(hf.pointSizeF() + 1)
        muted = look.color("muted")
        for cat, items in pal:
            self.sections[cat] = y
            if self.titles:
                t = QGraphicsSimpleTextItem(tr(titles[cat]))
                t.setFont(hf)
                t.setBrush(look.color("text"))
                t.setPos(12, y)
                self.scene_.addItem(t)
                y += 30
            folded = False
            indent = 14
            for item in items:
                if isinstance(item, tuple):
                    sub = item[0] == "sub"
                    if sub:
                        name = item[3] if len(item) > 3 else item[1]
                        folded = (cat, name) in self.folded
                        h = self._group_row(item, name, folded, y)
                        if len(item) > 2 and item[2]:
                            h.setToolTip(item[2])
                        self.groups.append((h, (cat, name)))
                        y += 30
                        indent = 30
                        continue
                    else:
                        folded = False
                        h = QGraphicsSimpleTextItem(tr(item[1]))
                        h.setBrush(muted)
                    h.setPos(14, y + 4)
                    self.scene_.addItem(h)
                    y += 26
                    continue
                if folded:
                    continue
                g = layout.measure(item)
                it = BlockItem(item, g, self.font_)
                it.setPos(indent, y)
                self.scene_.addItem(it)
                self.items_.append(it)
                y += g.h + 14
            y += 18
        if empty and not self.items_:
            t = QGraphicsSimpleTextItem(empty)
            t.setBrush(muted)
            t.setPos(14, y)
            self.scene_.addItem(t)
            y += 30
        r = self.scene_.itemsBoundingRect()
        self.scene_.setSceneRect(QRectF(0, 0, r.right() + 20, y + 300))

    def _group_row(self, item, name, folded, y):
        """A register row: chevron, name, offset and access (coloured) on the right; a click
        folds its blocks."""
        right = max(240, self.viewport().width() - 14)
        row = QGraphicsRectItem(0, y, right + 14, 28)
        row.setPen(QPen(Qt.PenStyle.NoPen))
        row.setBrush(QColor(0, 0, 0, 1))                 # clickable everywhere
        row.setCursor(Qt.CursorShape.PointingHandCursor)
        self.scene_.addItem(row)
        muted = look.color("muted")
        mono = look.mono_font(-1)
        chev = QGraphicsSimpleTextItem("▸" if folded else "▾", row)
        chev.setBrush(muted)
        chev.setPos(12, y + 6)
        bold = QFont(mono)
        bold.setBold(True)
        t = QGraphicsSimpleTextItem(name, row)
        t.setFont(bold)
        t.setBrush(look.color("text"))
        t.setPos(28, y + 6)
        if len(item) > 5:
            acc = QGraphicsSimpleTextItem(item[5], row)
            f = QFont(mono)
            f.setBold(True)
            acc.setFont(f)
            acc.setBrush(QColor(ACCESS_COLORS.get(item[5], "#667085")))
            aw = QFontMetricsF(f).horizontalAdvance(item[5])
            acc.setPos(right - aw, y + 6)
            off = QGraphicsSimpleTextItem(item[4], row)
            off.setFont(mono)
            off.setBrush(muted)
            off.setPos(right - 34 - QFontMetricsF(mono).horizontalAdvance(item[4]), y + 6)
        return row

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.groups and abs(e.size().width() - e.oldSize().width()) > 2:
            v = self.verticalScrollBar().value()
            self.fill(self.pal, self.empty, self.titles)
            self.verticalScrollBar().setValue(v)

    def fold(self, key, folded=None):
        folded = key not in self.folded if folded is None else folded
        if folded:
            self.folded.add(key)
        else:
            self.folded.discard(key)
        v = self.verticalScrollBar().value()
        self.fill(self.pal, self.empty, self.titles)
        self.verticalScrollBar().setValue(v)

    def drawBackground(self, painter, rect):
        painter.fillRect(rect, look.color("surface2"))

    def scroll_to(self, cat):
        if cat in self.sections:
            self.verticalScrollBar().setValue(int(self.sections[cat] * self.transform().m11()))

    def mousePressEvent(self, e):
        under = self.items(e.position().toPoint())
        for h, key in self.groups:
            if h in under or any(i.parentItem() is h for i in under):
                self.fold(key)
                return
        it = next((i for i in under if isinstance(i, BlockItem)), None)
        self._press = (it, e.position(), self.mapToScene(e.position().toPoint())) if it else None

    def mouseMoveEvent(self, e):
        if self._press and (e.position() - self._press[1]).manhattanLength() >= 4:
            it, _p, sp = self._press
            self._press = None
            stack = [it.block.copy()]
            hot = sp - it.scenePos()
            self.canvas.run_drag(stack, hot, "palette")
            DRAG.pop("stack", None)

    def mouseReleaseEvent(self, e):
        self._press = None

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME) and DRAG.get("source") == "canvas":
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasFormat(MIME) and DRAG.get("source") == "canvas":
            DRAG.pop("stack", None)                 # dropped on the palette: deleted
            e.setDropAction(Qt.DropAction.MoveAction)
            e.accept()
        else:
            e.ignore()


COUNT_ROLE = Qt.ItemDataRole.UserRole + 1
ACCESS_COLORS = {"RW": "#2E6FD8", "RO": "#667085", "WO": "#B54708", "W1C": "#B42318", "RW1C": "#B42318"}


def count_blocks(items):
    return sum(1 for it in items if not isinstance(it, tuple))


class CountDelegate(QStyledItemDelegate):
    """A rail row with its number of blocks on the right."""

    def paint(self, painter, opt, index):
        super().paint(painter, opt, index)
        n = index.data(COUNT_ROLE)
        if n:
            painter.save()
            painter.setPen(look.color("muted"))
            painter.drawText(QRectF(opt.rect).adjusted(0, 0, -8, 0),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, n)
            painter.restore()


def search_icon():
    pix = QPixmap(16, 16)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(look.color("muted"), 1.6))
    p.drawEllipse(QRectF(2.5, 2.5, 8, 8))
    p.drawLine(QPointF(9.5, 9.5), QPointF(13.5, 13.5))
    p.end()
    return QIcon(pix)


class CountTab(QPushButton):
    """An underlined tab with a count badge (the kinds of blocks of the Project category)."""

    def __init__(self, text):
        super().__init__(text)
        self.title = text
        self.count = ""
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)

    def set_count(self, n):
        self.count = str(n)
        self.updateGeometry()
        self.update()

    def _fonts(self):
        f = QFont(self.font())
        f.setBold(self.isChecked())
        small = QFont(self.font())
        small.setPointSizeF(self.font().pointSizeF() * 0.85)
        return f, small

    def sizeHint(self):
        f, small = self._fonts()
        w = QFontMetricsF(f).horizontalAdvance(self.title) + 2
        if self.count:
            w += 6 + QFontMetricsF(small).horizontalAdvance(self.count) + 10
        return QSize(int(w) + 2, 30)

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f, small = self._fonts()
        on = self.isChecked()
        accent, muted = look.color("accent"), look.color("muted")
        p.setFont(f)
        p.setPen(accent if on else (look.color("text") if self.underMouse() else muted))
        tw = QFontMetricsF(f).horizontalAdvance(self.title)
        h = self.height() - 2
        p.drawText(QRectF(0, 0, tw + 2, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.title)
        if self.count:
            cw = QFontMetricsF(small).horizontalAdvance(self.count) + 10
            r = QRectF(tw + 8, h / 2 - 8, cw, 16)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(look.color("accent_soft") if on else look.color("surface2"))
            p.drawRoundedRect(r, 8, 8)
            p.setFont(small)
            p.setPen(accent if on else muted)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.count)
        if on:
            p.fillRect(QRectF(0, self.height() - 2, self.width(), 2), accent)
        p.end()


class ZoomBox(QFrame):
    """− 100 % + Fit, floating at the bottom right of the canvas."""

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.setObjectName("Floating")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.pct = QLabel("100%")
        self.pct.setFont(look.mono_font(-2))
        self.pct.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pct.setFixedWidth(44)
        lay.addWidget(icon_button("−", lambda: canvas.zoom(1 / 1.2), tr("Zoom out")))
        lay.addWidget(self.pct)
        lay.addWidget(icon_button("+", lambda: canvas.zoom(1.2), tr("Zoom in")))
        fit = icon_button(tr("Fit"), canvas.fit, tr("Show every block"))
        fit.setStyleSheet("font-size: 12px")
        lay.addWidget(fit)
        canvas.zoomed.connect(lambda s: self.pct.setText(f"{round(s * 100)}%"))
        canvas.viewport().installEventFilter(self)
        self.adjustSize()

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Resize:
            self.adjustSize()
            vp = self.canvas.viewport()
            self.move(vp.width() - self.width() - 12, vp.height() - self.height() - 12)
        return False


def menu_button(text, menu):
    """A toolbar button that opens a menu (File ▾, Edit ▾)."""
    b = QToolButton()
    b.setText(text + "  ▾")
    b.setMenu(menu)
    b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    b.setProperty("variant", "ghost")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def icon_button(text, slot, tip):
    b = QToolButton()
    b.setText(text)
    b.setToolTip(tip)
    b.setProperty("variant", "icon")
    b.setAutoRaise(True)
    b.clicked.connect(slot)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def block_words(b):
    """The text a palette search looks in: the block's text and its register / field names."""
    words = [B.block_text(b, tr), b.spec.rows[0]]
    words += [str(b.params.get(k, "")) for k in ("addr", "field")]
    words += [k[2:] for k in b.params if k.startswith("f:")]
    return " ".join(words).lower()


def filter_items(items, q):
    """Palette items whose text has q; a register row that matches keeps all its blocks."""
    out, group, keep_all = [], None, False
    for it in items:
        if isinstance(it, tuple):
            if it[0] == "sub":
                group = [it]
                keep_all = q in (it[1] + " " + (it[2] if len(it) > 2 else "")).lower()
            else:
                out.append(it)
                group = None
            continue
        if keep_all or q in block_words(it):
            if group:
                out += group
                group = None
            out.append(it)
    return [x for x in out if not (isinstance(x, tuple) and x[0] == "header")] if any(
        isinstance(x, B.Block) for x in out) else []


def dot_icon(color):
    pix = QPixmap(16, 16)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(QPen(QColor(color).darker(125), 1))
    p.drawRoundedRect(QRectF(4, 4, 9, 9), 2, 2)
    p.end()
    return QIcon(pix)


# ================================================================ the tab
class BlocksTab(QWidget):
    """The Blocks tab: toolbar, categories, palette, canvas and the generated program."""
    to_program = Signal(bool)          # True: load and run as well
    path_changed = Signal(str)
    want_program = Signal()            # convert the program editor's text (convert_text)
    message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.pmap = B.ProjectMap()
        self.syms = {}
        self.imem_aw, self.dmem_aw = 9, 8
        self.path = ""
        self.modified = False
        self.prog = None
        self.asm_ok = False
        self.inst = None                   # IP whose blocks the Project category shows
        self.mode = "all"                  # its kind of blocks (blocks.MODES)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.io_buttons = []
        self.btn_send = look.button(tr("Send to Code") + "  →", None, lambda: self.to_program.emit(False),
                                    tr("Open these blocks as text in the Code view and assemble them"))
        self.btn_run = look.button(tr("Load & Run").replace("&", "&&"), "primary", lambda: self.to_program.emit(True),
                                   tr("Write the code into the device and start it"))
        self.io_buttons.append(self.btn_run)
        self.file_lbl = QLabel("")
        self.file_lbl.setFont(look.mono_font(-1))
        self.file_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.canvas = Canvas(self)
        file_menu = QMenu(self)
        file_menu.addAction(tr("New"), self.new)
        file_menu.addAction(tr("Open…"), self.open)
        file_menu.addSeparator()
        file_menu.addAction(tr("Save"), self.save)
        file_menu.addAction(tr("Save as…"), self.save_as)
        edit_menu = QMenu(self)
        SK = QKeySequence.StandardKey
        for entry in ((tr("Undo"), self.undo, SK.Undo), (tr("Redo"), self.redo, SK.Redo), None,
                      (tr("Cut"), self.canvas.cut, SK.Cut), (tr("Copy"), self.canvas.copy, SK.Copy),
                      (tr("Paste"), self.canvas.paste, SK.Paste),
                      (tr("Duplicate"), self.canvas.duplicate, "Ctrl+D"),
                      (tr("Disable / enable"), self.canvas.toggle_disabled, "Ctrl+/"),
                      (tr("Delete"), self.canvas.delete_selection, SK.Delete), None,
                      (tr("Select all"), lambda: self.canvas.select_many(b.id for b in self.canvas.ws.blocks()),
                       SK.SelectAll),
                      (tr("Copy as assembly"), self.canvas.copy_assembly, None),
                      (tr("Clean up blocks"), self.canvas.clean_up, None)):
            if entry is None:
                edit_menu.addSeparator()
                continue
            text, slot, keys = entry
            a = edit_menu.addAction(text, slot)
            if keys is not None:
                a.setShortcut(QKeySequence(keys))
                a.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(1)
        split.setObjectName("Flat")
        # ---- category rail
        rail = QFrame()
        rail.setObjectName("Panel")
        rl0 = QVBoxLayout(rail)
        rl0.setContentsMargins(6, 10, 6, 6)
        rl0.setSpacing(4)
        cap = look.label(tr("Categories").upper(), "section")
        cap.setContentsMargins(8, 0, 0, 4)
        rl0.addWidget(cap)
        self.cats = QListWidget()
        self.cats.setObjectName("Rail")
        self.cats.setSpacing(1)
        self.cats.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rl0.addWidget(self.cats, 1)
        rail.setFixedWidth(150)
        self.palette = Palette(self.canvas)
        self.palette.setFrameShape(QFrame.Shape.NoFrame)
        self.palette.setMinimumWidth(250)
        self._fill_categories()
        self.cats.itemClicked.connect(self._category_clicked)
        split.addWidget(rail)

        # ---- palette: search; for Project the IP and the kind of block
        self.cat = "project"               # the category the palette shows
        side = QFrame()
        side.setObjectName("Side")
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        head = QFrame()
        head.setObjectName("PanelHead")
        hl = QVBoxLayout(head)
        hl.setContentsMargins(10, 10, 10, 10)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search all blocks, registers, fields"))
        self.search.setClearButtonEnabled(True)
        self.search.addAction(search_icon(), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setToolTip("Ctrl+F")
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self.refill)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        hl.addWidget(self.search)
        sl.addWidget(head)
        self.proj_box = QFrame()
        self.proj_box.setObjectName("PanelHead")
        pl = QVBoxLayout(self.proj_box)
        pl.setContentsMargins(10, 8, 10, 0)
        pl.setSpacing(6)
        self.ip_box = QComboBox()
        self.ip_box.setToolTip(tr("IP whose register blocks are shown"))
        self.ip_box.activated.connect(lambda _i: self.show_ip(self.ip_box.currentData()))
        self.ip_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.ip_base = look.label("", "muted")
        self.ip_base.setFont(look.mono_font(-1))
        pl.addLayout(look.hline(look.label(tr("IP"), "section"), self.ip_box, self.ip_base, stretch=False))
        tabs = QHBoxLayout()
        tabs.setSpacing(14)
        self.mode_group = QButtonGroup(self)
        self.mode_btns = {}
        for mode, text in B.MODE_TITLES:
            b = CountTab(tr(text))
            b.setChecked(mode == "all")
            b.clicked.connect(lambda _c=False, m=mode: self.set_mode(m))
            self.mode_group.addButton(b)
            self.mode_btns[mode] = b
            tabs.addWidget(b)
        tabs.addStretch(1)
        pl.addLayout(tabs)
        sl.addWidget(self.proj_box)
        sl.addWidget(self.palette, 1)
        split.addWidget(side)

        # ---- canvas with its bar and zoom
        mid = QFrame()
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("PanelHead")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(12, 5, 8, 5)
        bl.setSpacing(6)
        bl.addWidget(self.file_lbl)
        bl.addStretch(1)
        for w in (menu_button(tr("File"), file_menu), menu_button(tr("Edit"), edit_menu)):
            bl.addWidget(w)
        bl.addWidget(icon_button("↶", self.undo, tr("Undo (Ctrl+Z)")))
        bl.addWidget(icon_button("↷", self.redo, tr("Redo (Ctrl+Shift+Z)")))
        vline = QFrame()
        vline.setFrameShape(QFrame.Shape.VLine)
        vline.setStyleSheet(f"color: {look.tokens().get('border', '#D3DAE6')}")
        bl.addWidget(vline)
        bl.addWidget(self.btn_send)
        bl.addWidget(self.btn_run)
        ml.addWidget(bar)
        self.canvas.setFrameShape(QFrame.Shape.NoFrame)
        ml.addWidget(self.canvas, 1)
        self.zoom_box = ZoomBox(self.canvas)
        split.addWidget(mid)

        # ---- code preview
        right = QFrame()
        right.setObjectName("Panel")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        ph = QFrame()
        ph.setObjectName("PanelHead")
        phl = QHBoxLayout(ph)
        phl.setContentsMargins(12, 8, 12, 8)
        phl.addWidget(look.label(tr("Code preview").upper(), "section"))
        phl.addStretch(1)
        self.problems_lbl = QLabel("")
        phl.addWidget(self.problems_lbl)
        rl.addWidget(ph)
        self.code = asm_editor.CodeEditor()
        self.code.setReadOnly(True)
        self.code.setFont(look.mono_font(-1))
        self.code.setFrameShape(QFrame.Shape.NoFrame)
        rl.addWidget(self.code, 1)
        self.err_list = QListWidget()
        self.err_list.setMaximumHeight(110)
        self.err_list.itemClicked.connect(lambda it: self.canvas.select(it.data(Qt.ItemDataRole.UserRole), True))
        rl.addWidget(self.err_list)
        foot = QFrame()
        foot.setObjectName("PanelFoot")
        g = QGridLayout(foot)
        g.setContentsMargins(12, 8, 12, 8)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(3)
        self.stats = {}
        for i, (key, text) in enumerate((("n", tr("Instructions")), ("sum", tr("Checksum")), ("tmp", tr("Temporaries")))):
            g.addWidget(look.label(text, "muted"), i, 0)
            v = QLabel("—")
            v.setFont(look.mono_font(-1))
            g.addWidget(v, i, 1)
            self.stats[key] = v
        g.setColumnStretch(1, 1)
        self.status = look.label("", "muted", wrap=True)          # a message of the last action
        self.status.hide()
        rl.addWidget(foot)
        split.addWidget(right)
        split.setStretchFactor(2, 1)
        split.setCollapsible(2, False)
        split.setSizes([150, 330, 640, 300])
        lay.addWidget(split, 1)
        self.toast = QLabel(self.canvas.viewport())
        self.toast.setObjectName("Toast")
        self.toast.hide()
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.setInterval(2500)
        self._toast_timer.timeout.connect(self.toast.hide)
        self.canvas.changed.connect(self._changed)
        for keys, slot in ((QKeySequence.StandardKey.Undo, self.undo), (QKeySequence.StandardKey.Redo, self.redo),
                           (QKeySequence("Ctrl+Shift+Z"), self.redo),
                           (QKeySequence.StandardKey.Find, lambda: (self.search.setFocus(), self.search.selectAll()))):
            sc = QShortcut(QKeySequence(keys), self, slot)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.history, self.hpos = [], -1
        self._fill_pickers()
        self.show_category(self.cat)
        self.set_workspace(B.starter_workspace(), modified=False)

    def notify(self, text):
        """A short message at the bottom of the canvas (copied, pasted …)."""
        self.toast.setText(text)
        self.toast.adjustSize()
        vp = self.canvas.viewport()
        self.toast.move(12, vp.height() - self.toast.height() - 12)
        self.toast.show()
        self.toast.raise_()
        self._toast_timer.start()
        self.message.emit(text)

    # ---- project
    def set_map(self, entries, own):
        self.pmap = B.ProjectMap(entries, own)
        self.syms = S.symbols(entries)
        self._update_ctx()
        if self.inst not in [i.name for i in self.pmap.instances]:
            self.inst = None
        self._fill_pickers()
        self.refill()
        self.canvas.render()
        self.regenerate()

    def _update_ctx(self):
        consts = {str(b.params.get("name", "")).strip() for b in self.canvas.ws.blocks() if b.kind == "const"}
        CTX["pmap"], CTX["names"] = self.pmap, set(self.syms) | consts

    # ---- categories, IP and register pickers, search
    def _fill_categories(self):
        self.cats.clear()
        self.cats.setItemDelegate(CountDelegate(self.cats))
        for cat, title, color in B.CATEGORIES:
            it = QListWidgetItem(dot_icon(color), tr(title))
            it.setData(Qt.ItemDataRole.UserRole, ("cat", cat))
            it.setSizeHint(QSize(110, 30))
            self.cats.addItem(it)

    def _update_counts(self):
        """The number of blocks of each category on the rail; per kind on the Project tabs."""
        for i in range(self.cats.count()):
            it = self.cats.item(i)
            cat = it.data(Qt.ItemDataRole.UserRole)[1]
            it.setData(COUNT_ROLE, str(count_blocks(B.category_blocks(cat, self.pmap, self.inst, None, "all"))))
        for mode, text in B.MODE_TITLES:
            n = count_blocks(B.project_blocks(self.pmap, self.inst, None, mode))
            self.mode_btns[mode].set_count(n)

    def _category_clicked(self, it):
        self.show_category(it.data(Qt.ItemDataRole.UserRole)[1])

    def show_category(self, cat):
        """The palette shows the blocks of one category (a search looks in all of them)."""
        self.cat = cat
        for i in range(self.cats.count()):
            if self.cats.item(i).data(Qt.ItemDataRole.UserRole)[1] == cat:
                self.cats.setCurrentRow(i)
        self.refill()

    def _insts(self):
        return [i for i in self.pmap.instances if i.registers]

    def _fill_pickers(self):
        insts = self._insts()
        if self.inst is None and insts:
            self.inst = insts[0].name
        self.ip_box.blockSignals(True)
        self.ip_box.clear()
        for inst in insts:
            self.ip_box.addItem(inst.name, inst.name)
            self.ip_box.setItemData(self.ip_box.count() - 1, f"{inst.name} · 0x{inst.base:08X}" +
                                    (f" · {inst.ip}" if inst.ip else ""), Qt.ItemDataRole.ToolTipRole)
        if not insts:
            self.ip_box.addItem(tr("No IP with registers"), None)
        self.ip_box.setCurrentIndex(max(0, self.ip_box.findData(self.inst)))
        self.ip_box.setEnabled(bool(insts))
        self.ip_box.blockSignals(False)
        inst = next((i for i in insts if i.name == self.inst), None)
        self.ip_base.setText(f"0x{inst.base:08X}" if inst else "")
        self._update_counts()

    def show_ip(self, name):
        """The Project category shows the blocks of one IP."""
        if name is None:
            return
        self.inst = name
        self.cat = "project"
        self._fill_pickers()
        self.show_category("project")

    def set_mode(self, mode):
        self.mode = mode
        self.mode_btns[mode].setChecked(True)
        self.show_category("project")

    def refill(self):
        """The palette: the blocks of the chosen category; with a search text, the blocks of every
        category that match it."""
        q = self.search.text().strip().lower()
        self.proj_box.setVisible(self.cat == "project" and not q)
        if q:
            pal = B.palette(self.pmap, self.inst, None, self.mode if self.cat == "project" else "all")
            pal = [(cat, filter_items(items, q)) for cat, items in pal]
            pal = [(cat, items) for cat, items in pal if items]
            self.palette.fill(pal, tr("No blocks match '{0}'").format(self.search.text().strip()))
        else:
            self.palette.fill([(self.cat, B.category_blocks(self.cat, self.pmap, self.inst, None, self.mode))],
                              titles=False)
        self.palette.verticalScrollBar().setValue(0)

    def set_sizes(self, imem_aw, dmem_aw):
        self.imem_aw, self.dmem_aw = imem_aw, dmem_aw
        self.regenerate()

    def completions(self, b, key):
        """Words offered while typing an input: registers, constants, project names."""
        t = B.kind_of(b, key)
        consts = [str(x.params.get("name", "")) for x in self.canvas.ws.blocks() if x.kind == "const"]
        if t in ("val",):
            return B.USER_REGS + consts + sorted(self.syms)
        if t == "num":
            return consts + sorted(self.syms)
        if t == "name":
            if b.kind == "call":
                return [str(x.params.get("name", "")) for x in self.canvas.ws.blocks() if x.kind == "sub"]
            if b.kind == "goto":
                return [str(x.params.get("name", "")) for x in self.canvas.ws.blocks() if x.kind == "label"]
        if t == "d":
            return ["0"] + B.USER_REGS
        return []

    def slot_menu(self, b, key, parent):
        t = B.kind_of(b, key)
        menu = QMenu(parent)
        cur = str(b.params.get(key, ""))

        def add(m, text, data):
            a = m.addAction(text)
            a.setData(data)
            a.setCheckable(True)
            a.setChecked(data == cur)
            return a
        if t == "reg":
            for r in B.USER_REGS:
                add(menu, r, r)
        elif t == "creg":
            add(menu, tr("auto"), B.AUTO)
            for r in B.USER_REGS:
                add(menu, r, r)
        elif t in ("cmp", "eq"):
            for label, op in (B.CMP_OPS if t == "cmp" else B.EQ_OPS):
                add(menu, tr(label), op)
        elif t == "alu":
            names = {"ADD": "add", "SUB": "subtract", "AND": "and", "OR": "or", "XOR": "xor",
                     "SHL": "shift left", "SHR": "shift right"}
            for label, op in B.ALU_OPS:
                add(menu, f"{label}    {tr(names[op])}", op)
        elif t == "ev":
            for label, ev in B.EVENTS:
                add(menu, label, ev)
        elif t in ("addr", "field"):
            self._register_menu(menu, b, t, add)
        elif t == "flag":
            for label, code in B.FLAGS:
                add(menu, f"{code:<4} {tr(label)}", code)
        elif t == "fval":
            rf = B.field_of(b, key, self.pmap)
            if rf:
                _r, f = rf
                fmt, width, meanings, _d = B.slot_type(b, key, self.pmap)
                cur_n = B.literal_value(b, key, self.pmap, CTX["names"])[0]
                values = list(f.values)
                if not values and V.split(fmt or "", width)[0] == "bool":
                    values = [("true", 1), ("false", 0)]
                for name, v in values:
                    text = V.format_value(v, width, fmt, meanings)
                    act = add(menu, name if name == text else f"{name}  = {v}", text)
                    act.setChecked(cur_n == v and cur != B.KEEP)
                if values:
                    menu.addSeparator()
            if key.startswith("f:"):
                add(menu, tr("keep (the field keeps its value)"), B.KEEP)
            a = menu.addAction(tr("Type a value…"))
            a.setData("__text__")
            if rf and B.value_menu(b, key, self.pmap):
                types = self.type_menu(b, key, menu)
                types.setTitle(tr("Data type"))
                menu.addMenu(types)
                for act in types.actions():
                    if act.menu():
                        for sub in act.menu().actions():
                            sub.setData(("__fmt__", sub.data()))
                    elif act.data() is not None:
                        act.setData(("__fmt__", act.data()))
        return menu

    def _register_menu(self, menu, b, t, add):
        """Registers (or bit fields, grouped by register) of the block's IP; the other IPs
        under "Other IP"."""
        write = b.kind in ("p_write", "p_setf", "p_writef")
        cur = str(b.params.get("addr" if t == "addr" else "field", ""))
        insts = [i for i in self.pmap.instances if i.registers]
        own = next((i for i in insts if cur.split(".")[0] == i.name), insts[0] if insts else None)

        def fill(m, inst):
            for r in inst.registers:
                if not (r.writable if write else r.readable):
                    continue
                if b.kind == "p_writef" and len(B.writef_fields(r)) < 2:
                    continue
                if t == "addr":
                    act = add(m, f"{r.name}    +0x{r.offset:02X}  {r.access}", r.key)
                    act.setToolTip(r.desc)
                    continue
                fields = [f for f in r.fields if f is not r.whole]
                if not fields:
                    continue
                m.addSection(f"{r.name}  +0x{r.offset:02X}")
                for f in fields:
                    bits = f"[{f.lsb + f.width - 1}:{f.lsb}]" if f.width > 1 else f"[{f.lsb}]"
                    act = add(m, f"{f.name}  {bits}  {V.label(f.default_fmt, f.width)}", f"{r.key}.{f.name}")
                    act.setToolTip(f.desc)
        if own is None:
            a = menu.addAction(tr("No IP with registers under this sequencer in the address map"))
            a.setEnabled(False)
            return
        menu.addSection(own.name)
        fill(menu, own)
        others = [i for i in insts if i is not own]
        if others:
            menu.addSeparator()
            sub = menu.addMenu(tr("Other IP"))
            for inst in others:
                fill(sub.addMenu(inst.name), inst)

    def has_value_menu(self, b, key="fval"):
        rf = B.field_of(b, key, self.pmap)
        return bool(rf and rf[1].values) or B.value_menu(b, key, self.pmap)

    def type_menu(self, b, key, parent):
        """Data types of a value input; the register map's type is the default."""
        menu = QMenu(parent)
        fmt, width, _m, default = B.slot_type(b, key, self.pmap)
        explicit = b.params.get(B.fmt_key(key))
        if default:
            a = menu.addAction(tr("Register map: {0}").format(V.label(default, width)))
        else:
            a = menu.addAction(tr("Any notation (decimal, 0x, 0b)"))
        a.setData("")
        a.setCheckable(True)
        a.setChecked(not explicit)
        menu.addSeparator()
        for base, label in V.FORMATS:
            if base == "enum" and not (_m or {}):
                continue
            if base in ("ufix", "sfix"):
                sub = menu.addMenu(tr(label))
                for frac in range(1, width - (1 if base == "sfix" else 0)):
                    q = V.join(base, frac)
                    act = sub.addAction(V.label(q, width))
                    act.setData(q)
                    act.setCheckable(True)
                    act.setChecked(explicit == q)
                continue
            act = menu.addAction(f"{V.SHORT[base]:<6} {tr(label)}")
            act.setData(base)
            act.setCheckable(True)
            act.setChecked(explicit == base)
        return menu

    # ---- workspace and history
    def set_workspace(self, ws, modified=True):
        self.canvas.ws = ws
        self._update_ctx()
        self.canvas.set_workspace(ws)
        self.history, self.hpos = [ws.dumps()], 0
        self.modified = modified
        self.regenerate()
        self._file_text()

    def _changed(self):
        snap = self.canvas.ws.dumps()
        if self.history and snap == self.history[self.hpos]:
            return
        del self.history[self.hpos + 1:]
        self.history.append(snap)
        self.hpos = len(self.history) - 1
        self.modified = True
        self._file_text()
        self.regenerate()

    def _restore(self, pos):
        self.hpos = pos
        self.canvas.set_workspace(B.Workspace.loads(self.history[pos]))
        self.modified = True
        self._file_text()
        self.regenerate()

    def undo(self):
        if self.hpos > 0:
            self._restore(self.hpos - 1)

    def redo(self):
        if self.hpos < len(self.history) - 1:
            self._restore(self.hpos + 1)

    def regenerate(self):
        """Blocks -> program text; assemble it to check it (errors marked on the blocks)."""
        self._update_ctx()
        self.prog = B.generate(self.canvas.ws, self.pmap, self.syms)
        self.code.setPlainText(self.prog.text)
        errs = self.prog.messages(tr)
        self.asm_ok = False
        if not errs:
            try:
                prog, _entry, _lines = S.assemble(self.prog.text, self.imem_aw, self.dmem_aw, self.syms)
                self.asm_ok = True
                self.stats["n"].setText(f"{len(prog)} / {1 << self.imem_aw}")
                self.stats["sum"].setText(f"0x{A.imem_sum(prog):08X}")
            except A.AsmError as exc:
                m = re.match(r"line (\d+)", str(exc))
                errs = [(self.prog.block_of_line(int(m.group(1))) if m else None, str(exc))]
        m = re.search(r"temporaries: ([^\n]+)", self.prog.text)
        self.stats["tmp"].setText(m.group(1).strip() if m else "—")
        if errs:
            self.stats["n"].setText("—")
            self.stats["sum"].setText("—")
        self.problems_lbl.setText(("✖ " + tr("{0} problem(s)").format(len(errs))) if errs else "● " + tr("No problems"))
        self.problems_lbl.setStyleSheet(f"color: {look.tokens().get('danger' if errs else 'success')}")
        if errs:
            self.status.setText("✖ " + tr("{0} problem(s)").format(len(errs)))
        self.err_list.clear()
        for bid, text in errs:
            it = QListWidgetItem("✖ " + text)
            it.setData(Qt.ItemDataRole.UserRole, bid)
            self.err_list.addItem(it)
        self.err_list.setVisible(bool(errs))
        self.canvas.set_errors({bid: text for bid, text in errs if bid is not None})
        self.btn_send.setEnabled(True)

    # ---- files
    def _file_text(self):
        name = os.path.basename(self.path) if self.path else tr("untitled") + ".seqblocks.json"
        unsaved = self.modified or not self.path
        self.file_lbl.setText(f"<span style='color:{look.tokens().get('muted', '#5A6475')}'>{html.escape(name)}</span>" +
                              ("&nbsp;<span style='color:#F79009'>●</span>" if unsaved else ""))
        self.file_lbl.setToolTip((self.path or tr("(not saved)")) + ("\n" + tr("Unsaved changes") if unsaved else ""))

    def confirm_discard(self):
        return not self.modified or look.confirm(self, tr("Blocks"), tr("Discard the unsaved changes?"), tr("Discard"))

    def new(self):
        if not self.confirm_discard():
            return
        self.path = ""
        self.set_workspace(B.starter_workspace(), modified=False)
        self.path_changed.emit("")

    def open(self):
        if not self.confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("Open block program"), os.path.dirname(self.path or ""),
                                              tr(OPEN_FILTER))
        if not path:
            return
        if path.endswith(".json"):
            self.open_path(path)
            return
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except OSError as exc:
            QMessageBox.critical(self, tr("Blocks"), tr("Cannot read {0}: {1}").format(path, exc.strerror))
            return
        self.convert_text(text, os.path.dirname(path), os.path.splitext(path)[0] + ".seqblocks.json", ask=False)

    def convert_text(self, text, base_dir=".", suggested="", ask=True):
        """An assembler program -> blocks (asm2blocks). The result is checked by generating the
        program again; the message says whether the instructions are the same."""
        if ask and not self.confirm_discard():
            return False
        try:
            res = C.convert(text, self.pmap, self.syms, self.imem_aw, self.dmem_aw, base_dir)
        except C.ConvertError as exc:
            QMessageBox.warning(self, tr("Blocks"), tr("The program does not assemble, it cannot be turned into blocks:\n{0}").format(exc))
            return False
        self.path = ""
        self.set_workspace(res.ws, modified=True)
        self.canvas.arrange()
        self.suggested = suggested
        if res.identical:
            msg = tr("Turned into blocks: {0} instructions, the blocks make the same instructions").format(res.n_orig)
        else:
            msg = tr("Turned into blocks: the blocks make {0} instructions, the program has {1}; check the result").format(
                res.n_new, res.n_orig)
        if res.raw:
            msg += " · " + tr("{0} lines kept as asm blocks").format(res.raw)
        self.status.setText(msg)
        self.message.emit(msg)
        return res

    def open_path(self, path, quiet=False):
        try:
            with open(path, encoding="utf-8") as fh:
                ws = B.Workspace.loads(fh.read())
        except (OSError, ValueError) as exc:
            if not quiet:
                QMessageBox.critical(self, tr("Blocks"), tr("Cannot read {0}: {1}").format(path, exc))
            return False
        self.path = path
        self.set_workspace(ws, modified=False)
        self.path_changed.emit(path)
        return True

    def save(self):
        if not self.path:
            return self.save_as()
        try:
            with open(self.path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(self.canvas.ws.dumps() + "\n")
        except OSError as exc:
            QMessageBox.critical(self, tr("Blocks"), str(exc))
            return False
        self.modified = False
        self._file_text()
        self.path_changed.emit(self.path)
        return True

    def save_as(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Save block program"),
                                              self.path or getattr(self, "suggested", "") or "program.seqblocks.json", tr(FILTER))
        if not path:
            return False
        self.path = path
        return self.save()

    def program_path(self):
        """The .s file next to the saved block program ("" when not saved)."""
        if not self.path:
            return ""
        base = self.path
        for ext in (".seqblocks.json", ".json"):
            if base.endswith(ext):
                base = base[:-len(ext)]
                break
        return base + ".s"
