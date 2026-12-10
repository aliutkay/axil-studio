"""AXIL Studio main window (hub) and the stand-alone tool window."""

import argparse
import os
import sys

from PySide6.QtCore import QCoreApplication, QObject, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
                               QStackedWidget, QVBoxLayout, QWidget)

from axil_studio import APP_NAME, ORG_NAME, ROOT, icons, theme, ui, version_text
from axil_studio.project import PROJECT_FILTER, ProjectContext
from axil_studio.tools import TOOLS, TOOLS_BY_ID, resolve
from axil_studio import errors, i18n
from axil_studio.i18n import tr



# ============================================================================ project menu
class ProjectActions:
    """New / open / save handling shared by the hub and the stand-alone windows."""

    def __init__(self, window: QMainWindow, ctx: ProjectContext):
        self.win, self.ctx = window, ctx

    def build_menu(self, menubar):
        m = menubar.addMenu(tr("&Project"))
        self._act(m, tr("New project"), self.new, QKeySequence.StandardKey.New)
        self._act(m, tr("Open…"), self.open, QKeySequence.StandardKey.Open)
        self.recent_menu = m.addMenu(tr("Recent projects"))
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        self._act(m, tr("Save"), self.save, QKeySequence.StandardKey.Save)
        self._act(m, tr("Save as…"), self.save_as, QKeySequence.StandardKey.SaveAs)
        m.addSeparator()
        self._act(m, tr("Quit"), self.win.close, QKeySequence.StandardKey.Quit)
        return m

    def build_edit_menu(self, menubar, page=None):
        """Undo / redo. In a tool with its own history (the Register Map Editor's unsaved register
        map) they act on that; everywhere else on the project."""
        m = menubar.addMenu(tr("&Edit"))
        self._page = page
        self.undo_act = self._act(m, tr("Undo"), self.undo, QKeySequence.StandardKey.Undo)
        self.redo_act = self._act(m, tr("Redo"), self.redo, QKeySequence.StandardKey.Redo)
        m.aboutToShow.connect(self._sync_edit)
        return m

    def _history(self):
        target = getattr(self._page, "history_target", None)
        return target() if callable(target) else self.ctx

    def _sync_edit(self):
        h = self._history()
        self.undo_act.setEnabled(h.can_undo())
        self.redo_act.setEnabled(h.can_redo())

    def _say(self, text):
        bar = self.win.statusBar() if hasattr(self.win, "statusBar") else None
        if bar is not None:
            bar.showMessage(text, 3000)

    def undo(self):
        self._say(tr("Undone") if self._history().undo() else tr("Nothing to undo"))

    def redo(self):
        self._say(tr("Redone") if self._history().redo() else tr("Nothing to redo"))

    def _act(self, menu, text, slot, shortcut=None):
        a = QAction(text, self.win)
        if shortcut:
            a.setShortcut(shortcut)
        a.triggered.connect(slot)
        menu.addAction(a)
        return a

    def _fill_recent(self):
        self.recent_menu.clear()
        items = self.ctx.recent()
        if not items:
            a = self.recent_menu.addAction(tr("(empty)"))
            a.setEnabled(False)
        for p in items:
            self.recent_menu.addAction(os.path.basename(p), lambda *_, p=p: self.open(p))

    def confirm_discard(self):
        if not self.ctx.dirty:
            return True
        r = ui.ask_save(self.win, APP_NAME, tr("Project “{0}” has unsaved changes.").format(self.ctx.project.name))
        if r == "save":
            return self.save()
        return r == "discard"

    def new(self):
        if self.confirm_discard():
            self.ctx.new()

    def open(self, path=None):
        if not self.confirm_discard():
            return False
        if not path:
            path, _ = QFileDialog.getOpenFileName(self.win, tr("Open project"), os.path.dirname(self.ctx.path or ROOT),
                                                  PROJECT_FILTER)
            if not path:
                return False
        try:
            self.ctx.open(path)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            QMessageBox.critical(self.win, tr("Could not open the project"), f"{path}\n\n{exc}")
            return False
        return True

    def save(self):
        if not self.ctx.path:
            return self.save_as()
        try:
            self.ctx.save()
        except OSError as exc:
            QMessageBox.critical(self.win, tr("Could not save"), str(exc))
            return False
        return True

    def save_as(self):
        start = self.ctx.path or os.path.join(ROOT, f"{self.ctx.project.name}.axproj.json")
        path, _ = QFileDialog.getSaveFileName(self.win, tr("Save project"), start, PROJECT_FILTER)
        if not path:
            return False
        if not path.endswith(".json"):
            path += ".axproj.json"
        try:
            self.ctx.save(path)
        except OSError as exc:
            QMessageBox.critical(self.win, tr("Could not save"), str(exc))
            return False
        return True


class _ThemeMenu(QObject):
    """Theme actions of one window's View menu. A QObject child of the window, so its connection to
    the theme manager ends with the window (a plain function would outlive the deleted actions)."""

    def __init__(self, window, menu):
        super().__init__(window)
        self.group = []
        for mode in theme.MODES:
            a = QAction(theme.MODE_LABELS[mode], window, checkable=True)
            a.setChecked(theme.manager().mode == mode)
            a.triggered.connect(lambda _=False, mode=mode: theme.manager().set_mode(mode))
            menu.addAction(a)
            self.group.append((mode, a))
        theme.manager().changed.connect(self.sync)

    def sync(self):
        for mode, a in self.group:
            a.setChecked(theme.manager().mode == mode)


def build_tools_menu(window, menubar, open_cb):
    """Every tool (Ctrl+1 …): the hub opens them, a tool window jumps to another one."""
    m = menubar.addMenu(tr("&Tools"))
    for i, tool in enumerate(TOOLS):
        a = m.addAction(icons.icon(tool.icon_name, "accent", 16), tool.title,
                        lambda *_, t=tool: open_cb(t.tool_id))
        a.setShortcut(QKeySequence(f"Ctrl+{i + 1}"))
    return m


def build_help_menu(window, menubar):
    m = menubar.addMenu(tr("&Help"))
    m.addAction(tr("About {0}").format(APP_NAME), lambda: show_about(window))
    m.addAction(tr("Open log folder"), open_logs)
    return m


def open_logs():
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    os.makedirs(errors.log_dir(), exist_ok=True)
    QDesktopServices.openUrl(QUrl.fromLocalFile(errors.log_dir()))


def show_about(parent):
    QMessageBox.about(parent, tr("About {0}").format(APP_NAME),
                      f"<b>{APP_NAME}</b> {version_text()}<br><br>"
                      + tr("Register maps, the system's addresses and connections, HDL export and on-hardware testing for AXI4-Lite IPs.")
                      + "<br><br>" + tr("Includes ZipCPU wb2axip cores (Apache 2.0, Gisselquist Technology LLC)."))


def window_title(ctx, tool=None):
    """“project — tool — AXIL Studio” (no project open: without the project)."""
    parts = ([ctx.display_name] if ctx.is_open else []) + ([tool] if tool else []) + [APP_NAME]
    return " — ".join(parts)


def build_view_menu(window, menubar):
    m = menubar.addMenu(tr("&View"))
    window._theme_menu = _ThemeMenu(window, m.addMenu(tr("Theme")))
    build_language_menu(window, m.addMenu(tr("Language")))
    return m


def build_language_menu(window, menu):
    """Interface languages; the choice is used from the next start (offers to restart now)."""
    current = i18n.saved_language()
    group = QActionGroup(menu)
    group.setExclusive(True)
    actions = {}
    for code, name in i18n.LANGUAGES.items():
        a = QAction(name, window, checkable=True)
        a.setChecked(code == current)
        a.triggered.connect(lambda *_, code=code: change_language(window, code, actions))
        group.addAction(a)
        menu.addAction(a)
        actions[code] = a
    if os.environ.get(i18n.ENV):
        menu.addSeparator()
        note = menu.addAction(tr("Set by {0}={1} for this run").format(i18n.ENV, os.environ[i18n.ENV]))
        note.setEnabled(False)


def change_language(window, code, actions=None):
    if code == i18n.saved_language():
        if actions and code in actions:
            actions[code].setChecked(True)
        return
    try:
        i18n.set_saved_language(code)
    except OSError as exc:
        if actions:
            cur = i18n.saved_language()
            if cur in actions:
                actions[cur].setChecked(True)
        QMessageBox.critical(window, APP_NAME, str(exc))
        return
    if actions and code in actions:
        actions[code].setChecked(True)
    if ui.confirm(window, tr("Language"), tr("The language changes when {0} starts again. Restart now?").format(APP_NAME),
                  ok=tr("Restart"), cancel=tr("Later")):
        restart_application()


def _restart_args():
    """Arguments to re-launch the application (handles both studio.py and python -m axil_studio)."""
    main_mod = sys.modules.get("__main__")
    spec = getattr(main_mod, "__spec__", None)
    if spec is not None and spec.name == "axil_studio.__main__":
        return ["-m", "axil_studio"] + sys.argv[1:]
    if sys.argv and os.path.basename(sys.argv[0]) == "__main__.py":
        return ["-m", "axil_studio"] + sys.argv[1:]
    return list(sys.argv)


def restart_application():
    """Close every window (they ask about unsaved changes) and start the program again."""
    from PySide6.QtCore import QProcess
    app = QApplication.instance()
    app.closeAllWindows()
    if any(w.isVisible() for w in app.topLevelWidgets() if isinstance(w, QMainWindow)):
        return                                  # a window was kept open (unsaved changes): no restart
    QProcess.startDetached(sys.executable, _restart_args())
    app.quit()


# ============================================================================ home page
def _passive(w):
    """A label inside a clickable row: the row gets the mouse."""
    w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    return w


class _RowButton(QPushButton):
    """A flat button laid out like a list row (icon and two lines of text)."""

    def sizeHint(self):
        return self.layout().sizeHint()

    def minimumSizeHint(self):
        return self.layout().minimumSize()


class ToolRow(_RowButton):
    """One tool on the start page: icon tile, name and a one-line description; click opens it."""

    def __init__(self, tool_cls, open_cb):
        super().__init__()
        self.setObjectName("HubTool")
        self.tool_cls = tool_cls
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tool_cls.subtitle)
        self.setAccessibleName(tool_cls.title)
        self.clicked.connect(open_cb)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 8, 10, 8)
        lay.setSpacing(12)
        self.tile = _passive(QLabel())
        self.tile.setObjectName("HubTile")
        self.tile.setFixedSize(32, 32)
        self.tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.tile)
        text = QVBoxLayout()
        text.setSpacing(1)
        name = _passive(QLabel(tool_cls.title))
        name.setStyleSheet("font-size: 14px; font-weight: 500;")
        text.addWidget(name)
        text.addWidget(_passive(ui.label(tool_cls.hub_text or tool_cls.subtitle, "muted")))
        self.info = _passive(QLabel())
        self.info.setObjectName("HubToolInfo")
        self.info.hide()
        text.addWidget(self.info)
        lay.addLayout(text, 1)
        self.retint()

    def set_info(self, text, state="ok"):
        """What the tool has in the open project ("" = nothing to say); state: ok | warn | off."""
        t = theme.manager().tokens
        color = {"ok": t["success"], "warn": t["highlight"]}.get(state, t["muted"])
        self.info.setText(f'<span style="color:{color}">●</span>&nbsp; {text}' if text else "")
        self.info.setVisible(bool(text))

    def retint(self):
        self.tile.setPixmap(icons.pixmap(self.tool_cls.icon_name, 16, theme.manager().tokens["accent"]))


class ProjectCard(QFrame):
    """The start page's top card: what is open. No project: says so, with New / Open. A project:
    its name (click the pencil, or double-click, to rename it), where it is saved, unsaved
    changes, Save and Close."""

    def __init__(self, hub):
        super().__init__()
        self.setObjectName("HubProject")
        self.hub, self.ctx = hub, hub.ctx
        lay = QHBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(16)
        self.tile = QLabel()
        self.tile.setObjectName("HubProjectTile")
        self.tile.setFixedSize(46, 46)
        self.tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.tile, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(3)
        self.kicker = ui.label("", "hubKicker")
        text.addWidget(self.kicker)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.names = QStackedWidget()
        self.names.setStyleSheet("background: transparent;")
        self.name = QLabel()
        self.name.setObjectName("HubProjectName")
        self.name.mouseDoubleClickEvent = lambda _ev: self.start_rename()
        self.name_ed = QLineEdit()
        self.name_ed.setObjectName("HubProjectEdit")
        self.name_ed.returnPressed.connect(self.finish_rename)
        self.name_ed.editingFinished.connect(self.finish_rename)
        self.names.addWidget(self.name)
        self.names.addWidget(self.name_ed)
        self.names.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        row.addWidget(self.names)
        self.rename_btn = ui.button("", "edit", "ghost", self.start_rename, tr("Rename the project"))
        self.rename_btn.setFixedSize(28, 28)
        row.addWidget(self.rename_btn)
        self.unsaved = ui.label(tr("Unsaved changes"), "pill")
        self.unsaved.setProperty("state", "warn")
        row.addWidget(self.unsaved)
        row.addStretch(1)
        text.addLayout(row)
        self.where = ui.label("", "hubPath")
        text.addWidget(self.where)
        lay.addLayout(text, 1)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(8)
        self.new_btn = ui.button(tr("New project…"), "file", None, hub.actions.new, tr("Start an empty project"))
        self.open_btn = ui.button(tr("Open project…"), "folder", "primary", lambda: hub.actions.open(),
                                  tr("Open a project file"))
        self.save_btn = ui.button(tr("Save"), "save", "primary", hub.actions.save, tr("Save the project"))
        self.close_btn = ui.button(tr("Close project"), None, None, hub.close_project,
                                   tr("Close the project (asks about unsaved changes)"))
        for b in (self.new_btn, self.open_btn, self.save_btn, self.close_btn):
            self.buttons.addWidget(b)
        lay.addLayout(self.buttons)
        self.refresh()

    def refresh(self):
        ctx = self.ctx
        is_open = ctx.is_open
        self.setProperty("open", is_open)
        theme.repolish(self)
        t = theme.manager().tokens
        self.tile.setPixmap(icons.pixmap("folder", 24, t["accent"] if is_open else t["muted"]))
        self.kicker.setText(tr("OPEN PROJECT") if is_open else "")
        self.kicker.setVisible(is_open)
        if self.names.currentIndex() == 0:
            self.name.setText(ctx.project.name if is_open else tr("No project open"))
        self.rename_btn.setVisible(is_open)
        self.unsaved.setVisible(is_open and ctx.dirty)
        if is_open:
            self.where.setText(HomePage._short_path(ctx.path) if ctx.path else tr("Not saved yet"))
            self.where.setToolTip(ctx.path or "")
        else:
            self.where.setText(tr("Open a project or start a new one."))
        self.where.setProperty("role", "hubPath" if is_open else "muted")
        theme.repolish(self.where)
        for b, show in ((self.new_btn, not is_open), (self.open_btn, not is_open),
                        (self.save_btn, is_open), (self.close_btn, is_open)):
            b.setVisible(show)

    def start_rename(self):
        if not self.ctx.is_open:
            return
        self.name_ed.setText(self.ctx.project.name)
        self.name_ed.setMinimumWidth(max(260, self.name.width() + 40))
        self.names.setCurrentIndex(1)
        self.name_ed.setFocus()
        self.name_ed.selectAll()

    def finish_rename(self):
        if self.names.currentIndex() != 1:
            return
        self.names.setCurrentIndex(0)
        self.ctx.rename(self.name_ed.text())
        self.refresh()


class HomePage(QWidget):
    """Start page: what is open on top; Start (IPs, other projects) and Recent on the left, the
    tools on the right."""

    WIDTH = 920

    def __init__(self, hub):
        super().__init__()
        self.setObjectName("HubPage")
        self.hub, self.ctx = hub, hub.ctx
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        inner = QWidget()
        inner.setObjectName("HubPage")
        scroll.setWidget(inner)
        centre = QHBoxLayout(inner)
        centre.setContentsMargins(32, 36, 32, 32)
        body = QWidget()
        body.setMaximumWidth(self.WIDTH)
        centre.addStretch(1)
        centre.addWidget(body, 100)
        centre.addStretch(1)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(30)

        # ---- name and version (small: the project is what matters here)
        head = QHBoxLayout()
        head.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(icons.app_icon().pixmap(QSize(28, 28)))
        head.addWidget(logo)
        title = QLabel(APP_NAME)
        title.setStyleSheet("font-size: 15px; font-weight: 600;")
        head.addWidget(title)
        head.addWidget(ui.label(version_text(), "muted"))
        head.addStretch(1)
        lay.addLayout(head)

        self.card = ProjectCard(hub)
        lay.addWidget(self.card)

        cols = QHBoxLayout()
        cols.setSpacing(56)
        lay.addLayout(cols)

        # ---- left: Start and Recent
        left = QVBoxLayout()
        left.setSpacing(4)
        left.addWidget(ui.label(tr("Start"), "hubHead"))
        left.addSpacing(6)
        self.lib_btn = self._link(tr("Manage IPs"), "library", lambda: hub.open_tool_window("library"),
                                  tr("IP Library: the project's IPs and their address-map instances, IP libraries"))
        self.other_btn = self._link(tr("Open another project…"), "folder", lambda: hub.actions.open(),
                                    tr("Open a project file"))
        self.newp_btn = self._link(tr("New project…"), "file", hub.actions.new, tr("Start an empty project"))
        for b in (self.lib_btn, self.other_btn, self.newp_btn):
            left.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        left.addSpacing(24)
        left.addWidget(ui.label(tr("Recent"), "hubHead"))
        left.addSpacing(6)
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(2)
        left.addLayout(self.recent_box)
        left.addStretch(1)
        lw = QWidget()
        lw.setLayout(left)
        left.setContentsMargins(0, 0, 0, 0)
        lw.setFixedWidth(400)
        cols.addWidget(lw)

        # ---- right: the tools (IP Library opens from Start)
        right = QVBoxLayout()
        right.setSpacing(2)
        self.tools_head = ui.label(tr("Tools"), "hubHead")
        right.addWidget(self.tools_head)
        right.addSpacing(6)
        self.cards = []
        for tool in (t for t in TOOLS if t.tool_id != "library"):
            row = ToolRow(tool, lambda _=False, t=tool: hub.open_tool_window(t.tool_id))
            right.addWidget(row)
            self.cards.append(row)
        right.addStretch(1)
        cols.addLayout(right, 1)
        lay.addStretch(1)

        self._gens = None                 # HDL generators, found once
        self.ctx.state_changed.connect(self.refresh)
        self.ctx.replaced.connect(self.refresh)
        theme.manager().changed.connect(self.retint)
        self._link_timer = QTimer(self)       # the Debug Bridge's link comes and goes on its own
        self._link_timer.timeout.connect(self._refresh_link)
        self._link_timer.start(2000)
        self.refresh()

    # ---- what each tool has in the open project
    def refresh_info(self):
        for row in self.cards:
            text, state = self.tool_info(row.tool_cls.tool_id) if self.ctx.is_open else ("", "off")
            row.set_info(text, state)

    def _refresh_link(self):
        if self.ctx.is_open and self.isVisible():
            for row in self.cards:
                if row.tool_cls.tool_id == "debug":
                    row.set_info(*self.tool_info("debug"))

    def tool_info(self, tool_id):
        from axil_studio.core import addrmap as A
        proj = self.ctx.project
        try:
            if tool_id == "regmap":
                n = sum(len(ip.registers) for ip in proj.ips)
                ips = tr("1 IP") if len(proj.ips) == 1 else tr("{0} IPs").format(len(proj.ips))
                regs = tr("1 register") if n == 1 else tr("{0} registers").format(n)
                return f"{ips} · {regs}", "ok" if proj.ips else "off"
            if tool_id == "system":
                blocks = len(proj.all_instances()) + len(A.xbar_masters(proj, None))
                conns = sum(1 for b in A.levels(proj) if proj.level(b))
                bl = tr("1 block") if blocks == 1 else tr("{0} blocks").format(blocks)
                cn = tr("1 connection") if conns == 1 else tr("{0} connections").format(conns)
                return f"{bl} · {cn}", "ok" if proj.instances else "off"
            if tool_id == "hdlgen":
                from axil_studio.core import export as E
                if self._gens is None:
                    from axil_studio.core import generators as GN
                    from axil_studio.interfaces.host import settings_folders
                    libs = [lib.path for lib in self.ctx.libraries if getattr(lib, "path", None)]
                    self._gens = GN.discover(settings_folders(), libs)[0]
                d = os.path.dirname(os.path.abspath(self.ctx.path)) if self.ctx.path else ""
                pl = E.plan(proj, self._gens, d)
                text = tr("1 file") if len(pl.items) == 1 else tr("{0} files").format(len(pl.items))
                if pl.errors:
                    k = len(pl.errors)
                    return text + " · " + (tr("1 problem") if k == 1 else tr("{0} problems").format(k)), "warn"
                return text, "ok" if pl.items else "off"
            if tool_id == "debug":
                w = self.hub.tool_windows.get("debug")
                link = getattr(getattr(w, "page", None), "link", None)
                if link is not None and link.connected:
                    return tr("Connected"), "ok"
                return tr("Not connected"), "off"
        except Exception:  # noqa: BLE001 - a summary line must never break the start page
            return "", "off"
        return "", "off"

    def _link(self, text, icon, slot, tip):
        b = QPushButton(text)
        b.setObjectName("HubLink")
        b.setProperty("iconName", icon)
        b.setIcon(icons.icon(icon, "accent", 16))
        b.setIconSize(QSize(16, 16))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(tip)
        b.clicked.connect(slot)
        return b

    def retint(self):
        self.card.refresh()
        for c in self.cards:
            c.retint()
        for b in self.findChildren(QPushButton, "HubLink"):
            b.setIcon(icons.icon(b.property("iconName"), "accent", 16))

    def refresh(self):
        is_open = self.ctx.is_open
        self.card.refresh()
        self.other_btn.setVisible(is_open)
        self.newp_btn.setVisible(is_open)
        self.tools_head.setText(tr("Tools · on this project") if is_open else tr("Tools"))
        self.refresh_info()
        while self.recent_box.count():
            w = self.recent_box.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        here = os.path.abspath(self.ctx.path) if is_open and self.ctx.path else None
        recent = [r for r in self.ctx.recent() if os.path.abspath(r) != here]   # the open one is on top
        if not recent:
            self.recent_box.addWidget(ui.label(tr("No recent projects"), "muted"))
            return
        for path in recent[:6]:
            self.recent_box.addWidget(self._recent_row(path), 0, Qt.AlignmentFlag.AlignLeft)

    def _recent_row(self, path):
        b = _RowButton()
        b.setObjectName("HubRecent")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(path)
        b.clicked.connect(lambda _=False, p=path: self.hub.actions.open(p))
        lay = QVBoxLayout(b)
        lay.setContentsMargins(0, 5, 8, 5)
        lay.setSpacing(1)
        name = os.path.basename(path)
        for suffix in (".axproj.json", ".json"):
            if name.endswith(suffix):
                name = name[:-len(suffix)]
                break
        lay.addWidget(_passive(ui.label(name, "hubName")))
        short = self._short_path(path)
        lay.addWidget(_passive(ui.label(short, "hubPath")))
        b.setAccessibleName(name)
        return b

    @staticmethod
    def _short_path(path):
        home = os.path.expanduser("~")
        p = os.path.abspath(path)
        if p.startswith(home + os.sep):
            p = "~" + p[len(home):]
        return p if len(p) <= 54 else "…" + p[-53:]


# ============================================================================ hub window
class HubWindow(QMainWindow):
    """Launcher: start page with the tools. Every tool opens in its own window that shares the project."""

    def __init__(self, ctx: ProjectContext):
        super().__init__()
        self.ctx = ctx
        self.actions = ProjectActions(self, ctx)
        self.tool_windows = {}
        self._closing = False
        self.resize(1080, 760)
        self.setMinimumSize(QSize(860, 600))
        self.home = HomePage(self)
        self.setCentralWidget(self.home)

        mb = self.menuBar()
        self.actions.build_menu(mb)
        self.actions.build_edit_menu(mb)
        build_view_menu(self, mb)
        build_tools_menu(self, mb, self.open_tool_window)
        build_help_menu(self, mb)
        self.statusBar().showMessage(tr("Ready"))
        ctx.state_changed.connect(self._update_title)
        self._update_title()

    def open_tool_window(self, tool_id):
        tool_id = resolve(tool_id)
        w = self.tool_windows.get(tool_id)
        if w is None:
            w = ToolWindow(self.ctx, tool_id, owned=False)
            w.destroyed.connect(lambda *_, k=tool_id: self._closed(k))
            self.tool_windows[tool_id] = w
            g = self.geometry()
            w.move(g.left() + 40 * (1 + list(TOOLS_BY_ID).index(tool_id)), g.top() + 30)
            w.show()
        else:
            w.showNormal()
        w.raise_()
        w.activateWindow()
        return w

    def close_project(self):
        if self.actions.confirm_discard():
            self.ctx.close()

    def _closed(self, tool_id):
        self.tool_windows.pop(tool_id, None)

    def _update_title(self):
        self.setWindowTitle(window_title(self.ctx))

    def closeEvent(self, ev):
        wins = list(self.tool_windows.values())
        if not all(w.page.can_close() for w in wins) or not self.actions.confirm_discard():
            ev.ignore()
            return
        self._closing = True
        for w in wins:
            w.page.shutdown()
            w.force_close()
        ev.accept()


# ============================================================================ stand-alone tool
class ToolWindow(QMainWindow):
    """One tool in its own window. `owned`: the window owns the project (stand-alone launch)
    rather than sharing the hub's, so it asks to save on close."""

    def __init__(self, ctx: ProjectContext, tool_id, owned=True):
        super().__init__()
        self.ctx, self.owned = ctx, owned
        cls = TOOLS_BY_ID[resolve(tool_id)]
        self.page = cls(ctx)
        self.tool_title = cls.title
        self.setCentralWidget(self.page)
        self.resize(1180, 780)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.actions = ProjectActions(self, ctx)
        self._forced = False
        self.actions.build_menu(self.menuBar())
        self.actions.build_edit_menu(self.menuBar(), self.page)
        self.page.build_menus(self.menuBar())
        build_view_menu(self, self.menuBar())
        build_tools_menu(self, self.menuBar(), self.page.open_tool)
        build_help_menu(self, self.menuBar())
        issues = getattr(self.page, "issues", None)
        if issues is not None:            # validation lives in the bottom line, not in a panel
            self.statusBar().addPermanentWidget(issues)
        self.statusBar().showMessage(tr("Ready"))
        ctx.state_changed.connect(self._update_title)
        self._update_title()

    def _update_title(self):
        self.setWindowTitle(window_title(self.ctx, self.tool_title))

    def force_close(self):
        """Close without asking (the hub already asked)."""
        self._forced = True
        self.close()

    def closeEvent(self, ev):
        if not self._forced and (not self.page.can_close() or
                                 (self.owned and not self.actions.confirm_discard())):
            ev.ignore()
            return
        if not self._forced:
            self.page.shutdown()
        ev.accept()


# ============================================================================ entry point
def install_qt_translations(app):
    """Qt's own dialogs and buttons (file dialogs, Yes/No, Save/Cancel ...) in the interface language."""
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
    code = i18n.language()
    app._translators = []
    if code == "en":
        QLocale.setDefault(QLocale(QLocale.Language.English, QLocale.Country.UnitedStates))
        return
    QLocale.setDefault(QLocale(code))
    path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    for name in (f"qtbase_{code}", f"qt_{code}"):
        qtr = QTranslator(app)
        if qtr.load(name, path):
            app.installTranslator(qtr)
            app._translators.append(qtr)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="axil_studio", description=APP_NAME)
    ap.add_argument("--tool", choices=sorted(TOOLS_BY_ID), help=tr("open only this tool in its own window"))
    ap.add_argument("project", nargs="?", help=tr(".axproj.json file"))
    args = ap.parse_args(argv)

    QCoreApplication.setOrganizationName(ORG_NAME)
    QCoreApplication.setApplicationName(APP_NAME)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationDisplayName(APP_NAME)
    install_qt_translations(app)
    errors.install()                             # unexpected errors: log file + dialog
    app.setWindowIcon(icons.app_icon())
    if sys.platform.startswith("win"):           # own task-bar entry and icon, not python.exe's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AXILStudio.AXILStudio")
        except (AttributeError, OSError):
            pass
    theme.install(app)

    ctx = ProjectContext(app)
    if args.project:
        try:
            ctx.open(args.project)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(None, tr("Could not open the project"), f"{args.project}\n\n{exc}")

    win = ToolWindow(ctx, args.tool) if args.tool else HubWindow(ctx)
    win.show()
    return app.exec()
