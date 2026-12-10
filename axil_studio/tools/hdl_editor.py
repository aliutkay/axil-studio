"""Opening an HDL file (.v / .sv / .vhd) for editing: in Notepad++ when it is installed, otherwise in a
small text editor of AXIL Studio (save, undo / redo, find, go to line).

Notepad++ is looked for in the settings (hdlgen/notepadpp), the usual Windows install folders and
PATH. A file the HDL Generator makes again at every export is opened with a warning.
"""

import os
import shutil

from PySide6.QtCore import QProcess, QSettings, Qt
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor, QTextDocument
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QInputDialog, QLineEdit, QMessageBox, QPlainTextEdit,
                               QVBoxLayout)

from axil_studio import theme, ui
from axil_studio.i18n import tr

SETTINGS_KEY = "hdlgen/notepadpp"
WINDOWS_PATHS = (r"C:\Program Files\Notepad++\notepad++.exe", r"C:\Program Files (x86)\Notepad++\notepad++.exe")


def notepadpp(settings=None):
    """Path of notepad++.exe, or ""."""
    s = settings if settings is not None else QSettings()
    p = str(s.value(SETTINGS_KEY, "") or "")
    if p and os.path.isfile(p):
        return p
    for p in WINDOWS_PATHS:
        if os.path.isfile(p):
            return p
    for name in ("notepad++", "notepad++.exe"):
        p = shutil.which(name)
        if p:
            return p
    return ""


def open_file(parent, path, generated=False, external=True):
    """Open `path`: Notepad++ if found (and `external`), else the built-in editor. Returns "notepad++"
    or the editor dialog."""
    exe = notepadpp() if external else ""
    if exe and QProcess.startDetached(exe, [path]):
        return "notepad++"
    dlg = TextEditor(parent, path, generated)
    dlg.show()
    return dlg


GENERATED_NOTE = tr("This file is made by the HDL Generator: the next export writes it again and your changes are lost. "
                    "Change the settings, the register map or the generator instead.")


class TextEditor(QDialog):
    """A plain text editor for one HDL file."""

    def __init__(self, parent, path, generated=False):
        super().__init__(parent)
        self.path = path
        self.setWindowTitle(os.path.basename(path))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(900, 680)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.save_btn = ui.button(tr("Save"), "save", "primary", self.save, "Ctrl+S")
        bar.addWidget(self.save_btn)
        bar.addWidget(ui.button(tr("Undo"), None, "ghost", lambda: self.text.undo(), "Ctrl+Z"))
        bar.addWidget(ui.button(tr("Redo"), None, "ghost", lambda: self.text.redo(), "Ctrl+Y"))
        self.find_ed = QLineEdit()
        self.find_ed.setPlaceholderText(tr("Find (Enter: next, Shift+Enter: previous)"))
        self.find_ed.setClearButtonEnabled(True)
        self.find_ed.returnPressed.connect(lambda: self.find())
        bar.addWidget(self.find_ed, 1)
        bar.addWidget(ui.button(tr("Go to line…"), None, "ghost", self.goto_line, "Ctrl+G"))
        lay.addLayout(bar)
        self.note = ui.label(GENERATED_NOTE, "notice", wrap=True)
        self.note.setVisible(generated)
        lay.addWidget(self.note)
        self.text = QPlainTextEdit()
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setFont(theme.mono_font())
        lay.addWidget(self.text, 1)
        self.where = ui.label(path, "muted")
        lay.addWidget(self.where)
        with open(path, encoding="utf-8", errors="replace") as fh:
            self.text.setPlainText(fh.read())
        self.text.document().setModified(False)
        self.text.document().modificationChanged.connect(self._title)
        self.text.cursorPositionChanged.connect(self._where)
        QShortcut(QKeySequence.StandardKey.Save, self, self.save)
        QShortcut(QKeySequence.StandardKey.Find, self, lambda: (self.find_ed.setFocus(), self.find_ed.selectAll()))
        QShortcut(QKeySequence("Ctrl+G"), self, self.goto_line)
        QShortcut(QKeySequence("Shift+Return"), self.find_ed, lambda: self.find(back=True))

    def _title(self, modified):
        self.setWindowTitle(("● " if modified else "") + os.path.basename(self.path))

    def _where(self):
        c = self.text.textCursor()
        self.where.setText(f"{self.path}   ·   " + tr("line {0}, column {1}").format(c.blockNumber() + 1,
                                                                                    c.positionInBlock() + 1))

    def save(self):
        try:
            with open(self.path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(self.text.toPlainText())
        except OSError as exc:
            QMessageBox.warning(self, tr("Could not save"), str(exc))
            return False
        self.text.document().setModified(False)
        return True

    def find(self, back=False):
        q = self.find_ed.text()
        if not q:
            return False
        flags = QTextDocument.FindFlag.FindBackward if back else QTextDocument.FindFlag(0)
        if self.text.find(q, flags):
            return True
        c = self.text.textCursor()                      # wrap around
        c.movePosition(QTextCursor.MoveOperation.End if back else QTextCursor.MoveOperation.Start)
        self.text.setTextCursor(c)
        return self.text.find(q, flags)

    def goto_line(self, line=None):
        n = self.text.blockCount()
        if line is None:
            line, ok = QInputDialog.getInt(self, tr("Go to line"), tr("Line (1–{0})").format(n),
                                           self.text.textCursor().blockNumber() + 1, 1, n)
            if not ok:
                return
        block = self.text.document().findBlockByNumber(max(0, min(n, line) - 1))
        c = self.text.textCursor()
        c.setPosition(block.position())
        self.text.setTextCursor(c)
        self.text.centerCursor()

    def closeEvent(self, event):
        if self.text.document().isModified():
            r = ui.ask_save(self, self.windowTitle(), tr("“{0}” has unsaved changes.").format(os.path.basename(self.path)))
            if r == "save" and not self.save() or r not in ("save", "discard"):
                event.ignore()
                return
        super().closeEvent(event)
