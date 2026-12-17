"""HDL generators (core/generators.py, generators/*) and the HDL Generator tool."""

import json
import os
import shutil
import subprocess

import pytest

from axil_studio.core import generators as GN
from axil_studio.core import vhdlparse as VP
from axil_studio.core.model import Project

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RS485 = os.path.join(ROOT, "examples", "cmd_seq_rs485", "rs485_terminal.axproj.json")
V = os.path.join(ROOT, "hdl", "v2005")
UP = os.path.join(ROOT, "ips", "uart", "hdl")
GP = os.path.join(ROOT, "ips", "axilgpio", "hdl")
IVERILOG = shutil.which("iverilog")
GHDL = shutil.which("ghdl")


def _gens():
    gens, errors = GN.discover()
    assert not errors
    return gens


def _req(name, gid, settings):
    return {"name": name, "ip": gid, "base": 0, "settings": settings}


def test_discovery():
    gens = _gens()
    assert {"uart", "hexbus_axil_top", "axilgpio"} <= set(gens)
    for g in gens.values():
        assert os.path.isfile(g.source), g.source


def test_uart_values():
    g = _gens()["uart"]
    r = GN.run_batch(g, _req("U", "uart", {}))
    # the defaults give the reset values of the hardware (library SETUP reset, DEF_TIMING default)
    assert r["params"]["INITIAL_SETUP"] == "31'h400001B2" and r["params"]["DEF_TIMING"] == "32'h00000000"
    r = GN.run_batch(g, _req("U", "uart", {"clock_mhz": 50, "baud": 9600, "parity": "even",
                                                   "stop_bits": 2, "line": "rs485_2w"}))
    assert r["params"]["INITIAL_SETUP"] == "31'h4D001458"          # div 5208, PAR_EN, even, 2 stop, no flow
    assert r["params"]["DEF_CTRL"] == "32'h000000C6" and r["params"]["DEF_TIMING"] == "32'h00FA0032"
    r = GN.run_batch(g, _req("U", "uart", {"data_bits": 7, "parity": "mark", "flow": True}))
    setup = int(r["params"]["INITIAL_SETUP"].split("h")[1], 16)
    assert setup >> 28 & 3 == 1 and setup >> 24 & 7 == 0b111 and not setup >> 30 & 1
    with pytest.raises(GN.GeneratorError):
        GN.run_batch(g, _req("U", "uart", {"clock_mhz": 1, "baud": 1_000_000}))
    with pytest.raises(GN.GeneratorError):
        GN.run_batch(g, _req("U", "uart", {"line": "rs485_2w", "has_de": False}))


def test_hexbus_and_gpio_values():
    gens = _gens()
    r = GN.run_batch(gens["hexbus_axil_top"], _req("H", "hexbus_axil_top", {"clock_mhz": 100, "baud": 921600}))
    assert r["params"] == {"CLK_FREQ_HZ": 100000000, "BAUD_RATE": 921600, "C_AXI_ADDR_WIDTH": 32}
    r = GN.run_batch(gens["axilgpio"], _req("G", "axilgpio", {"outputs": 4, "inputs": 2, "default_hex": "5"}))
    assert r["params"]["NOUT"] == 4 and r["params"]["DEFAULT_OUTPUT"] == "32'h00000005"
    with pytest.raises(GN.GeneratorError):
        GN.run_batch(gens["axilgpio"], _req("G", "axilgpio", {"outputs": 2, "default_hex": "F"}))


def test_blocks_compile(tmp_path):
    gens = _gens()
    hb_files = [f"{V}/hexbus/{f}" for f in os.listdir(f"{V}/hexbus") if f.startswith(("hexbus_axil_top.", "hb"))] \
        + [f"{V}/wbuart32/rxuartlite.v", f"{V}/wbuart32/txuartlite.v"]
    for name, gid, st in (("UART1", "uart", {"baud": 9600, "fifo": 64}),
                          ("LEDS", "axilgpio", {"outputs": 4, "inputs": 2}),
                          ("DBG", "hexbus_axil_top", {"clock_mhz": 100})):
        r = GN.run_batch(gens[gid], _req(name, gid, st))
        p = GN.write_block(gens[gid], name, r["params"], str(tmp_path), r["summary"])
        text = open(p, encoding="utf-8").read()
        if gens[gid].is_vhdl:
            assert os.path.basename(p) == f"{name.lower()}_pk.vhd" and f"entity {name.lower()}_pk is" in text
            if GHDL:
                work = tmp_path / f"work_{name.lower()}"
                work.mkdir()
                ar = subprocess.run([GHDL, "-a", "--std=93", "-Wall", f"--workdir={work}"] + gens[gid].vhdl_sources + [p],
                                    capture_output=True, text=True)
                assert ar.returncode == 0 and not ar.stderr.strip(), ar.stdout + ar.stderr
                er = subprocess.run([GHDL, "-e", "--std=93", f"--workdir={work}", f"{name.lower()}_pk"],
                                    cwd=work, capture_output=True, text=True)
                assert er.returncode == 0 and not er.stderr.strip(), er.stdout + er.stderr
        else:
            assert os.path.basename(p) == f"{name.lower()}_pk.v" and f"module {name.lower()}_pk (" in text
            if IVERILOG:
                res = subprocess.run(["iverilog", "-g2005", "-o", os.devnull, "-s", f"{name.lower()}_pk", p] + hb_files,
                                     capture_output=True, text=True)
                assert res.returncode == 0, res.stderr
    assert "o_gpio        : out std_logic_vector(3 downto 0)" in (tmp_path / "leds_pk.vhd").read_text(encoding="utf-8")


@pytest.mark.skipif(not shutil.which("yosys"), reason="needs Yosys")
def test_uart_defaults_equal_the_ready_block(tmp_path):
    """The UART generator with its defaults gives the same logic as ips/uart/hdl/axiluart_phy_pk.v
    except for the documented reset values (it writes DEF_CTRL / DEF_TIMING of a TTL line)."""
    from axil_studio.core import axilpack as P
    g = _gens()["uart"]
    r = GN.run_batch(g, _req("U", "uart", {"line": "rs485_4w"}))
    assert r["params"]["DEF_CTRL"] == "32'h000000C2" and r["params"]["DEF_TIMING"] == "32'h00FA0032"
    p = tmp_path / "axiluart_phy_pk.v"
    with open(os.path.join(UP, "axiluart_phy.v"), encoding="utf-8") as fh:
        info = P.parse_module(fh.read(), "axiluart_phy")
    p.write_text(P.gen_pack_wrapper(info, "axiluart_phy_pk", r["params"]), encoding="utf-8")
    # Paths are quoted: the checkout path may contain spaces.
    cores = " ".join(f'"{UP}/{f}.v"' for f in ("axiluart_phy", "axiluart_v2", "txuart_v2", "uart_phy_adapter")) \
        + f' "{V}/wbuart32/rxuart.v" "{V}/wbuart32/ufifo.v" "{V}/common/skidbuffer.v"'
    script = (f'read_verilog "{UP}/axiluart_phy_pk.v" {cores}; hierarchy -top axiluart_phy_pk; proc; flatten; '
              f'memory; opt_clean; rename axiluart_phy_pk gold; design -stash gold; read_verilog "{p}" {cores}; '
              "hierarchy -top axiluart_phy_pk; proc; flatten; memory; opt_clean; rename axiluart_phy_pk gate; "
              "design -stash gate; design -copy-from gold -as gold gold; design -copy-from gate -as gate gate; "
              "equiv_make gold gate equiv; hierarchy -top equiv; async2sync; equiv_simple -seq 5; "
              "equiv_induct -seq 5; equiv_status -assert")
    res = subprocess.run(["yosys", "-q", "-p", script], capture_output=True, text=True, timeout=600)
    assert res.returncode == 0, res.stdout[-2000:] + res.stderr[-2000:]


def test_rows_store_and_generate_all(tmp_path):
    p = Project.load(RS485)
    assert GN.rows(p) == [("GPIO", "axilgpio", "instance"), ("UART1", "uart", "instance"),
                          ("UART2", "uart", "instance"), ("hexbus", "hexbus_axil_top", "master")]
    GN.blocks(p)["DBG"] = {"generator": "hexbus_axil_top", "settings": {"clock_mhz": 50}, "free": True}
    GN.blocks(p)["UART1"] = {"generator": "uart", "settings": {"line": "rs485_4w", "baud": 57600}}
    paths, errors = GN.generate_all(p, _gens(), str(tmp_path))
    assert not errors and sorted(os.path.basename(x) for x in paths) == ["dbg_pk.v", "gpio_pk.vhd", "hexbus_pk.v",
                                                                        "uart1_pk.vhd", "uart2_pk.vhd"]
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
    assert [f.name for f in uart1.files][-2:] == ["uart1_pk.vhd", "uart1_axi.vhd"] and not uart1.configured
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
    assert (tmp_path / "ip" / "uart" / "uart2_pk.vhd").exists()
    assert (tmp_path / "ip" / "common" / "skidbuffer.vhd").exists()
    assert not (tmp_path / "ip" / "uart" / "uart1_pk.vhd").exists() and not (tmp_path / "ip" / "DBG").exists()
    assert "230400" in (tmp_path / "ip" / "uart" / "uart2_pk.vhd").read_text()
    # then everything
    res = page.export_all()
    assert res is not None and not res["kept"]
    assert (tmp_path / "ip" / "DBG" / "dbg_pk.v").exists() and (tmp_path / "ip" / "hexbus" / "hexbus_pk.v").exists()
    assert (tmp_path / "ip" / "common" / "reset_bridge.vhd").exists()
    listed = (tmp_path / "files.f").read_text().split()
    assert listed[0] == "ip/common/skidbuffer.vhd" and "ip/DBG/dbg_pk.v" in listed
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
    r = GN.run_batch(gens["uart"], _req("U", "uart", {"baud": 9600}))
    shown = dict(r["shown"])
    assert shown["Baud rate"] == "9600 baud" and shown["RTS / CTS flow control"] == "✗"
    assert not any("DE on" in k for k in shown)           # RS-485 timing only on an RS-485 line
    r = GN.run_batch(gens["uart"], _req("U", "uart", {"line": "rs485_2w"}))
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
    assert "GPIO_pk.vhd" in [f.name for f in page.block("slave:GPIO").files]
    assert "Edit register map" in {a.text() for a in page.context_menu().actions()}
    page.pv_tabs.setCurrentWidget(page.spec_view)
    assert '"axil-ip-hdlspec"' in page.spec_view.text.toPlainText()
    page.packed_cb.setChecked(False)
    assert gpio.regspec["packed"] is False
    names = [f.name for f in page.block("slave:GPIO").files]
    assert "GPIO_pk.vhd" not in names and "GPIO.vhd" in names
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


UART_VHDL_CASES = [
    ("defaults", {}),
    (
        "baud9600_rs485_fifo1024",
        {"clock_mhz": 50, "baud": 9600, "parity": "even", "stop_bits": 2, "line": "rs485_2w", "fifo": 1024},
    ),
    (
        "tx_only_flow",
        {"clock_mhz": 100, "baud": 921600, "has_tx": True, "has_rx": False, "has_de": False, "has_re": False,
         "flow": True, "fifo": 64},
    ),
    (
        "rx_only_fifo4",
        {"baud": 57600, "data_bits": 7, "parity": "odd", "has_tx": False, "has_rx": True, "has_de": False,
         "has_re": True, "fifo": 4},
    ),
    (
        "flow_rs485_4w",
        {"baud": 230400, "line": "rs485_4w", "de_lead_us": 2.5, "de_tail_us": 10.0, "flow": True, "fifo": 256},
    ),
]


def test_uart_vhdl_manifest_and_generic_map(tmp_path):
    g = _gens()["uart"]
    assert os.path.isfile(g.vhdl_source)
    assert os.path.isfile(g.vhdl_pk)
    assert g.vhdl_sources and all(os.path.isfile(s) for s in g.vhdl_sources)

    for case_name, settings in UART_VHDL_CASES:
        res = GN.run_batch(g, _req("UART1", "uart", settings), lang="tr")
        params = res["params"]
        gmap = GN.vhdl_generic_map(g, params)
        setup_val = VP.parse_verilog_value(params["INITIAL_SETUP"])[0]
        lgflen_val = VP.parse_verilog_value(params["LGFLEN"])[0]
        ctrl_val = VP.parse_verilog_value(params["DEF_CTRL"])[0]
        timing_val = VP.parse_verilog_value(params["DEF_TIMING"])[0]

        assert f'INITIAL_SETUP => "{setup_val:031b}"' in gmap
        assert f"LGFLEN        => {lgflen_val}" in gmap
        assert f'DEF_CTRL      => x"{ctrl_val:08X}"' in gmap
        assert f'DEF_TIMING    => x"{timing_val:08X}"' in gmap
        for bname in ("HAS_TX", "HAS_RX", "HAS_DE", "HAS_RE", "HAS_FLOW"):
            expected_bool = "true" if VP.parse_verilog_value(params[bname])[0] else "false"
            assert f"{bname:<13} => {expected_bool}" in gmap

        inst = GN.vhdl_inst_text(g, "UART1", params, summary=res["summary"])
        assert "u_uart1 : entity work.axiluart_phy_pk" in inst
        assert inst.isascii()

        sub = tmp_path / case_name
        sub.mkdir()
        pk_path = GN.write_vhdl_block(g, "UART1", params, str(sub), summary=res["summary"], packed=True)
        axi_path = GN.write_vhdl_block(g, "UART1", params, str(sub), summary=res["summary"], packed=False)
        pk_txt = open(pk_path, encoding="utf-8").read()
        axi_txt = open(axi_path, encoding="utf-8").read()
        assert os.path.basename(pk_path) == "uart1_pk.vhd" and "entity uart1_pk is" in pk_txt
        assert "entity work.axiluart_phy_pk" in pk_txt and pk_txt.isascii()
        assert os.path.basename(axi_path) == "uart1_axi.vhd" and "entity uart1_axi is" in axi_txt
        assert "entity work.axiluart_phy" in axi_txt and axi_txt.isascii()

    # Width mismatch / out-of-range parameters are rejected with clear errors
    bad_params = dict(GN.run_batch(g, _req("UART1", "uart", {}))["params"], INITIAL_SETUP="32'h000001B2")
    with pytest.raises(VP.VhdlValueError):
        GN.vhdl_generic_map(g, bad_params)
    bad_lg = dict(GN.run_batch(g, _req("UART1", "uart", {}))["params"], LGFLEN="4'd11")
    with pytest.raises(VP.VhdlValueError):
        GN.vhdl_generic_map(g, bad_lg)


@pytest.mark.skipif(not GHDL, reason="needs GHDL")
@pytest.mark.parametrize("case_name, settings", UART_VHDL_CASES, ids=[c[0] for c in UART_VHDL_CASES])
def test_uart_vhdl_generics_elaborate_and_readback_ghdl(case_name, settings, tmp_path):
    g = _gens()["uart"]
    res = GN.run_batch(g, _req("UART1", "uart", settings))
    params = res["params"]

    pk_path = GN.write_vhdl_block(g, "UART1", params, str(tmp_path), summary=res["summary"], packed=True)
    port_map = {
        "S_AXI_ACLK": "clk",
        "S_AXI_ARESETN": "rst_n",
        "o_txd": "d_txd",
        "i_rxd": "'1'",
        "o_de": "d_de",
        "o_re_n": "d_re_n",
        "o_rts_n": "d_rts_n",
        "i_cts_n": "'0'",
        "o_uart_rx_int": "d_rx_int",
        "o_uart_tx_int": "d_tx_int",
        "o_uart_rxfifo_int": "d_rxfifo_int",
        "o_uart_txfifo_int": "d_txfifo_int",
        "SLAVE_AXI_REQ": "d_req",
        "SLAVE_AXI_RSP": "d_rsp",
    }
    direct_inst = GN.vhdl_inst_text(g, "direct", params, packed=True, port_map=port_map, indent="    ")

    setup_exp = VP.parse_verilog_value(params["INITIAL_SETUP"])[0]
    lgflen_exp = VP.parse_verilog_value(params["LGFLEN"])[0]
    ctrl_exp = VP.parse_verilog_value(params["DEF_CTRL"])[0]
    timing_exp = VP.parse_verilog_value(params["DEF_TIMING"])[0]
    status_bits = "".join(
        str(VP.parse_verilog_value(params[k])[0])
        for k in ("HAS_FLOW", "HAS_RE", "HAS_DE", "HAS_RX", "HAS_TX")
    )

    tb_vhd = f"""\
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity tb_uart_gen is
end entity tb_uart_gen;

architecture sim of tb_uart_gen is
    signal clk         : std_logic := '0';
    signal rst_n       : std_logic := '0';
    signal sim_done    : boolean := false;

    signal w_req       : std_logic_vector(110 downto 0) := (others => '0');
    signal w_rsp       : std_logic_vector(40 downto 0);
    signal w_txd       : std_logic;
    signal w_de        : std_logic;
    signal w_re_n      : std_logic;
    signal w_rts_n     : std_logic;
    signal w_rx_int    : std_logic;
    signal w_tx_int    : std_logic;
    signal w_rxfifo_int : std_logic;
    signal w_txfifo_int : std_logic;

    signal d_req       : std_logic_vector(110 downto 0) := (others => '0');
    signal d_rsp       : std_logic_vector(40 downto 0);
    signal d_txd       : std_logic;
    signal d_de        : std_logic;
    signal d_re_n      : std_logic;
    signal d_rts_n     : std_logic;
    signal d_rx_int    : std_logic;
    signal d_tx_int    : std_logic;
    signal d_rxfifo_int : std_logic;
    signal d_txfifo_int : std_logic;

    procedure axi_read (
        signal clk_s  : in  std_logic;
        signal req_s  : out std_logic_vector(110 downto 0);
        signal rsp_s  : in  std_logic_vector(40 downto 0);
        constant addr : in  std_logic_vector(31 downto 0);
        variable data : out std_logic_vector(31 downto 0)
    ) is
        variable v_req : std_logic_vector(110 downto 0);
    begin
        v_req := (others => '0');
        v_req(36 downto 5) := addr;
        v_req(1) := '1';
        v_req(0) := '1';
        req_s <= v_req;
        wait until rising_edge(clk_s);
        while rsp_s(35) = '0' loop
            wait until rising_edge(clk_s);
        end loop;
        v_req(1) := '0';
        req_s <= v_req;
        if rsp_s(0) = '0' then
            loop
                wait until rising_edge(clk_s);
                exit when rsp_s(0) = '1';
            end loop;
        end if;
        data := rsp_s(34 downto 3);
        v_req(0) := '0';
        req_s <= v_req;
        wait until rising_edge(clk_s);
    end procedure;
begin

    clk_gen : process
    begin
        while not sim_done loop
            clk <= '0';
            wait for 10 ns;
            clk <= '1';
            wait for 10 ns;
        end loop;
        wait;
    end process;

    u_wrap : entity work.uart1_pk
        port map (
            S_AXI_ACLK        => clk,
            S_AXI_ARESETN     => rst_n,
            o_txd             => w_txd,
            i_rxd             => '1',
            o_de              => w_de,
            o_re_n            => w_re_n,
            o_rts_n           => w_rts_n,
            i_cts_n           => '0',
            o_uart_rx_int     => w_rx_int,
            o_uart_tx_int     => w_tx_int,
            o_uart_rxfifo_int => w_rxfifo_int,
            o_uart_txfifo_int => w_txfifo_int,
            SLAVE_AXI_REQ     => w_req,
            SLAVE_AXI_RSP     => w_rsp
        );

{direct_inst}

    check_proc : process
        variable rd_w : std_logic_vector(31 downto 0);
        variable rd_d : std_logic_vector(31 downto 0);
    begin
        rst_n <= '0';
        wait until rising_edge(clk);
        wait until rising_edge(clk);
        rst_n <= '1';
        wait until rising_edge(clk);

        -- 0x00: SETUP (INITIAL_SETUP)
        axi_read(clk, w_req, w_rsp, x"00000000", rd_w);
        axi_read(clk, d_req, d_rsp, x"00000000", rd_d);
        assert rd_w(30 downto 0) = "{setup_exp:031b}" and rd_d = rd_w
            report "{case_name}: INITIAL_SETUP mismatch" severity failure;

        -- 0x04: FIFO (LGFLEN in bits [15:12] and [31:28])
        axi_read(clk, w_req, w_rsp, x"00000004", rd_w);
        axi_read(clk, d_req, d_rsp, x"00000004", rd_d);
        assert to_integer(unsigned(rd_w(15 downto 12))) = {lgflen_exp}
           and to_integer(unsigned(rd_w(31 downto 28))) = {lgflen_exp}
           and rd_d = rd_w
            report "{case_name}: LGFLEN mismatch" severity failure;

        -- 0x10: PHY_CTRL (DEF_CTRL)
        axi_read(clk, w_req, w_rsp, x"00000010", rd_w);
        axi_read(clk, d_req, d_rsp, x"00000010", rd_d);
        assert rd_w = x"{ctrl_exp:08X}" and rd_d = rd_w
            report "{case_name}: DEF_CTRL mismatch" severity failure;

        -- 0x14: PHY_TIMING (DEF_TIMING)
        axi_read(clk, w_req, w_rsp, x"00000014", rd_w);
        axi_read(clk, d_req, d_rsp, x"00000014", rd_d);
        assert rd_w = x"{timing_exp:08X}" and rd_d = rd_w
            report "{case_name}: DEF_TIMING mismatch" severity failure;

        -- 0x18: PHY_STATUS[4:0] (HAS_FLOW, HAS_RE, HAS_DE, HAS_RX, HAS_TX)
        axi_read(clk, w_req, w_rsp, x"00000018", rd_w);
        axi_read(clk, d_req, d_rsp, x"00000018", rd_d);
        assert rd_w(4 downto 0) = "{status_bits}" and rd_d(4 downto 0) = "{status_bits}"
            report "{case_name}: HAS_* flags mismatch" severity failure;

        sim_done <= true;
        wait;
    end process;

end architecture sim;
"""
    tb_path = tmp_path / "tb_uart_gen.vhd"
    tb_path.write_text(tb_vhd, encoding="utf-8", newline="\n")
    work = tmp_path / "ghdl_work"
    work.mkdir()

    analyze = subprocess.run(
        [GHDL, "-a", "--std=93", "-Wall", f"--workdir={work}"] + g.vhdl_sources + [pk_path, str(tb_path)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert analyze.returncode == 0 and not analyze.stderr.strip(), analyze.stdout + analyze.stderr

    elab = subprocess.run(
        [GHDL, "-e", "--std=93", f"--workdir={work}", "tb_uart_gen"],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert elab.returncode == 0 and not elab.stderr.strip(), elab.stdout + elab.stderr

    run = subprocess.run(
        [GHDL, "-r", "--std=93", f"--workdir={work}", "tb_uart_gen"],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert run.returncode == 0 and not run.stderr.strip(), run.stdout + run.stderr
