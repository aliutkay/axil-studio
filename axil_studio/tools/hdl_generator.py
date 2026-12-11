"""HDL Generator: every block of the design and its HDL, made and exported in one place.

The list shows the blocks the project needs, each by itself (core/export.blocks):
  * Slaves (System Builder): an IP placed in the address map; one row per instance when its IP has an HDL
    generator (UART1, UART2 …), else one row for the IP (its slave generated from the register map,
    or its own HDL files);
  * Masters (System Builder): the bus masters, e.g. the hexbus Debug Bridge, made by their
    generator; marked "not configured" while they run on the generator's defaults;
  * Crossbars and Sequencers: the crossbar wrappers (ip/interconnect/) and the command sequencer
    blocks (ip/cmd_seq/) the System Builder asks for;
  * Added by hand: a generator block nothing else brings.
Under a block are the export files it needs (shared sources included). The details on the right
show the selected block, its actions and the selected file. Blocks can be exported by themselves
(tick them: "Export selected") or all together ("Export all"); every file can be opened in Notepad++
or in a small built-in editor.
"""

import copy
import json
import os
import re
import shutil
import subprocess
import tempfile

from PySide6.QtCore import QPoint, QProcess, QProcessEnvironment, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QRadioButton, QSplitter,
                               QStackedWidget, QTabWidget, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from axil_studio import ROOT, APP_NAME, theme, ui, version_text
from axil_studio.core import axilgen as G
from axil_studio.core import axilpack
from axil_studio.core import export as E
from axil_studio.core import generators as GN
from axil_studio.core import hdlspec as H
from axil_studio.core.model import hex32
from axil_studio.i18n import language, tr
from axil_studio.tools import hdl_editor
from axil_studio.tools.base import ToolPage

ROLE = Qt.ItemDataRole.UserRole
GEN_KINDS = ("instance", "ip", "master", "block")      # blocks a generator makes (Configure…)
SECTION_TEXT = {"slaves": tr("Slaves · System Builder"),
                "masters": tr("Masters · System Builder"),
                "xbars": tr("Interconnects · System Builder → ip/interconnect/"),
                "seqs": tr("Command sequencers · System Builder bridges → ip/cmd_seq/"),
                "hand": tr("Added by hand")}
FILE_KIND = {"source": tr("IP source"), "slave": tr("generated slave"), "block": tr("generated block"),
             "xbar": tr("generated crossbar"), "cmd_seq": tr("generated block")}
STATE_TEXT = {"new": tr("new"), "changed": tr("changed"), "same": tr("up to date")}
REMOVE_WHY = {"slaves": tr("placed in the System Builder: remove it there"),
              "masters": tr("a master of the System Builder: remove it there"),
              "xbars": tr("made from the System Builder's connections"),
              "seqs": tr("a subsystem of the System Builder: remove it there")}


class HdlGeneratorPage(ToolPage):
    tool_id = "hdlgen"
    title = "HDL Generator"
    short_title = "HDL Generator"
    subtitle = tr("Every block of the design and its HDL: slaves, interconnects, command sequencers; exported together or one by one.")
    description = tr("Makes and exports all of the project's HDL: each IP's own sources, the AXI4-Lite slaves of the register maps, parameterless HDL Designer blocks set up in each IP's generator, the interconnects (axilxbar) and the command sequencer blocks, one copy of every file.")
    icon_name = "generator"
    hub_text = tr("Make and export the project's HDL")

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.gens = {}
        self._procs = []
        self._plan = E.Plan()
        self._blocks = []
        self._states = {}
        self._checked = set()           # keys of the blocks ticked for "Export selected"
        self._jobs = ui.Async(self)
        self._editors = []
        self.has_iverilog = bool(shutil.which("iverilog"))
        bar = self.header
        bar.add(tr("Add block…"), "plus", self.add_block,
                tr("An IP with a register map, a generator block or a ready-made module "
                   "(blocks of the System Builder come by themselves)"))
        self.cfg_btn = bar.add(tr("Configure…"), "edit", self.configure_selected,
                               tr("Set up the selected block in its generator application (clock, baud rate, pins …); "
                                  "double-click does the same"))
        self.edit_btn = bar.add(tr("Open in editor"), "file", lambda: self.open_in_editor(),
                                tr("Open the selected file in Notepad++ (or the built-in editor when it is not installed)"))
        bar.sep()
        bar.add(tr("Export folder…"), "folder", self.choose_outdir)
        bar.add(tr("Reload generators"), "refresh", self.reload)
        self.export_sel_btn = ui.button(tr("Export selected"), "play", None, self.export_selected,
                                        tr("Write only the ticked blocks (with the files they need)"))
        bar.add_right(self.export_sel_btn)
        self.export_btn = ui.button(tr("Export all"), "play", "primary", self.export_all,
                                    tr("Run every generator with its stored settings and write the export folder"))
        bar.add_right(self.export_btn)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(8)
        head = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(ui.label(tr("Blocks in this project"), "cardTitle"))
        self.summary = ui.label("", "muted")
        col.addWidget(self.summary)
        head.addLayout(col, 1)
        self.todo_pill = ui.Pill("")
        head.addWidget(self.todo_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        ll.addLayout(head)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Block"), tr("Comes from"), tr("Settings"), tr("Export"), ""])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        h = self.tree.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        h.resizeSection(0, 220)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        h.resizeSection(1, 190)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        ui.actions_column(h, 4)
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        self.tree.itemDoubleClicked.connect(self._double_clicked)
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        ll.addWidget(self.tree, 1)
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setTextFormat(Qt.TextFormat.PlainText)
        ll.addWidget(self.notes)
        self.out_label = ui.label("", "muted", wrap=True)
        ll.addWidget(self.out_label)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        card = ui.Card(margins=14, spacing=8)
        trow = QHBoxLayout()
        trow.setSpacing(8)
        self.d_title = ui.label(tr("Select a block"), "cardTitle")
        trow.addWidget(self.d_title)
        self.d_pill = ui.Pill("")
        trow.addWidget(self.d_pill)
        trow.addStretch(1)
        self.d_cfg = ui.button(tr("Configure…"), "edit", "primary", self.configure_selected)
        trow.addWidget(self.d_cfg)
        card.lay.addLayout(trow)
        self.d_sub = ui.label("", "muted", wrap=True)
        card.lay.addWidget(self.d_sub)
        arow = QHBoxLayout()
        arow.setSpacing(6)
        self.d_regmap = ui.button(tr("Edit register map"), "regmap", None, lambda: self._edit_regmap())
        self.d_export = ui.button(tr("Export this block"), "play", None, lambda: self.export_selected(self._block()))
        self.tb_btn = ui.button(tr("Run testbench"), "play", None, self.run_testbench,
                                tr("Self-checking testbench of the slave, with iverilog") if self.has_iverilog
                                else tr("iverilog not found"))
        self.d_ic = ui.button(tr("Connections in the System Builder…"), "system", None, lambda: self.open_tool("interconnect"))
        self.rm_btn = ui.button(tr("Remove"), "trash", "ghost", self.remove_block)
        for b in (self.d_regmap, self.d_export, self.tb_btn, self.d_ic, self.rm_btn):
            arow.addWidget(b)
        arow.addStretch(1)
        card.lay.addLayout(arow)
        self._loading = False
        self.packed_cb = QCheckBox(tr("Packed AXI wrapper for HDL Designer"))
        self.packed_cb.setToolTip(tr("Besides the IP with S_AXI_* ports, also generates a block with packed\nSLAVE_AXI_REQ / SLAVE_AXI_RSP ports (<module>_pk.v) for HDL Designer."))
        self.packed_cb.toggled.connect(self._packed_changed)
        self.packed_cb.hide()
        card.lay.addWidget(self.packed_cb)
        rl.addWidget(card)
        top = QHBoxLayout()
        self.pv_title = ui.label("", "mono")
        self.pv_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        top.addWidget(self.pv_title, 1)
        self.pv_edit = ui.button(tr("Open in editor"), "file", "ghost", lambda: self.open_in_editor())
        top.addWidget(self.pv_edit)
        rl.addLayout(top)
        self.pv_tabs = QTabWidget()
        self.pv_tabs.setDocumentMode(True)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.preview.setFont(theme.mono_font())
        self.pv_tabs.addTab(self.preview, tr("File"))
        self.spec_view = ui.SpecView(
            tr("HDL spec (read-only): the Verilog files of the selected slave or crossbar are made from this alone. Command line: python -m axil_studio.core.hdlspec <file> -o out"),
            self.save_hdlspec, tr("Save (.hdlspec.json)…"), tr("Write the HDL spec to a file"))
        self.pv_tabs.addTab(self.spec_view, "Spec")
        self.pv_tabs.currentChanged.connect(lambda *_: self._refresh_spec())
        rl.addWidget(self.pv_tabs, 1)
        split.addWidget(right)
        split.setSizes([760, 560])
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 3)
        self.body.addWidget(split, 1)
        self.reload()

    # ------------------------------------------------------------ data
    @property
    def proj(self):
        return self.ctx.project

    def _project_dir(self):
        return os.path.dirname(os.path.abspath(self.ctx.path)) if self.ctx.path else ""

    def build_menus(self, menubar):
        m = menubar.addMenu(tr("&HDL"))
        for text, slot in ((tr("Add block…"), self.add_block), (tr("Configure…"), self.configure_selected),
                           (tr("Open in editor"), lambda: self.open_in_editor()), (None, None),
                           (tr("Export selected"), self.export_selected), (tr("Export all"), self.export_all),
                           (tr("Export folder…"), self.choose_outdir), (None, None),
                           (tr("Reload generators"), self.reload),
                           (tr("Connections in the System Builder…"), lambda: self.open_tool("system"))):
            if text is None:
                m.addSeparator()
            else:
                m.addAction(text, slot)

    def reload(self):
        from axil_studio.interfaces.host import settings_folders
        libs = [lib.path for lib in getattr(self.ctx, "libraries", []) if getattr(lib, "path", None)]
        self.gens, errors = GN.discover(settings_folders(), libs)
        if errors:
            self.status("; ".join(errors), 10000)
        self.refresh()

    def plan(self):
        return E.plan(self.proj, self.gens, self._project_dir())

    def blocks(self):
        return list(self._blocks)

    def block(self, key):
        return next((b for b in self._blocks if b.key == key), None)

    def _gen_label(self, gid):
        g = self.gens.get(gid)
        return g.label(language()) if g else gid

    def _comes_from(self, b):
        where = f" · {hex32(b.base)}" if b.base is not None else ""
        if b.kind in GEN_KINDS:
            return self._gen_label(b.gen) + where
        if b.kind == "slave":
            return tr("Register map → slave") + where
        if b.kind == "source":
            return tr("Own HDL files") + where
        if b.kind == "external":
            return tr("Interconnect master")
        if b.kind == "xbar":
            return tr("Interconnect")
        if b.kind == "seq":
            return tr("Command sequencer") + where
        return ""

    def _settings_text(self, b):
        stored = (self.proj.hdl_gen or {}).get("blocks", {})
        if b.kind in GEN_KINDS:
            if b.gen not in self.gens:
                return tr("generator '{0}' not found").format(b.gen)
            return stored.get(b.name, {}).get("summary") if b.configured else tr("⚠ not configured")
        if b.kind == "slave":
            ip = self.proj.get_ip(b.ip)
            try:
                return tr("packed wrapper") if ip is not None and G.spec_from_ipblock(ip).packed else tr("plain AXI ports")
            except (G.SpecError, ValueError):
                return ""
        if b.kind == "source":
            ip = self.proj.get_ip(b.ip)
            return tr("{0} source files").format(len(ip.sources)) if ip is not None else ""
        if b.kind == "external":
            return tr("no HDL generator: its HDL is not made here")
        if b.kind == "xbar":
            x = next((x for x in H.project_xbar_specs(self.proj) if x.module == b.name), None)
            return tr("masters: {0} · slaves: {1}").format(x.nm, len(x.slaves)) if x is not None else ""
        if b.kind == "seq":
            inst = self.proj.get_instance(b.name)
            from axil_studio.core import cmdseq
            return f"SELF_ID {cmdseq.self_id(inst)}" if inst is not None else ""
        return ""

    def _state(self, b):
        st = [self._states.get(r) for r in b.rels]
        if not st or not self._states:
            return ""
        for s in ("new", "changed"):
            if s in st:
                return s
        return "same"

    def refresh(self):
        sel = self._selected()
        self._plan = pl = self.plan()
        self._blocks = E.blocks(self.proj, pl)
        keys = {b.key for b in self._blocks}
        self._checked &= keys
        out = self.outdir()
        self._states = E.status(pl, out) if out and os.path.isdir(out) else {}
        muted = QColor(theme.manager().tokens["muted"])
        warn = QColor(theme.manager().tokens.get("highlight", "#B26B00"))
        self.tree.blockSignals(True)
        self.tree.clear()
        sections = {}
        target = None
        for b in self._blocks:
            top = sections.get(b.section)
            if top is None:
                top = sections[b.section] = QTreeWidgetItem([SECTION_TEXT[b.section]])
                top.setData(0, ROLE, ("section", b.section))
                f = top.font(0)
                f.setBold(True)
                top.setFont(0, f)
                top.setForeground(0, muted)
                top.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.tree.addTopLevelItem(top)
                top.setFirstColumnSpanned(True)
                top.setExpanded(True)
            st = self._state(b)
            row = QTreeWidgetItem([b.name, self._comes_from(b), self._settings_text(b) or "", STATE_TEXT.get(st, ""), ""])
            row.setData(0, ROLE, ("block", b.key))
            if b.files:
                row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                row.setCheckState(0, Qt.CheckState.Checked if b.key in self._checked else Qt.CheckState.Unchecked)
            if not b.configured:
                row.setForeground(2, warn)
            if st == "same":
                row.setForeground(3, muted)
            row.setForeground(1, muted)
            row.setToolTip(1, row.text(1))
            row.setToolTip(2, row.text(2))
            row.setToolTip(0, tr("{0}: {1} files → ip/{2}/").format(b.name, len(b.files), b.group) if b.files
                           else self._settings_text(b))
            top.addChild(row)
            for f in b.files:
                fs = self._states.get(f.rel, "")
                kind = tr("made by the generator") if f.make is not None and f.kind == "source" \
                    else FILE_KIND.get(f.kind, f.kind)
                frow = QTreeWidgetItem([f.name, kind if f.group != E.COMMON else tr("shared → common/"), "",
                                        STATE_TEXT.get(fs, ""), ""])
                frow.setData(0, ROLE, ("file", b.key, f.rel))
                frow.setToolTip(0, f.rel)
                if f.kind == "source" and f.make is None:
                    frow.setToolTip(0, f"{f.rel}\n{f.src}")
                for c in (1, 2):
                    frow.setForeground(c, muted)
                if fs == "same":
                    frow.setForeground(3, muted)
                row.addChild(frow)
                if sel == ("file", b.key, f.rel):
                    target = frow
            if sel and sel[:2] == ("block", b.key):
                target = row
        self.tree.blockSignals(False)
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for k in range(top.childCount()):
                self._dots(top.child(k))
        if not self._blocks:
            it = QTreeWidgetItem([tr("Nothing to export yet: place IPs in the address map (System Builder) "
                                     "or add a block.")])
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.tree.addTopLevelItem(it)
            it.setFirstColumnSpanned(True)
        if target is not None:
            self.tree.setCurrentItem(target)
        notes = [tr("Error: {0}").format(e) for e in pl.errors]
        self.notes.setText("\n".join(notes))
        self.notes.setVisible(bool(notes))
        self.notes.setStyleSheet(f"color: {theme.manager().tokens['danger']};")
        n = len(pl.items)
        todo = sum(1 for b in self._blocks if not b.configured)
        self.summary.setText(tr("{0} blocks · {1} files").format(len(self._blocks), n))
        self.todo_pill.set(tr("{0} not configured").format(todo), "warn")
        self.todo_pill.setVisible(bool(todo))
        self.out_label.setText(tr("Export folder: {0}").format(out) if out else
                               tr("Export folder: not chosen yet (asked at the first export)"))
        self.export_btn.setEnabled(not pl.errors and n > 0)
        self._update_export_sel()
        self._selection_changed()

    def _dots(self, row):
        """The ⋯ button of a block row: its menu."""
        w = QWidget()
        w.setObjectName("RowActions")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(2, 0, 4, 0)
        lay.addStretch(1)
        b = QToolButton()
        b.setObjectName("RowAction")
        b.setText("⋯")
        b.setAutoRaise(True)
        b.setFixedSize(24, 22)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(tr("Actions"))
        b.clicked.connect(lambda _=False, row=row, b=b: self._dots_clicked(row, b))
        lay.addWidget(b)
        self.tree.setItemWidget(row, 4, w)

    def _dots_clicked(self, row, btn):
        self.tree.setCurrentItem(row)
        m = self.context_menu()
        m.exec(btn.mapToGlobal(QPoint(0, btn.height())))

    def _item_changed(self, item, col):
        d = item.data(0, ROLE)
        if col != 0 or not d or d[0] != "block":
            return
        if item.checkState(0) == Qt.CheckState.Checked:
            self._checked.add(d[1])
        else:
            self._checked.discard(d[1])
        self._update_export_sel()

    def _update_export_sel(self):
        n = len(self._checked)
        self.export_sel_btn.setText(tr("Export selected ({0})").format(n) if n else tr("Export selected"))
        self.export_sel_btn.setEnabled(bool(n) and not self._plan.errors)

    def check(self, key, on=True):
        """Tick a block for "Export selected"."""
        for row in self._rows():
            if row.data(0, ROLE)[1] == key:
                row.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                return True
        return False

    def _rows(self):
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for k in range(top.childCount()):
                yield top.child(k)

    # ------------------------------------------------------------ selection
    def _selected(self):
        it = self.tree.currentItem()
        d = it.data(0, ROLE) if it else None
        return tuple(d) if d else None

    def _block(self):
        d = self._selected()
        return self.block(d[1]) if d and d[0] in ("block", "file") else None

    def _selected_item(self):
        """The export file shown: the selected file, or the selected block's first generated file."""
        d = self._selected()
        if not d or d[0] not in ("block", "file"):
            return None
        if d[0] == "file":
            return self._plan.find(d[2])
        b = self.block(d[1])
        if b is None or not b.files:
            return None
        own = [f for f in b.files if f.kind != "source" and f.owner in (b.name, b.ip)]
        return (own or [f for f in b.files if f.group == b.group] or b.files)[0]

    def selected_name(self):
        b = self._block()
        return b.name if b is not None and b.kind in GEN_KINDS else None

    def config_targets(self):
        """Generator blocks the selection stands for."""
        b = self._block()
        return [b.name] if b is not None and b.kind in GEN_KINDS else []

    def slave_ip(self):
        """The project IP whose slave (made from its register map) the selected block is."""
        b = self._block()
        if b is None or b.kind not in ("slave", "ip"):
            return None
        ip = self.proj.get_ip(b.ip)
        return ip if ip is not None and (b.kind == "slave" or E._has_slave(ip)) else None

    def spec_data(self):
        """HDL spec of the selected slave or crossbar (what its Verilog is made from), or None."""
        try:
            ip = self.slave_ip()
            if ip is not None:
                return H.ip_hdlspec(G.spec_from_ipblock(ip))
            b = self._block()
            if b is not None and b.kind == "xbar":
                x = next((x for x in H.project_xbar_specs(self.proj) if x.module == b.name), None)
                return H.xbar_hdlspec(x) if x is not None else None
        except (G.SpecError, H.HdlSpecError, ValueError):
            return None
        return None

    def _refresh_spec(self):
        if self.pv_tabs.currentWidget() is not self.spec_view:
            return
        data = self.spec_data()
        self.spec_view.set_data(data if data is not None else
                                tr("Select a slave (register map) or an interconnect to see its HDL spec."))

    def save_hdlspec(self):
        d = self.spec_data()
        if d is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "HDL spec", os.path.join(self.outdir() or ROOT, H.file_name(d)),
                                              "HDL spec (*.hdlspec.json);;JSON (*.json)")
        if not path:
            return
        try:
            H.save(d, path)
        except OSError as exc:
            return self.error(tr("Could not save"), exc)
        self.status(tr("Saved: {0}").format(path))

    def _packed_changed(self, on):
        if self._loading:
            return
        b = self._block()
        if b is not None and b.kind == "xbar":           # one wrapper style for every interconnect
            d = dict(self.proj.interconnect or {})
            style = "packed" if on else "signals"
            if d.get("style", "packed") == style:
                return
            d["style"] = style
            self.proj.interconnect = d
            self.ctx.mark_modified(self.tool_id)
            self.refresh()
            return
        ip = self.slave_ip()
        if ip is None or b is None or b.kind != "slave":
            return
        spec = G.spec_from_ipblock(ip)
        if spec.packed == on:
            return
        spec.packed = on                # kept with the IP definition, as the Register Map Editor stores it
        ip.regspec = dict(ip.regspec, packed=on) if ip.regspec else spec.to_dict()
        self.ctx.mark_modified(self.tool_id)
        self.refresh()

    def _why_not_remove(self, b):
        return "" if b is not None and b.section == "hand" else REMOVE_WHY.get(b.section if b else "", "")

    def _selection_changed(self):
        b = self._block()
        cfg = b is not None and b.kind in GEN_KINDS and b.gen in self.gens
        self.cfg_btn.setEnabled(cfg)
        self.d_cfg.setVisible(cfg)
        self.rm_btn.setEnabled(b is not None and b.section == "hand")
        self.rm_btn.setToolTip(self._why_not_remove(b) or tr("Remove the block from the project"))
        self.rm_btn.setVisible(b is not None)
        self.d_regmap.setVisible(b is not None and bool(b.ip))
        self.d_export.setVisible(b is not None and bool(b.files))
        self.d_ic.setVisible(b is not None and b.section in ("masters", "xbars"))
        ip = self.slave_ip()
        self.tb_btn.setVisible(ip is not None)
        self.tb_btn.setEnabled(self.has_iverilog and ip is not None)
        xbar = b is not None and b.kind == "xbar"
        self.packed_cb.setVisible((ip is not None and b.kind == "slave") or xbar)   # "ip": its generator decides
        self.packed_cb.setToolTip(tr("For every interconnect: besides the crossbar with separate AXI ports, also a block with packed\nREQ / RSP ports (<module>_pk.v) for HDL Designer.") if xbar else
                                  tr("Besides the IP with S_AXI_* ports, also generates a block with packed\nSLAVE_AXI_REQ / SLAVE_AXI_RSP ports (<module>_pk.v) for HDL Designer."))
        if xbar:
            self._loading = True
            self.packed_cb.setChecked((self.proj.interconnect or {}).get("style", "packed") == "packed")
            self._loading = False
        if ip is not None:
            self._loading = True
            try:
                self.packed_cb.setChecked(G.spec_from_ipblock(ip).packed)
            except (G.SpecError, ValueError):
                pass
            self._loading = False
        if b is None:
            self.d_title.setText(tr("Select a block"))
            self.d_pill.hide()
            self.d_sub.setText(tr("Every block the project needs is listed by itself. Crossbars share ip/interconnect/ "
                                  "and sequencers share ip/cmd_seq/, so their common sources are stored once."))
        else:
            self.d_title.setText(b.name)
            st = self._state(b)
            if not b.configured:
                self.d_pill.set(tr("⚠ not configured"), "warn")
            elif st:
                self.d_pill.set(STATE_TEXT[st], "ok" if st == "same" else "accent")
            self.d_pill.setVisible(not b.configured or bool(st))
            self.d_sub.setText(self._details(b))
        self._refresh_spec()
        f = self._selected_item()
        self.edit_btn.setEnabled(f is not None)
        self.pv_edit.setVisible(f is not None)
        if f is None:
            self.pv_title.setText("")
            self.preview.setPlainText("")
            return
        self.pv_title.setText(f.rel + (f"   ←  {f.entry}" if f.entry else ""))
        try:
            text = f.text()
        except (OSError, ValueError) as exc:
            text = tr("// cannot make the file: {0}").format(exc)
        pos = self.preview.verticalScrollBar().value()
        self.preview.setPlainText(text)
        self.preview.verticalScrollBar().setValue(pos)

    def _details(self, b):
        parts = [self._comes_from(b)]
        if b.kind in GEN_KINDS:
            g = self.gens.get(b.gen)
            parts.append(f"{b.gen} {g.version}" if g else tr("generator '{0}' not found").format(b.gen))
            if not b.configured:
                parts.append(tr("runs on the generator's defaults until it is configured"))
        if b.kind == "external":
            parts.append(tr("no generator is known for this master: add its HDL to the design yourself, or add a "
                            "generator block with the same name"))
        if b.files:
            parts.append(tr("{0} files → ip/{1}/").format(len(b.files), b.group))
        return " · ".join(p for p in parts if p)

    def select(self, name):
        """Select the block called `name` (an instance, master, IP, crossbar, sequencer or hand-added block)."""
        for row in self._rows():
            b = self.block(row.data(0, ROLE)[1])
            if b is not None and b.name == name:
                self.tree.setCurrentItem(row)
                self.tree.scrollToItem(row)
                return True
        return False

    def show_group(self, group):
        """Select the first block whose files go to ip/<group>/ (an IP, interconnect, cmd_seq)."""
        for row in self._rows():
            b = self.block(row.data(0, ROLE)[1])
            if b is not None and (b.group == group or b.ip == group):
                self.tree.setCurrentItem(row)
                self.tree.scrollToItem(row)
                return True
        return False

    # ------------------------------------------------------------ export folder
    def outdir(self):
        d = (self.proj.hdl_gen or {}).get("outdir", "")
        if d and not os.path.isabs(d) and self.ctx.path:
            d = os.path.normpath(os.path.join(os.path.dirname(self.ctx.path), d))
        return d

    def _set_outdir(self, d):
        if self.proj.hdl_gen is None:
            self.proj.hdl_gen = {}
        if self.ctx.path:
            try:
                d = os.path.relpath(d, os.path.dirname(self.ctx.path))
            except ValueError:
                pass
        self.proj.hdl_gen["outdir"] = d.replace(os.sep, "/")
        self.ctx.mark_modified(self.tool_id)

    def choose_outdir(self):
        start = self.outdir() or (os.path.join(self._project_dir(), "hdl_export") if self.ctx.path else "")
        d = QFileDialog.getExistingDirectory(self, tr("Export folder"), start)
        if d:
            self._set_outdir(d)
            self.refresh()
        return d

    def on_project_modified(self):
        self.refresh()

    # ------------------------------------------------------------ adding and removing blocks
    def add_block(self):
        """The Add block dialog: an IP with a register map, a generator block or a ready-made module."""
        dlg = AddBlockDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        choice = dlg.choice()
        if choice == "wrap":
            return self.pack_existing()
        if choice == "generator":
            return self.add_generator_block(dlg.gen_id(), dlg.block_name())
        return self.add_ip_block(dlg.ip_source(), dlg.block_name(), dlg.packed())

    def _name_error(self, name):
        if not name:
            return tr("Give the block a name.")
        if not name.replace("_", "").isalnum() or name[0].isdigit():
            return tr("Use letters, digits and _ (not starting with a digit).")
        if any(n == name for n, _, _ in GN.rows(self.proj, self.gens)) or self.proj.get_instance(name) is not None \
                or self.proj.get_ip(name) is not None:
            return tr("'{0}' is already used.").format(name)
        return ""

    def add_generator_block(self, gid, name):
        err = self._name_error(name) or ("" if gid in self.gens else tr("Generator '{0}' not found.").format(gid))
        if err:
            QMessageBox.warning(self, tr("Add block"), err)
            return None
        GN.blocks(self.proj)[name] = {"generator": gid, "settings": {}, "free": True}
        self.ctx.mark_modified(self.tool_id)
        self.refresh()
        self.select(name)
        return name

    def add_ip_block(self, src, name, packed=True):
        """Place an IP with a register map in the address map. `src`: ("project", ip name) or
        ("library", library, entry)."""
        if not src:
            return None
        if src[0] == "library":
            lib, e = src[1], src[2]
            old = self.proj.get_ip(e.name)
            ip_name = old.name if old is not None else self.ctx.import_from_library(lib, e, source=self.tool_id)
        else:
            ip_name = src[1]
        if name and self.proj.get_instance(name) is not None:
            QMessageBox.warning(self, tr("Add block"), tr("'{0}' is already used.").format(name))
            return None
        inst = self.ctx.add_instance(ip_name, name or None, source=self.tool_id)
        ip = self.proj.get_ip(ip_name)
        if ip is not None and E._has_slave(ip):
            try:
                spec = G.spec_from_ipblock(ip)
                if spec.packed != packed:
                    spec.packed = packed
                    ip.regspec = dict(ip.regspec, packed=packed) if ip.regspec else spec.to_dict()
                    self.ctx.mark_modified(self.tool_id)
            except (G.SpecError, ValueError):
                pass
        self.refresh()
        self.select(inst.name) or self.select(ip_name)
        self.status(tr("{0} added to the address map ({1})").format(inst.name, hex32(inst.base)))
        return inst.name

    def remove_block(self):
        b = self._block()
        if b is None or b.section != "hand":
            return
        GN.blocks(self.proj).pop(b.name, None)
        self.ctx.mark_modified(self.tool_id)
        self.refresh()

    # ------------------------------------------------------------ menus
    def configure_selected(self):
        names = self.config_targets()
        if names:
            self.configure(names[0])

    def _double_clicked(self, item, _col):
        d = item.data(0, ROLE)
        if not d:
            return
        if d[0] == "file":
            return self.open_in_editor()
        if self.config_targets():
            self.configure_selected()

    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is None:
            return
        self.tree.setCurrentItem(it)
        m = self.context_menu()
        if not m.isEmpty():
            m.exec(self.tree.viewport().mapToGlobal(pos))

    @staticmethod
    def _act(m, text, slot, why=""):
        """A menu entry; when it cannot be used, it stays visible, disabled, with the reason."""
        a = m.addAction(f"{text}   —   {why}" if why else text, slot)
        a.setEnabled(not why)
        return a

    def context_menu(self):
        """Commands for the selected block or file (right-click, ⋯)."""
        m = QMenu(self)
        m.setToolTipsVisible(True)
        b = self._block()
        if b is None:
            return m
        f = self._selected_item()
        if b.kind in GEN_KINDS:
            self._act(m, tr("Configure {0}…").format(b.name), self.configure_selected,
                      "" if b.gen in self.gens else tr("generator '{0}' not found").format(b.gen))
        else:
            self._act(m, tr("Configure…"), self.configure_selected,
                      {"slave": tr("made from the register map"), "source": tr("ready-made HDL, no settings"),
                       "external": tr("no HDL generator"), "xbar": tr("set up in the System Builder"),
                       "seq": tr("set up in the System Builder")}.get(b.kind, ""))
        if b.ip:
            m.addAction(tr("Edit register map"), self._edit_regmap)
        ip = self.slave_ip()
        if ip is not None:
            if b.kind == "slave":
                a = m.addAction(self.packed_cb.text(), lambda: self.packed_cb.setChecked(not self.packed_cb.isChecked()))
                a.setCheckable(True)
                a.setChecked(self.packed_cb.isChecked())
            self._act(m, tr("Run testbench"), self.run_testbench, "" if self.has_iverilog else tr("iverilog not found"))
        if b.section in ("masters", "xbars"):
            m.addAction(tr("Connections in the System Builder…"), lambda: self.open_tool("interconnect"))
        m.addSeparator()
        self._act(m, tr("Open in editor"), lambda: self.open_in_editor(), "" if f is not None else tr("no file"))
        self._act(m, tr("Export this block"), lambda: self.export_selected(b),
                  "" if b.files else tr("nothing to export"))
        if self.spec_data() is not None:
            m.addAction(tr("Save (.hdlspec.json)…"), self.save_hdlspec)
        m.addSeparator()
        self._act(m, tr("Remove from project"), self.remove_block, self._why_not_remove(b))
        return m

    def _edit_regmap(self):
        b = self._block()
        if b is not None and b.ip:
            self.edit_register_map(b.ip)

    # ------------------------------------------------------------ open a file in an editor
    def open_in_editor(self, item=None):
        """Open the selected file: an IP source where it is, a generated file in the export folder
        (exported first when it is not there yet)."""
        f = item or self._selected_item()
        if f is None:
            return None
        if f.kind == "source" and f.make is None:
            path, generated = f.src, False
        else:
            out = self.outdir()
            path = os.path.join(out, *f.rel.split("/")) if out else ""
            if not path or not os.path.isfile(path):
                b = self._block()
                if not ui.confirm(self, self.title, tr("{0} is made at the export and is not in the export folder yet. "
                                                        "Export this block now?").format(f.name), ok=tr("Export")):
                    return None
                if self.export_selected(b, quiet=True) is None:
                    return None
                path = os.path.join(self.outdir(), *f.rel.split("/"))
            generated = True
        r = hdl_editor.open_file(self, path, generated)
        if r == "notepad++":
            self.status(tr("Opened in Notepad++: {0}").format(path) + ("  ·  " + hdl_editor.GENERATED_NOTE if generated else ""),
                        10000)
        else:
            self._editors.append(r)
        return r

    def configure(self, name):
        row = GN.row_of(self.proj, name, self.gens)
        if row is None:
            return
        name = row[0]
        gen = self.gens.get(row[1])
        if gen is None:
            return QMessageBox.warning(self, self.title, tr("Generator '{0}' not found.").format(row[1]))
        tmp = tempfile.mkdtemp(prefix="axilgen_")
        fin, fout = os.path.join(tmp, "in.json"), os.path.join(tmp, "out.json")
        with open(fin, "w", encoding="utf-8") as fh:
            json.dump(GN.request(self.proj, name, gen), fh)
        argv, env = GN.app_command(gen, fin, fout, False, language())
        p = QProcess(self)
        p.setWorkingDirectory(gen.folder)
        penv = QProcessEnvironment.systemEnvironment()
        penv.insert("PYTHONPATH", env["PYTHONPATH"])
        p.setProcessEnvironment(penv)
        p.finished.connect(lambda code, _st, p=p: self._configured(p, name, row, fout, code))
        self._procs.append(p)
        self.status(tr("{0}: generator window open").format(name))
        p.start(argv[0], argv[1:])
        return p

    def _configured(self, p, name, row, fout, code):
        if p in self._procs:
            self._procs.remove(p)
        err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
        if code == GN.CANCELLED:
            self.status(tr("{0}: not changed").format(name))
            return
        try:
            if code != 0:
                raise GN.GeneratorError(err or tr("exit code {0}").format(code))
            res = GN.read_result(fout)
        except (OSError, ValueError) as exc:
            return QMessageBox.warning(self, self.title, tr("{0}: the generator failed: {1}").format(name, exc))
        self.apply_result(name, row[1], res, row[2] == "block")

    def apply_result(self, name, gid, res, free=False):
        try:
            GN.store(self.proj, name, gid, res, free)
        except GN.GeneratorError as exc:
            return QMessageBox.warning(self, self.title, str(exc))
        self.ctx.mark_modified(self.tool_id)
        self.refresh()
        self.select(name)
        self.status(tr("{0}: {1}").format(name, res.get("summary", "")))

    # ------------------------------------------------------------ export
    def _ensure_outdir(self):
        d = self.outdir()
        if not d:
            d = self.choose_outdir()
        return d

    def export_all(self):
        """Run every generator again, then write the export folder. Returns the write result
        (core/export.write) or None."""
        return self._export(None)

    def export_selected(self, block=None, quiet=False):
        """Write the ticked blocks (or `block`) and the files they need; the rest of the folder stays."""
        keys = [block.key] if block is not None else [b.key for b in self._blocks if b.key in self._checked]
        if not keys:
            return None
        return self._export(keys, quiet)

    def _export(self, keys, quiet=False):
        out = self._ensure_outdir()
        if not out:
            return None
        chosen = [b for b in self._blocks if keys is None or b.key in keys]
        names = None if keys is None else {b.name for b in chosen if b.kind in GEN_KINDS}
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            errors = GN.run_all(self.proj, self.gens, names, language()) if names is None or names else []
            if GN.rows(self.proj, self.gens) and (names is None or names):
                self.ctx.mark_modified(self.tool_id)
            pl = self.plan()
            errors += pl.errors
            only = None
            if keys is not None:
                fresh = {b.key: b for b in E.blocks(self.proj, pl)}
                only = {r for k in keys if k in fresh for r in fresh[k].rels}
            res = None if errors else E.write(pl, out, f"{APP_NAME} {version_text()}", only)
        except (OSError, E.ExportError) as exc:
            errors, res = errors + [str(exc)], None
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh()
        if errors:
            QMessageBox.warning(self, tr("Export"), tr("Nothing was written:") + "\n\n" + "\n".join(errors))
            return None
        n = len(pl.items) if only is None else len(only)
        if quiet:
            self.status(tr("{0} files: {1} written, {2} unchanged").format(n, len(res["written"]), len(res["unchanged"])))
            return res
        lines = [out, ""]
        if keys is not None:
            lines.append(tr("Exported: {0}").format(", ".join(b.name for b in chosen)))
        lines.append(tr("{0} files: {1} written, {2} unchanged").format(n, len(res["written"]), len(res["unchanged"])))
        if res["removed"]:
            lines.append(tr("Removed (no longer produced): {0}").format(", ".join(res["removed"])))
        if res["kept"]:
            lines.append(tr("Kept because they were changed by hand (no longer produced): {0}").format(", ".join(res["kept"])))
        lines += ["", tr("Add the files listed in {0} to the HDL project, in that order. Each *_pk.v block has no "
                         "parameters: use it in HDL Designer as it is; *_axi.v has plain AXI ports "
                         "(Libero, Vivado …).").format(E.FILELIST)]
        QMessageBox.information(self, tr("Export complete"), "\n".join(lines))
        return res

    # ------------------------------------------------------------ testbench of a generated slave
    def run_testbench(self):
        ip = self.slave_ip()
        if ip is None:
            return
        spec = G.spec_from_ipblock(copy.deepcopy(ip))
        if spec.validate():
            return QMessageBox.warning(self, self.title, tr("The register map has errors. Fix them in the Register Map Editor and try again."))
        d = tempfile.mkdtemp(prefix="axil_tb_")
        self.status(tr("Running the testbench…"), 0)

        def job():
            G.generate_all(spec, d, 0, xlsx=False)
            m = spec.module
            exe = os.path.join(d, f"{m}_tb.vvp")
            srcs = [os.path.join(d, x) for x in [f"{m}_tb.v"] + G.hdl_files(spec)]
            subprocess.run(["iverilog", "-g2012", "-o", exe] + srcs, check=True, capture_output=True, text=True)
            return subprocess.run(["vvp", "-n", exe], capture_output=True, text=True, timeout=120).stdout

        def ok(out):
            lines = [ln for ln in out.splitlines() if ln.startswith(("FAIL", "TIMEOUT")) or "checks" in ln]
            summary = lines[-1] if lines else out[-500:]
            self.status(summary)
            box = QMessageBox.information if "PASSED" in summary else QMessageBox.critical
            box(self, "Testbench", "\n".join(lines[-20:]) or out[-2000:])

        def err(exc):
            self.status(tr("Testbench failed"))
            msg = exc.stderr[-2000:] if isinstance(exc, subprocess.CalledProcessError) else str(exc)
            QMessageBox.critical(self, "Testbench", msg)

        self._jobs.run(job, ok, err)

    # ------------------------------------------------------------ HDL Designer block of a ready-made module
    def pack_existing(self):
        src, _ = QFileDialog.getOpenFileName(self, tr("AXI4-Lite module to wrap for HDL Designer (.v)"),
                                             self._project_dir() or ROOT, tr("Verilog (*.v *.sv);;All files (*)"))
        if not src:
            return
        try:
            with open(src, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            infos = []
            for n in re.findall(r"^\s*module\s+([A-Za-z_]\w*)", text, re.M):
                try:
                    info = axilpack.parse_module(text, n)
                except axilpack.ParseError:
                    continue
                if axilpack.axi_groups(info):
                    infos.append(info)
            if not infos:
                raise axilpack.ParseError(tr("No module with ANSI header and S_AXI_* / M_AXI_* ports found in the file"))
        except (OSError, axilpack.ParseError) as exc:
            return self.error(tr("Could not wrap"), exc)
        d = QFileDialog.getExistingDirectory(self, tr("Output folder"), os.path.dirname(src))
        if not d:
            return
        out = []
        for info in infos:
            values = self.ask_pack_values(info)
            if values is None:
                return
            try:
                for name, t in G.hdl_designer_files(info, values).items():
                    if name.endswith("_inst.v"):
                        continue
                    with open(os.path.join(d, name), "w", encoding="utf-8", newline="\n") as fh:
                        fh.write(t)
            except (OSError, axilpack.ParseError) as exc:
                return self.error(tr("Could not write"), exc)
            groups = ", ".join(axilpack.PACKED_NAME[g] + "_REQ/RSP" for g in axilpack.axi_groups(info))
            out.append(f"{info['name']}_pk.v  →  {groups}")
        QMessageBox.information(self, tr("HDL Designer wrapper generated"),
                                "\n".join(out) + tr("\n\n{0}\n\nUse the _pk block in HDL Designer. The original module file must be in the project too.").format(d))

    def ask_pack_values(self, info):
        """Parameter values fixed in <module>_pk.v (it has no generics): {name: text} of the changed
        ones, {} for the defaults, None when cancelled."""
        params = [(p, d.split("=", 1)[1].strip()) for k, d, p in info["params"] if k == "parameter"]
        if not params:
            return {}
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("{0}_pk parameter values").format(info["name"]))
        lay = QVBoxLayout(dlg)
        note = QLabel(tr("The HDL Designer block has no generics (a VHDL top would turn 32-bit values into "
                         "overflowing integers). These values are fixed in it; change them here if needed."))
        note.setWordWrap(True)
        lay.addWidget(note)
        form = QFormLayout()
        edits = {}
        for p, default in params:
            e = QLineEdit(default)
            e.setPlaceholderText(default)
            edits[p] = (e, default)
            form.addRow(p, e)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        while True:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            values = {p: e.text().strip() for p, (e, d) in edits.items() if e.text().strip() and e.text().strip() != d}
            try:
                axilpack.param_values(info, values)
                return values
            except axilpack.ParseError as exc:
                QMessageBox.warning(self, tr("Parameter values"), str(exc))

    def on_theme(self):
        self.preview.setFont(theme.mono_font())
        self.refresh()

    def shutdown(self):
        for p in list(self._procs):
            p.kill()
            p.waitForFinished(1000)
        self._jobs.shutdown()


class AddBlockDialog(QDialog):
    """What to add: an IP with a register map (placed in the address map), a generator block, or a
    ready-made module to wrap. Slaves of the System Builder and masters of the System Builder
    are listed by themselves and not added here."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setWindowTitle(tr("Add block"))
        self.setMinimumSize(720, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(ui.label(tr("Add block"), "cardTitle"))
        lay.addWidget(ui.label(tr("Blocks placed in the System Builder and masters of the System Builder are "
                                  "listed by themselves; add here what they do not bring."), "muted", wrap=True))
        self.group = QButtonGroup(self)
        self.opts = {}
        for key, title, desc in (
                ("ip", tr("IP with a register map"),
                 tr("From the project or an IP library: placed in the address map, its AXI4-Lite slave is generated "
                    "(with the HDL Designer wrapper if you want it).")),
                ("generator", tr("Generator block"),
                 tr("hexbus, UART PHY, GPIO …: set up in the generator's own window (clock, baud rate, pins).")),
                ("wrap", tr("Wrap a ready-made module"),
                 tr("A .v file with S_AXI_* ports gets a packed REQ/RSP block (_pk) for HDL Designer."))):
            rb = QRadioButton(title)
            f = rb.font()
            f.setBold(True)
            rb.setFont(f)
            self.group.addButton(rb)
            self.opts[key] = rb
            lay.addWidget(rb)
            d = ui.label(desc, "muted", wrap=True)
            d.setContentsMargins(24, 0, 0, 4)
            lay.addWidget(d)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)

        # IP with a register map
        ipw = QWidget()
        il = QVBoxLayout(ipw)
        il.setContentsMargins(0, 6, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search IP"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._fill_ips)
        il.addWidget(self.search)
        self.ips = QTreeWidget()
        self.ips.setHeaderLabels([tr("IP"), tr("Where"), "Register", tr("In the project")])
        self.ips.setRootIsDecorated(False)
        self.ips.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.ips.currentItemChanged.connect(lambda *_: self._ip_changed())
        il.addWidget(self.ips, 1)
        self.packed_cb = QCheckBox(tr("Packed AXI wrapper for HDL Designer"))
        self.packed_cb.setChecked(True)
        il.addWidget(self.packed_cb)
        self.stack.addWidget(ipw)

        # generator block
        gw = QWidget()
        gl = QVBoxLayout(gw)
        gl.setContentsMargins(0, 6, 0, 0)
        self.gens = QListWidget()
        for gid in sorted(page.gens):
            it = QListWidgetItem(f"{page.gens[gid].label(language())}  ({gid})")
            it.setData(ROLE, gid)
            it.setToolTip(page.gens[gid].description(language()))
            self.gens.addItem(it)
        self.gens.currentItemChanged.connect(lambda *_: self._gen_changed())
        gl.addWidget(self.gens, 1)
        self.stack.addWidget(gw)

        # wrap: nothing more to ask here
        ww = QWidget()
        wl = QVBoxLayout(ww)
        wl.setContentsMargins(0, 6, 0, 0)
        wl.addWidget(ui.label(tr("OK asks for the module file, then for the output folder and its parameter values."),
                              "muted", wrap=True))
        wl.addStretch(1)
        self.stack.addWidget(ww)

        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText(tr("instance name"))
        form.addRow(tr("Name"), self.name)
        lay.addLayout(form)
        self.files = ui.label("", "muted", wrap=True)
        lay.addWidget(self.files)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(tr("Add"))
        ok.setProperty("variant", "primary")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Cancel"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.group.buttonToggled.connect(lambda *_: self._mode())
        self.opts["ip"].setChecked(True)
        self._fill_ips()

    def choice(self):
        return next(k for k, rb in self.opts.items() if rb.isChecked())

    def _mode(self):
        c = self.choice()
        self.stack.setCurrentIndex(("ip", "generator", "wrap").index(c))
        self.name.setEnabled(c != "wrap")
        if c == "ip":
            self._ip_changed()
        elif c == "generator":
            self._gen_changed()
        else:
            self.files.setText("")

    def _ip_rows(self):
        """[(label, where, registers, in project, source)] of IPs with a register map."""
        proj = self.page.proj
        out = []
        for ip in proj.ips:
            n = len(proj.instances_of(ip.name))
            out.append((f"{ip.name} {ip.version or ''}".strip(), tr("this project"), len(ip.registers),
                        tr("yes · {0}× placed").format(n) if n else tr("yes · not placed"), ("project", ip.name)))
        names = {ip.name for ip in proj.ips}
        for lib in getattr(self.page.ctx, "libraries", []):
            for name in lib.names():
                e = lib.get(name)
                if e is None:
                    continue
                out.append((f"{e.name} {e.version}", os.path.basename(lib.path or lib.name), len(e.ip.registers),
                            tr("yes") if e.name in names else tr("no"), ("library", lib, e)))
        return out

    def _fill_ips(self):
        q = self.search.text().strip().lower()
        self.ips.clear()
        for label, where, nregs, inproj, src in self._ip_rows():
            if q and q not in label.lower() and q not in where.lower():
                continue
            it = QTreeWidgetItem([label, where, str(nregs), inproj])
            it.setData(0, ROLE, src)
            self.ips.addTopLevelItem(it)
        if self.ips.topLevelItemCount():
            self.ips.setCurrentItem(self.ips.topLevelItem(0))

    def ip_source(self):
        it = self.ips.currentItem()
        return it.data(0, ROLE) if it else None

    def _ip_name(self):
        src = self.ip_source()
        if not src:
            return ""
        return src[1] if src[0] == "project" else src[2].name

    def _ip_changed(self):
        name = self._ip_name()
        if not name:
            self.files.setText("")
            return
        from axil_studio.core import addrmap
        self.name.setText(addrmap.unique_name(self.page.proj, name))
        self.files.setText(tr("Placed in the address map at the next free address (the System Builder shows it); "
                              "its files go to ip/{0}/.").format(name))

    def gen_id(self):
        it = self.gens.currentItem()
        return it.data(ROLE) if it else ""

    def _gen_changed(self):
        gid = self.gen_id()
        if gid:
            stem = gid.split("_")[0].upper()
            self.name.setText(stem)
            g = self.page.gens.get(gid)
            self.files.setText(tr("Its files go to ip/<name>/: <name>_pk.v (HDL Designer), <name>_axi.v (plain AXI) "
                                  "and the generator's sources ({0}).").format(
                ", ".join(os.path.basename(s) for s in (g.sources if g else []))))

    def block_name(self):
        return self.name.text().strip()

    def packed(self):
        return self.packed_cb.isChecked()

    def _ok(self):
        c = self.choice()
        if c == "ip" and not self.ip_source():
            return QMessageBox.warning(self, self.windowTitle(), tr("Select an IP."))
        if c == "generator":
            if not self.gen_id():
                return QMessageBox.warning(self, self.windowTitle(), tr("Select a generator."))
            err = self.page._name_error(self.block_name())
            if err:
                return QMessageBox.warning(self, self.windowTitle(), err)
        self.accept()
