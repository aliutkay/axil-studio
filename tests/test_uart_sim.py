"""UART VHDL simulation harness (roadmap step 0.4, decision D2: double verification).

Runs two independent checks of the same representative scenario (gapless
100-byte TX->RX loopback bursts across 5E1, 6O2, 7N1, 8N2, 8E1, 7O1) against
ips/uart/vhdl/*.vhd:
  1. Plain VHDL-93 self-checking testbench (ips/uart/sim/vhdl/tb_formats_loopback.vhd)
  2. cocotb testbench on GHDL (ips/uart/sim/cocotb/cocotb_formats_loopback.py)

Tests skip cleanly when GHDL and/or cocotb are not installed (e.g. on Windows).
"""

import os
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UART = os.path.join(ROOT, "ips", "uart")
VHDL = os.path.join(UART, "vhdl")
COMMON = os.path.join(ROOT, "hdl", "vhdl", "common")
SIM_VHDL = os.path.join(UART, "sim", "vhdl")
SIM_COCOTB = os.path.join(UART, "sim", "cocotb")
UART_IFC = os.path.join(UART, "interface")

ORDER = [
    "skidbuffer.vhd",
    "ufifo.vhd",
    "rxuart.vhd",
    "txuart_v2.vhd",
    "axiluart_v2.vhd",
    "uart_phy_adapter.vhd",
    "axiluart_phy.vhd",
]


def _import_get_runner():
    for mod in ("cocotb_tools.runner", "cocotb.runner"):
        try:
            m = __import__(mod, fromlist=["get_runner"])
            return m.get_runner
        except ImportError:
            continue
    return None


HAS_GHDL = bool(shutil.which("ghdl"))
HAS_COCOTB = _import_get_runner() is not None

needs_ghdl = pytest.mark.skipif(not HAS_GHDL, reason="ghdl not installed")
needs_cocotb_ghdl = pytest.mark.skipif(
    not (HAS_GHDL and HAS_COCOTB),
    reason="ghdl and cocotb required",
)


@needs_ghdl
def test_formats_loopback_vhdl(tmp_path):
    """Run the plain VHDL-93 self-checking testbench on GHDL."""
    tb_vhd = os.path.join(SIM_VHDL, "tb_formats_loopback.vhd")
    with open(tb_vhd, "rb") as fh:
        fh.read().decode("ascii")

    srcs = [os.path.join(COMMON if f == "skidbuffer.vhd" else VHDL, f) for f in ORDER] + [tb_vhd]
    res = subprocess.run(
        ["ghdl", "-a", "--std=93", "-Wall", f"--workdir={tmp_path}"] + srcs,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0 and not res.stderr.strip(), res.stderr

    res = subprocess.run(
        ["ghdl", "-e", "--std=93", f"--workdir={tmp_path}", "tb_formats_loopback"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr

    res = subprocess.run(
        ["ghdl", "-r", "--std=93", f"--workdir={tmp_path}", "tb_formats_loopback"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=300,
    )
    out = res.stdout + res.stderr
    assert res.returncode == 0, out[-2000:]
    assert "PASSED" in out and "FAIL" not in out, out[-2000:]


@needs_cocotb_ghdl
def test_formats_loopback_cocotb(tmp_path, monkeypatch):
    """Run the cocotb testbench against axiluart_phy VHDL on GHDL."""
    get_runner = _import_get_runner()
    runner = get_runner("ghdl")

    build_dir = tmp_path / "sim_build"
    sources = [os.path.join(COMMON if f == "skidbuffer.vhd" else VHDL, f) for f in ORDER]

    runner.build(
        sources=sources,
        hdl_toplevel="axiluart_phy",
        hdl_library="work",
        build_args=["--std=93", "-Wall"],
        build_dir=build_dir,
        always=True,
    )

    monkeypatch.syspath_prepend(SIM_COCOTB)

    results_xml = runner.test(
        hdl_toplevel="axiluart_phy",
        hdl_toplevel_library="work",
        test_module="cocotb_formats_loopback",
        test_args=["--std=93"],
        parameters={
            "INITIAL_SETUP": format(16, "031b"),
            "LGFLEN": 8,
            "HAS_RE": "false",
            "DEF_TIMING": format(0, "032b"),
        },
        build_dir=build_dir,
    )

    assert results_xml.is_file(), f"cocotb results XML missing: {results_xml}"
    tree = ET.parse(results_xml)
    cases = tree.findall(".//testcase")
    assert len(cases) >= 1, "no cocotb testcases recorded"
    failures = tree.findall(".//failure") + tree.findall(".//error")
    assert not failures, ET.tostring(tree.getroot(), encoding="unicode")
