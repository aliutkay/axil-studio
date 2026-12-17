"""The AXI wrapper of an IP instance (axil_studio/core/ipwrap.py, owner decision D13): register block + core
joined by wires, everything set in the IP's definition (no Python)."""

import copy
import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
GPIO_DIR = os.path.join(ROOT, "ips", "axilgpio", "core")
sys.path.insert(0, GPIO_DIR)
sys.path.insert(0, os.path.join(GPIO_DIR, "verif"))

from axil_studio.core import axilgen as G       # noqa: E402
from axil_studio.core import ipwrap as W        # noqa: E402
from axil_studio.core import vhdlparse as VP    # noqa: E402

HAVE_SBY = shutil.which("sby") is not None
HAVE_GHDL = shutil.which("ghdl") is not None


def gpio_def():
    with open(os.path.join(GPIO_DIR, "axilgpio_regs.regspec.json"), encoding="utf-8") as fh:
        return json.load(fh)


# ------------------------------------------------------------------ GPIO
@pytest.mark.parametrize("nout,nin,dflt", [(30, 5, 0x1234), (32, 0, 0xA5A5A5A5), (8, 32, 0xA5), (1, 1, 1),
                                           (1, 0, 0)])
def test_gpio_instances_build(nout, nin, dflt):
    inst = W.build(gpio_def(), {"NOUT": nout, "NIN": nin, "DEFAULT_OUTPUT": dflt}, "gpio0", GPIO_DIR)
    assert inst.ok, inst.errors
    assert not inst.warnings, inst.warnings
    assert inst.spec.module == "gpio0_regs"
    top = VP.parse_entity(inst.top_vhdl)
    assert top.name == "gpio0"
    names = [p.name for p in top.ports]
    assert names[:2] == ["S_AXI_ACLK", "S_AXI_ARESETN"] and "o_gpio" in names
    assert ("i_gpio" in names) == (nin > 0) and ("o_int" in names) == (nin > 0)
    assert (inst.core is not None) == (nin > 0)
    if nin:
        assert inst.core_generics == {"NIN": nin}
        assert "i_clk     => S_AXI_ACLK" in inst.top_vhdl        # clock straight into the port map
    assert " process" not in inst.top_vhdl                        # wires only


def test_gpio_check_message():
    inst = W.build(gpio_def(), {"NOUT": 1, "DEFAULT_OUTPUT": 3}, "g", GPIO_DIR, lang="tr")
    assert inst.errors == ["Reset sonrası çıkışlar: çıkış sayısının üstünde bit var"]
    inst = W.build(gpio_def(), {"NOUT": 0}, "g", GPIO_DIR)
    assert "outside 1..32" in inst.errors[0]


def test_gpio_regspec_still_plain_register_map():
    """The IP keys do not reach the plain register map (elaboration strips them)."""
    import gpio_regspec as GR
    assert "core" not in GR.gpio_spec(30, 5, 0).to_dict()


# ------------------------------------------------------------------ rules, on a small core
CORE = """library ieee;
use ieee.std_logic_1164.all;
entity mini_core is
    generic (N_CH : positive range 1 to 8 := 2; FAST : boolean := false);
    port (
        clk     : in  std_logic;
        rst_n   : in  std_logic;
        i_duty  : in  std_logic_vector(8*N_CH-1 downto 0);
        i_en    : in  std_logic;
        o_busy  : out std_logic_vector(N_CH-1 downto 0);
        o_flag  : out std_logic;
        o_pwm   : out std_logic_vector(N_CH-1 downto 0)
    );
end entity mini_core;
architecture rtl of mini_core is
begin
    o_busy <= (others => '0');
    o_flag <= i_en;
    o_pwm  <= (others => '0');
end architecture rtl;
"""


def mini_def():
    return {
        "format": G.SPEC_FORMAT, "version": 1, "module": "mini_regs", "desc": "", "packed": False,
        "parameters": [{"name": "N_CH", "min": 1, "max": 8, "default": 2},
                       {"name": "FAST", "type": "bool", "default": False}],
        "derived": [{"name": "LAST", "expr": "N_CH - 1"}],
        "registers": [
            {"name": "CTRL", "offset": "0x00", "fields": [{"name": "EN", "lsb": 0, "width": 1, "kind": "RW", "reset": 0}]},
            {"name": "CH{i}_DUTY", "offset": "0x10", "count": "N_CH", "stride": 4,
             "fields": [{"name": "D", "lsb": 0, "width": 8, "kind": "RW", "reset": 0}]},
            {"name": "STAT", "offset": "0x08",
             "fields": [{"name": "BUSY", "lsb": 0, "width": "N_CH", "kind": "RO"},
                        {"name": "FLAG", "lsb": 8, "width": 1, "kind": "RO"}]},
        ],
        "core": {"entity": "mini_core", "sources": ["mini_core.vhd"], "generics": {"N_CH": "N_CH", "FAST": "FAST"}},
        "pins": [{"name": "o_pwm", "dir": "out", "width": "N_CH", "scalar": False}],
        "connect": [
            {"from": "bus.aclk", "to": "core.clk"},
            {"from": "bus.aresetn", "to": "core.rst_n"},
            {"from": "regs.o_ctrl_en", "to": "core.i_en"},
            {"from": "regs.o_ch{i}_duty_d", "to": "core.i_duty[8*i+7:8*i]", "count": "N_CH"},
            {"from": "core.o_busy", "to": "regs.i_stat_busy"},
            {"from": "core.o_flag", "to": "regs.i_stat_flag"},
            {"from": "core.o_pwm", "to": "pin.o_pwm"},
        ],
    }


@pytest.fixture()
def core_dir(tmp_path):
    (tmp_path / "mini_core.vhd").write_text(CORE, encoding="utf-8")
    return str(tmp_path)


def test_arrays_slices_and_generics(core_dir):
    inst = W.build(mini_def(), {"N_CH": 3, "FAST": True}, "pwm0", core_dir)
    assert inst.ok, inst.errors
    assert inst.values["LAST"] == 2 and inst.core_generics == {"N_CH": 3, "FAST": 1}
    t = inst.top_vhdl
    for i in range(3):
        assert f"core_i_duty({8 * i + 7} downto {8 * i}) <= regs_o_ch{i}_duty_d;" in t
    assert "FAST => true" in t and "N_CH => 3" in t
    assert "signal core_i_duty" in t and "std_logic_vector(23 downto 0)" in t


@pytest.mark.parametrize("change,msg", [
    (lambda d: d["connect"].pop(3), "'core.i_duty' is not driven"),
    (lambda d: d["connect"].append({"from": "regs.o_ctrl_en", "to": "core.i_en"}), "already driven"),
    (lambda d: d["connect"].append({"from": "core.o_busy", "to": "core.i_en"}), "bits drive"),
    (lambda d: d["connect"].append({"from": "pin.o_pwm", "to": "core.i_en"}), "cannot be a source"),
    (lambda d: d["connect"].append({"from": "core.o_nothing", "to": "core.i_en"}), "does not exist"),
    (lambda d: d["connect"].append({"from": "const.4", "to": "core.i_en"}), "does not fit"),
    (lambda d: d["connect"].append({"from": "core.o_busy[9:0]", "to": "pin.o_pwm"}), "outside"),
    (lambda d: d["core"].update(entity="other_core"), "not found"),
    (lambda d: d["core"].update(sources=["missing.vhd"]), "not found"),
    (lambda d: d["core"]["generics"].update(N_CH="N_CH + 8"), "above maximum"),
    (lambda d: d["core"]["generics"].update(SPEED="1"), "no generic"),
    (lambda d: d["pins"].append({"name": "o_pwm", "dir": "out"}), "used twice"),
    (lambda d: d.update(checks=[{"expr": "N_CH > 4", "msg": "needs more than 4 channels"}]), "needs more than 4"),
])
def test_problems_are_reported(core_dir, change, msg):
    d = copy.deepcopy(mini_def())
    change(d)
    inst = W.build(d, {}, "pwm0", core_dir)
    assert not inst.ok
    assert any(msg in e for e in inst.errors), inst.errors


def test_unused_outputs_are_warnings(core_dir):
    d = mini_def()
    d["connect"] = [c for c in d["connect"] if c["from"] != "core.o_flag"]
    d["connect"].append({"from": "const.0", "to": "regs.i_stat_flag"})
    inst = W.build(d, {}, "pwm0", core_dir)
    assert inst.ok, inst.errors
    assert inst.warnings == ["'core.o_flag' is not used"]
    assert "regs_i_stat_flag <= '0';" in inst.top_vhdl


# ------------------------------------------------------------------ tools
@pytest.mark.skipif(not HAVE_GHDL, reason="needs ghdl")
@pytest.mark.parametrize("which", ["gpio", "mini"])
def test_generated_wrapper_is_strict_vhdl93(which, core_dir, tmp_path):
    if which == "gpio":
        inst = W.build(gpio_def(), {"NOUT": 30, "NIN": 5, "DEFAULT_OUTPUT": 0x1234}, "gpio0", GPIO_DIR)
    else:
        inst = W.build(mini_def(), {"N_CH": 3}, "pwm0", core_dir)
    assert inst.ok, inst.errors
    (tmp_path / "regs.vhd").write_text(inst.regs_vhdl, encoding="utf-8")
    (tmp_path / "top.vhd").write_text(inst.top_vhdl, encoding="utf-8")
    files = [os.path.join(ROOT, "hdl", "vhdl", "common", "skidbuffer.vhd")] + inst.core_sources \
        + [str(tmp_path / "regs.vhd"), str(tmp_path / "top.vhd")]
    w = tmp_path / "work"
    w.mkdir()
    for f in files:
        r = subprocess.run(["ghdl", "-a", "--std=93", "-Wall", f"--workdir={w}", f], capture_output=True, text=True)
        assert r.returncode == 0 and not r.stderr.strip(), (f, r.stderr)
    r = subprocess.run(["ghdl", "-e", "--std=93", f"--workdir={w}", inst.name], capture_output=True, text=True,
                       cwd=str(tmp_path))       # the executable goes to tmp_path, not the repository
    assert r.returncode == 0, r.stderr


@pytest.mark.skipif(not HAVE_SBY, reason="needs SymbiYosys (sby)")
@pytest.mark.parametrize("s", __import__("top_eq").SETS, ids=lambda s: f"n{s[0]}_i{s[1]}_s{s[3]}_l{s[4]}")
def test_gpio_wrapper_equals_pilot(s):
    import top_eq as E
    r = E.check(*s)
    assert r["ok"], r["status"] + "\n" + r["log"][-3000:]


TOP_MUTATIONS = [("changed_from_raw_pin", "i_changed_tgl => core_o_pins", "i_changed_tgl => i_gpio"),
                 ("int_from_irq", "o_int <= core_o_int;", "o_int <= regs_o_irq;"),
                 ("mask_wrong_field", "i_mask    => regs_o_mask_en", "i_mask    => regs_o_changed_tgl"),
                 ("gpio_inverted", "o_gpio <= regs_o_load_gpio;", "o_gpio <= not regs_o_load_gpio;")]


@pytest.mark.skipif(not HAVE_SBY, reason="needs SymbiYosys (sby)")
@pytest.mark.parametrize("mid,old,new", TOP_MUTATIONS, ids=[m[0] for m in TOP_MUTATIONS])
def test_gpio_wrapper_mutation_caught(mid, old, new):
    import top_eq as E
    inst = W.build(E.definition(), {"NOUT": 30, "NIN": 5, "DEFAULT_OUTPUT": 0x1234}, "gpio_ip", E.CORE)
    assert inst.top_vhdl.count(old) == 1
    r = E.check(30, 5, 0x1234, 1, 0, top_text=inst.top_vhdl.replace(old, new))
    assert r["status"] == "FAIL", f"{mid}: {r['status']}"


# ------------------------------------------------------------------ composite IP (blocks, mirror, top skeleton)
COMP_DIR = os.path.join(ROOT, "tests", "data", "ip", "composite")


def comp_def():
    with open(os.path.join(COMP_DIR, "top.regspec.json"), encoding="utf-8") as fh:
        return json.load(fh)


def test_composite_layout_and_names():
    inst = W.build(comp_def(), {}, "pc", COMP_DIR)
    assert inst.ok, inst.errors
    assert [(b["name"], b["base"], b["size"]) for b in inst.blocks] == [("patgen", 0x100, 0x100), ("crc", 0x200, 0x100)]
    offs = {r.name: r.offset for r in inst.spec.registers}
    assert offs == {"ID": 0, "SUMMARY": 4, "PATGEN_CTRL": 0x100, "PATGEN_STATUS": 0x104,
                    "CRC_CTRL": 0x200, "CRC_POLY": 0x204, "CRC_RESULT": 0x208}
    assert [lb for lb, _, _ in inst.cores] == ["patgen", "crc"]
    assert inst.mode == "regs" and inst.top_name == "patgen_top"


def test_composite_skeleton():
    inst = W.build(comp_def(), {}, "pc", COMP_DIR)
    top = VP.parse_entity(inst.top_vhdl)
    assert top.name == "patgen_top"
    assert [p.name for p in top.ports][-3:] == ["patgen_trig_in", "patgen_pattern", "patgen_irq"]
    t = inst.top_vhdl
    assert "u_patgen : entity work.patgen_core" in t and "u_crc : entity work.crc_core" in t
    assert "o_crc_ctrl_clear     => crc_clear" in t and "i_clear => crc_clear" in t
    assert "o_crc   => crc_out" in t
    assert "i_summary_crc        => crc_out" in t                     # the mirror reads the same wire
    assert "-- TODO data path" in t
    assert set(inst.todo) >= {"core.crc.i_data", "core.crc.i_valid", "core.patgen.i_mem_req"}
    assert not any("not driven" in e for e in inst.errors)


def test_composite_wrapper_needs_every_port():
    d = comp_def()
    d["generate"] = "wrapper"
    inst = W.build(d, {}, "pc", COMP_DIR)
    assert any("'core.crc.i_data' is not driven" in e for e in inst.errors)
    d["connect"] = [{"from": "const.0", "to": ["core.patgen.i_mem_req", "core.patgen.i_mem_we",
                                               "core.patgen.i_mem_addr", "core.patgen.i_mem_wdata"]},
                    {"from": "core.patgen.o_pattern", "to": "core.crc.i_data"},
                    {"from": "core.patgen.o_done", "to": "core.crc.i_valid"}]
    inst = W.build(d, {}, "pc", COMP_DIR)
    assert inst.ok, inst.errors
    assert VP.parse_entity(inst.top_vhdl).name == "pc"
    assert "i_data  => core_patgen_o_pattern," in inst.top_vhdl          # straight into the port map


def test_composite_fixed_base_detach_and_errors():
    d = comp_def()
    d["blocks"][1]["base"] = "0x1000"
    inst = W.build(d, {}, "pc", COMP_DIR)
    assert inst.ok and inst.blocks[1]["base"] == 0x1000
    d["blocks"][1]["base"] = "0x1080"
    assert "not a multiple of its size" in W.build(d, {}, "pc", COMP_DIR).errors[0]
    d = comp_def()
    with open(os.path.join(COMP_DIR, "crc.regspec.json"), encoding="utf-8") as fh:
        regs = json.load(fh)["registers"]
    regs[2]["offset"] = "0x0C"
    d["blocks"][1].update(detached=True, registers=regs)
    inst = W.build(d, {}, "pc", COMP_DIR)
    assert inst.ok and {r.name: r.offset for r in inst.spec.registers}["CRC_RESULT"] == 0x20C
    d = comp_def()
    d["registers"][1]["fields"][0]["mirror"] = "crc.NOPE.VAL"
    assert "not found" in W.build(d, {}, "pc", COMP_DIR).errors[0]
    d = comp_def()
    d["blocks"][0]["src"] = "missing.regspec.json"
    assert "register map not found" in W.build(d, {}, "pc", COMP_DIR).errors[0]
    d = comp_def()
    d["blocks"][1]["name"] = "patgen"
    assert "used twice" in W.build(d, {}, "pc", COMP_DIR).errors[0]


@pytest.mark.skipif(not HAVE_GHDL, reason="needs ghdl")
@pytest.mark.parametrize("mode", ["regs", "wrapper"])
def test_composite_is_strict_vhdl93(mode, tmp_path):
    d = comp_def()
    d["generate"] = mode
    if mode == "wrapper":
        d["connect"] = [{"from": "const.0", "to": ["core.patgen.i_mem_req", "core.patgen.i_mem_we",
                                                   "core.patgen.i_mem_addr", "core.patgen.i_mem_wdata"]},
                        {"from": "core.patgen.o_pattern", "to": "core.crc.i_data"},
                        {"from": "core.patgen.o_done", "to": "core.crc.i_valid"}]
    inst = W.build(d, {}, "pc", COMP_DIR)
    assert inst.ok, inst.errors
    (tmp_path / "regs.vhd").write_text(inst.regs_vhdl, encoding="utf-8")
    (tmp_path / "top.vhd").write_text(inst.top_vhdl, encoding="utf-8")
    files = [os.path.join(ROOT, "hdl", "vhdl", "common", "skidbuffer.vhd")] + inst.core_sources \
        + [str(tmp_path / "regs.vhd"), str(tmp_path / "top.vhd")]
    for f in files:
        subprocess.run(["ghdl", "-a", "--std=93", f"--workdir={tmp_path}", f], check=True)
    subprocess.run(["ghdl", "-e", "--std=93", f"--workdir={tmp_path}", inst.top_name], check=True, cwd=tmp_path)
