#!/usr/bin/env python3
"""V3: prove the reset-refactored UART VHDL equal to the 1:1 translation (../ref/).

    python3 ips/uart/vhdl/verif/reset_v3.py              # every module, every parameter set
    python3 ips/uart/vhdl/verif/reset_v3.py rxuart       # one module

Roadmap step 1.2, docs/RESET_STANDARD.md. Thin wrapper over `scripts/hdlproof.py` check_v3:
after a hard reset of at least two clocks (RST-03), and around any later hard or soft reset, every
output of the refactored module equals the 1:1 module on every clock. Datapath outputs from
registers that are not reset (RST-11) are compared while their valid output is high.

Gold adjustments. The refactored code makes a few intended changes, so V3 compares it with a
temporary copy of the 1:1 file that carries exactly those changes (never written to ref/):
  * a register that the original only initialises gets that value as its reset value (txuart_v2
    r_setup, uart_phy_adapter rx_sync, rxuart zero_baud_counter); in rxuart the soft reset
    (i_rx_reset) still leaves zero_baud_counter alone, so its gold copy takes the hard reset
    through hdlproof's hard-reset-only input;
  * axiluart_v2: S_AXI_ARESETN also resets the transmitter, which the original leaves unconnected
    (the TX line goes to its idle level on reset, RST-19).

Proof depth. A full proof (temporal induction) is used where it closes in reasonable time. Where
it does not (wide counters, FIFO memory that is not reset, the whole IP), a bounded proof from
reset is used and marked BOUNDED (roadmap principle 6, decision D6). BOUNDED below gives the
depth in clocks after the reset.
Needs Yosys with the GHDL plugin (`yosys -m ghdl`). Exit code 0 = every proof passed.
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
VHDL = os.path.dirname(HERE)
REF = os.path.join(VHDL, "ref")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import equiv  # noqa: E402
from equiv import hdlproof  # noqa: E402

COMMON = os.path.join(equiv.ROOT, "hdl", "vhdl", "common")

SUB = ("skidbuffer", "ufifo", "rxuart", "txuart_v2", "uart_phy_adapter")

# The refactored module's name for the original synchronous i_reset: None when it was removed
# (unused: the parent tied it to '0' or to the bus reset that rst_n now carries).
SOFT_RESET = {
    "skidbuffer": None,
    "txuart_v2": None,
    "uart_phy_adapter": None,
    "ufifo": "i_flush",
    "rxuart": "i_rx_reset",
}

# None = full proof (induction); a number = bounded proof of that many clocks after reset;
# "fifo" = bounded, FIFO depth + 4 clocks, at most 20 (fills a FIFO of up to 16 entries completely
# and writes into the full FIFO; about 30 minutes for LGFLEN 4). Deeper runs (LGFLEN 5 filled, a
# full pointer wrap at 2 * depth) take hours and are a later stage.
# Induction does not close for the wide counters (24-bit baud counters, 16-bit driver-enable
# timers), the FIFO memory that is not reset, or the whole IP: those are bounded for now.
DEPTH = {
    "skidbuffer": None,
    "txuart_v2": 40,
    "uart_phy_adapter": 24,
    "rxuart": 24,
    "ufifo": "fifo",
    "axiluart_v2": 16,
    "axiluart_phy": 16,
}


# rxuart: with a frame shorter than 8 data bits, o_data carries bits of data_reg that were not
# received in this frame; data_reg is datapath, reset neither in the original nor here, so such a
# bit is undefined in both. It is not counted as a difference (hdlproof undef_equal); a bit that
# is defined in the original and undefined here still is.
UNDEF_EQUAL = ("rxuart",)


def qualify(top, p):
    """Datapath outputs (not reset, RST-11): compared only while their valid output is high."""
    if top == "skidbuffer":
        return None if p["OPT_LOWPOWER"][0] else {"o_data": "o_valid"}
    if top == "ufifo":
        return {"o_data": "o_empty_n"}
    if top == "rxuart":
        return {"o_data": "o_wr"}
    if top in ("axiluart_v2", "axiluart_phy"):
        return {"S_AXI_RDATA": "S_AXI_RVALID"}
    return None


def _replace(src, old, new):
    assert src.count(old) == 1, f"gold adjustment does not match ref/: {old[:60]!r}"
    return src.replace(old, new)


def _adjust(name, src):
    """The documented gold adjustments (see the module docstring). None = use ref/ as it is."""
    if name == "axiluart_v2.vhd":
        src = _replace(src,
                       "port map (i_clk => S_AXI_ACLK, i_reset => '0', i_setup => uart_setup,",
                       "port map (i_clk => S_AXI_ACLK, i_reset => i_reset, i_setup => uart_setup,")
        # the adjusted rxuart (below) takes the bus reset on its hard-reset-only input
        return _replace(src,
                        "port map (i_clk => S_AXI_ACLK, i_reset => rx_reset,",
                        f"port map (i_clk => S_AXI_ACLK, i_reset => rx_reset, "
                        f"{hdlproof.V3_GOLD_HARD_RESET} => i_reset,")
    if name == "uart_phy_adapter.vhd":
        return _replace(src,
                        "        if rising_edge(i_clk) then\n"
                        "            rx_sync <= rx_sync(0) & (i_rxd xor rx_inv);",
                        "        if rising_edge(i_clk) then\n"
                        "            if i_reset = '1' then\n"
                        "                rx_sync <= \"11\";\n"
                        "            else\n"
                        "                rx_sync <= rx_sync(0) & (i_rxd xor rx_inv);\n"
                        "            end if;")
    if name == "txuart_v2.vhd":
        return _replace(src,
                        "        if rising_edge(i_clk) then\n"
                        "            if r_busy = '0' then\n"
                        "                r_setup <= i_setup;",
                        "        if rising_edge(i_clk) then\n"
                        "            if i_reset = '1' then\n"
                        "                r_setup <= INITIAL_SETUP;\n"
                        "            elsif r_busy = '0' then\n"
                        "                r_setup <= i_setup;")
    if name == "rxuart.vhd":
        src = _replace(src,
                       "        i_reset      : in  std_logic;\n",
                       "        i_reset      : in  std_logic;\n"
                       f"        {hdlproof.V3_GOLD_HARD_RESET} : in std_logic;\n")
        return _replace(src,
                        "    zero : process (i_clk)\n    begin\n        if rising_edge(i_clk) then\n"
                        "            if state = RXU_IDLE then",
                        "    zero : process (i_clk)\n    begin\n        if rising_edge(i_clk) then\n"
                        f"            if {hdlproof.V3_GOLD_HARD_RESET} = '1' then\n"
                        "                zero_baud_counter <= '0';\n"
                        "            elsif state = RXU_IDLE then")
    return None


def gold_files(top, work):
    """The gold file list for `top`: ref/ files, adjusted copies written to `work`."""
    out = []
    for f in equiv.MODULES[top]["vhdl"]:
        name = os.path.basename(f)
        path = os.path.join(REF, name)
        with open(path, encoding="utf-8") as fh:
            src = fh.read().replace("\r\n", "\n")
        adj = _adjust(name, src)
        if adj is not None:
            path = os.path.join(work, name)
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(adj)
        out.append(path)
    return out


def gate_files(top):
    return [
        os.path.join(COMMON if os.path.basename(f) == "skidbuffer.vhd" else VHDL, os.path.basename(f))
        for f in equiv.MODULES[top]["vhdl"]
    ]


def depth(top, p):
    d = DEPTH[top]
    if d == "fifo":
        return min((2 ** p["LGFLEN"][0]) + 4, 20)
    return d


def check(top, p, gate=None, timeout=900, synth=True):
    """V3 for one module and parameter set. `gate` overrides the refactored file list."""
    if top in SUB:
        kw = dict(clk="i_clk", reset="rst_n", gold_reset="i_reset", gate_soft_reset=SOFT_RESET[top])
        if top in UNDEF_EQUAL:
            kw["undef_equal"] = True
    else:
        kw = dict(clk="S_AXI_ACLK", reset="S_AXI_ARESETN", reset_active=0)
    q = qualify(top, p)
    if q:
        kw["qualify"] = q
    d = depth(top, p)
    if d is not None:
        kw.update(baseonly=True, maxsteps=d)
    with tempfile.TemporaryDirectory(prefix="uart_v3_") as work:
        r = hdlproof.check_v3(top, gold_files(top, work), gate or gate_files(top), p,
                              synth=synth, timeout=timeout, **kw)
    r["depth"] = d
    return r


def status(r):
    if not r["ok"]:
        return "FAILED"
    return "PROVEN" if r["depth"] is None else f"BOUNDED({r['depth']})"


def main(argv):
    """Arguments: module names (all their sets) or `module:index` (one set); none = everything."""
    jobs = []
    for a in argv or list(DEPTH):
        top, _, idx = a.partition(":")
        sets = equiv.MODULES[top]["params"]
        jobs += [(top, sets[int(idx)])] if idx else [(top, p) for p in sets]
    bad = 0
    for top, p in jobs:
        t = time.time()
        r = check(top, p)
        res = " | ".join(
            f"{tg}: LUT {r.get('gold_' + tg, {}).get('LUT')}->{r.get('gate_' + tg, {}).get('LUT')}"
            f" FF {r.get('gold_' + tg, {}).get('FF')}->{r.get('gate_' + tg, {}).get('FF')}"
            for tg in hdlproof.DEFAULT_TARGETS)
        print(f"{top} {hdlproof.format_label(p) or 'defaults'}: {status(r)} "
              f"({time.time() - t:.0f} s) | {res}", flush=True)
        bad += not r["ok"]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
