#!/usr/bin/env python3
"""V3: prove the reset-refactored cmd_seq VHDL equal to the 1:1 translation (../ref/).

    python3 hdl/vhdl/cmd_seq/verif/cmdseq_reset_v3.py
    python3 hdl/vhdl/cmd_seq/verif/cmdseq_reset_v3.py core_min_tmo1 --mode prove
    python3 hdl/vhdl/cmd_seq/verif/cmdseq_reset_v3.py --mutations

Roadmap step 3.4 (part 2), docs/RESET_STANDARD.md.
Uses SymbiYosys (`sby` with `smtbmc yices`) and Yosys + GHDL plugin (`yosys -m ghdl`):
- Both designs receive identical inputs; hard reset (`rst_n` / `S_AXI_ARESETN`) is held
  low for at least 2 clocks at startup and may re-assert later for >= 2 clocks (RST-03).
- Gate flip-flops and RAM output registers start uninitialized (`setattr -unset init w:*`).
- Outputs are compared on every clock where reset is released now and on the previous clock.
- Datapath outputs that are unreset in gate (`d_addr`, `d_wdata`, `bus_addr`, `wr_data`,
  `S_AXI_RDATA`, `S_AXI_BRESP`, `S_AXI_RRESP`, `M_AXI_AWADDR/PROT`, `M_AXI_WDATA/WSTRB`,
  `M_AXI_ARADDR/PROT`) are qualified by their valid / request signals.

Gold adjustments (applied only to temporary copies in the scratch workdir, never ref/):
- `cmd_seq_core.vhd`: on hard `rst = '1'` only (not soft `reset = '1'`), reset `r_err_pc`
  and `r_err_addr` to zero (init-only registers in 1:1 get that value as async reset).
- `cmd_seq.vhd`: gate `dmem_proc` writes (`b_we` and `core_d_we`) with `rst = '0'`,
  matching `imem_we` and `stk_we` so a mid-run reset does not complete a stray write
  on the first reset clock (async reset clears `b_we` and `core_d_we` immediately).

Gate memory alignment (temporary copy in workdir only, never hdl/vhdl/cmd_seq/cmd_seq.vhd):
- `imem` and `dmem` arrays in `cmd_seq.vhd` are temporarily initialized to zero to match
  `ref/` RAM contents at t=0; all flip-flops and RAM output registers stay uninitialized.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BLOCK = os.path.dirname(HERE)
REF = os.path.join(BLOCK, "ref")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(BLOCK)))
SCRIPTS = os.path.join(ROOT, "scripts")
if HERE not in sys.path:
    sys.path.insert(0, HERE)
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import equiv_cmdseq  # noqa: E402
import hdlproof  # noqa: E402
from hdlproof import B, N, U  # noqa: E402

# Proof configuration per parameter set:
#   (name, top, params, mode, depth, engine, quick_depth)
# mode="prove" runs k-induction; mode="bmc" runs bounded model checking to `depth` cycles.
V3_SETS = [
    ("core_defaults", "cmd_seq_core", {}, "bmc", 12, "smtbmc bitwuzla", 8),
    ("core_small_tmo0", "cmd_seq_core", {
        "SELF_ID": U(0xA5, 8), "IMEM_AW": N(3), "DMEM_AW": N(2), "BUS_TIMEOUT": N(0),
    }, "bmc", 12, "smtbmc bitwuzla", 8),
    ("core_min_tmo1", "cmd_seq_core", {
        "SELF_ID": U(0xFF, 8), "IMEM_AW": N(1), "DMEM_AW": N(1), "BUS_TIMEOUT": N(1),
    }, "bmc", 12, "smtbmc bitwuzla", 8),
    ("core_large_tmo65535", "cmd_seq_core", {
        "SELF_ID": U(0x10, 8), "IMEM_AW": N(16), "DMEM_AW": N(13), "BUS_TIMEOUT": N(65535),
    }, "bmc", 12, "smtbmc bitwuzla", 8),
    ("seq_defaults", "cmd_seq", {}, "bmc", 14, "btor btormc", 10),
    ("seq_small", "cmd_seq", {
        "IMEM_AW": N(3), "DMEM_AW": N(2), "PT_TIMEOUT": N(4), "BUS_TIMEOUT": N(4),
    }, "bmc", 16, "btor btormc", 10),
    ("seq_min_tmo", "cmd_seq", {
        "SELF_ID": U(0x5A, 8), "ADDR_CHECK": B(1), "SELF_HI": U(0x80, 8),
        "FWD_BASE": U(0x805A_0000, 32), "FWD_MASK": U(0xFFFF_0000, 32),
        "IMEM_AW": N(1), "DMEM_AW": N(1), "PT_TIMEOUT": N(1), "BUS_TIMEOUT": N(0),
    }, "bmc", 16, "btor btormc", 10),
    ("seq_large_tmo65535", "cmd_seq", {
        "SELF_ID": U(0x33, 8), "ADDR_CHECK": B(1), "SELF_HI": U(0x80, 8),
        "FWD_BASE": U(0x8000_0000, 32), "FWD_MASK": U(0xFF00_0000, 32),
        "IMEM_AW": N(10), "DMEM_AW": N(9), "PT_TIMEOUT": N(65535), "BUS_TIMEOUT": N(1),
    }, "bmc", 14, "btor btormc", 10),
    ("axi4_defaults", "cmd_seq_axi4", {}, "bmc", 14, "btor btormc", 10),
    ("axi4_small_ids", "cmd_seq_axi4", {
        "SELF_ID": U(0x04, 8), "ADDR_CHECK": B(1), "SELF_HI": U(0x12, 8),
        "FWD_BASE": U(0x1204_0000, 32), "FWD_MASK": U(0xFFFC_0000, 32),
        "IMEM_AW": N(3), "DMEM_AW": N(2), "PT_TIMEOUT": N(8), "BUS_TIMEOUT": N(8),
        "S_ID_WIDTH": N(4), "M_ID_WIDTH": N(8),
    }, "bmc", 16, "btor btormc", 10),
]

QUICK_NAMES = (
    "core_small_tmo0",
    "core_min_tmo1",
    "seq_small",
    "seq_min_tmo",
    "axi4_small_ids",
)
QUICK_SETS = [s for s in V3_SETS if s[0] in QUICK_NAMES]

QUALIFY = {
    "cmd_seq_core": {
        "d_addr": ("d_we",),
        "d_wdata": ("d_we",),
        "bus_addr": ("wr_req", "rd_req"),
        "wr_data": ("wr_req",),
    },
    "cmd_seq": {
        "s_axi_bresp": ("s_axi_bvalid",),
        "s_axi_rdata": ("s_axi_rvalid",),
        "s_axi_rresp": ("s_axi_rvalid",),
        "m_axi_awaddr": ("m_axi_awvalid",),
        "m_axi_awprot": ("m_axi_awvalid",),
        "m_axi_wdata": ("m_axi_wvalid",),
        "m_axi_wstrb": ("m_axi_wvalid",),
        "m_axi_araddr": ("m_axi_arvalid",),
        "m_axi_arprot": ("m_axi_arvalid",),
    },
    "cmd_seq_axi4": {
        "s_axi_bresp": ("s_axi_bvalid",),
        "s_axi_rdata": ("s_axi_rvalid",),
        "s_axi_rresp": ("s_axi_rvalid",),
        "m_axi_awaddr": ("m_axi_awvalid",),
        "m_axi_awprot": ("m_axi_awvalid",),
        "m_axi_wdata": ("m_axi_wvalid",),
        "m_axi_wstrb": ("m_axi_wvalid",),
        "m_axi_araddr": ("m_axi_arvalid",),
        "m_axi_arprot": ("m_axi_arvalid",),
    },
}

MUTATIONS = [
    (
        "mut_wrong_reset_val",
        "cmd_seq",
        {
            "SELF_ID": U(0x5A, 8), "ADDR_CHECK": B(1), "SELF_HI": U(0x80, 8),
            "FWD_BASE": U(0x805A_0000, 32), "FWD_MASK": U(0xFFFF_0000, 32),
            "IMEM_AW": N(1), "DMEM_AW": N(1), "PT_TIMEOUT": N(1), "BUS_TIMEOUT": N(0),
        },
        "cmd_seq.vhd",
        "            err_halt   <= '1';",
        "            err_halt   <= '0';",
        12,
    ),
    (
        "mut_missing_port_reset",
        "cmd_seq",
        {
            "SELF_ID": U(0x5A, 8), "ADDR_CHECK": B(1), "SELF_HI": U(0x80, 8),
            "FWD_BASE": U(0x805A_0000, 32), "FWD_MASK": U(0xFFFF_0000, 32),
            "IMEM_AW": N(1), "DMEM_AW": N(1), "PT_TIMEOUT": N(1), "BUS_TIMEOUT": N(0),
        },
        "cmd_seq.vhd",
        "            s_bvalid   <= '0';\n",
        "",
        10,
    ),
    (
        "mut_soft_reset_behavior",
        "cmd_seq_core",
        {"SELF_ID": U(0xFF, 8), "IMEM_AW": N(1), "DMEM_AW": N(1), "BUS_TIMEOUT": N(1)},
        "cmd_seq_core.vhd",
        "            if reset = '1' then\n"
        "                -- Soft reset is synchronous (RST-14)\n"
        "                state      <= S_IDLE;\n"
        "                pc         <= unsigned(entry);",
        "            if reset = '1' then\n"
        "                -- Soft reset is synchronous (RST-14)\n"
        "                state      <= S_IDLE;\n"
        "                pc         <= (others => '0');",
        10,
    ),
    (
        "mut_axi4_missing_bid_reset",
        "cmd_seq_axi4",
        {
            "SELF_ID": U(0x04, 8), "ADDR_CHECK": B(1), "SELF_HI": U(0x12, 8),
            "FWD_BASE": U(0x1204_0000, 32), "FWD_MASK": U(0xFFFC_0000, 32),
            "IMEM_AW": N(3), "DMEM_AW": N(2), "PT_TIMEOUT": N(8), "BUS_TIMEOUT": N(8),
            "S_ID_WIDTH": N(4), "M_ID_WIDTH": N(8),
        },
        "cmd_seq_axi4.vhd",
        "            bid_q <= (others => '0');\n",
        "",
        10,
    ),
]


def _replace_exact(src, old, new, desc):
    cnt = src.count(old)
    assert cnt == 1, f"{desc}: expected 1 match, got {cnt} for {old[:80]!r}"
    return src.replace(old, new, 1)


def _adjust_gold(name, src):
    """Apply documented temporary V3 gold adjustments (never written to ref/)."""
    if name == "cmd_seq_core.vhd":
        return _replace_exact(
            src,
            "            if rst = '1' or reset = '1' then\n"
            "                state      <= S_IDLE;",
            "            if rst = '1' then\n"
            "                r_err_pc   <= (others => '0');\n"
            "                r_err_addr <= (others => '0');\n"
            "            end if;\n"
            "            if rst = '1' or reset = '1' then\n"
            "                state      <= S_IDLE;",
            "gold cmd_seq_core.vhd",
        )
    if name == "cmd_seq.vhd":
        return _replace_exact(
            src,
            "            if b_we = '1' then\n"
            "                dmem(to_integer(unsigned(b_addr))) <= b_wdata;\n"
            "            else\n"
            "                b_rdata <= dmem(to_integer(unsigned(b_addr)));\n"
            "            end if;\n\n"
            "            if core_d_we = '1' then\n"
            "                dmem(to_integer(unsigned(a_addr))) <= core_d_wdata;\n"
            "            end if;",
            "            if rst = '0' and b_we = '1' then\n"
            "                dmem(to_integer(unsigned(b_addr))) <= b_wdata;\n"
            "            else\n"
            "                b_rdata <= dmem(to_integer(unsigned(b_addr)));\n"
            "            end if;\n\n"
            "            if rst = '0' and core_d_we = '1' then\n"
            "                dmem(to_integer(unsigned(a_addr))) <= core_d_wdata;\n"
            "            end if;",
            "gold cmd_seq.vhd",
        )
    return src


def _stage_gate(name, src, overrides=None):
    """Prepare gate VHDL copy in workdir; align RAM array init in cmd_seq.vhd only."""
    if overrides and name in overrides:
        src = overrides[name]
    if name == "cmd_seq.vhd":
        src = _replace_exact(
            src,
            "    signal imem : imem_t;\n    signal dmem : dmem_t;",
            "    signal imem : imem_t := (others => (others => '0'));\n"
            "    signal dmem : dmem_t := (others => (others => '0'));",
            "gate cmd_seq.vhd RAM alignment",
        )
    return src


def _stage_files(top, work, gate_overrides=None):
    gold_list = []
    gate_list = []
    gdir = os.path.join(work, "gold_src")
    hdir = os.path.join(work, "gate_src")
    os.makedirs(gdir, exist_ok=True)
    os.makedirs(hdir, exist_ok=True)

    for fname in equiv_cmdseq.FILE_LISTS[top][1]:
        with open(os.path.join(REF, fname), encoding="utf-8") as fh:
            gsrc = fh.read().replace("\r\n", "\n")
        gpath = os.path.join(gdir, fname)
        with open(gpath, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_adjust_gold(fname, gsrc))
        gold_list.append(gpath)

        with open(os.path.join(BLOCK, fname), encoding="utf-8") as fh:
            hsrc = fh.read().replace("\r\n", "\n")
        hpath = os.path.join(hdir, fname)
        with open(hpath, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_stage_gate(fname, hsrc, overrides=gate_overrides))
        gate_list.append(hpath)

    return gold_list, gate_list


def _build_miter(top, gold_ports, gate_ports):
    gp = {k.lower(): (k, len(v["bits"]), v["direction"]) for k, v in gold_ports.items()}
    hp = {k.lower(): (k, len(v["bits"]), v["direction"]) for k, v in gate_ports.items()}

    if top == "cmd_seq_core":
        clk_key, gold_rst_key, gate_rst_key = "clk", "rst", "rst_n"
        g_norm = {("rst_n" if k == "rst" else k): (w, d) for k, (_, w, d) in gp.items()}
        h_norm = {k: (w, d) for k, (_, w, d) in hp.items()}
        assert g_norm == h_norm, f"Port mismatch: gold={g_norm} gate={h_norm}"
    else:
        clk_key, gold_rst_key, gate_rst_key = "s_axi_aclk", "s_axi_aresetn", "s_axi_aresetn"
        g_norm = {k: (w, d) for k, (_, w, d) in gp.items()}
        h_norm = {k: (w, d) for k, (_, w, d) in hp.items()}
        assert g_norm == h_norm, f"Port mismatch: gold={g_norm} gate={h_norm}"

    decls, gconns, hconns, wires = [], [], [], []
    outs = []
    for key in sorted(hp):
        hname, width, direction = hp[key]
        wspec = f"[{width - 1}:0] " if width > 1 else ""
        if direction == "input":
            decls.append(f"  input wire {wspec}in_{key}")
            hconns.append(f"    .{hname}(in_{key})")
            if key == gate_rst_key and top == "cmd_seq_core":
                gname = gp[gold_rst_key][0]
                gconns.append(f"    .{gname}(~in_{key})")
            else:
                gname = gp[key][0]
                gconns.append(f"    .{gname}(in_{key})")
        else:
            gname = gp[key][0]
            outs.append(key)
            wires.append(f"  wire {wspec}g_{key};")
            wires.append(f"  wire {wspec}h_{key};")
            gconns.append(f"    .{gname}(g_{key})")
            hconns.append(f"    .{hname}(h_{key})")

    qual = QUALIFY[top]
    asserts = []
    for key in outs:
        if key in qual:
            cond = " || ".join(f"g_{q}" for q in qual[key])
            asserts.append(f"      if ({cond}) assert (g_{key} == h_{key});")
        else:
            asserts.append(f"      assert (g_{key} == h_{key});")

    extra_assume = ""
    if top == "cmd_seq_core":
        extra_assume = "    if (!rst_released) assume (in_entry == 0);\n"

    return (
        "`default_nettype none\n"
        "module miter(\n"
        + ",\n".join(decls)
        + "\n);\n"
        + "\n".join(wires)
        + "\n  gold_top u_gold (\n"
        + ",\n".join(gconns)
        + "\n  );\n"
        + "  gate_top u_gate (\n"
        + ",\n".join(hconns)
        + "\n  );\n"
        + f"  wire rst_released = in_{gate_rst_key};\n"
        + "  reg [1:0] age = 2'b00;\n"
        + "  reg past_rstn = 1'b0;\n"
        + "  reg past2_rstn = 1'b0;\n"
        + f"  always @(posedge in_{clk_key}) begin\n"
        + "    if (age != 2'b11) age <= age + 2'b01;\n"
        + "    past_rstn <= rst_released;\n"
        + "    past2_rstn <= past_rstn;\n"
        + "  end\n"
        + "  always @(*) begin\n"
        + "    if (age < 2) assume (!rst_released);\n"
        + "    assume (!(rst_released && !past_rstn && past2_rstn));\n"
        + extra_assume
        + "  end\n"
        + "  always @(*) begin\n"
        + "    if (age >= 2 && rst_released && past_rstn) begin\n"
        + "\n".join(asserts)
        + "\n    end\n"
        + "  end\n"
        + "endmodule\n"
    )


# Yosys 0.72 `fsm_extract` asserts in kernel/consteval.h:136 on cmd_seq.sw_state
# when cmd_seq is the top module, and otherwise one-hot-recodes async-reset ($adff)
# FSMs while leaving ref/'s sync-reset FSMs binary-encoded. Disabling Yosys FSM
# recoding in the synthesis script (never in VHDL) gives an apples-to-apples count.
_PF_FLOW_NOFSM = (
    "synth_microchip -top {top} -family polarfire -noiopad -run :prepare\n"
    'setattr -set fsm_encoding "none" w:*\n'
    "synth_microchip -top {top} -family polarfire -noiopad -run prepare:map_ffs\n"
    "setattr -unset init w:*\n"
    "synth_microchip -top {top} -family polarfire -noiopad -run map_ffs:"
)
_CV_FLOW_NOFSM = (
    "synth_intel_alm -top {top} -family cyclonev -noiopad -run :coarse\n"
    'setattr -set fsm_encoding "none" w:*\n'
    "synth_intel_alm -top {top} -family cyclonev -noiopad -run coarse:"
)


def _synth_stats(top, read_cmd, work, side, tries, target):
    txt = os.path.join(work, f"{side}_{target}.txt")
    tmpl = _PF_FLOW_NOFSM if target == "polarfire" else _CV_FLOW_NOFSM
    flow = tmpl.format(top=top)
    ok, _ = hdlproof.run_yosys(f"{read_cmd}\n{flow}\ntee -o {hdlproof._q(txt)} stat\n", work, tries=tries)
    if not ok or not os.path.exists(txt):
        return {}
    with open(txt, encoding="utf-8", errors="replace") as fh:
        return hdlproof._stat(fh.read(), target)


def _synth_both(top, params, work, tries=4):
    res = {}
    read_gold = hdlproof._read_vhdl_cmd(top, equiv_cmdseq._vhdl_files(top), params, work, "synth_gold")
    read_gate = hdlproof._read_vhdl_cmd(
        top, [os.path.join(BLOCK, f) for f in equiv_cmdseq.FILE_LISTS[top][1]], params, work, "synth_gate"
    )
    for i, t in enumerate(hdlproof.DEFAULT_TARGETS):
        g = _synth_stats(top, read_gold, work, "gold", tries, t)
        h = _synth_stats(top, read_gate, work, "gate", tries, t)
        res[f"gold_{t}"], res[f"gate_{t}"] = g, h
        if i == 0:
            res["gold"], res["gate"] = g, h
    return res


def check(
    top,
    params=None,
    *,
    mode="bmc",
    depth=20,
    engine="smtbmc yices",
    timeout=1800,
    synth=True,
    gate_overrides=None,
    tries=4,
    keep=None,
):
    """Run V3 reset-refactor check for one entity + parameter set via SymbiYosys."""
    params = params or {}
    t0 = time.time()
    work = tempfile.mkdtemp(prefix="cmdseq_v3_")
    try:
        gold_files, gate_files = _stage_files(top, work, gate_overrides=gate_overrides)
        read_gold = hdlproof._read_vhdl_cmd(top, gold_files, params, work, "gold")
        read_gate = hdlproof._read_vhdl_cmd(top, gate_files, params, work, "gate")

        gj = os.path.join(work, "gold.json")
        hj = os.path.join(work, "gate.json")
        gr = os.path.join(work, "gold.il")
        hr = os.path.join(work, "gate.il")

        ok, log = hdlproof.run_yosys(
            f"{read_gold}\nprep -top {top} -flatten\nasync2sync\n"
            f"rename -top gold_top\nwrite_json {hdlproof._q(gj)}\nwrite_rtlil {hdlproof._q(gr)}\n",
            work, tries=tries,
        )
        if not ok:
            return dict(ok=False, status="ERROR", mode=mode, depth=depth, engine=engine,
                        seconds=time.time() - t0, log=log)

        ok, log = hdlproof.run_yosys(
            f"{read_gate}\nprep -top {top} -flatten\nasync2sync\n"
            f"setattr -unset init w:*\nrename -top gate_top\n"
            f"write_json {hdlproof._q(hj)}\nwrite_rtlil {hdlproof._q(hr)}\n",
            work, tries=tries,
        )
        if not ok:
            return dict(ok=False, status="ERROR", mode=mode, depth=depth, engine=engine,
                        seconds=time.time() - t0, log=log)

        gold_ports = hdlproof._ports(gj, "gold_top")
        gate_ports = hdlproof._ports(hj, "gate_top")
        miter_path = os.path.join(work, "miter.v")
        with open(miter_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_build_miter(top, gold_ports, gate_ports))

        sby_path = os.path.join(work, "v3.sby")
        depth_line = f"depth {int(depth)}\n" if mode == "bmc" else ""
        is_bitlevel = engine.split()[0] in ("abc", "aiger")
        mem_line = "memory_map\n" if is_bitlevel else ""
        with open(sby_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(
                f"[options]\n"
                f"mode {mode}\n"
                f"{depth_line}"
                f"multiclock off\n\n"
                f"[engines]\n"
                f"{engine}\n\n"
                f"[script]\n"
                f"read_rtlil gold.il\n"
                f"read_rtlil gate.il\n"
                f"read_verilog -formal miter.v\n"
                f"{mem_line}"
                f"prep -top miter\n\n"
                f"[files]\n"
                f"gold.il\n"
                f"gate.il\n"
                f"miter.v\n"
            )

        try:
            proc = subprocess.run(
                ["sby", "-f", "v3.sby"],
                cwd=work,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            sby_log = proc.stdout + proc.stderr
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            sby_log = out + err + "\nTIMEOUT\n"

        if re.search(r"DONE \(PASS", sby_log):
            status = "PASS"
        elif re.search(r"DONE \(FAIL", sby_log):
            status = "FAIL"
        elif "TIMEOUT" in sby_log:
            status = "TIMEOUT"
        else:
            status = "ERROR"

        res = dict(
            ok=(status == "PASS"),
            status=status,
            mode=mode,
            depth=depth,
            engine=engine,
            seconds=time.time() - t0,
            log=sby_log,
        )
        if synth and res["ok"]:
            res.update(_synth_both(top, params, work, tries=tries))
        return res
    finally:
        if keep:
            shutil.rmtree(keep, ignore_errors=True)
            shutil.copytree(work, keep)
        shutil.rmtree(work, ignore_errors=True)


def format_status(r):
    if not r["ok"]:
        return r["status"]
    return "PROVEN" if r["mode"] == "prove" else f"BOUNDED({r['depth']})"


def run_mutations(timeout=600, engine="smtbmc yices"):
    bad = 0
    for mid, top, params, fname, old, new, depth in MUTATIONS:
        with open(os.path.join(BLOCK, fname), encoding="utf-8") as fh:
            orig = fh.read().replace("\r\n", "\n")
        mutated = _replace_exact(orig, old, new, mid)
        r = check(
            top,
            params,
            mode="bmc",
            depth=depth,
            engine=engine,
            timeout=timeout,
            synth=False,
            gate_overrides={fname: mutated},
        )
        caught = (not r["ok"]) and (r["status"] == "FAIL")
        print(f"MUTATION {mid}: {'CAUGHT' if caught else 'MISSED'} ({r['status']}, {r['seconds']:.1f}s)", flush=True)
        if not caught:
            bad += 1
            print(r["log"][-2000:], flush=True)
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description="V3 reset-refactor equivalence check for cmd_seq")
    ap.add_argument("targets", nargs="*", help="Set names or entity names to run (default: all)")
    ap.add_argument("--mode", choices=("prove", "bmc"), default=None)
    ap.add_argument("--depth", type=int, default=None)
    ap.add_argument("--engine", default=None)
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--no-synth", action="store_true")
    ap.add_argument("--synth-only", action="store_true", help="Skip SBY and run Yosys resource counts only")
    ap.add_argument("--mutations", action="store_true", help="Run mutation tests")
    ap.add_argument("--quick", action="store_true", help="Run QUICK_SETS only at quick depth")
    ap.add_argument("--jobs", type=int, default=1, help="Parallel workers (capped at 2)")
    ap.add_argument("--keep", default=None, help="Copy last workdir here for inspection")
    args = ap.parse_args(argv)

    if args.mutations and not args.targets:
        return 1 if run_mutations(timeout=args.timeout, engine=args.engine or "smtbmc bitwuzla") else 0

    selected = QUICK_SETS if args.quick else V3_SETS
    if args.targets:
        tset = set(args.targets)
        selected = [s for s in V3_SETS if s[0] in tset or s[1] in tset]
        if not selected:
            print(f"No matching sets for: {sorted(tset)}", file=sys.stderr)
            return 2

    tasks = []
    for name, top, params, default_mode, default_depth, default_engine, quick_depth in selected:
        mode = args.mode or default_mode
        if args.depth is not None:
            depth = args.depth
        elif args.quick:
            depth = quick_depth
        else:
            depth = default_depth
        engine = args.engine or default_engine
        tasks.append((name, top, params, mode, depth, engine))

    def _run_one(item):
        name, top, params, mode, depth, engine = item
        if args.synth_only:
            t0 = time.time()
            work = tempfile.mkdtemp(prefix="cmdseq_v3_synth_")
            try:
                r = dict(ok=True, status="SYNTH", mode=mode, depth=depth, engine=engine, seconds=0.0, log="")
                r.update(_synth_both(top, params, work))
                r["ok"] = all(r.get(f"{s}_{t}") for s in ("gold", "gate") for t in hdlproof.DEFAULT_TARGETS)
                if not r["ok"]:
                    r["status"] = "ERROR"
                r["seconds"] = time.time() - t0
            finally:
                if args.keep:
                    shutil.rmtree(args.keep, ignore_errors=True)
                    shutil.copytree(work, args.keep)
                shutil.rmtree(work, ignore_errors=True)
            return item, r
        r = check(
            top,
            params,
            mode=mode,
            depth=depth,
            engine=engine,
            timeout=args.timeout,
            synth=not args.no_synth,
            keep=args.keep,
        )
        return item, r

    def _fmt_line(item, r):
        name, top, params, _, _, engine = item
        label = hdlproof.format_label(params, hex_keys=equiv_cmdseq._HEX_KEYS) or "defaults"
        res_str = ""
        if (args.synth_only or not args.no_synth) and r["ok"]:
            res_str = " | " + " ".join(
                f"{tg}: LUT {r.get('gold_' + tg, {}).get('LUT')}->{r.get('gate_' + tg, {}).get('LUT')} "
                f"MX4 {r.get('gold_' + tg, {}).get('MX4', 0)}->{r.get('gate_' + tg, {}).get('MX4', 0)} "
                f"FF {r.get('gold_' + tg, {}).get('FF')}->{r.get('gate_' + tg, {}).get('FF')} "
                f"CARRY {r.get('gold_' + tg, {}).get('CARRY')}->{r.get('gate_' + tg, {}).get('CARRY')} "
                f"RAM {r.get('gold_' + tg, {}).get('RAM')}->{r.get('gate_' + tg, {}).get('RAM')}"
                for tg in hdlproof.DEFAULT_TARGETS
            )
        status_str = "SYNTH" if args.synth_only else format_status(r)
        return f"{status_str} [{engine}] ({r['seconds']:.1f}s){res_str} | {name} ({top}: {label})"

    jobs = 1 if args.synth_only else max(1, min(2, int(args.jobs)))
    bad = 0
    if jobs > 1 and len(tasks) > 1:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futs = {pool.submit(_run_one, t): t for t in tasks}
            for fut in as_completed(futs):
                item, r = fut.result()
                print(_fmt_line(item, r), flush=True)
                if not r["ok"]:
                    bad += 1
                    print(r["log"][-3000:], flush=True)
    else:
        for t in tasks:
            item, r = _run_one(t)
            print(_fmt_line(item, r), flush=True)
            if not r["ok"]:
                bad += 1
                print(r["log"][-3000:], flush=True)

    if args.mutations:
        bad += run_mutations(timeout=args.timeout, engine=args.engine or "smtbmc bitwuzla")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
