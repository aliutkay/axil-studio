"""Block editor of the cmd_seq interface: a palette of blocks (the sequencer's own instructions and
blocks made from the project's register maps), a canvas where they are snapped together, and the
assembler program generated from them (blocks.py).

Drag blocks from the palette onto the canvas; a block snaps under another one or into the mouth of a
C block when it is dropped near it. Dragging a block takes the blocks under it along; dropping it on
the palette deletes it. Click an input to change it (white: type, coloured: choose from a menu).
"""

import os
import re

from PySide6.QtCore import QMimeData, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QDrag, QFont, QFontMetricsF, QIcon, QKeySequence, QPainter,
                           QPainterPath, QPen, QPixmap, QShortcut)
from PySide6.QtWidgets import (QCompleter, QFileDialog, QGraphicsItem, QGraphicsScene, QGraphicsSimpleTextItem,
                               QGraphicsView, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPlainTextEdit, QSplitter, QVBoxLayout, QWidget)

import blocks as B
import look
import seq_core as S
import seqasm as A
from look import tr

MIME = "application/x-cmdseq-blocks"
PAD, ROW, SLOT, GAP = 9, 38, 24, 6
NX, NW, NH = 14, 16, 5                 # notch: x, width, depth
ARM, FOOT, MOUTH, HAT = 16, 20, 26, 18
SNAP_DIST = 34
MENU_SLOTS = ("reg", "creg", "cmp", "eq", "alu", "ev", "addr", "field", "fval")
FILTER = "cmd_seq block program (*.seqblocks.json);;All files (*)"

# the dragged stack (drags never leave this process)
DRAG = {}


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
        t = b.spec.slots.get(key)
        if t == "creg" and v == B.AUTO:
            return tr("auto")
        if t == "fval":
            rf = DRAG.get("pmap_fields", {}).get(b.params.get("field", ""))
            n = B.num(v)
            if rf and n is not None:
                name = next((nm for nm, val in rf[1].values if val == n), None)
                if name:
                    return f"{v} ({name})"
        return v or " "

    def row(self, b, text):
        segs, x = [], PAD
        for part in re.split(r"(\{\w+\})", text):
            m = re.fullmatch(r"\{(\w+)\}", part)
            if m:
                key = m.group(1)
                t = self.slot_text(b, key)
                menu = b.spec.slots.get(key) in MENU_SLOTS
                w = self.text_w(t) + (26 if menu else 16)
                segs.append(("slot", x, w, t, key))
                x += w + GAP
            else:
                t = part.strip()
                if t:
                    w = self.text_w(t)
                    segs.append(("text", x, w, t, None))
                    x += w + GAP
        return segs, x - GAP + PAD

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
        self.color = QColor(B.CAT_COLOR.get(block.spec.cat, "#888888"))
        self.active = False
        self.error = ""
        self.selected = False
        tip = tr(block.spec.tip) if block.spec.tip else ""
        self.setToolTip(tip)

    def boundingRect(self):
        return self.path.boundingRect().adjusted(-4, -4, 4, 4)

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
        painter.setFont(self.font)
        for y, h, segs in self.geo.rows:
            cy = y + h / 2
            for kind, x, w, text, key in segs:
                if kind == "text":
                    painter.setPen(QColor("white"))
                    painter.drawText(QRectF(x, y, w + 2, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
                    continue
                r = QRectF(x, cy - SLOT / 2, w, SLOT)
                menu = self.block.spec.slots.get(key) in MENU_SLOTS
                if menu:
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
                    painter.setPen(QColor("#1E2733"))
                    painter.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    def slot_rect(self, key):
        for y, h, segs in self.geo.rows:
            for kind, x, w, _t, k in segs:
                if kind == "slot" and k == key:
                    return QRectF(x, y + h / 2 - SLOT / 2, w, SLOT)
        return None

    def slot_at(self, pos):
        for y, h, segs in self.geo.rows:
            for kind, x, w, _t, key in segs:
                if kind == "slot" and QRectF(x, y + h / 2 - SLOT / 2, w, SLOT).contains(pos):
                    return key
        return None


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
        self.selected = None
        self.active = None
        self.errors = {}
        self._press = None
        self._pan = None
        self._marker = None
        self._editor = None

    # ---- drawing
    def set_workspace(self, ws):
        self.ws = ws
        self.selected = None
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
        for bid, it in self.items_.items():
            it.selected = bid == self.selected
            it.active = bid == self.active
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

    def set_active(self, bid):
        if bid == self.active:
            return
        for k in (self.active, bid):
            it = self.items_.get(k)
            if it:
                it.active = k == bid
                it.update()
        self.active = bid

    def set_errors(self, errs):
        self.errors = dict(errs)
        for bid, it in self.items_.items():
            it.set_error(self.errors.get(bid, ""))

    def select(self, bid, center=False):
        self.selected = bid
        for k, it in self.items_.items():
            if it.selected != (k == bid):
                it.selected = k == bid
                it.update()
        if center and bid in self.items_:
            self.centerOn(self.items_[bid])

    # ---- mouse
    def _block_at(self, pos):
        for it in self.items(pos.toPoint()):
            if isinstance(it, BlockItem):
                return it
        return None

    def mousePressEvent(self, e):
        self._close_editor()
        if e.button() == Qt.MouseButton.LeftButton:
            it = self._block_at(e.position())
            if it:
                self._press = (it, e.position(), self.mapToScene(e.position().toPoint()))
                self.select(it.block.id)
                return
            self.select(None)
            self._pan = e.position()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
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
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._press:
            it, _p0, sp = self._press
            self._press = None
            key = it.slot_at(it.mapFromScene(sp))
            if key:
                self.edit_slot(it.block, key)
            return
        if self._pan is not None:
            self._pan = None
            self.viewport().unsetCursor()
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

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.selected and not self._editor:
            self.ws.delete(self.selected)
            self.selected = None
            self.render()
            self.changed.emit()
            return
        super().keyPressEvent(e)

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
        kind = b.spec.slots.get(key)
        it = self.items_.get(b.id)
        if it is None:
            return
        rect = it.slot_rect(key)
        vr = self.mapFromScene(it.mapToScene(rect)).boundingRect()
        if kind in MENU_SLOTS:
            menu = self.owner.slot_menu(b, key, self)
            if menu is None:
                return
            act = menu.exec(self.viewport().mapToGlobal(vr.bottomLeft()))
            if act is not None and act.data() is not None:
                if act.data() == "__text__":
                    self.text_editor(b, key, vr)
                    return
                self.set_param(b, key, act.data())
            return
        self.text_editor(b, key, vr)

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
        self.render()
        self.changed.emit()

    # ---- context menu
    def contextMenuEvent(self, e):
        it = self._block_at(QPointF(e.pos()))
        menu = QMenu(self)
        if it:
            b = it.block
            self.select(b.id)
            menu.addAction(tr("Duplicate"), lambda: self.duplicate(b))
            menu.addAction(tr("Delete block"), lambda: self._delete(b))
            if "cnt" in b.spec.slots:
                sub = menu.addMenu(tr("Counter register"))
                cur = str(b.params.get("cnt", B.AUTO))
                for r in [B.AUTO] + B.USER_REGS:
                    a = sub.addAction(tr("auto") if r == B.AUTO else r, lambda r=r: self.set_param(b, "cnt", r))
                    a.setCheckable(True)
                    a.setChecked(r == cur)
        else:
            menu.addAction(tr("Clean up blocks"), self.clean_up)
        menu.addSeparator()
        menu.addAction(tr("Zoom in"), lambda: self.zoom(1.2))
        menu.addAction(tr("Zoom out"), lambda: self.zoom(1 / 1.2))
        menu.addAction(tr("Actual size"), self.resetTransform)
        menu.exec(e.globalPos())

    def _delete(self, b):
        self.ws.delete(b.id)
        self.render()
        self.changed.emit()

    def duplicate(self, b):
        lst, i = self.ws.find(b.id)
        it = self.items_[b.id]
        stack = [x.copy() for x in lst[i:]]
        if stack[0].spec.is_hat and stack[0].kind == "start":
            stack[0] = B.Block("sub")
        self.ws.add_script(stack, it.scenePos().x() + 30, it.scenePos().y() + 30)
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

    def fill(self, pal):
        self.scene_.clear()
        self.sections, self.items_ = {}, []
        layout = Layout(QFontMetricsF(self.font_))
        titles = {c: t for c, t, _ in B.CATEGORIES}
        y = 10
        hf = QFont(self.font_)
        hf.setPointSizeF(hf.pointSizeF() + 1)
        muted = look.color("muted")
        for cat, items in pal:
            self.sections[cat] = y
            t = QGraphicsSimpleTextItem(tr(titles[cat]))
            t.setFont(hf)
            t.setBrush(look.color("text"))
            t.setPos(12, y)
            self.scene_.addItem(t)
            y += 30
            for item in items:
                if isinstance(item, tuple):
                    h = QGraphicsSimpleTextItem(tr(item[1]))
                    h.setBrush(muted)
                    h.setPos(14, y + 4)
                    self.scene_.addItem(h)
                    y += 26
                    continue
                g = layout.measure(item)
                it = BlockItem(item, g, self.font_)
                it.setPos(14, y)
                self.scene_.addItem(it)
                self.items_.append(it)
                y += g.h + 14
            y += 18
        r = self.scene_.itemsBoundingRect()
        self.scene_.setSceneRect(QRectF(0, 0, r.right() + 20, y + 300))

    def drawBackground(self, painter, rect):
        painter.fillRect(rect, look.color("surface2"))

    def scroll_to(self, cat):
        if cat in self.sections:
            self.verticalScrollBar().setValue(int(self.sections[cat] * self.transform().m11()))

    def mousePressEvent(self, e):
        it = next((i for i in self.items(e.position().toPoint()) if isinstance(i, BlockItem)), None)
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


def dot_icon(color):
    pix = QPixmap(16, 16)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(QPen(QColor(color).darker(125), 1))
    p.drawEllipse(2, 2, 12, 12)
    p.end()
    return QIcon(pix)


# ================================================================ the tab
class BlocksTab(QWidget):
    """The Blocks tab: toolbar, categories, palette, canvas and the generated program."""
    to_program = Signal(bool)          # True: load and run as well
    path_changed = Signal(str)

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

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        self.io_buttons = []
        self.btn_send = look.button(tr("To program editor"), None, lambda: self.to_program.emit(False),
                                    tr("Put the generated program into the Program tab and assemble it"))
        self.btn_run = look.button(tr("Load and run"), "primary", lambda: self.to_program.emit(True),
                                   tr("Generate, assemble, load into I-mem and run"))
        self.io_buttons.append(self.btn_run)
        self.file_lbl = look.label("", "muted")
        lay.addLayout(look.hline(
            look.button(tr("New"), "ghost", self.new), look.button(tr("Open…"), None, self.open),
            look.button(tr("Save"), None, self.save), look.button(tr("Save as…"), "ghost", self.save_as), 12,
            look.button("↶", "ghost", self.undo, tr("Undo (Ctrl+Z)")),
            look.button("↷", "ghost", self.redo, tr("Redo (Ctrl+Shift+Z)")), 12,
            self.btn_send, self.btn_run, "stretch", self.file_lbl, stretch=False))

        split = QSplitter(Qt.Orientation.Horizontal)
        self.cats = QListWidget()
        self.cats.setFixedWidth(130)
        for cat, title, color in B.CATEGORIES:
            it = QListWidgetItem(dot_icon(color), tr(title))
            it.setData(Qt.ItemDataRole.UserRole, cat)
            self.cats.addItem(it)
        self.canvas = Canvas(self)
        self.palette = Palette(self.canvas)
        self.palette.setMinimumWidth(240)
        self.cats.currentItemChanged.connect(
            lambda it, _p: it and self.palette.scroll_to(it.data(Qt.ItemDataRole.UserRole)))
        split.addWidget(self.cats)
        split.addWidget(self.palette)
        split.addWidget(self.canvas)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(look.label(tr("Generated program"), "cardTitle"))
        self.code = QPlainTextEdit()
        self.code.setReadOnly(True)
        self.code.setFont(look.mono_font(-1))
        self.code.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        rl.addWidget(self.code, 1)
        self.status = look.label("", "muted", wrap=True)
        rl.addWidget(self.status)
        self.err_list = QListWidget()
        self.err_list.setMaximumHeight(110)
        self.err_list.itemClicked.connect(lambda it: self.canvas.select(it.data(Qt.ItemDataRole.UserRole), True))
        rl.addWidget(self.err_list)
        split.addWidget(right)
        split.setStretchFactor(2, 1)
        split.setSizes([130, 300, 640, 330])
        lay.addWidget(split, 1)
        self.canvas.changed.connect(self._changed)
        QShortcut(QKeySequence.StandardKey.Undo, self, self.undo)
        QShortcut(QKeySequence.StandardKey.Redo, self, self.redo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, self.redo)
        self.history, self.hpos = [], -1
        self.palette.fill(B.palette(self.pmap))
        self.set_workspace(B.starter_workspace(), modified=False)

    # ---- project
    def set_map(self, entries, own):
        self.pmap = B.ProjectMap(entries, own)
        self.syms = S.symbols(entries)
        DRAG["pmap_fields"] = self.pmap.fields
        self.palette.fill(B.palette(self.pmap))
        self.canvas.render()
        self.regenerate()

    def set_sizes(self, imem_aw, dmem_aw):
        self.imem_aw, self.dmem_aw = imem_aw, dmem_aw
        self.regenerate()

    def completions(self, b, key):
        """Words offered while typing an input: registers, constants, project names."""
        t = b.spec.slots.get(key)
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
        t = b.spec.slots.get(key)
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
            write = b.kind in ("p_write", "p_setf")
            for inst in self.pmap.instances:
                if not inst.registers:
                    continue
                sub = menu.addMenu(inst.name)
                for r in inst.registers:
                    if not (r.writable if write else r.readable):
                        continue
                    text = f"{r.name}    0x{r.offset:02X} {r.access}"
                    if t == "addr":
                        a = add(sub, text, r.key)
                        a.setToolTip(r.desc)
                    elif r.fields:
                        fsub = sub.addMenu(text)
                        for f in r.fields:
                            bits = f"[{f.lsb + f.width - 1}:{f.lsb}]" if f.width > 1 else f"[{f.lsb}]"
                            add(fsub, f"{f.name}  {bits}", f"{r.key}.{f.name}")
            if menu.isEmpty():
                a = menu.addAction(tr("No IP with registers under this sequencer in the address map"))
                a.setEnabled(False)
        elif t == "fval":
            rf = self.pmap.fields.get(b.params.get("field", ""))
            if rf:
                _r, f = rf
                for name, v in f.values:
                    add(menu, f"{name}  = {v}", str(v))
                if f.width == 1 and not f.values:
                    add(menu, "0", "0")
                    add(menu, "1", "1")
                if not menu.isEmpty():
                    menu.addSeparator()
            a = menu.addAction(tr("Type a value…"))
            a.setData("__text__")
        return menu

    # ---- workspace and history
    def set_workspace(self, ws, modified=True):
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
        self.prog = B.generate(self.canvas.ws, self.pmap)
        self.code.setPlainText(self.prog.text)
        errs = self.prog.messages(tr)
        self.asm_ok = False
        if not errs:
            try:
                prog, _entry, _lines = S.assemble(self.prog.text, self.imem_aw, self.dmem_aw, self.syms)
                self.asm_ok = True
                self.status.setText(tr("{0} instructions · IMEM_SUM 0x{1:08X} · I-mem {2}").format(
                    len(prog), A.imem_sum(prog), 1 << self.imem_aw))
            except A.AsmError as exc:
                m = re.match(r"line (\d+)", str(exc))
                errs = [(self.prog.block_of_line(int(m.group(1))) if m else None, str(exc))]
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
        name = os.path.basename(self.path) if self.path else tr("(not saved)")
        self.file_lbl.setText(name + (" *" if self.modified else ""))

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
        path, _ = QFileDialog.getOpenFileName(self, tr("Open block program"), os.path.dirname(self.path or ""), tr(FILTER))
        if path:
            self.open_path(path)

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
        path, _ = QFileDialog.getSaveFileName(self, tr("Save block program"), self.path or "program.seqblocks.json", tr(FILTER))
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
