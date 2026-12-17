"""Tests for axiluart_phy generics and the VHDL-93 packed wrapper axiluart_phy_pk (roadmap step 1.3).

1. SymbiYosys + GHDL miter proving axiluart_phy_pk equals axiluart_phy directly across
   the defaults and 5 non-default generic sets (mode prove / k-induction).
2. Mutation checks confirming the SBY miter catches packed-bus and generic-forwarding bugs.
3. GHDL --std=93 -Wall elaboration of axiluart_phy_pk with defaults, non-default sets, and
   elaboration-time rejection of out-of-range LGFLEN values (< 2 or > 10).
4. Yosys synthesis FF count equality between axiluart_phy_pk and axiluart_phy for defaults.
"""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VHDL = os.path.join(ROOT, "ips", "uart", "vhdl")
VERIF = os.path.join(VHDL, "verif")
if VERIF not in sys.path:
    sys.path.insert(0, VERIF)

import pk_equiv  # noqa: E402
from pk_equiv import N, hdlproof  # noqa: E402

HAS_SBY_GHDL = pk_equiv.have_sby() and pk_equiv.have_ghdl_plugin()
needs_sby_ghdl = pytest.mark.skipif(
    not HAS_SBY_GHDL,
    reason="SymbiYosys (sby) and Yosys GHDL plugin (yosys -m ghdl) required",
)
needs_ghdl = pytest.mark.skipif(
    not pk_equiv.have_ghdl(),
    reason="ghdl not installed",
)
needs_plugin = pytest.mark.skipif(
    not pk_equiv.have_ghdl_plugin(),
    reason="Yosys with the GHDL plugin (yosys -m ghdl) not installed",
)

PARAM_DICT = dict(pk_equiv.PARAM_SETS)


@needs_sby_ghdl
@pytest.mark.parametrize("name, params", pk_equiv.PARAM_SETS, ids=[n for n, _ in pk_equiv.PARAM_SETS])
def test_pk_equiv_sby(name, params):
    r = pk_equiv.check_sby(params)
    assert r["ok"] and r["status"] == "PASS", f"{name}: {r['status']}\n" + r["log"][-2500:]


@needs_sby_ghdl
@pytest.mark.parametrize("kind", ["req_slice", "rsp_order", "dropped_generic"])
def test_pk_equiv_catches_mutations(kind):
    with open(os.path.join(VHDL, "axiluart_phy_pk.vhd"), encoding="utf-8") as fh:
        src = fh.read()

    if kind == "req_slice":
        old = "s_awaddr  <= SLAVE_AXI_REQ(83 downto 79);"
        new = "s_awaddr  <= SLAVE_AXI_REQ(84 downto 80);"
        params = {}
    elif kind == "rsp_order":
        old = "SLAVE_AXI_RSP <= s_awready & s_wready & s_bresp & s_bvalid & s_arready & s_rdata & s_rresp & s_rvalid;"
        new = "SLAVE_AXI_RSP <= s_wready & s_awready & s_bresp & s_bvalid & s_arready & s_rdata & s_rresp & s_rvalid;"
        params = {}
    else:
        old = "HAS_FLOW      => HAS_FLOW,"
        new = "HAS_FLOW      => false,"
        params = PARAM_DICT["tx_only_flow"]

    assert src.count(old) == 1, f"mutation point missing for {kind}"
    r = pk_equiv.check_sby(params, pk_source=src.replace(old, new))
    assert not r["ok"] and r["status"] == "FAIL", f"{kind} mutant unexpectedly {r['status']}\n" + r["log"][-2000:]


@needs_ghdl
@pytest.mark.parametrize("name, params", pk_equiv.PARAM_SETS, ids=[n for n, _ in pk_equiv.PARAM_SETS])
def test_pk_ghdl_elaborate(name, params):
    r = pk_equiv.check_elaborate(params)
    assert r["ok"], f"{name} ({r['stage']}):\n{r['log']}"


@needs_ghdl
@pytest.mark.parametrize("bad_lgflen", [1, 11])
def test_pk_rejects_out_of_range_lgflen(bad_lgflen):
    r = pk_equiv.check_elaborate({"LGFLEN": N(bad_lgflen)})
    assert not r["ok"], f"out-of-range LGFLEN={bad_lgflen} was not rejected"


@needs_plugin
def test_pk_synth_ff_count_matches_core():
    r = pk_equiv.check_synth({})
    assert r["ok"], f"FF mismatch or synthesis failure: {r}"
    for t in hdlproof.DEFAULT_TARGETS:
        core_s = r[f"core_{t}"]
        pk_s = r[f"pk_{t}"]
        assert core_s and pk_s, (t, core_s, pk_s)
        assert pk_s["FF"] == core_s["FF"], (t, core_s, pk_s)
        assert pk_s["CARRY"] == core_s["CARRY"], (t, core_s, pk_s)
        assert pk_s["RAM"] == core_s["RAM"], (t, core_s, pk_s)
