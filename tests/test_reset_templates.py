"""Reset template proofs (docs/reset_templates).

- reset_bridge.v (DEPTH = 3) is equivalent to Intel's original reset synchronizer (vendor/intel),
  with the active-low ports this standard uses.
- reset_bridge.vhd is equivalent to reset_bridge.v for every DEPTH tested.
- hdl/vhdl/common/reset_bridge.vhd is byte-identical to docs/reset_templates/reset_bridge.vhd.
- The VHDL analyses under strict VHDL-93.

Equivalence: both designs start from an arbitrary state, reset is asserted on the first step,
and SAT induction proves the outputs equal on every later step.
"""

import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TPL = os.path.join(ROOT, "docs", "reset_templates")
INTEL = os.path.join(TPL, "vendor", "intel")
SHIPPED_VHD = os.path.join(ROOT, "hdl", "vhdl", "common", "reset_bridge.vhd")


def _q(path):
    """Quote a path for a Yosys script (the checkout path may contain spaces)."""
    return '"' + path + '"'

GOLD_WRAP = """
module gold(input clk, input arst_n, output rst_n);
  wire s;
  eth_f_reset_synchronizer u (.aclr(~arst_n), .clk(clk), .aclr_sync(s));
  assign rst_n = ~s;
endmodule
"""


def _have_ghdl_plugin():
    if not shutil.which("yosys"):
        return False
    r = subprocess.run(["yosys", "-m", "ghdl", "-p", "help ghdl"], capture_output=True)
    return r.returncode == 0


needs_plugin = pytest.mark.skipif(not _have_ghdl_plugin(),
                                  reason="Yosys with the GHDL plugin (yosys -m ghdl) not installed")


def _prove(tmp_path, gold_cmds, gate_cmds):
    script = f"""
{gold_cmds}
prep -flatten; async2sync; opt_clean; rename -top gold_m; design -stash g
{gate_cmds}
prep -flatten; async2sync; opt_clean; rename -top gate_m; design -stash t
design -copy-from g -as gold gold_m
design -copy-from t -as gate gate_m
miter -equiv -flatten -make_assert gold gate miter
hierarchy -top miter
sat -verify -tempinduct -prove-asserts -set-init-undef -set-at 1 in_arst_n 0 -seq 1 miter
"""
    ys = tmp_path / "proof.ys"
    ys.write_text(script)
    r = subprocess.run(["yosys", "-m", "ghdl", "-s", str(ys)], capture_output=True, text=True,
                       cwd=tmp_path)
    return r.returncode == 0 and "Induction step proven: SUCCESS!" in r.stdout, r.stdout[-3000:]


def _verilog_gate(depth):
    return (f"read_verilog {_q(os.path.join(TPL, 'reset_bridge.v'))}\n"
            f"chparam -set DEPTH {depth} reset_bridge\nhierarchy -top reset_bridge")


@needs_plugin
def test_verilog_template_matches_intel(tmp_path):
    (tmp_path / "gold_wrap.v").write_text(GOLD_WRAP)
    gold = (f"read_verilog gold_wrap.v {_q(os.path.join(INTEL, 'eth_f_reset_synchronizer.v'))} "
            f"{_q(os.path.join(INTEL, 'eth_f_altera_std_synchronizer_nocut.v'))}\nhierarchy -top gold")
    ok, log = _prove(tmp_path, gold, _verilog_gate(3))
    assert ok, log


@needs_plugin
def test_proof_rejects_wrong_depth(tmp_path):
    (tmp_path / "gold_wrap.v").write_text(GOLD_WRAP)
    gold = (f"read_verilog gold_wrap.v {_q(os.path.join(INTEL, 'eth_f_reset_synchronizer.v'))} "
            f"{_q(os.path.join(INTEL, 'eth_f_altera_std_synchronizer_nocut.v'))}\nhierarchy -top gold")
    ok, _ = _prove(tmp_path, gold, _verilog_gate(4))
    assert not ok


@needs_plugin
@pytest.mark.parametrize("depth", [2, 3, 4, 6])
def test_vhdl_template_matches_verilog(tmp_path, depth):
    # The GHDL plugin does not take quoted paths: copy the file next to the script instead.
    shutil.copy(os.path.join(TPL, "reset_bridge.vhd"), tmp_path / "reset_bridge.vhd")
    gate = (f"ghdl --std=93c -gDEPTH={depth} reset_bridge.vhd -e reset_bridge\n"
            f"hierarchy -top reset_bridge")
    ok, log = _prove(tmp_path, _verilog_gate(depth), gate)
    assert ok, log


@pytest.mark.skipif(not shutil.which("ghdl"), reason="ghdl not installed")
def test_vhdl_template_is_strict_vhdl93(tmp_path):
    r = subprocess.run(["ghdl", "-a", "--std=93", "-Wall", f"--workdir={tmp_path}",
                        os.path.join(TPL, "reset_bridge.vhd")], capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr


@pytest.mark.skipif(not shutil.which("ghdl"), reason="ghdl not installed")
def test_vhdl_template_rejects_depth_1(tmp_path):
    # RST-03: the generic range makes a one-flip-flop chain a compile-time error.
    vhd = os.path.join(TPL, "reset_bridge.vhd")
    a = subprocess.run(["ghdl", "-a", "--std=93", f"--workdir={tmp_path}", vhd],
                       capture_output=True, text=True)
    assert a.returncode == 0, a.stderr
    e = subprocess.run(["ghdl", "--elab-run", "--std=93", f"--workdir={tmp_path}", "-gDEPTH=1",
                        "reset_bridge", "--no-run"], capture_output=True, text=True, cwd=tmp_path)
    assert e.returncode != 0


def test_templates_carry_quartus_and_synplify_attributes():
    # RST-24: each HDL template carries the Quartus and the Synplify Pro preservation attribute.
    v = open(os.path.join(TPL, "reset_bridge.v")).read()
    vhd = open(os.path.join(TPL, "reset_bridge.vhd")).read()
    assert v.count("altera_attribute") == 2 and v.count("/* synthesis syn_preserve = 1 */") == 2
    assert vhd.count("attribute altera_attribute of") == 2
    assert vhd.count("attribute syn_preserve of") == 2


def test_shipped_vhdl_matches_template():
    # Roadmap step 0.2: the shipped Studio copy stays byte-identical to the verified template.
    tpl = os.path.join(TPL, "reset_bridge.vhd")
    assert os.path.isfile(SHIPPED_VHD), f"Missing shipped reset bridge: {SHIPPED_VHD}"
    with open(tpl, "rb") as f_tpl, open(SHIPPED_VHD, "rb") as f_ship:
        assert f_ship.read() == f_tpl.read()
