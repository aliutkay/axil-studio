"""HDL Generator: every HDL file of the project, made and exported in one place.

The list shows what an export writes (core/export.py), grouped as the export folder is: ip/<IP>/
for each IP placed in the address map (its own sources, the slave generated from its register map,
the blocks of its instances), ip/interconnect/ (axilxbar and the crossbar wrappers of the Interconnect
Configurator's settings), ip/cmd_seq/ and ip/common/ (files several groups share, one copy). The
selected file is previewed on the right.

Blocks with an HDL generator (core/generators.py) are set up here in the IP's own generator
application (clock, baud rate, line type, pins ...); "Export all" runs every generator again with
its stored settings, then writes the folder. Blocks that are not in the address map (a bus master
such as the hexbus Debug Bridge) are added by hand.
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
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox,
                               QPlainTextEdit, QSplitter, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from axil_studio import ROOT, APP_NAME, theme, ui, version_text
from axil_studio.core import axilgen as G
from axil_studio.core import axilpack
from axil_studio.core import export as E
from axil_studio.core import generators as GN
from axil_studio.core import hdlspec as H
from axil_studio.i18n import language, tr
from axil_studio.tools.base import ToolPage

ROLE = Qt.ItemDataRole.UserRole
KIND_TEXT = {"source": tr("source"), "slave": tr("slave (register map)"), "block": tr("block (generator)"),
             "xbar": tr("crossbar"), "cmd_seq": tr("sequencer block")}
STATE_TEXT = {"new": tr("new"), "changed": tr("changed"), "same": tr("up to date")}


class HdlGeneratorPage(ToolPage):
    tool_id = "hdlgen"
    title = "HDL Generator"
    short_title = "HDL Generator"
    subtitle = tr("Every HDL file of the project in one export folder: IP sources, slaves, generator blocks and crossbars.")
    description = tr("Makes and exports all of the project's HDL: each IP's own sources, the AXI4-Lite slaves of the register maps, parameterless HDL Designer blocks set up in each IP's generator, the crossbars and the command sequencer blocks, one copy of every file.")
    icon_name = "generator"
    hub_text = tr("Export all of the project's HDL")

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.gens = {}
        self._procs = []
        self._plan = E.Plan()
        self._jobs = ui.Async(self)
        self.has_iverilog = bool(shutil.which("iverilog"))
        bar = self.header
        self.cfg_btn = bar.add(tr("Configure…"), "edit", self.configure_selected,
                               tr("Set up the selected IP's block in its own generator application "
                                  "(clock, baud rate, pins …); double-click a block does the same"))
        bar.add(tr("Add block…"), "plus", self.add_block,
                tr("A block that is not in the address map (e.g. the hexbus Debug Bridge)"))
        self.rm_btn = bar.add(tr("Remove block"), "trash", self.remove_block, tr("Only blocks added by hand"))
        bar.sep()
        self.tb_btn = bar.add(tr("Run testbench"), "play", self.run_testbench,
                              tr("Self-checking testbench of the selected slave, with iverilog") if self.has_iverilog
                              else tr("iverilog not found"), self.has_iverilog)
        bar.add(tr("Wrap a ready-made module…"), "wrapper", self.pack_existing,
                tr("Makes a <module>_pk.v block with packed REQ/RSP ports around an existing AXI4-Lite module"))
        bar.sep()
        bar.add(tr("Export folder…"), "folder", self.choose_outdir)
        bar.add(tr("Reload generators"), "refresh", self.reload)
        self.export_btn = ui.button(tr("Export all"), "play", "primary", self.export_all,
                                    tr("Run every generator with its stored settings and write the export folder"))
        bar.add_right(self.export_btn)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(8)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("File"), tr("Kind"), tr("Export"), tr("Settings")])
        self.tree.setAlternatingRowColors(True)
        h = self.tree.header()
        for i in range(3):
            h.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        h.setStretchLastSection(True)
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        self.tree.itemDoubleClicked.connect(self._double_clicked)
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
        rl.setSpacing(6)
        top = QHBoxLayout()
        self.pv_title = ui.label("", "mono")
        self.pv_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        top.addWidget(self.pv_title, 1)
        self._loading = False
        self.packed_cb = QCheckBox(tr("Packed AXI wrapper for HDL Designer"))
        self.packed_cb.setToolTip(tr("Besides the IP with S_AXI_* ports, also generates a block with packed\nSLAVE_AXI_REQ / SLAVE_AXI_RSP ports (<module>_pk.v) for HDL Designer."))
        self.packed_cb.toggled.connect(self._packed_changed)
        self.packed_cb.hide()
        top.addWidget(self.packed_cb)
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
        split.setSizes([520, 680])
        self.body.addWidget(split, 1)
        self.reload()

    # ------------------------------------------------------------ data
    @property
    def proj(self):
        return self.ctx.project

    def _project_dir(self):
        return os.path.dirname(os.path.abspath(self.ctx.path)) if self.ctx.path else ""

    def reload(self):
        from axil_studio.interfaces.host import settings_folders
        libs = [lib.path for lib in getattr(self.ctx, "libraries", []) if getattr(lib, "path", None)]
        self.gens, errors = GN.discover(settings_folders(), libs)
        if errors:
            self.status("; ".join(errors), 10000)
        self.refresh()

    def plan(self):
        return E.plan(self.proj, self.gens, self._project_dir())

    def refresh(self):
        sel = self._selected()
        self.tree.clear()
        self._plan = pl = self.plan()
        out = self.outdir()
        states = E.status(pl, out) if out and os.path.isdir(out) else {}
        stored = (self.proj.hdl_gen or {}).get("blocks", {})
        free = {n for n, _, k in GN.rows(self.proj) if k == "block"}
        gids = {n: g for n, g, _ in GN.rows(self.proj)}
        groups = {}
        for g in pl.groups:
            top = QTreeWidgetItem([f"ip/{g}/", self._group_text(g, free), "", ""])
            top.setData(0, ROLE, ("group", g))
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            self.tree.addTopLevelItem(top)
            top.setExpanded(True)
            groups[g] = top
        muted = QColor(theme.manager().tokens["muted"])
        for it in pl.items:
            settings = ""
            kind = KIND_TEXT.get(it.kind, it.kind)
            if it.kind == "block":
                e = stored.get(it.owner, {})
                settings = e.get("summary") or tr("defaults (not configured yet)")
                gen = self.gens.get(gids.get(it.owner, ""))
                kind = f"{it.owner} · " + (gen.label(language()) if gen else kind)
            elif it.kind == "source":
                settings = it.entry
            row = QTreeWidgetItem([it.name, kind, STATE_TEXT.get(states.get(it.rel), ""), settings])
            row.setData(0, ROLE, ("file", it.rel))
            row.setToolTip(0, it.rel)
            if it.kind == "block":
                tip = tr("Double-click: set up {0} in its generator application").format(it.owner)
                for c in (1, 3):
                    row.setToolTip(c, tip)
            if it.kind == "source":
                row.setToolTip(3, it.src)
                for c in (1, 3):
                    row.setForeground(c, muted)
            if states.get(it.rel) == "same":
                row.setForeground(2, muted)
            groups[it.group].addChild(row)
            if sel == ("file", it.rel) or (sel and sel[0] == "block" and it.kind == "block" and it.owner == sel[1]):
                self.tree.setCurrentItem(row)
        if sel and sel[0] == "group" and sel[1] in groups:
            self.tree.setCurrentItem(groups[sel[1]])
        if not pl.items:
            it = QTreeWidgetItem([tr("Nothing to export yet: place IPs in the address map (Address Map Editor) "
                                     "or add a block by hand.")])
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.tree.addTopLevelItem(it)
        notes = [tr("Error: {0}").format(e) for e in pl.errors] + pl.warnings
        self.notes.setText("\n".join(notes))
        self.notes.setVisible(bool(notes))
        self.notes.setStyleSheet(f"color: {theme.manager().tokens['danger' if pl.errors else 'muted']};")
        n = len(pl.items)
        self.out_label.setText((tr("Export folder: {0}").format(out) if out else
                                tr("Export folder: not chosen yet (asked at the first export)"))
                               + "  ·  " + tr("{0} files").format(n))
        self.export_btn.setEnabled(not pl.errors and n > 0)
        self._selection_changed()

    @staticmethod
    def _group_text(g, free):
        if g == E.COMMON:
            return tr("shared by several groups")
        if g == E.XBAR_GROUP:
            return tr("crossbars")
        if g == E.CMD_SEQ_GROUP:
            return tr("command sequencer")
        return tr("block added by hand") if g in free else "IP"

    # ------------------------------------------------------------ selection
    def _selected(self):
        it = self.tree.currentItem()
        d = it.data(0, ROLE) if it else None
        if d and d[0] == "file":
            f = self._plan.find(d[1])
            if f is not None and f.kind == "block":
                return ("block", f.owner)
        return tuple(d) if d else None

    def _selected_item(self):
        it = self.tree.currentItem()
        d = it.data(0, ROLE) if it else None
        return self._plan.find(d[1]) if d and d[0] == "file" else None

    def selected_name(self):
        """Name of the selected generator block (instance or block added by hand)."""
        d = self._selected()
        return d[1] if d and d[0] == "block" else None

    def _block_row(self):
        name = self.selected_name()
        return next((r for r in GN.rows(self.proj) if r[0] == name), None) if name else None

    def _sel_group(self):
        it = self.tree.currentItem()
        d = it.data(0, ROLE) if it else None
        if not d:
            return None
        if d[0] == "group":
            return d[1]
        f = self._plan.find(d[1]) if d[0] == "file" else None
        return f.group if f is not None else None

    def config_targets(self):
        """Generator blocks the selection stands for: the selected block, or every block of the
        selected IP's group (its header row or any of its files)."""
        f = self._selected_item()
        if f is not None and f.kind == "block":
            return [f.owner]
        g = self._sel_group()
        if g is None or g == E.COMMON:
            return []
        return list(dict.fromkeys(it.owner for it in self._plan.items if it.kind == "block" and it.group == g))

    def slave_ip(self):
        """The project IP whose slave (made from its register map) the selection belongs to."""
        f = self._selected_item()
        if f is not None and f.kind == "slave":
            name = f.owner
        else:
            g = self._sel_group()
            name = g if g and g != E.COMMON and any(it.kind == "slave" and it.group == g
                                                    for it in self._plan.items) else None
        return self.proj.get_ip(name) if name else None

    def spec_data(self):
        """HDL spec of the selected slave or crossbar (what its Verilog is made from), or None."""
        try:
            ip = self.slave_ip()
            if ip is not None:
                return H.ip_hdlspec(G.spec_from_ipblock(ip))
            f = self._selected_item()
            mod = f.owner if f is not None and f.kind == "xbar" else None
            if mod or self._sel_group() == E.XBAR_GROUP:
                specs = [x for x in H.project_xbar_specs(self.proj) if x.slaves]
                x = next((x for x in specs if x.module == mod), specs[0] if specs else None)
                return H.xbar_hdlspec(x) if x is not None else None
        except (G.SpecError, H.HdlSpecError, ValueError):
            return None
        return None

    def _refresh_spec(self):
        if self.pv_tabs.currentWidget() is not self.spec_view:
            return
        data = self.spec_data()
        self.spec_view.set_data(data if data is not None else
                                tr("Select a slave (register map) or a crossbar file to see its HDL spec."))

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
        ip = self.slave_ip()
        if ip is None:
            return
        spec = G.spec_from_ipblock(ip)
        if spec.packed == on:
            return
        spec.packed = on                # kept with the IP definition, as the Register Map Editor stores it
        ip.regspec = dict(ip.regspec, packed=on) if ip.regspec else spec.to_dict()
        self.ctx.mark_modified(self.tool_id)
        self.refresh()

    def _selection_changed(self):
        row = self._block_row()
        targets = [n for n in self.config_targets()
                   if (next((r for r in GN.rows(self.proj) if r[0] == n), (0, None))[1] in self.gens)]
        self.cfg_btn.setEnabled(bool(targets))
        self.rm_btn.setEnabled(bool(row and row[2] == "block"))
        f = self._selected_item()
        self.tb_btn.setEnabled(self.has_iverilog and f is not None and f.kind == "slave")
        ip = self.slave_ip()
        self.packed_cb.setVisible(ip is not None)
        if ip is not None:
            self._loading = True
            try:
                self.packed_cb.setChecked(G.spec_from_ipblock(ip).packed)
            except (G.SpecError, ValueError):
                pass
            self._loading = False
        self._refresh_spec()
        if f is None:
            self.pv_title.setText("")
            self.preview.setPlainText("")
            return
        self.pv_title.setText(f.rel + (f"   ←  {f.entry}" if f.entry else ""))
        try:
            text = f.text()
        except (OSError, ValueError) as exc:
            text = tr("// cannot make the file: {0}").format(exc)
        bar = self.preview.verticalScrollBar().value()
        self.preview.setPlainText(text)
        self.preview.verticalScrollBar().setValue(bar)

    def select(self, name):
        """Select generator block `name` (an instance or a block added by hand)."""
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for k in range(top.childCount()):
                it = top.child(k)
                d = it.data(0, ROLE)
                f = self._plan.find(d[1]) if d and d[0] == "file" else None
                if f is not None and f.kind == "block" and f.owner == name:
                    self.tree.setCurrentItem(it)
                    return True
        return False

    def show_group(self, group):
        """Select the group of an IP (or interconnect / cmd_seq) and its first generated file."""
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            d = top.data(0, ROLE)
            if d and d[0] == "group" and d[1] == group:
                gen = next((top.child(k) for k in range(top.childCount())
                            if (self._plan.find(top.child(k).data(0, ROLE)[1]) or E.Item("", "", "source", "")).kind
                            != "source"), None)
                self.tree.setCurrentItem(gen or top)
                self.tree.scrollToItem(gen or top)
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

    # ------------------------------------------------------------ blocks added by hand
    def add_block(self):
        if not self.gens:
            return QMessageBox.information(self, self.title, tr("No HDL generator found."))
        ids = sorted(self.gens)
        labels = [f"{self.gens[i].label(language())} ({i})" for i in ids]
        lab, ok = QInputDialog.getItem(self, tr("Add block"), tr("Generator"), labels, 0, False)
        if not ok:
            return
        gid = ids[labels.index(lab)]
        name, ok = QInputDialog.getText(self, tr("Add block"), tr("Block name (the module is <name>_pk)"),
                                        text=gid.split("_")[0].upper())
        name = (name or "").strip()
        if not ok or not name:
            return
        if not name.replace("_", "").isalnum() or name[0].isdigit():
            return QMessageBox.warning(self, tr("Add block"), tr("Use letters, digits and _ (not starting with a digit)."))
        if any(n == name for n, _, _ in GN.rows(self.proj)) or self.proj.get_instance(name) is not None \
                or self.proj.get_ip(name) is not None:
            return QMessageBox.warning(self, tr("Add block"), tr("'{0}' is already used.").format(name))
        GN.blocks(self.proj)[name] = {"generator": gid, "settings": {}, "free": True}
        self.ctx.mark_modified(self.tool_id)
        self.refresh()
        self.select(name)

    def remove_block(self):
        row = self._block_row()
        if not row or row[2] != "block":
            return
        GN.blocks(self.proj).pop(row[0], None)
        self.ctx.mark_modified(self.tool_id)
        self.refresh()

    # ------------------------------------------------------------ configure (the generator's window)
    def configure_selected(self):
        names = self.config_targets()
        if len(names) == 1:
            self.configure(names[0])
        elif names:                     # an IP with several instances: choose one
            m = QMenu(self)
            for n in names:
                m.addAction(tr("Configure {0}…").format(n), lambda n=n: self.configure(n))
            m.exec(self.cfg_btn.mapToGlobal(QPoint(0, self.cfg_btn.height())))

    def _double_clicked(self, item, _col):
        d = item.data(0, ROLE)
        f = self._plan.find(d[1]) if d and d[0] == "file" else None
        if f is not None and f.kind == "block":
            self.configure(f.owner)

    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is None:
            return
        self.tree.setCurrentItem(it)
        m = self.context_menu()
        if not m.isEmpty():
            m.exec(self.tree.viewport().mapToGlobal(pos))

    def context_menu(self):
        """Commands for the selected row (right-click)."""
        m = QMenu(self)
        for n in self.config_targets():
            row = next((r for r in GN.rows(self.proj) if r[0] == n), None)
            a = m.addAction(tr("Configure {0}…").format(n), lambda n=n: self.configure(n))
            a.setEnabled(bool(row and row[1] in self.gens))
        if self.rm_btn.isEnabled():
            m.addAction(tr("Remove block"), self.remove_block)
        ip = self.slave_ip()
        if ip is not None:
            if not m.isEmpty():
                m.addSeparator()
            a = m.addAction(self.packed_cb.text(), lambda: self.packed_cb.setChecked(not self.packed_cb.isChecked()))
            a.setCheckable(True)
            a.setChecked(self.packed_cb.isChecked())
            m.addAction(tr("Edit register map"), lambda: self.edit_register_map(ip.name))
            if self.tb_btn.isEnabled():
                m.addAction(tr("Run testbench"), self.run_testbench)
        if self._sel_group() == E.XBAR_GROUP:
            if not m.isEmpty():
                m.addSeparator()
            m.addAction(tr("Interconnect settings…"), lambda: self.open_tool("interconnect"))
        if self.spec_data() is not None:
            m.addAction(tr("Save (.hdlspec.json)…"), self.save_hdlspec)
        return m

    def configure(self, name):
        row = next((r for r in GN.rows(self.proj) if r[0] == name), None)
        if row is None:
            return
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
        GN.store(self.proj, name, gid, res, free)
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
        out = self._ensure_outdir()
        if not out:
            return None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            errors = GN.run_all(self.proj, self.gens, None, language())
            if GN.rows(self.proj):
                self.ctx.mark_modified(self.tool_id)
            pl = self.plan()
            errors += pl.errors
            res = None if errors else E.write(pl, out, f"{APP_NAME} {version_text()}")
        except (OSError, E.ExportError) as exc:
            errors, res = errors + [str(exc)], None
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh()
        if errors:
            QMessageBox.warning(self, tr("Export"), tr("Nothing was written:") + "\n\n" + "\n".join(errors))
            return None
        lines = [out, "",
                 tr("{0} files: {1} written, {2} unchanged").format(len(pl.items), len(res["written"]), len(res["unchanged"]))]
        if res["removed"]:
            lines.append(tr("Removed (no longer produced): {0}").format(", ".join(res["removed"])))
        if res["kept"]:
            lines.append(tr("Kept because they were changed by hand (no longer produced): {0}").format(", ".join(res["kept"])))
        lines += ["", tr("Add the files listed in {0} to the HDL project, in that order. Each *_pk.v block has no "
                         "parameters: use it in HDL Designer as it is.").format(E.FILELIST)]
        QMessageBox.information(self, tr("Export complete"), "\n".join(lines))
        return res

    # ------------------------------------------------------------ testbench of a generated slave
    def run_testbench(self):
        f = self._selected_item()
        ip = self.proj.get_ip(f.owner) if f is not None and f.kind == "slave" else None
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
