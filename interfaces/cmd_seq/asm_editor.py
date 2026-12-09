"""The assembler editor of the Program tab: line numbers with the PC and the error line in the
gutter, syntax colours and a find bar."""

import re

import look
import seqasm as A
from look import tr
from PySide6.QtCore import QRect, QRegularExpression, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QToolButton,
    QWidget,
)


class Gutter(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, e):
        self.editor.paint_gutter(e)

    def mousePressEvent(self, e):
        self.editor.gutter_clicked(e.position().y())


class CodeEditor(QPlainTextEdit):
    """QPlainTextEdit with a gutter: line number, ▶ at the line of the PC, ● at the error line."""
    gutter_line = Signal(int)            # a line number was clicked (1-based)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pc_line = None
        self.err_line = None
        self.gutter = Gutter(self)
        self.setFont(look.mono_font())
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 8)
        self.blockCountChanged.connect(self._update_width)
        self.updateRequest.connect(self._update_gutter)
        self._update_width()
        self.highlighter = AsmHighlighter(self.document())

    def gutter_width(self):
        digits = max(3, len(str(self.blockCount())))
        return 26 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_width(self, *_):
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)

    def _update_gutter(self, rect, dy):
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        cr = self.contentsRect()
        self.gutter.setGeometry(QRect(cr.left(), cr.top(), self.gutter_width(), cr.height()))

    def set_marks(self, pc_line=None, err_line=None):
        if (pc_line, err_line) != (self.pc_line, self.err_line):
            self.pc_line, self.err_line = pc_line, err_line
            self.gutter.update()

    def paint_gutter(self, e):
        p = QPainter(self.gutter)
        t = look.tokens()
        p.fillRect(e.rect(), QColor(t.get("surface2", "#EEF1F7")))
        block = self.firstVisibleBlock()
        no = block.blockNumber() + 1
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        h = self.fontMetrics().height()
        w = self.gutter.width()
        cur = self.textCursor().blockNumber() + 1
        while block.isValid() and top <= e.rect().bottom():
            bh = round(self.blockBoundingRect(block).height())
            if block.isVisible() and top + bh >= e.rect().top():
                if no == self.err_line:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(t.get("danger", "#C62828")))
                    p.drawEllipse(5, top + h // 2 - 4, 8, 8)
                elif no == self.pc_line:
                    p.setPen(QColor(t.get("accent", "#003087")))
                    p.drawText(QRect(2, top, 14, h), Qt.AlignmentFlag.AlignCenter, "▶")
                p.setPen(QColor(t.get("text" if no == cur else "muted", "#5A6475")))
                p.drawText(QRect(16, top, w - 22, h), Qt.AlignmentFlag.AlignRight, str(no))
            block = block.next()
            top += bh
            no += 1
        p.end()

    def gutter_clicked(self, y):
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid():
            bh = self.blockBoundingRect(block).height()
            if top <= y < top + bh:
                self.gutter_line.emit(block.blockNumber() + 1)
                return
            top += bh
            block = block.next()

    def goto_line(self, no):
        block = self.document().findBlockByNumber(max(0, no - 1))
        cur = self.textCursor()
        cur.setPosition(block.position())
        self.setTextCursor(cur)
        self.centerCursor()
        self.setFocus()

    def insert_word(self, word):
        self.textCursor().insertText(word)
        self.setFocus()


class AsmHighlighter(QSyntaxHighlighter):
    """Mnemonics, registers, numbers, labels, directives and comments."""

    def __init__(self, doc):
        super().__init__(doc)
        self.rules = []
        self.restyle()

    def restyle(self):
        t = look.tokens()
        dark = QColor(t.get("bg", "#F2F4F8")).lightness() < 128

        def fmt(color, bold=False, italic=False):
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Weight.DemiBold)
            f.setFontItalic(italic)
            return f
        ops = "|".join(sorted(A.OPS, key=len, reverse=True))
        self.rules = [
            (QRegularExpression(rf"\b({ops})\b", QRegularExpression.PatternOption.CaseInsensitiveOption),
             fmt("#7FA7FF" if dark else t.get("accent", "#003087"), bold=True)),
            (QRegularExpression(r"\b[Rr]\d{1,2}\b"), fmt("#FFB061" if dark else "#B4530A")),
            (QRegularExpression(r"\bD\["), fmt("#C9A2FF" if dark else "#6E3FC4")),
            (QRegularExpression(r"(?<![\w.])(-?0[xX][0-9a-fA-F_]+|-?0[bB][01_]+|-?\d+)\b"),
             fmt("#5FD3B3" if dark else "#0B7A63")),
            (QRegularExpression(r"^\s*\.\w+"), fmt("#C9A2FF" if dark else "#6E3FC4", bold=True)),
            (QRegularExpression(r"^\s*[A-Za-z_]\w*\s*:"), fmt("#E7A4D8" if dark else "#9C2780", bold=True)),
        ]
        self.comment = fmt("#8A95A8" if dark else "#6B7686", italic=True)
        self.rehighlight()

    def highlightBlock(self, text):
        m = re.search(r"[;#]", text)
        end = m.start() if m else len(text)
        code = text[:end]
        for rx, f in self.rules:
            it = rx.globalMatch(code)
            while it.hasNext():
                mm = it.next()
                self.setFormat(mm.capturedStart(), mm.capturedLength(), f)
        if m:
            self.setFormat(end, len(text) - end, self.comment)


class FindBar(QWidget):
    """Find in the editor: Enter next, Shift+Enter previous, Esc closes."""

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(tr("Find"))
        self.edit.setClearButtonEnabled(True)
        self.edit.setMaximumWidth(280)
        self.edit.textChanged.connect(lambda _t: self.find(from_start=True))
        self.edit.returnPressed.connect(self.find)
        self.edit.installEventFilter(self)
        self.count = look.label("", "muted")
        lay.addWidget(self.edit)
        for text, tip, back in (("▲", tr("Previous (Shift+Enter)"), True), ("▼", tr("Next (Enter)"), False)):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, back=back: self.find(back=back))
            lay.addWidget(b)
        lay.addWidget(self.count)
        lay.addStretch(1)
        close = QToolButton()
        close.setText("✕")
        close.setToolTip(tr("Close (Esc)"))
        close.clicked.connect(self.close_bar)
        lay.addWidget(close)
        self.hide()

    def open(self):
        sel = self.editor.textCursor().selectedText()
        if sel and " " not in sel:
            self.edit.setText(sel)
        self.show()
        self.edit.setFocus()
        self.edit.selectAll()

    def close_bar(self):
        self.hide()
        self.editor.setFocus()

    def eventFilter(self, obj, ev):
        if obj is self.edit and ev.type() == ev.Type.KeyPress:
            if ev.key() == Qt.Key.Key_Escape:
                self.close_bar()
                return True
            if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and ev.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.find(back=True)
                return True
        return super().eventFilter(obj, ev)

    def find(self, back=False, from_start=False):
        text = self.edit.text()
        ed = self.editor
        if not text:
            self.count.setText("")
            return False
        n = len(re.findall(re.escape(text), ed.toPlainText(), re.IGNORECASE))
        self.count.setText(tr("{0} found").format(n) if n else tr("No match"))
        if from_start:
            cur = ed.textCursor()
            cur.setPosition(cur.selectionStart())
            ed.setTextCursor(cur)
        flags = QTextDocument.FindFlag.FindBackward if back else QTextDocument.FindFlag(0)
        if ed.find(text, flags):
            return True
        cur = ed.textCursor()                      # wrap around
        cur.movePosition(cur.MoveOperation.End if back else cur.MoveOperation.Start)
        ed.setTextCursor(cur)
        return ed.find(text, flags)
