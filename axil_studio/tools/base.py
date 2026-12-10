"""Base class for a tool page. A page works the same inside the hub and in its own window."""

from PySide6.QtWidgets import QMessageBox, QVBoxLayout, QWidget

from axil_studio import theme, ui
from axil_studio.project import ProjectContext
from axil_studio.i18n import tr


class ToolPage(QWidget):
    tool_id = ""
    title = ""
    short_title = ""        # sidebar label
    subtitle = ""
    description = ""        # home page card text
    icon_name = "file"
    hub_text = ""           # one line under the tool on the start page

    def __init__(self, ctx: ProjectContext, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.ctx = ctx
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(0, 0, 0, 0)     # the bar runs the full width, like the start page
        self.outer.setSpacing(0)
        # one bar: icon, name, version, then the tool's commands (pages add them with header.add /
        # header.sep), status and the main action on the right (header.add_right)
        self.header = ui.ToolHeader(self.title, self.icon_name, "", self.subtitle)
        self.outer.addWidget(self.header)
        ctx.state_changed.connect(self._update_context)
        self._update_context()
        self.body = QVBoxLayout()
        self.body.setContentsMargins(12, 12, 12, 12)
        self.body.setSpacing(12)
        self.outer.addLayout(self.body, 1)
        ctx.replaced.connect(self.on_project_replaced)
        # bound methods (not lambdas) so the connections die with the page
        ctx.modified.connect(self._on_modified)
        theme.manager().changed.connect(self._on_theme)

    # ------------------------------------------------------------ hooks for subclasses
    def on_project_replaced(self):
        self.on_project_modified()

    def on_project_modified(self):
        pass

    def on_theme(self):
        pass

    def can_close(self):
        """Return False to keep the window open."""
        return True

    def shutdown(self):
        """The window is closing: release ports, threads ..."""

    def build_menus(self, menubar):
        """Add the tool's own menus to its window's menu bar."""

    # ------------------------------------------------------------ other tools
    def open_tool(self, tool_id):
        """Open (or raise) another tool's window that shares this page's project; returns the window."""
        from PySide6.QtWidgets import QApplication
        from axil_studio.hub import HubWindow, ToolWindow
        from axil_studio.tools import resolve
        tool_id = resolve(tool_id)
        hub = next((w for w in QApplication.topLevelWidgets() if isinstance(w, HubWindow) and w.ctx is self.ctx),
                   None)
        if hub is not None:
            return hub.open_tool_window(tool_id)
        for w in QApplication.topLevelWidgets():     # stand-alone launch: reuse an open window
            if isinstance(w, ToolWindow) and w.ctx is self.ctx and w.page.tool_id == tool_id and w.isVisible():
                w.showNormal()
                w.raise_()
                w.activateWindow()
                return w
        w = ToolWindow(self.ctx, tool_id, owned=False)
        self._windows = [x for x in getattr(self, "_windows", []) if x is not None] + [w]
        w.show()
        return w

    def edit_register_map(self, ip_name, reg=None, field=None):
        """Every register-map edit goes through the Register Map Editor."""
        w = self.open_tool("regmap")
        w.page.edit_project_ip(ip_name, reg, field)
        return w

    def edit_address_map(self, instance=None):
        """Every address edit goes through the System Builder (its address map view)."""
        w = self.open_tool("system")
        w.page.select_instance(instance)
        return w

    def pick_ip(self, title=tr("Select IP"), note=""):
        """Choose an IP in the IP Library (project IPs or any open library). A library IP is
        brought into the project first. Returns the project IP definition name or None."""
        from axil_studio.tools.ip_library import IPPickerDialog
        return IPPickerDialog.pick(self, self.ctx, title, note)

    # ------------------------------------------------------------ helpers
    def _on_modified(self, source):
        if source != self.tool_id:
            self.on_project_modified()

    def _update_context(self):
        self.header.set_context(self.ctx.display_name, self.ctx.path or tr("Not saved yet"))

    def _on_theme(self):
        self.header.retint()
        ui.refresh_icons(self)
        self.on_theme()

    def status(self, text, ms=5000):
        win = self.window()
        if hasattr(win, "statusBar"):
            win.statusBar().showMessage(text, ms)

    def error(self, title, exc):
        QMessageBox.critical(self, title, str(exc))
