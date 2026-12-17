"""Interconnect VHDL reset refactor (roadmap step 3.1, docs/RESET_STANDARD.md):
hdl/vhdl/interconnect against hdl/vhdl/interconnect/ref/.

1. V3: every parameter set of addrdecode and axilxbar is equal to its 1:1 translation (ref/)
   after reset and around every later reset (hdl/vhdl/interconnect/verif/xbar_reset_v3.py). Full proof
   where temporal induction closes (addrdecode: all 8 sets), bounded proof from reset where it
   does not (roadmap principle 6, decision D6).
2. A forgotten reset is caught: axilxbar with s_bvalid_proc's asynchronous reset removed fails V3.
3. Resources: no gross blow-up (>1.5x + 4) from the reset change on PolarFire (synth_microchip) or
   Cyclone V (synth_intel_alm). Small differences are expected and reported in hdl/vhdl/README.md.
"""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VHDL = os.path.join(ROOT, "hdl", "vhdl", "interconnect")
COMMON = os.path.join(ROOT, "hdl", "vhdl", "common")
SCRIPTS = os.path.join(ROOT, "scripts")
for _p in (os.path.join(VHDL, "verif"), SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import equiv_axilxbar  # noqa: E402
import hdlproof  # noqa: E402
import xbar_reset_v3 as reset_v3  # noqa: E402

needs_plugin = pytest.mark.skipif(
    not hdlproof.have_ghdl_plugin(),
    reason="Yosys with the GHDL plugin (yosys -m ghdl) not installed",
)

BLOWUP = 1.5
LONG = os.environ.get("AXIL_LONG_PROOFS") == "1"

CASES = [
    (top, i)
    for top in reset_v3.MODULES
    for i in range(len(reset_v3.MODULES[top]["params"]))
]
CASE_IDS = [f"{top}-{reset_v3.MODULES[top]['names'][i]}" for top, i in CASES]


def _is_long(top, i):
    if top != "axilxbar":
        return False
    return reset_v3.MODULES[top]["names"][i] in equiv_axilxbar.LONG_PARAM_NAMES


@needs_plugin
@pytest.mark.parametrize("top, i", CASES, ids=CASE_IDS)
def test_reset_refactor_is_equal_after_reset(top, i):
    if _is_long(top, i) and not LONG:
        pytest.skip("long proof (> 2 min): set AXIL_LONG_PROOFS=1")
    r = reset_v3.check(top, reset_v3.MODULES[top]["params"][i])
    assert r["ok"], (top, reset_v3.MODULES[top]["names"][i], reset_v3.status(r), r["log"][-3000:])
    for t in hdlproof.DEFAULT_TARGETS:
        g, h = r.get("gold_" + t) or {}, r.get("gate_" + t) or {}
        assert g and h, (top, i, t, "synthesis failed", g, h)
        for k in ("LUT", "FF", "RAM"):
            assert h.get(k, 0) <= g.get(k, 0) * BLOWUP + 4, (top, i, t, k, "resource blow-up", g, h)
        assert (h.get("LUT", 0) + h.get("CARRY", 0)) <= (g.get("LUT", 0) + g.get("CARRY", 0)) * BLOWUP + 4, (
            top, i, t, "LUT+CARRY", "resource blow-up", g, h
        )


@needs_plugin
def test_forgotten_reset_is_caught_axilxbar(tmp_path):
    """Removing the async reset on a control register (axi_bvalid) must fail V3."""
    src = open(os.path.join(VHDL, "axilxbar.vhd"), encoding="utf-8").read().replace("\r\n", "\n")
    old = (
        "        s_bvalid_proc : process (S_AXI_ACLK, S_AXI_ARESETN)\n"
        "        begin\n"
        "            if S_AXI_ARESETN = '0' then\n"
        "                axi_bvalid <= '0';\n"
        "            elsif rising_edge(S_AXI_ACLK) then"
    )
    new = (
        "        s_bvalid_proc : process (S_AXI_ACLK)\n"
        "        begin\n"
        "            if rising_edge(S_AXI_ACLK) then"
    )
    assert src.count(old) == 1, "mutation point not found in axilxbar.vhd"
    mutant = tmp_path / "axilxbar.vhd"
    mutant.write_text(src.replace(old, new), encoding="utf-8", newline="\n")
    fast_idx = equiv_axilxbar.PARAM_NAMES.index("m1_s1_default_map")
    fast_params = reset_v3.MODULES["axilxbar"]["params"][fast_idx]
    gate = [
        os.path.join(COMMON, "skidbuffer.vhd"),
        os.path.join(VHDL, "addrdecode.vhd"),
        str(mutant),
    ]
    r = reset_v3.check("axilxbar", fast_params, gate=gate, timeout=300, synth=False)
    assert not r["ok"] and r["unproven"] == 1, ("mutant not caught", r["log"][-2000:])
