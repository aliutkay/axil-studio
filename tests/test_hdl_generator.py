"""HDL generators (core/generators.py, generators/*) and the HDL Generator tool."""

import json
import os
import shutil
import subprocess

import pytest

from axil_studio.core import generators as GN
from axil_studio.core.model import Project

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RS485 = os.path.join(ROOT, "examples", "cmd_seq_rs485", "rs485_terminal.axproj.json")
V = os.path.join(ROOT, "hdl", "v2005")
UP = os.path.join(ROOT, "ips", "axiluart_phy", "hdl")
GP = os.path.join(ROOT, "ips", "axilgpio", "hdl")
IVERILOG = shutil.which("iverilog")


def _gens():
    gens, errors = GN.discover()
    assert not errors
    return gens


def _req(name, gid, settings):
    return {"name": name, "ip": gid, "base": 0, "settings": settings}


def test_discovery():
    gens = _gens()
    assert {"axiluart_phy", "hexbus_axil_top", "axilgpio"} <= set(gens)
    for g in gens.values():
        assert os.path.isfile(g.source), g.source


def test_uart_values():
    g = _gens()["axiluart_phy"]
    r = GN.run_batch(g, _req("U", "axiluart_phy", {}))
    # the defaults give the reset values of the hardware (library SETUP reset, DEF_TIMING default)
    assert r["params"]["INITIAL_SETUP"] == "31'h400001B2" and r["params"]["DEF_TIMING"] == "32'h00000000"
    r = GN.run_batch(g, _req("U", "axiluart_phy", {"clock_mhz": 50, "baud": 9600, "parity": "even",
                                                   "stop_bits": 2, "line": "rs485_2w"}))
    assert r["params"]["INITIAL_SETUP"] == "31'h4D001458"          # div 5208, PAR_EN, even, 2 stop, no flow
    assert r["params"]["DEF_CTRL"] == "32'h000000C6" and r["params"]["DEF_TIMING"] == "32'h00FA0032"
    r = GN.run_batch(g, _req("U", "axiluart_phy", {"data_bits": 7, "parity": "mark", "flow": True}))
    setup = int(r["params"]["INITIAL_SETUP"].split("h")[1], 16)
    assert setup >> 28 & 3 == 1 and setup >> 24 & 7 == 0b111 and not setup >> 30 & 1
    with pytest.raises(GN.GeneratorError):
        GN.run_batch(g, _req("U", "axiluart_phy", {"clock_mhz": 1, "baud": 1_000_000}))
    with pytest.raises(GN.GeneratorError):
        GN.run_batch(g, _req("U", "axiluart_phy", {"line": "rs485_2w", "has_de": False}))


def test_hexbus_and_gpio_values():
    gens = _gens()
    r = GN.run_batch(gens["hexbus_axil_top"], _req("H", "hexbus_axil_top", {"clock_mhz": 100, "baud": 921600}))
    assert r["params"] == {"CLK_FREQ_HZ": 100000000, "BAUD_RATE": 921600, "C_AXI_ADDR_WIDTH": 32}
    r = GN.run_batch(gens["axilgpio"], _req("G", "axilgpio", {"outputs": 4, "inputs": 2, "default_hex": "5"}))
    assert r["params"]["NOUT"] == 4 and r["params"]["DEFAULT_OUTPUT"] == "4'h5"
    with pytest.raises(GN.GeneratorError):
        GN.run_batch(gens["axilgpio"], _req("G", "axilgpio", {"outputs": 2, "default_hex": "F"}))


@pytest.mark.skipif(not IVERILOG, reason="needs Icarus Verilog")
def test_blocks_compile(tmp_path):
    gens = _gens()
    files = {
        "axiluart_phy": [f"{UP}/{f}.v" for f in ("axiluart_phy", "axiluart_v2", "txuart_v2", "uart_phy_adapter")]
        + [f"{V}/wbuart32/rxuart.v", f"{V}/wbuart32/ufifo.v", f"{V}/common/skidbuffer.v"],
        "axilgpio": [f"{GP}/axilgpio.v", f"{V}/common/skidbuffer.v"],
        "hexbus_axil_top": [f"{V}/hexbus/{f}" for f in os.listdir(f"{V}/hexbus") if f.startswith(("hexbus_axil_top.", "hb"))]
        + [f"{V}/wbuart32/rxuartlite.v", f"{V}/wbuart32/txuartlite.v"],
    }
    for name, gid, st in (("UART1", "axiluart_phy", {"baud": 9600, "fifo": 64}),
                          ("LEDS", "axilgpio", {"outputs": 4, "inputs": 2}),
                          ("DBG", "hexbus_axil_top", {"clock_mhz": 100})):
        r = GN.run_batch(gens[gid], _req(name, gid, st))
        p = GN.write_block(gens[gid], name, r["params"], str(tmp_path), r["summary"])
        text = open(p).read()
        assert os.path.basename(p) == f"{name.lower()}_pk.v" and f"module {name.lower()}_pk (" in text
        res = subprocess.run(["iverilog", "-g2005", "-o", os.devnull, "-s", f"{name.lower()}_pk", p] + files[gid],
                             capture_output=True, text=True)
        assert res.returncode == 0, res.stderr
    assert "output wire [3:0] o_gpio" in open(tmp_path / "leds_pk.v").read()


@pytest.mark.skipif(not shutil.which("yosys"), reason="needs Yosys")
def test_uart_defaults_equal_the_ready_block(tmp_path):
    """The UART generator with its defaults gives the same logic as ips/axiluart_phy/hdl/axiluart_phy_pk.v
    except for the documented reset values (it writes DEF_CTRL / DEF_TIMING of a TTL line)."""
    g = _gens()["axiluart_phy"]
    r = GN.run_batch(g, _req("U", "axiluart_phy", {"line": "rs485_4w"}))
    assert r["params"]["DEF_CTRL"] == "32'h000000C2" and r["params"]["DEF_TIMING"] == "32'h00FA0032"
    p = GN.write_block(g, "axiluart_phy", r["params"], str(tmp_path))
    cores = " ".join(f"{UP}/{f}.v" for f in ("axiluart_phy", "axiluart_v2", "txuart_v2", "uart_phy_adapter")) \
        + f" {V}/wbuart32/rxuart.v {V}/wbuart32/ufifo.v {V}/common/skidbuffer.v"
    script = (f"read_verilog {UP}/axiluart_phy_pk.v {cores}; hierarchy -top axiluart_phy_pk; proc; flatten; "
              f"memory; opt_clean; rename axiluart_phy_pk gold; design -stash gold; read_verilog {p} {cores}; "
              "hierarchy -top axiluart_phy_pk; proc; flatten; memory; opt_clean; rename axiluart_phy_pk gate; "
              "design -stash gate; design -copy-from gold -as gold gold; design -copy-from gate -as gate gate; "
              "equiv_make gold gate equiv; hierarchy -top equiv; async2sync; equiv_simple -seq 5; "
              "equiv_induct -seq 5; equiv_status -assert")
    res = subprocess.run(["yosys", "-q", "-p", script], capture_output=True, text=True, timeout=600)
    assert res.returncode == 0, res.stdout[-2000:] + res.stderr[-2000:]


def test_rows_store_and_generate_all(tmp_path):
    p = Project.load(RS485)
    assert GN.rows(p) == [("GPIO", "axilgpio", "instance"), ("UART1", "axiluart_phy", "instance"),
                          ("UART2", "axiluart_phy", "instance"), ("hexbus", "hexbus_axil_top", "master")]
    GN.blocks(p)["DBG"] = {"generator": "hexbus_axil_top", "settings": {"clock_mhz": 50}, "free": True}
    GN.blocks(p)["UART1"] = {"generator": "axiluart_phy", "settings": {"line": "rs485_4w", "baud": 57600}}
    paths, errors = GN.generate_all(p, _gens(), str(tmp_path))
    assert not errors and sorted(os.path.basename(x) for x in paths) == ["dbg_pk.v", "gpio_pk.v", "hexbus_pk.v", "uart1_pk.v",
                                                                                    "uart2_pk.v"]
    e = p.hdl_gen["blocks"]["UART1"]
    assert e["summary"].startswith("57600 8N1") and e["params"]["DEF_CTRL"] == "32'h000000C2"
    again = Project.from_data(p.to_data())               # kept in the project file
    assert again.hdl_gen["blocks"]["DBG"]["free"] and again.hdl_gen["blocks"]["UART1"]["settings"]["baud"] == 57600


def _sections(page):
    return {page.tree.topLevelItem(i).data(0, 0x0100)[1]: [page.tree.topLevelItem(i).child(k).text(0)
            for k in range(page.tree.topLevelItem(i).childCount())] for i in range(page.tree.topLevelItemCount())}


def test_tool_page(qapp, no_dialogs, monkeypatch, tmp_path):
    from axil_studio.project import ProjectContext
    from axil_studio.tools.hdl_generator import HdlGeneratorPage
    ctx = ProjectContext(qapp)
    ctx.project = Project.load(RS485)
    page = HdlGeneratorPage(ctx)
    sec = _sections(page)
    assert list(sec) == ["slaves", "masters", "xbars", "seqs"]
    assert sec["slaves"] == ["GPIO", "UART1", "UART2"] and sec["masters"] == ["hexbus"]     # hexbus by itself
    # the main bus has one slave (SEQ_MAIN): Auto wires hexbus straight to it, no top crossbar
    assert sec["seqs"] == ["SEQ_MAIN", "SEQ_GPIO", "SEQ_UART"] and sec["xbars"] == ["axil_xbar_SEQ_MAIN", "axil_xbar_SEQ_UART"]
    assert page.todo_pill.text().startswith("4") and not page.todo_pill.isHidden()
    uart1 = page.block("instance:UART1")
    assert [f.name for f in uart1.files][-2:] == ["uart1_pk.v", "uart1_axi.v"] and not uart1.configured
    # configure: the generator's window is replaced by its batch run with chosen settings
    gens = page.gens

    def fake_configure(name):
        row = next(r for r in GN.rows(ctx.project) if r[0] == name)
        res = GN.run_batch(gens[row[1]], _req(name, row[1], {"baud": 230400, "line": "rs485_2w"}))
        page.apply_result(name, row[1], res, row[2] == "block")
    monkeypatch.setattr(page, "configure", fake_configure)
    assert page.select("UART2")
    assert "uart2_pk" in page.preview.toPlainText()          # the block's own file is shown
    page.configure_selected()
    assert page.tree.currentItem().text(2).startswith("230400 8N1, RS-485 2-wire")
    assert page.block("instance:UART2").configured
    # the menu says why a block cannot be removed
    texts = [a.text() for a in page.context_menu().actions()]
    rm = next(a for a in page.context_menu().actions() if a.text().startswith("Remove from project"))
    assert not rm.isEnabled() and "System Builder" in rm.text() and any(t.startswith("Configure UART2") for t in texts)
    # a generator block added by hand
    assert page.add_generator_block("hexbus_axil_top", "DBG") == "DBG"
    assert page.select("DBG") and page.rm_btn.isEnabled() and "DBG" in _sections(page)["hand"]
    # export the ticked blocks only: what they need, nothing else
    monkeypatch.setattr("axil_studio.tools.hdl_generator.QFileDialog.getExistingDirectory", lambda *a, **k: str(tmp_path))
    assert page.check("instance:UART2")
    assert page.export_sel_btn.text().endswith("(1)")
    res = page.export_selected()
    assert res is not None
    assert (tmp_path / "ip" / "axiluart_phy" / "uart2_pk.v").exists()
    assert (tmp_path / "ip" / "common" / "skidbuffer.v").exists()
    assert not (tmp_path / "ip" / "axiluart_phy" / "uart1_pk.v").exists() and not (tmp_path / "ip" / "DBG").exists()
    assert "230400" in (tmp_path / "ip" / "axiluart_phy" / "uart2_pk.v").read_text()
    # then everything
    res = page.export_all()
    assert res is not None and not res["kept"]
    assert (tmp_path / "ip" / "DBG" / "dbg_pk.v").exists() and (tmp_path / "ip" / "hexbus" / "hexbus_pk.v").exists()
    assert (tmp_path / "ip" / "common" / "rxuartlite.v").exists()       # UART PHY + hexbus: one copy
    listed = (tmp_path / "files.f").read_text().split()
    assert listed[0] == "ip/common/skidbuffer.v" and "ip/DBG/dbg_pk.v" in listed
    # a selected export later keeps the other files and their place in files.f
    page.export_selected(page.block("seq:SEQ_MAIN"))
    assert (tmp_path / "files.f").read_text().split() == listed
    assert page.select("DBG")
    page.remove_block()
    assert not page.select("DBG")
    res = page.export_all()                       # the block's files go
    assert "ip/DBG/dbg_pk.v" in res["removed"] and not (tmp_path / "ip" / "DBG").exists()
    page.shutdown()


def test_hand_added_master_becomes_the_interconnect_master():
    """A hexbus block added by hand earlier is the System Builder's master now (same settings)."""
    p = Project.load(RS485)
    GN.blocks(p)["hexbus"] = {"generator": "hexbus_axil_top", "settings": {"baud": 9600}, "free": True}
    assert [r for r in GN.rows(p) if r[0] == "hexbus"] == [("hexbus", "hexbus_axil_top", "master")]
    p.interconnect = {"masters": [{"name": "hexbus"}, {"name": "dma"}]}
    assert ("dma", "", "") in GN.masters(p) and all(r[0] != "dma" for r in GN.rows(p))
    from axil_studio.core import export as E
    pl = E.plan(p, _gens(), os.path.dirname(RS485))
    kinds = {b.name: b.kind for b in E.blocks(p, pl)}
    assert kinds["dma"] == "external" and kinds["hexbus"] == "master"


def test_open_in_editor_builtin(qapp, no_dialogs, monkeypatch, tmp_path):
    from axil_studio.tools import hdl_editor
    monkeypatch.setattr(hdl_editor, "notepadpp", lambda settings=None: "")
    f = tmp_path / "a.v"
    f.write_text("module a;\nendmodule\n")
    from PySide6.QtWidgets import QWidget
    host = QWidget()
    dlg = hdl_editor.open_file(host, str(f), generated=True)
    assert isinstance(dlg, hdl_editor.TextEditor) and not dlg.note.isHidden()
    dlg.find_ed.setText("endmodule")
    assert dlg.find()
    dlg.goto_line(1)
    assert dlg.text.textCursor().blockNumber() == 0
    dlg.text.setPlainText("module b;\nendmodule\n")
    assert dlg.save() and f.read_text().startswith("module b")
    dlg.close()
    host.deleteLater()


def test_shown_settings():
    """Every generator reports its settings with labels and units (enabled fields only): the System
    Builder shows them on the instance's card."""
    gens = _gens()
    r = GN.run_batch(gens["axiluart_phy"], _req("U", "axiluart_phy", {"baud": 9600}))
    shown = dict(r["shown"])
    assert shown["Baud rate"] == "9600 baud" and shown["RTS / CTS flow control"] == "✗"
    assert not any("DE on" in k for k in shown)           # RS-485 timing only on an RS-485 line
    r = GN.run_batch(gens["axiluart_phy"], _req("U", "axiluart_phy", {"line": "rs485_2w"}))
    assert any("DE on" in k for k, _ in r["shown"])
    r = GN.run_batch(gens["hexbus_axil_top"], _req("H", "hexbus_axil_top", {}))
    assert ["AXI address width", "32 bit"] in r["shown"]


def test_window_runs(qapp, tmp_path):
    """The SDK window opens, computes and writes OUT on OK (driven without a user)."""
    import sys
    sys.path.insert(0, os.path.join(ROOT, "generators", "sdk"))
    sys.path.insert(0, os.path.join(ROOT, "ips", "axilgpio", "generator"))
    import axil_gen
    import gen as gpio_gen
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QSpinBox
    fin, fout = tmp_path / "in.json", tmp_path / "out.json"
    fin.write_text(json.dumps(_req("LEDS", "axilgpio", {"outputs": 6})))

    def press_ok():
        dlg = next(w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible())
        spin = dlg.findChildren(QSpinBox)[0]
        spin.setValue(12)
        dlg.accept()
    QTimer.singleShot(200, press_ok)
    rc = axil_gen.run({"en": "GPIO generator"}, gpio_gen.FIELDS, gpio_gen.compute,
                      ["--in", str(fin), "--out", str(fout), "--lang", "tr"])
    assert rc == 0 and json.loads(fout.read_text())["params"]["NOUT"] == 12
    sys.path.remove(os.path.join(ROOT, "ips", "axilgpio", "generator"))
    sys.modules.pop("gen", None)


def test_tool_page_ip_settings(qapp, no_dialogs):
    """A slave made from a register map keeps the packed-wrapper option and shows its HDL spec; an IP
    can be added from the Add block dialog's choices."""
    from axil_studio.project import ProjectContext
    from axil_studio.tools.hdl_generator import HdlGeneratorPage

    ctx = ProjectContext(qapp)
    ctx.project = Project.load(os.path.join(ROOT, "examples", "gpio_demo.axproj.json"))
    gpio = ctx.project.get_ip("GPIO")
    gpio.sources, gpio.hdl_gen = [], ""             # its slave is generated from the register map
    page = HdlGeneratorPage(ctx)
    assert page.select("GPIO")
    assert page.slave_ip() is gpio and not page.packed_cb.isHidden() and page.packed_cb.isChecked()
    assert "GPIO_pk.v" in [f.name for f in page.block("slave:GPIO").files]
    assert "Edit register map" in {a.text() for a in page.context_menu().actions()}
    page.pv_tabs.setCurrentWidget(page.spec_view)
    assert '"axil-ip-hdlspec"' in page.spec_view.text.toPlainText()
    page.packed_cb.setChecked(False)
    assert gpio.regspec["packed"] is False
    names = [f.name for f in page.block("slave:GPIO").files]
    assert "GPIO_pk.v" not in names and "GPIO.v" in names
    # Add block → IP with a register map: placed once more in the address map
    n = len(ctx.project.instances_of("GPIO"))
    name = page.add_ip_block(("project", "GPIO"), "GPIO_B", packed=True)
    assert name == "GPIO_B" and len(ctx.project.instances_of("GPIO")) == n + 1 and gpio.regspec["packed"] is True
    from axil_studio.tools.hdl_generator import AddBlockDialog
    dlg = AddBlockDialog(page)
    assert dlg.choice() == "ip" and dlg.ip_source() is not None
    dlg.opts["generator"].setChecked(True)
    assert dlg.stack.currentIndex() == 1
    dlg.deleteLater()
    page.deleteLater()
