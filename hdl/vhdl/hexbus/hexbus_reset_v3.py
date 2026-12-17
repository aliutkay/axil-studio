#!/usr/bin/env python3
"""V3: prove the reset-refactored hexbus VHDL equal to the 1:1 translation (ref/).

    tabbypy3 hdl/vhdl/hexbus/hexbus_reset_v3.py
    tabbypy3 hdl/vhdl/hexbus/hexbus_reset_v3.py --quick
    tabbypy3 hdl/vhdl/hexbus/hexbus_reset_v3.py --mutations
    tabbypy3 hdl/vhdl/hexbus/hexbus_reset_v3.py --synth

Roadmap step 3.5 (part 2), docs/RESET_STANDARD.md.
Uses SymbiYosys (`sby`) and Yosys + GHDL plugin (`yosys -m ghdl`):
- Leaf modules are verified directly against `ref/<mod>.vhd`:
  * Gate flip-flops start uninitialized (`setattr -unset init w:*`).
  * Hard reset `rst_n` is held active (`0`) for at least 2 clocks at startup
    and may re-assert later for >= 2 clocks (RST-03).
  * Outputs are compared on every clock where `rst_n` is released now and on
    the previous clock (`rst_released && past_rstn`).
  * Datapath outputs left unreset under RST-11 (`o_pck_word`, `o_dw_bits`,
    `o_gx_char`, `o_nl_byte`, `o_int_word`, `o_cmd_word`, `M_AXI_WDATA` when
    `not OPT_LOWPOWER`, `o_data` in `rxuartlite`) are qualified by their
    valid/strobe outputs.
- `hexbus_axil_top` and `hexbus_axil_top_pk` are verified compositionally via
  `bb_*` cutpoint blackboxes: proves `rst_n === S_AXI_ARESETN` on all 11
  leaves (no combinational logic on async reset, RST-04), soft reset
  `i_reset === dec_reset` on the 8 protocol leaves (RST-14), and exact
  glue/generic/output equivalence.

Temporary gold adjustments (applied only to scratch copies in workdir, never ref/):
- `hbidle.vhd`: on hard `v3_hard_reset = '1'` only (not soft `i_reset`), reset
  `idl_word_r <= IDLE_WORD` (init-only in 1:1, RST-07).
- `hbexecaxi.vhd`: on hard `v3_hard_reset = '1'` only (not soft `i_reset`),
  reset `axi_awaddr_r <= 0` and `inc <= '0'` (init-only in 1:1, RST-07).
"""

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REF = os.path.join(HERE, "ref")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SCRIPTS = os.path.join(ROOT, "scripts")
for _p in (HERE, SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import equiv_hexbus  # noqa: E402
import hdlproof  # noqa: E402
from hdlproof import B, N  # noqa: E402

PROTOCOL_LEAVES = (
    "hbpack",
    "hbdeword",
    "hbgenhex",
    "hbidle",
    "hbnewline",
    "hbints",
    "hbauto",
    "hbexecaxi",
)

UART_LEAVES = ("rxuartlite", "txuartlite")
ALL_LEAVES = ("hbdechex",) + PROTOCOL_LEAVES + UART_LEAVES
ALL_MODULES = equiv_hexbus.ALL_MODULES

BLOWUP = equiv_hexbus.BLOWUP

# Unreset RST-11 datapath output qualifiers: {output_port: valid_output_port}
LEAF_QUALIFY = {
    "hbdechex": {},
    "hbpack": {"o_pck_word": "o_pck_stb"},
    "hbdeword": {"o_dw_bits": "o_dw_stb"},
    "hbgenhex": {"o_gx_char": "o_gx_stb"},
    "hbidle": {},
    "hbnewline": {"o_nl_byte": "o_nl_stb"},
    "hbints": {"o_int_word": "o_int_stb"},
    "hbauto": {"o_cmd_word": "o_cmd_stb"},
    "rxuartlite": {"o_data": "o_wr"},
    "txuartlite": {},
}

# Parameter sets: (set_name, module, params, prove_timeout, bmc_depths, quick_bmc_depth)
V3_SETS = [
    ("hbdechex_defaults", "hbdechex", {}, 180, (32,), None),
    ("hbpack_defaults", "hbpack", {}, 180, (32,), None),
    ("hbdeword_defaults", "hbdeword", {}, 180, (32,), None),
    ("hbgenhex_defaults", "hbgenhex", {}, 180, (32,), None),
    ("hbidle_defaults", "hbidle", {}, 180, (512, 256, 128, 64, 32), 32),
    ("hbnewline_defaults", "hbnewline", {}, 180, (32,), None),
    ("hbints_defaults", "hbints", {}, 180, (32,), None),
    ("hbauto_defaults", "hbauto", {}, 120, (48, 32, 24, 16), 16),
    ("hbauto_ms2_aw1", "hbauto", {"MAX_SCAN": N(2), "SCAN_AW": N(1)}, 120, (48, 32, 24, 16), 16),
    ("hbauto_ms4_aw2", "hbauto", {"MAX_SCAN": N(4), "SCAN_AW": N(2)}, 120, (48, 32, 24, 16), 16),
    ("hbexecaxi_defaults", "hbexecaxi", {}, 180, (32,), None),
    ("hbexecaxi_aw30_lp1", "hbexecaxi", {"ADDRESS_WIDTH": N(30), "OPT_LOWPOWER": B(True)}, 180, (32,), None),
    ("hbexecaxi_aw6_lp0", "hbexecaxi", {"ADDRESS_WIDTH": N(6), "OPT_LOWPOWER": B(False)}, 180, (32,), None),
    ("hbexecaxi_aw6_lp1", "hbexecaxi", {"ADDRESS_WIDTH": N(6), "OPT_LOWPOWER": B(True)}, 180, (32,), None),
    ("rxuartlite_defaults", "rxuartlite", {}, 180, (512, 256, 128, 64, 32), 32),
    ("rxuartlite_tb4_cpb4", "rxuartlite", {"TIMER_BITS": N(4), "CLOCKS_PER_BAUD": N(4)}, 180, (64, 32), None),
    ("rxuartlite_tb8_cpb16", "rxuartlite", {"TIMER_BITS": N(8), "CLOCKS_PER_BAUD": N(16)}, 180, (512, 256, 128, 64, 32), 32),
    ("rxuartlite_tb24_cpb434", "rxuartlite", {"TIMER_BITS": N(24), "CLOCKS_PER_BAUD": N(434)}, 180, (512, 256, 128, 64, 32), 32),
    ("txuartlite_defaults", "txuartlite", {}, 180, (512, 256, 128, 64, 32), 32),
    ("txuartlite_tb4_cpb4", "txuartlite", {"TIMING_BITS": N(4), "CLOCKS_PER_BAUD": N(4)}, 180, (64, 32), None),
    ("txuartlite_tb8_cpb16", "txuartlite", {"TIMING_BITS": N(8), "CLOCKS_PER_BAUD": N(16)}, 180, (512, 256, 128, 64, 32), 32),
    ("txuartlite_tb24_cpb434", "txuartlite", {"TIMING_BITS": N(24), "CLOCKS_PER_BAUD": N(434)}, 180, (512, 256, 128, 64, 32), 32),
    ("top_defaults", "hexbus_axil_top", {}, 120, (), None),
    ("top_25M_115200_aw16", "hexbus_axil_top", {"CLK_FREQ_HZ": N(25_000_000), "BAUD_RATE": N(115200), "C_AXI_ADDR_WIDTH": N(16)}, 120, (), None),
    ("top_50M_1M_aw8", "hexbus_axil_top", {"CLK_FREQ_HZ": N(50_000_000), "BAUD_RATE": N(1_000_000), "C_AXI_ADDR_WIDTH": N(8)}, 120, (), None),
    ("top_100M_9600_aw24", "hexbus_axil_top", {"CLK_FREQ_HZ": N(100_000_000), "BAUD_RATE": N(9600), "C_AXI_ADDR_WIDTH": N(24)}, 120, (), None),
    ("pk_defaults", "hexbus_axil_top_pk", {}, 120, (), None),
    ("pk_50M_1M_aw8", "hexbus_axil_top_pk", {"CLK_FREQ_HZ": N(50_000_000), "BAUD_RATE": N(1_000_000), "C_AXI_ADDR_WIDTH": N(8)}, 120, (), None),
    ("pk_100M_115200_aw16", "hexbus_axil_top_pk", {"CLK_FREQ_HZ": N(100_000_000), "BAUD_RATE": N(115200), "C_AXI_ADDR_WIDTH": N(16)}, 120, (), None),
]

QUICK_NAMES = (
    "hbdechex_defaults",
    "hbpack_defaults",
    "hbdeword_defaults",
    "hbgenhex_defaults",
    "hbidle_defaults",
    "hbnewline_defaults",
    "hbints_defaults",
    "hbauto_ms2_aw1",
    "hbexecaxi_defaults",
    "hbexecaxi_aw6_lp1",
    "rxuartlite_tb4_cpb4",
    "txuartlite_tb4_cpb4",
    "top_defaults",
    "top_25M_115200_aw16",
    "pk_defaults",
    "pk_50M_1M_aw8",
)
QUICK_SETS = [s for s in V3_SETS if s[0] in QUICK_NAMES]

MUTATIONS = [
    (
        "mut_hbpack_drop_cmd_loaded_async_rst",
        "hbpack",
        {},
        "hbpack.vhd",
        "        if rst_n = '0' then\n            cmd_loaded <= '0';\n",
        "        if rst_n = '0' then\n            null;\n",
        16,
    ),
    (
        "mut_hbexecaxi_drop_awvalid_async_rst",
        "hbexecaxi",
        {"ADDRESS_WIDTH": N(6), "OPT_LOWPOWER": B(False)},
        "hbexecaxi.vhd",
        "            axi_awvalid_r <= '0';\n            axi_wvalid_r  <= '0';",
        "            axi_wvalid_r  <= '0';",
        16,
    ),
    (
        "mut_txuartlite_wrong_tx_reset_val",
        "txuartlite",
        {"TIMING_BITS": N(4), "CLOCKS_PER_BAUD": N(4)},
        "txuartlite.vhd",
        "    tx_proc : process (i_clk, rst_n)\n    begin\n        if rst_n = '0' then\n            uart_tx_r <= '1';",
        "    tx_proc : process (i_clk, rst_n)\n    begin\n        if rst_n = '0' then\n            uart_tx_r <= '0';",
        16,
    ),
    (
        "mut_hbints_drop_soft_reset",
        "hbints",
        {},
        "hbints.vhd",
        "    pending_int_proc : process (i_clk, rst_n)\n    begin\n        if rst_n = '0' then\n            pending_interrupt <= '0';\n        elsif rising_edge(i_clk) then\n            if i_reset = '1' then\n                pending_interrupt <= '0';\n            elsif",
        "    pending_int_proc : process (i_clk, rst_n)\n    begin\n        if rst_n = '0' then\n            pending_interrupt <= '0';\n        elsif rising_edge(i_clk) then\n            if",
        16,
    ),
    (
        "mut_top_gate_rstn",
        "hexbus_axil_top",
        {},
        "hexbus_axil_top.vhd",
        "    u_exec : entity work.hbexecaxi\n"
        "        generic map (\n"
        "            ADDRESS_WIDTH => AW,\n"
        "            OPT_LOWPOWER  => false\n"
        "        )\n"
        "        port map (\n"
        "            i_clk         => i_clk,\n"
        "            rst_n         => S_AXI_ARESETN,",
        "    u_exec : entity work.hbexecaxi\n"
        "        generic map (\n"
        "            ADDRESS_WIDTH => AW,\n"
        "            OPT_LOWPOWER  => false\n"
        "        )\n"
        "        port map (\n"
        "            i_clk         => i_clk,\n"
        "            rst_n         => S_AXI_ARESETN and (not dec_reset),",
        16,
    ),
]


def have_sby_ghdl():
    return equiv_hexbus.have_sby_ghdl()


def _ref_path(mod):
    return os.path.join(REF, f"{mod}.vhd")


def _gate_path(mod):
    return os.path.join(HERE, f"{mod}.vhd")


def _replace_exact(src, old, new, desc):
    cnt = src.count(old)
    assert cnt == 1, f"{desc}: expected 1 match, got {cnt} for {old[:80]!r}"
    return src.replace(old, new, 1)


def _adjust_gold(mod, src):
    """Temporary documented V3 gold adjustments in workdir only (never modifying ref/)."""
    if mod == "hbidle":
        src = _replace_exact(
            src,
            "        i_reset    : in  std_logic;\n",
            "        i_reset       : in  std_logic;\n"
            f"        {hdlproof.V3_GOLD_HARD_RESET} : in  std_logic;\n",
            "gold hbidle port",
        )
        return _replace_exact(
            src,
            "    word_proc : process (i_clk)\n    begin\n        if rising_edge(i_clk) then\n"
            "            if i_cmd_stb = '1' and idl_busy_w = '0' then",
            "    word_proc : process (i_clk)\n    begin\n        if rising_edge(i_clk) then\n"
            f"            if {hdlproof.V3_GOLD_HARD_RESET} = '1' then\n"
            "                idl_word_r <= IDLE_WORD;\n"
            "            elsif i_cmd_stb = '1' and idl_busy_w = '0' then",
            "gold hbidle word_proc",
        )
    if mod == "hbexecaxi":
        src = _replace_exact(
            src,
            "        i_reset       : in  std_logic;\n",
            "        i_reset       : in  std_logic;\n"
            f"        {hdlproof.V3_GOLD_HARD_RESET} : in  std_logic;\n",
            "gold hbexecaxi port",
        )
        return _replace_exact(
            src,
            "    addr_proc : process (i_clk)\n    begin\n        if rising_edge(i_clk) then\n"
            "            if i_cmd_addr = '1' then",
            "    addr_proc : process (i_clk)\n    begin\n        if rising_edge(i_clk) then\n"
            f"            if {hdlproof.V3_GOLD_HARD_RESET} = '1' then\n"
            "                axi_awaddr_r <= (others => '0');\n"
            "                inc          <= '0';\n"
            "                newaddr      <= '1';\n"
            "            else\n"
            "            if i_cmd_addr = '1' then",
            "gold hbexecaxi addr_proc start",
        ).replace(
            "            if i_reset = '1' then\n                newaddr <= '1';\n            end if;\n        end if;\n    end process addr_proc;",
            "            if i_reset = '1' then\n                newaddr <= '1';\n            end if;\n            end if;\n        end if;\n    end process addr_proc;",
            1,
        )
    return src


def _leaf_qualify(mod, params):
    if mod == "hbexecaxi":
        lp = bool(params.get("OPT_LOWPOWER", (False,))[0])
        return {} if lp else {"M_AXI_WDATA": "M_AXI_WVALID"}
    return LEAF_QUALIFY[mod]


def _build_leaf_miter(mod, gold_ports, gate_ports, qualify):
    gp = {k.lower(): (k, len(v["bits"]), v["direction"]) for k, v in gold_ports.items()}
    hp = {k.lower(): (k, len(v["bits"]), v["direction"]) for k, v in gate_ports.items()}
    qual = {k.lower(): v.lower() for k, v in qualify.items()}

    decls, gconns, hconns, wires = [], [], [], []
    outs = []
    for key in sorted(hp):
        hname, width, direction = hp[key]
        wspec = f"[{width - 1}:0] " if width > 1 else ""
        if direction == "input":
            decls.append(f"  input wire {wspec}in_{key}")
            hconns.append(f"    .{hname}(in_{key})")
            if key == "rst_n":
                continue
            if key == "i_reset":
                gconns.append(f"    .{gp['i_reset'][0]}(in_i_reset | ~in_rst_n)")
            else:
                gconns.append(f"    .{gp[key][0]}(in_{key})")
        else:
            outs.append(key)
            wires.append(f"  wire {wspec}g_{key};")
            wires.append(f"  wire {wspec}h_{key};")
            gconns.append(f"    .{gp[key][0]}(g_{key})")
            hconns.append(f"    .{hname}(h_{key})")

    if mod in UART_LEAVES:
        gconns.append(f"    .{gp['i_reset'][0]}(~in_rst_n)")
    if hdlproof.V3_GOLD_HARD_RESET in gp:
        gconns.append(f"    .{gp[hdlproof.V3_GOLD_HARD_RESET][0]}(~in_rst_n)")

    asserts = []
    for key in outs:
        if key in qual:
            q = qual[key]
            asserts.append(f"      if (g_{q}) assert (g_{key} == h_{key});")
        else:
            asserts.append(f"      assert (g_{key} == h_{key});")

    extra_reset_assert = ""
    if mod == "hbdechex":
        extra_reset_assert = (
            "    if (!rst_released) begin\n"
            "      assert (h_o_dh_stb == 1'b0);\n"
            "      assert (h_o_reset == 1'b0);\n"
            "    end\n"
        )
    elif mod == "txuartlite":
        extra_reset_assert = (
            "    if (!rst_released) begin\n"
            "      assert (h_o_uart_tx == 1'b1);\n"
            "    end\n"
        )
    elif mod == "hbexecaxi":
        extra_reset_assert = (
            "    if (!rst_released) begin\n"
            "      assert (h_m_axi_awvalid == 1'b0);\n"
            "      assert (h_m_axi_wvalid == 1'b0);\n"
            "      assert (h_m_axi_arvalid == 1'b0);\n"
            "    end\n"
        )

    return (
        "`default_nettype none\n"
        "module v3_top(\n"
        + ",\n".join(decls)
        + "\n);\n"
        + "\n".join(wires)
        + "\n  gold u_gold (\n"
        + ",\n".join(gconns)
        + "\n  );\n"
        + "  gate u_gate (\n"
        + ",\n".join(hconns)
        + "\n  );\n"
        + "  wire rst_released = in_rst_n;\n"
        + "  reg [1:0] age = 2'b00;\n"
        + "  reg past_rstn = 1'b0;\n"
        + "  reg past2_rstn = 1'b0;\n"
        + "  always @(posedge in_i_clk) begin\n"
        + "    if (age != 2'b11) age <= age + 2'b01;\n"
        + "    past_rstn <= rst_released;\n"
        + "    past2_rstn <= past_rstn;\n"
        + "  end\n"
        + "  always @(*) begin\n"
        + "    if (age < 2) assume (!rst_released);\n"
        + "    assume (!(rst_released && !past_rstn && past2_rstn));\n"
        + "  end\n"
        + "  always @(*) begin\n"
        + extra_reset_assert
        + "    if (age >= 2 && rst_released && past_rstn) begin\n"
        + "\n".join(asserts)
        + "\n    end\n"
        + "  end\n"
        + "endmodule\n"
        + "`default_nettype wire\n"
    )


def _run_sby(sby_text, work, name="v3", timeout=300, tries=3):
    return equiv_hexbus._run_sby(sby_text, work, name=name, timeout=timeout, tries=tries)


def check_leaf_v3(
    mod,
    params=None,
    *,
    prove_timeout=120,
    bmc_timeout=300,
    bmc_depths=(256, 128, 64, 32),
    vhdl_override=None,
    force_bmc_depth=None,
):
    """Run V3 proof (k-induction/PDR, then bounded BMC fallback) for one leaf module."""
    params = params or {}
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix=f"hb_v3_{mod}_") as work:
        gold_src = open(_ref_path(mod), encoding="utf-8").read().replace("\r\n", "\n")
        gold_adj = _adjust_gold(mod, gold_src)
        gold_file = os.path.join(work, f"gold_{mod}.vhd")
        with open(gold_file, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(gold_adj)

        gate_src_path = vhdl_override or _gate_path(mod)
        gate_file = os.path.join(work, f"gate_{mod}.vhd")
        shutil.copy2(gate_src_path, gate_file)

        read_gold = hdlproof._read_vhdl_cmd(mod, [gold_file], params, work, "gold")
        read_gate = hdlproof._read_vhdl_cmd(mod, [gate_file], params, work, "gate")

        ok, log = hdlproof.run_yosys(
            f"{read_gold}\nprep -top {mod} -flatten\nmemory_map\nasync2sync\nopt_clean\n"
            f"rename -top gold\nwrite_json gold.json\nwrite_rtlil gold.il\n",
            work, tries=4,
        )
        if not ok:
            return dict(ok=False, status="ERROR", bounded_depth=None, engine="yosys-gold",
                        elapsed=time.monotonic() - t0, log=log)

        ok, log = hdlproof.run_yosys(
            f"{read_gate}\nprep -top {mod} -flatten\nmemory_map\nasync2sync\nopt_clean\n"
            f"setattr -unset init w:*\nrename -top gate\nwrite_json gate.json\nwrite_rtlil gate.il\n",
            work, tries=4,
        )
        if not ok:
            return dict(ok=False, status="ERROR", bounded_depth=None, engine="yosys-gate",
                        elapsed=time.monotonic() - t0, log=log)

        gold_ports = hdlproof._ports(os.path.join(work, "gold.json"), "gold")
        gate_ports = hdlproof._ports(os.path.join(work, "gate.json"), "gate")
        qualify = _leaf_qualify(mod, params)
        with open(os.path.join(work, "miter.v"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_build_leaf_miter(mod, gold_ports, gate_ports, qualify))

        def _make_sby(mode, engine, depth=None):
            opts = [f"mode {mode}"]
            if depth is not None:
                opts.append(f"depth {int(depth)}")
            opts.append("multiclock off")
            if mode == "prove":
                opts.append("expect pass")
            return "\n".join(
                ["[options]"] + opts + ["", "[engines]", engine, "", "[script]",
                 "read_rtlil gold.il", "read_rtlil gate.il",
                 "read_verilog -formal miter.v", "prep -top v3_top -flatten", "chformal -lower",
                 "", "[files]", "gold.il", "gate.il", "miter.v", ""]
            )

        status = "ERROR"
        bounded_depth = None
        engine_used = ""
        last_log = ""

        if force_bmc_depth is None:
            for eng_label, eng_cmd, depth, tmo in (
                ("abc pdr", "abc pdr", None, prove_timeout),
                ("smtbmc bitwuzla (prove)", "smtbmc bitwuzla", 12, min(prove_timeout, 60)),
            ):
                st, _, log = _run_sby(_make_sby("prove", eng_cmd, depth), work, name="prove_task", timeout=tmo)
                last_log = log
                engine_used = eng_label
                if st == "PASS":
                    status = "PROVEN"
                    break
                if st == "FAIL":
                    status = "FAILED"
                    break

        if status not in ("PROVEN", "FAILED"):
            depths = (force_bmc_depth,) if force_bmc_depth is not None else bmc_depths
            bmc_eng = "smtbmc bitwuzla" if mod == "hbauto" else "btor btormc"
            for d in depths:
                st, _, log = _run_sby(_make_sby("bmc", bmc_eng, d), work, name=f"bmc_{d}", timeout=bmc_timeout)
                last_log = log
                engine_used = f"{bmc_eng} (bmc {d})"
                if st == "PASS":
                    status = "BOUNDED"
                    bounded_depth = d
                    break
                if st == "FAIL":
                    status = "FAILED"
                    break

        return dict(
            ok=status in ("PROVEN", "BOUNDED"),
            status=status,
            bounded_depth=bounded_depth,
            engine=engine_used,
            elapsed=time.monotonic() - t0,
            log=last_log,
        )


def _top_stubs_vhdl_refactored():
    """Blackbox stubs for the refactored leaf interfaces used by hexbus_axil_top."""
    src = equiv_hexbus._top_stubs_vhdl()
    # rxuartlite and txuartlite: replace i_reset with rst_n
    for mod in ("rxuartlite", "txuartlite"):
        src = src.replace(
            f"entity {mod} is", f"entity {mod} is"
        )
    # Replace i_reset on rxuartlite/txuartlite (entity, component, port map)
    src = re.sub(
        r"(entity (?:rxuartlite|txuartlite) is.*?port\s*\(.*?)i_reset(\s*:\s*in\s+std_logic;)",
        r"\1rst_n\2",
        src,
        flags=re.DOTALL,
    )
    src = re.sub(
        r"(component bb_(?:rxuartlite|txuartlite) is.*?port\s*\(.*?)i_reset(\s*:\s*in\s+std_logic;)",
        r"\1rst_n\2",
        src,
        flags=re.DOTALL,
    )
    src = re.sub(
        r"(entity (?:rxuartlite|txuartlite) is.*?u_bb : bb_(?:rxuartlite|txuartlite).*?)i_reset\s*=>\s*i_reset,",
        r"\1rst_n             => rst_n,",
        src,
        flags=re.DOTALL,
    )
    # hbdechex: add rst_n
    src = src.replace(
        "entity hbdechex is\n    port (\n        i_clk     : in  std_logic;",
        "entity hbdechex is\n    port (\n        i_clk     : in  std_logic;\n        rst_n     : in  std_logic;",
    )
    src = src.replace(
        "component bb_hbdechex is\n        port (\n            i_clk     : in  std_logic;",
        "component bb_hbdechex is\n        port (\n            i_clk     : in  std_logic;\n            rst_n     : in  std_logic;",
    )
    src = src.replace(
        "    u_bb : bb_hbdechex\n        port map (\n            i_clk     => i_clk,",
        "    u_bb : bb_hbdechex\n        port map (\n            i_clk     => i_clk,\n            rst_n     => rst_n,",
    )
    # 8 protocol leaves: add rst_n alongside i_reset
    for mod in PROTOCOL_LEAVES:
        src = re.sub(
            rf"(entity {mod} is.*?port\s*\(\s*i_clk\s*:\s*in\s+std_logic;\s*\n)",
            rf"\1        rst_n       : in  std_logic;\n",
            src,
            flags=re.DOTALL,
        )
        src = re.sub(
            rf"(component bb_{mod} is.*?port\s*\(.*?i_clk\s*:\s*in\s+std_logic;\s*\n)",
            rf"\1            rst_n       : in  std_logic;\n",
            src,
            flags=re.DOTALL,
        )
        src = re.sub(
            rf"(u_bb : bb_{mod}\s+port map\s*\(.*?i_clk\s*=>\s*i_clk,\s*\n)",
            rf"\1            rst_n       => rst_n,\n",
            src,
            flags=re.DOTALL,
        )
    return src


def _build_top_v3_miter(gold_ports, gate_ports):
    g_low = {k.lower(): (k, info) for k, info in gold_ports.items()}
    h_low = {k.lower(): (k, info) for k, info in gate_ports.items()}

    # Shared inputs (top inputs + bb outputs), except no rst_n inputs exist
    inputs = []
    for k_low, (g_name, info) in sorted(g_low.items()):
        if info["direction"] != "input":
            continue
        assert k_low in h_low and h_low[k_low][1]["direction"] == "input", k_low
        w = len(info["bits"])
        inputs.append((k_low, g_name, h_low[k_low][0], w))

    # Outputs on gold and gate
    g_outs = {k: (n, len(i["bits"])) for k, (n, i) in g_low.items() if i["direction"] == "output"}
    h_outs = {k: (n, len(i["bits"])) for k, (n, i) in h_low.items() if i["direction"] == "output"}

    rst_n_outs = [f"bb_{m}__rst_n" for m in ALL_LEAVES]
    for k in rst_n_outs:
        assert k in h_outs and k not in g_outs, k

    lines = ["`default_nettype none", "", "module miter_top ("]
    lines.append(",\n".join(f"    input  wire {f'[{w - 1}:0] ' if w > 1 else ''}{k}" for k, _, _, w in inputs))
    lines += [");", ""]
    for k, (_, w) in sorted(g_outs.items()):
        ws = f"[{w - 1}:0] " if w > 1 else ""
        lines.append(f"    wire {ws}g_{k};")
    for k, (_, w) in sorted(h_outs.items()):
        ws = f"[{w - 1}:0] " if w > 1 else ""
        lines.append(f"    wire {ws}h_{k};")
    lines.append("")

    lines.append("    gold u_gold (")
    lines.append(",\n".join(
        [f"        .{gn} ({k})" for k, gn, _, _ in inputs]
        + [f"        .{gn} (g_{k})" for k, (gn, _) in sorted(g_outs.items())]
    ))
    lines.append("    );")
    lines.append("")
    lines.append("    gate u_gate (")
    lines.append(",\n".join(
        [f"        .{hn} ({k})" for k, _, hn, _ in inputs]
        + [f"        .{hn} (h_{k})" for k, (hn, _) in sorted(h_outs.items())]
    ))
    lines.append("    );")
    lines.append("")

    lines.append("    always @(*) begin")
    for m in ALL_LEAVES:
        lines.append(f"        assert (h_bb_{m}__rst_n === s_axi_aresetn);")
    for m in UART_LEAVES:
        lines.append(f"        assert (g_bb_{m}__i_reset === ~s_axi_aresetn);")
    for m in PROTOCOL_LEAVES:
        lines.append(f"        assert (h_bb_{m}__i_reset === bb_hbdechex__o_reset);")
        lines.append(f"        assert (g_bb_{m}__i_reset === (h_bb_{m}__i_reset | ~s_axi_aresetn));")

    skip_cmp = {f"bb_{m}__i_reset" for m in UART_LEAVES + PROTOCOL_LEAVES}
    for k in sorted(g_outs):
        if k in skip_cmp:
            continue
        assert k in h_outs, k
        lines.append(f"        assert (g_{k} === h_{k});")
    lines += ["    end", "", "endmodule", "`default_nettype wire", ""]
    return "\n".join(lines)


def check_top_compositional_v3(params=None, *, vhdl_override=None, timeout=120):
    params = params or {}
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="hb_top_v3_") as work:
        gold_top = os.path.join(work, "gold_top.vhd")
        gate_top = os.path.join(work, "gate_top.vhd")
        shutil.copy2(_ref_path("hexbus_axil_top"), gold_top)
        shutil.copy2(vhdl_override or _gate_path("hexbus_axil_top"), gate_top)

        with open(os.path.join(work, "stubs_gold.vhd"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(equiv_hexbus._top_stubs_vhdl())
        with open(os.path.join(work, "stubs_gate.vhd"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_top_stubs_vhdl_refactored())

        gen = hdlproof._generics(params)
        gen_part = f"{gen} " if gen else ""

        ok, log = hdlproof.run_yosys(
            f"ghdl --std=93c {gen_part}stubs_gold.vhd gold_top.vhd -e hexbus_axil_top\n"
            f"prep -top hexbus_axil_top -flatten\nopt_clean\nwrite_json gold_raw.json\n",
            work, ghdl=True,
        )
        if not ok:
            return dict(ok=False, status="FAILED", bounded_depth=None,
                        engine="compositional", elapsed=time.monotonic() - t0, log=log)

        ok, log = hdlproof.run_yosys(
            f"ghdl --std=93c {gen_part}stubs_gate.vhd gate_top.vhd -e hexbus_axil_top\n"
            f"prep -top hexbus_axil_top -flatten\nopt_clean\nwrite_json gate_raw.json\n",
            work, ghdl=True,
        )
        if not ok:
            return dict(ok=False, status="FAILED", bounded_depth=None,
                        engine="compositional", elapsed=time.monotonic() - t0, log=log)

        g_ports = equiv_hexbus._promote_blackboxes(
            os.path.join(work, "gold_raw.json"), os.path.join(work, "gold_cut.json"),
            "hexbus_axil_top", "gold",
        )
        h_ports = equiv_hexbus._promote_blackboxes(
            os.path.join(work, "gate_raw.json"), os.path.join(work, "gate_cut.json"),
            "hexbus_axil_top", "gate",
        )
        with open(os.path.join(work, "miter.v"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_build_top_v3_miter(g_ports, h_ports))

        sby_txt = "\n".join([
            "[options]", "mode prove", "depth 1", "expect pass", "",
            "[engines]", "smtbmc yices", "",
            "[script]", "read_json gold_cut.json", "read_json gate_cut.json",
            "read_verilog -formal miter.v", "prep -top miter_top -flatten", "chformal -lower", "",
            "[files]", "gold_cut.json", "gate_cut.json", "miter.v", "",
        ])
        st, _, slog = _run_sby(sby_txt, work, name="top_v3", timeout=timeout)
        status = "PROVEN" if st == "PASS" else "FAILED"
        return dict(
            ok=status == "PROVEN", status=status, bounded_depth=None,
            engine="compositional (smtbmc yices)", elapsed=time.monotonic() - t0, log=slog,
        )


def check_pk_compositional_v3(params=None, *, pk_vhdl_override=None, timeout=120):
    params = params or {}
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="hb_pk_v3_") as work:
        gold_pk = os.path.join(work, "gold_pk.vhd")
        gate_pk = os.path.join(work, "gate_pk.vhd")
        shutil.copy2(_ref_path("hexbus_axil_top_pk"), gold_pk)
        shutil.copy2(pk_vhdl_override or _gate_path("hexbus_axil_top_pk"), gate_pk)

        with open(os.path.join(work, "stub_top.vhd"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(equiv_hexbus._pk_stub_vhdl())

        gen = hdlproof._generics(params)
        gen_part = f"{gen} " if gen else ""

        for side, src in (("gold", "gold_pk.vhd"), ("gate", "gate_pk.vhd")):
            ok, log = hdlproof.run_yosys(
                f"ghdl --std=93c {gen_part}stub_top.vhd {src} -e hexbus_axil_top_pk\n"
                f"prep -top hexbus_axil_top_pk -flatten\nopt_clean\nwrite_json {side}_raw.json\n",
                work, ghdl=True,
            )
            if not ok:
                return dict(ok=False, status="FAILED", bounded_depth=None,
                            engine="compositional", elapsed=time.monotonic() - t0, log=log)

        g_ports = equiv_hexbus._promote_blackboxes(
            os.path.join(work, "gold_raw.json"), os.path.join(work, "gold_cut.json"),
            "hexbus_axil_top_pk", "gold",
        )
        h_ports = equiv_hexbus._promote_blackboxes(
            os.path.join(work, "gate_raw.json"), os.path.join(work, "gate_cut.json"),
            "hexbus_axil_top_pk", "gate",
        )
        with open(os.path.join(work, "miter.v"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(equiv_hexbus._build_cut_miter(g_ports, h_ports))

        sby_txt = "\n".join([
            "[options]", "mode prove", "depth 1", "expect pass", "",
            "[engines]", "smtbmc yices", "",
            "[script]", "read_json gold_cut.json", "read_json gate_cut.json",
            "read_verilog -formal miter.v", "prep -top miter_top -flatten", "chformal -lower", "",
            "[files]", "gold_cut.json", "gate_cut.json", "miter.v", "",
        ])
        st, _, slog = _run_sby(sby_txt, work, name="pk_v3", timeout=timeout)
        status = "PROVEN" if st == "PASS" else "FAILED"
        return dict(
            ok=status == "PROVEN", status=status, bounded_depth=None,
            engine="compositional (smtbmc yices)", elapsed=time.monotonic() - t0, log=slog,
        )


def check_v3_case(mod, params=None, *, prove_timeout=120, bmc_timeout=300,
                  bmc_depths=(256, 128, 64, 32), vhdl_override=None, force_bmc_depth=None):
    if mod in ALL_LEAVES:
        return check_leaf_v3(
            mod, params, prove_timeout=prove_timeout, bmc_timeout=bmc_timeout,
            bmc_depths=bmc_depths, vhdl_override=vhdl_override, force_bmc_depth=force_bmc_depth,
        )
    if mod == "hexbus_axil_top":
        return check_top_compositional_v3(params, vhdl_override=vhdl_override, timeout=prove_timeout)
    if mod == "hexbus_axil_top_pk":
        return check_pk_compositional_v3(params, pk_vhdl_override=vhdl_override, timeout=prove_timeout)
    raise ValueError(f"Unknown module {mod!r}")


def check_synth_v3(mod, params=None, targets=hdlproof.DEFAULT_TARGETS):
    """Synthesize ref/ vs refactored VHDL for `mod` on PolarFire and Cyclone V."""
    params = params or {}
    if mod in ALL_LEAVES:
        gold_files = [_ref_path(mod)]
        gate_files = [_gate_path(mod)]
    elif mod == "hexbus_axil_top":
        gold_files = [_ref_path(m) for m in equiv_hexbus.LEAF_ORDER] + [_ref_path("hexbus_axil_top")]
        gate_files = [_gate_path(m) for m in equiv_hexbus.LEAF_ORDER] + [_gate_path("hexbus_axil_top")]
    elif mod == "hexbus_axil_top_pk":
        gold_files = [_ref_path(m) for m in equiv_hexbus.LEAF_ORDER] + [
            _ref_path("hexbus_axil_top"), _ref_path("hexbus_axil_top_pk")
        ]
        gate_files = [_gate_path(m) for m in equiv_hexbus.LEAF_ORDER] + [
            _gate_path("hexbus_axil_top"), _gate_path("hexbus_axil_top_pk")
        ]
    else:
        raise ValueError(f"Unknown module {mod!r}")

    with tempfile.TemporaryDirectory(prefix=f"hb_v3_synth_{mod}_") as work:
        read_gold = hdlproof._read_vhdl_cmd(mod, gold_files, params, work, "gold")
        read_gate = hdlproof._read_vhdl_cmd(mod, gate_files, params, work, "gate")
        res = {"module": mod}
        hdlproof._synth_both(res, mod, read_gold, read_gate, work, tries=4, targets=targets)
        for side in ("gold", "gate"):
            pf = res.get(f"{side}_polarfire", {})
            if pf:
                pf["eff_LUT"] = equiv_hexbus.polarfire_eff_lut(pf)
            cv = res.get(f"{side}_cyclonev", {})
            if cv:
                cv["eff_LUT"] = cv.get("LUT", 0)
        return res


def check_v3_resources(synth_res):
    """Return blow-up errors (<=1.5x+4) plus any FF/CARRY/RAM mismatches."""
    errs = equiv_hexbus.check_blowup(synth_res)
    for t in hdlproof.DEFAULT_TARGETS:
        v = synth_res.get(f"gold_{t}", {})
        h = synth_res.get(f"gate_{t}", {})
        for k in hdlproof.STRUCT_KEYS:
            if v.get(k, 0) != h.get(k, 0):
                errs.append(f"{t} {k}: {v.get(k, 0)} -> {h.get(k, 0)} (mismatch)")
    return errs


def run_mutations(timeout=180):
    bad = 0
    with tempfile.TemporaryDirectory(prefix="hb_v3_mut_") as work:
        for mid, mod, params, fname, old, new, depth in MUTATIONS:
            orig = open(os.path.join(HERE, fname), encoding="utf-8").read().replace("\r\n", "\n")
            mutated = _replace_exact(orig, old, new, mid)
            mut_path = os.path.join(work, f"{mid}_{fname}")
            with open(mut_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(mutated)
            r = check_v3_case(
                mod, params, prove_timeout=timeout, bmc_timeout=timeout,
                vhdl_override=mut_path,
                force_bmc_depth=depth if mod in ALL_LEAVES else None,
            )
            caught = (not r["ok"]) and (r["status"] == "FAILED")
            print(f"MUTATION {mid}: {'CAUGHT' if caught else 'MISSED'} ({r['status']}, {r['elapsed']:.1f}s)", flush=True)
            if not caught:
                bad += 1
                print(r["log"][-2000:], flush=True)
    return bad


def run_synth_report(mods=None):
    mods = mods or ALL_MODULES
    bad = 0
    for mod in mods:
        r = check_synth_v3(mod)
        errs = check_v3_resources(r)
        if errs:
            bad += 1
        pf_v, pf_h = r.get("gold_polarfire", {}), r.get("gate_polarfire", {})
        cv_v, cv_h = r.get("gold_cyclonev", {}), r.get("gate_cyclonev", {})
        print(
            f"{mod:20} | "
            f"PF LUT {pf_v.get('LUT', 0)}+{pf_v.get('MX4', 0)}xMX4(eff {pf_v.get('eff_LUT', 0)})->"
            f"{pf_h.get('LUT', 0)}+{pf_h.get('MX4', 0)}xMX4(eff {pf_h.get('eff_LUT', 0)}) "
            f"CARRY {pf_v.get('CARRY', 0)}->{pf_h.get('CARRY', 0)} "
            f"FF {pf_v.get('FF', 0)}->{pf_h.get('FF', 0)} "
            f"RAM {pf_v.get('RAM', 0)}->{pf_h.get('RAM', 0)} | "
            f"CV LUT {cv_v.get('LUT', 0)}->{cv_h.get('LUT', 0)} "
            f"CARRY {cv_v.get('CARRY', 0)}->{cv_h.get('CARRY', 0)} "
            f"FF {cv_v.get('FF', 0)}->{cv_h.get('FF', 0)} "
            f"RAM {cv_v.get('RAM', 0)}->{cv_h.get('RAM', 0)}"
            + (f" | DIFF/BLOWUP: {'; '.join(errs)}" if errs else ""),
            flush=True,
        )
    return 1 if bad else 0


def _run_set_item(item):
    name, mod, params, p_tmo, bmc_depths, b_tmo, force_d = item
    r = check_v3_case(
        mod, params, prove_timeout=p_tmo, bmc_timeout=b_tmo,
        bmc_depths=bmc_depths, force_bmc_depth=force_d,
    )
    return name, mod, params, r


def main(argv=None):
    ap = argparse.ArgumentParser(description="V3 reset-refactor equivalence check for hexbus.")
    ap.add_argument("targets", nargs="*", help="Set names or module names (default: all)")
    ap.add_argument("--quick", action="store_true", help="Run QUICK_SETS only")
    ap.add_argument("--mutations", action="store_true", help="Run V3 mutation tests")
    ap.add_argument("--synth", action="store_true", help="Run PolarFire and Cyclone V resource report")
    ap.add_argument("--jobs", type=int, default=1, help="Parallel SBY workers (clamped to <= 2)")
    ap.add_argument("--prove-timeout", type=int, default=None)
    ap.add_argument("--bmc-timeout", type=int, default=480)
    args = ap.parse_args(argv)

    if args.synth:
        mods = [m for m in ALL_MODULES if not args.targets or m in args.targets]
        return run_synth_report(mods)

    if args.mutations and not args.targets and not args.quick:
        return 1 if run_mutations() else 0

    selected = QUICK_SETS if args.quick else V3_SETS
    if args.targets:
        tset = set(args.targets)
        selected = [s for s in V3_SETS if s[0] in tset or s[1] in tset]
        if not selected:
            print(f"No matching sets for: {sorted(tset)}", file=sys.stderr)
            return 2

    items = [
        (
            name,
            mod,
            params,
            args.prove_timeout or (5 if args.quick and quick_d is not None else p_tmo),
            (quick_d,) if (args.quick and quick_d is not None) else bmc_depths,
            args.bmc_timeout,
            quick_d if (args.quick and quick_d is not None) else None,
        )
        for name, mod, params, p_tmo, bmc_depths, quick_d in selected
    ]
    workers = max(1, min(int(args.jobs or 1), 2))
    proven_cnt = 0
    bounded_cnt = 0
    failed = []

    def emit(idx, name, mod, params, r):
        nonlocal proven_cnt, bounded_cnt
        tag = r["status"] if r["status"] != "BOUNDED" else f"BOUNDED({r['bounded_depth']})"
        if r["status"] == "PROVEN":
            proven_cnt += 1
        elif r["status"] == "BOUNDED":
            bounded_cnt += 1
        else:
            failed.append((name, r))
        lbl = hdlproof.format_label(params) or "defaults"
        print(f"[{idx}/{len(items)}] {tag:12} ({r['elapsed']:5.1f}s) [{r['engine']}] | {name} ({mod}: {lbl})", flush=True)

    if workers > 1 and len(items) > 1:
        light = [it for it in items if it[1] != "hbauto"]
        heavy = [it for it in items if it[1] == "hbauto"]
        idx = 0
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_run_set_item, it) for it in light]
            for fut in as_completed(futs):
                idx += 1
                name, mod, params, r = fut.result()
                emit(idx, name, mod, params, r)
        for it in heavy:
            idx += 1
            name, mod, params, r = _run_set_item(it)
            emit(idx, name, mod, params, r)
    else:
        for idx, it in enumerate(items, 1):
            name, mod, params, r = _run_set_item(it)
            emit(idx, name, mod, params, r)

    print(f"summary: {proven_cnt} proven, {bounded_cnt} bounded, {len(failed)} failed (out of {len(items)})", flush=True)
    for name, r in failed:
        print(f"--- FAILED: {name} ---\n{r['log'][-2000:]}", flush=True)

    bad = len(failed)
    if args.mutations:
        bad += run_mutations()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
