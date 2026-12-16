"""Tests for scripts/hdlproof.py (V1 equivalence, V2 sweep/resume/retry, V3 reset miter)."""

import functools
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
UART_VHDL = os.path.join(ROOT, "ips", "uart", "vhdl")
EXAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hdlproof_examples")

if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
if UART_VHDL not in sys.path:
    sys.path.insert(0, UART_VHDL)

import equiv  # noqa: E402
import hdlproof  # noqa: E402

GOLD_V = os.path.join(EXAMPLES, "tiny_reg_gold.v")
GOLD_VHD = os.path.join(EXAMPLES, "tiny_reg_gold.vhd")
GATE_PASS_VHD = os.path.join(EXAMPLES, "tiny_reg_gate_pass.vhd")
GATE_FAIL_VHD = os.path.join(EXAMPLES, "tiny_reg_gate_fail.vhd")

HAS_PLUGIN = hdlproof.have_ghdl_plugin()
needs_plugin = pytest.mark.skipif(not HAS_PLUGIN, reason="Yosys with the GHDL plugin (yosys -m ghdl) not installed")
needs_ghdl = pytest.mark.skipif(not shutil.which("ghdl"), reason="ghdl not installed")


def _mock_sweep_worker(marker_dir, params):
    """Picklable worker: crashes once on W=2, then succeeds on retry."""
    w = params["W"][0]
    marker = os.path.join(marker_dir, f"crashed_{w}")
    if w == 2 and not os.path.exists(marker):
        open(marker, "w", encoding="utf-8").close()
        return dict(ok=False, proven=0, unproven=-1, gold={}, gate={}, log="simulated crash")
    return dict(ok=True, proven=4, unproven=0, gold={"LUT": 10, "FF": 4}, gate={"LUT": 10, "FF": 4}, log="")


@needs_ghdl
@pytest.mark.parametrize("name", ["tiny_reg_gold.vhd", "tiny_reg_gate_pass.vhd", "tiny_reg_gate_fail.vhd"])
def test_examples_are_strict_vhdl93(tmp_path, name):
    path = os.path.join(EXAMPLES, name)
    r = subprocess.run(
        ["ghdl", "-a", "--std=93", "-Wall", f"--workdir={tmp_path}", path],
        capture_output=True, text=True,
    )
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr


@needs_plugin
def test_v3_pass_example():
    r = hdlproof.check_v3("tiny_reg", [GOLD_VHD], [GATE_PASS_VHD], clk="clk", reset="rst_n", reset_active=0, synth=True)
    assert r["ok"], r["log"][-3000:]
    assert r["proven"] == 1 and r["unproven"] == 0
    assert r["gold"]["FF"] > 0 and r["gate"]["FF"] > 0


@needs_plugin
def test_v3_fail_missing_reset():
    r = hdlproof.check_v3("tiny_reg", [GOLD_VHD], [GATE_FAIL_VHD], clk="clk", reset="rst_n", reset_active=0)
    assert not r["ok"]
    assert r["unproven"] == 1


@needs_plugin
def test_v3_fail_wrong_reset_value(tmp_path):
    wrong_gate = tmp_path / "wrong_val.vhd"
    wrong_gate.write_text(
        open(GATE_PASS_VHD, encoding="utf-8").read().replace('reg_q <= "0101";', 'reg_q <= "0000";'),
        encoding="utf-8",
    )
    r = hdlproof.check_v3("tiny_reg", [GOLD_VHD], [str(wrong_gate)], clk="clk", reset="rst_n", reset_active=0)
    assert not r["ok"]
    assert r["unproven"] == 1


@needs_plugin
def test_v3_active_high_reset(tmp_path):
    gold_hi = tmp_path / "gold_hi.vhd"
    gate_pass_hi = tmp_path / "gate_pass_hi.vhd"
    gate_fail_hi = tmp_path / "gate_fail_hi.vhd"
    for src, dst in ((GOLD_VHD, gold_hi), (GATE_PASS_VHD, gate_pass_hi), (GATE_FAIL_VHD, gate_fail_hi)):
        txt = open(src, encoding="utf-8").read().replace("rst_n", "i_reset").replace("i_reset = '0'", "i_reset = '1'")
        dst.write_text(txt, encoding="utf-8")

    ok_res = hdlproof.check_v3("tiny_reg", [str(gold_hi)], [str(gate_pass_hi)], clk="clk", reset="i_reset", reset_active=1)
    assert ok_res["ok"], ok_res["log"][-3000:]

    fail_res = hdlproof.check_v3("tiny_reg", [str(gold_hi)], [str(gate_fail_hi)], clk="clk", reset="i_reset", reset_active=1)
    assert not fail_res["ok"]
    assert fail_res["unproven"] == 1


@needs_plugin
def test_v3_paths_with_spaces(tmp_path):
    spaced = tmp_path / "dir with spaces"
    spaced.mkdir()
    g_gold = spaced / "gold file.vhd"
    g_gate = spaced / "gate file.vhd"
    shutil.copy2(GOLD_VHD, g_gold)
    shutil.copy2(GATE_PASS_VHD, g_gate)
    r = hdlproof.check_v3("tiny_reg", [str(g_gold)], [str(g_gate)], clk="clk", reset="rst_n", reset_active=0)
    assert r["ok"], r["log"][-3000:]


@needs_plugin
@pytest.mark.parametrize("method", ["equiv", "miter"])
def test_v1_equiv_and_miter_with_spaces(tmp_path, method):
    spaced = tmp_path / "space dir"
    spaced.mkdir()
    v_gold = spaced / "gold verilog.v"
    h_gate = spaced / "gate vhdl.vhd"
    shutil.copy2(GOLD_V, v_gold)
    shutil.copy2(GOLD_VHD, h_gate)
    r = hdlproof.check_v1(
        "tiny_reg", [str(v_gold)], [str(h_gate)],
        method=method, reset="rst_n", reset_active=0, synth=True,
    )
    assert r["ok"], r["log"][-3000:]
    assert r["gold"]["FF"] > 0 and r["gate"]["FF"] > 0


def test_v2_sweep_resume_and_crash_retry(tmp_path):
    markers = tmp_path / "markers"
    markers.mkdir()
    log = tmp_path / "sweep.log"
    sets = [{"W": hdlproof.N(w)} for w in (1, 2, 3)]
    worker = functools.partial(_mock_sweep_worker, str(markers))

    res = hdlproof.sweep(worker, sets, jobs=2, log=str(log), resume=False)
    assert res["ok"]
    assert res["ran"] == 3 and res["passed"] == 3
    assert hdlproof.done_labels(str(log)) == {"W=1", "W=2", "W=3"}

    # Pre-seed a log with one proven set (W=1) and one crashed set (W=2, 0/-1) and verify resume.
    log2 = tmp_path / "resume.log"
    log2.write_text(
        "[1/3] PROVEN 4/0 LUT 10->10 (+0.0%) FF 4->4 | W=1\n"
        "[2/3] FAILED 0/-1 LUT None->None (+0.0%) FF None->None RESOURCES DIFFER | W=2\n",
        encoding="utf-8",
    )
    assert hdlproof.done_labels(str(log2)) == {"W=1"}
    res2 = hdlproof.sweep(worker, sets, jobs=2, log=str(log2), resume=True)
    assert res2["ok"]
    assert res2["skipped"] == 1 and res2["ran"] == 2 and res2["passed"] == 2
    assert hdlproof.done_labels(str(log2)) == {"W=1", "W=2", "W=3"}


def test_uart_sweep_log_compatibility():
    log_path = os.path.join(UART_VHDL, "sweep.log")
    done = hdlproof.done_labels(log_path)
    all_sets = equiv.sweep_sets()
    remaining = [p for p in all_sets if equiv._label(p) not in done]
    assert len(all_sets) == 288
    # every logged label is one of the 288 sets, and the sweep only ever runs in order of LGFLEN
    assert done <= {equiv._label(p) for p in all_sets}
    assert len(done) >= 272
    assert len(remaining) == 288 - len(done)
    assert all(p["LGFLEN"][0] == 10 for p in remaining)


@needs_plugin
def test_cli_v3_pass_and_fail():
    rc_pass = hdlproof.main([
        "v3", "--top", "tiny_reg",
        "--gold", GOLD_VHD,
        "--gate", GATE_PASS_VHD,
        "--clk", "clk", "--reset", "rst_n", "--reset-active", "0",
    ])
    assert rc_pass == 0

    rc_fail = hdlproof.main([
        "v3", "--top", "tiny_reg",
        "--gold", GOLD_VHD,
        "--gate", GATE_FAIL_VHD,
        "--clk", "clk", "--reset", "rst_n", "--reset-active", "0",
    ])
    assert rc_fail == 1
