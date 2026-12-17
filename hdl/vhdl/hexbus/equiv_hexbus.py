#!/usr/bin/env python3
"""V1 / V2 formal equivalence and resource report for 1:1 hexbus VHDL-93.

Verifies every module needed by `hexbus_axil_top` and `hexbus_axil_top_pk`:
  - 11 leaf modules directly against `hdl/v2005/{hexbus,wbuart32}/*.v` via
    SymbiYosys + Yosys GHDL plugin (`mode prove` with `abc pdr` / `smtbmc`,
    falling back to bounded `mode bmc` if induction does not converge).
  - `hexbus_axil_top` compositionally by stubbing all 11 leaf instances to
    `bb_<leaf>` blackboxes carrying every input, output, and computed generic,
    promoting those blackbox boundaries to cutpoint ports, and proving the
    flattened Verilog vs VHDL top-level glue, sideband constants, and generic
    calculations (`CPB = CLK_FREQ_HZ / BAUD_RATE`, `AW = C_AXI_ADDR_WIDTH - 2`)
    unboundedly equivalent.
  - `hexbus_axil_top_pk` compositionally against `hexbus_axil_top_pk.v` at
    defaults, and against direct `hexbus_axil_top.vhd` across non-default
    generics (verifying generic pass-through and 32-bit address zero-extension).

Usage (WSL with oss-cad-suite on PATH):
    tabbypy3 hdl/vhdl/hexbus/equiv_hexbus.py
    tabbypy3 hdl/vhdl/hexbus/equiv_hexbus.py --synth
    tabbypy3 hdl/vhdl/hexbus/equiv_hexbus.py --sweep hdl/vhdl/hexbus/sweep.log --jobs 2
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
V_HEXBUS = os.path.join(ROOT, "hdl", "v2005", "hexbus")
V_UART = os.path.join(ROOT, "hdl", "v2005", "wbuart32")
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import hdlproof  # noqa: E402
from hdlproof import B, N  # noqa: E402

LEAF_ORDER = [
    "hbdechex",
    "hbpack",
    "hbdeword",
    "hbgenhex",
    "hbidle",
    "hbnewline",
    "hbints",
    "hbauto",
    "hbexecaxi",
    "rxuartlite",
    "txuartlite",
]

LEAF_SPECS = {
    "hbdechex": dict(v_dir=V_HEXBUS, uninit=True),
    "hbpack": dict(v_dir=V_HEXBUS, uninit=False),
    "hbdeword": dict(v_dir=V_HEXBUS, uninit=True),
    "hbgenhex": dict(v_dir=V_HEXBUS, uninit=False),
    "hbidle": dict(v_dir=V_HEXBUS, uninit=False),
    "hbnewline": dict(v_dir=V_HEXBUS, uninit=False),
    "hbints": dict(v_dir=V_HEXBUS, uninit=False),
    "hbauto": dict(v_dir=V_HEXBUS, uninit=True),
    "hbexecaxi": dict(v_dir=V_HEXBUS, uninit=True),
    "rxuartlite": dict(v_dir=V_UART, uninit=True),
    "txuartlite": dict(v_dir=V_UART, uninit=False),
}

ALL_MODULES = LEAF_ORDER + ["hexbus_axil_top", "hexbus_axil_top_pk"]
BLOWUP = 1.5
DEFAULT_PROVE_TIMEOUT = 120
DEFAULT_BMC_TIMEOUT = 240
DEFAULT_BMC_DEPTHS = (256, 128, 64, 32, 16)
HBAUTO_BMC_DEPTHS = (32, 24, 16)


def have_sby_ghdl():
    """Return True if both `sby` and `yosys -m ghdl` are installed."""
    return bool(shutil.which("sby")) and hdlproof.have_ghdl_plugin()


def _v_path(mod):
    if mod in LEAF_SPECS:
        return os.path.join(LEAF_SPECS[mod]["v_dir"], f"{mod}.v")
    return os.path.join(V_HEXBUS, f"{mod}.v")


def _vhd_path(mod):
    return os.path.join(REF, f"{mod}.vhd")


def _copy_sources(files, work, tag):
    names = []
    for idx, src in enumerate(files):
        base = f"{tag}_{idx:02d}_{os.path.basename(src)}"
        dst = os.path.join(work, base)
        shutil.copy2(src, dst)
        names.append(base)
    return names


def _run_sby(sby_text, work, name="task", timeout=300, tries=3):
    sby_file = os.path.join(work, f"{name}.sby")
    with open(sby_file, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(sby_text)
    t0 = time.monotonic()
    log = ""
    for _ in range(tries):
        try:
            proc = subprocess.run(
                ["sby", "-f", f"{name}.sby"],
                cwd=work,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            log = proc.stdout + proc.stderr
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return "TIMEOUT", time.monotonic() - t0, out + err + f"\nTIMEOUT after {timeout}s"
        if "GHDL Bug occurred" not in log:
            break
    elapsed = time.monotonic() - t0
    if re.search(r"DONE \(PASS", log):
        return "PASS", elapsed, log
    if re.search(r"DONE \(FAIL", log):
        return "FAIL", elapsed, log
    if re.search(r"DONE \(UNKNOWN", log):
        return "UNKNOWN", elapsed, log
    return "ERROR", elapsed, log


def _build_comb_seq_miter(gold_ports, gate_ports):
    """Build Verilog miter_top comparing gold and gate (matched case-insensitively)."""
    gate_low = {k.lower(): k for k in gate_ports}
    inputs = []
    outputs = []
    for pname, info in gold_ports.items():
        w = len(info["bits"])
        wspec = f"[{w - 1}:0] " if w > 1 else ""
        gname = gate_low[pname.lower()]
        if info["direction"] == "input":
            inputs.append((pname, gname, wspec))
        elif info["direction"] == "output":
            outputs.append((pname, gname, wspec))
        else:
            raise ValueError(f"Unsupported inout port {pname!r}")

    lines = ["`default_nettype none", "", "module miter_top ("]
    lines.append(",\n".join(f"    input  wire {w}{n}" for n, _, w in inputs))
    lines += [");", ""]
    for n, _, w in outputs:
        lines.append(f"    wire {w}g_{n};")
        lines.append(f"    wire {w}h_{n};")
    lines.append("")

    g_conns = [f"        .{n} ({n})" for n, _, _ in inputs] + [f"        .{n} (g_{n})" for n, _, _ in outputs]
    h_conns = [f"        .{gn} ({n})" for n, gn, _ in inputs] + [f"        .{gn} (h_{n})" for n, gn, _ in outputs]

    lines.append("    gold u_gold (")
    lines.append(",\n".join(g_conns))
    lines.append("    );")
    lines.append("")
    lines.append("    gate u_gate (")
    lines.append(",\n".join(h_conns))
    lines.append("    );")
    lines.append("")

    lines.append("    always @(*) begin")
    for n, _, _ in outputs:
        lines.append(f"        assert (g_{n} === h_{n});")
    lines += ["    end", "", "endmodule", "`default_nettype wire", ""]
    return "\n".join(lines)


def _read_leaf_ports(mod, v_file, vhd_file, params, work):
    v_local = os.path.basename(v_file)
    vhd_local = os.path.basename(vhd_file)
    cp = hdlproof._chparams(mod, params)
    cp_line = f"{cp}\n" if cp else ""
    ok, log = hdlproof.run_yosys(
        f"read_verilog -DSYNTHESIS {v_local}\n"
        f"{cp_line}"
        f"hierarchy -top {mod}\n"
        f"proc\n"
        f"rename -top gold\n"
        f"write_json gold_ports.json\n",
        work,
        ghdl=False,
    )
    if not ok:
        raise RuntimeError(f"Failed to read Verilog ports for {mod}:\n{log}")
    gen = hdlproof._generics(params)
    gen_part = f"{gen} " if gen else ""
    ok, log = hdlproof.run_yosys(
        f"ghdl --std=93c {gen_part}{vhd_local} -e {mod}\n"
        f"proc\n"
        f"rename -top gate\n"
        f"write_json gate_ports.json\n",
        work,
        ghdl=True,
    )
    if not ok:
        raise RuntimeError(f"Failed to read VHDL ports for {mod}:\n{log}")
    return (
        hdlproof._ports(os.path.join(work, "gold_ports.json"), "gold"),
        hdlproof._ports(os.path.join(work, "gate_ports.json"), "gate"),
    )


def _leaf_sby_text(mod, v_local, vhd_local, params, *, mode, engine, depth=None,
                   setundef_val=None):
    cp = hdlproof._chparams(mod, params)
    cp_line = f"{cp}\n" if cp else ""
    gen = hdlproof._generics(params)
    gen_part = f"{gen} " if gen else ""
    undef_line = f"setundef -init -{setundef_val}\n" if setundef_val else ""
    opts = [f"mode {mode}"]
    if depth is not None:
        opts.append(f"depth {int(depth)}")
    if mode == "prove":
        opts.append("expect pass")
    script = [
        f"read_verilog -DSYNTHESIS {v_local}",
        cp_line.rstrip(),
        f"prep -top {mod} -flatten",
        "memory_map",
        "opt_clean",
        undef_line.rstrip(),
        "rename -top gold",
        "design -stash gold_design",
        "",
        "plugin -i ghdl",
        f"ghdl --std=93c {gen_part}{vhd_local} -e {mod}",
        f"prep -top {mod} -flatten",
        "memory_map",
        "opt_clean",
        undef_line.rstrip(),
        "rename -top gate",
        "design -stash gate_design",
        "",
        "design -copy-from gold_design -as gold gold",
        "design -copy-from gate_design -as gate gate",
        "read_verilog -formal miter.v",
        "prep -top miter_top -flatten",
        "chformal -lower",
    ]
    script = [ln for ln in script if ln != "" or ln == ""]
    return "\n".join(
        ["[options]"]
        + opts
        + ["", "[engines]", engine, "", "[script]"]
        + [ln for ln in script if ln != ""]
        + ["", "[files]", v_local, vhd_local, "miter.v", ""]
    )


def check_leaf(
    mod,
    params=None,
    *,
    prove_timeout=DEFAULT_PROVE_TIMEOUT,
    bmc_timeout=DEFAULT_BMC_TIMEOUT,
    bmc_depths=None,
    vhdl_override=None,
    verilog_override=None,
):
    """Verify V1/V2 equivalence of one leaf module against its Verilog gold."""
    params = params or {}
    spec = LEAF_SPECS[mod]
    v_src = verilog_override or _v_path(mod)
    vhd_src = vhdl_override or _vhd_path(mod)
    undef_main = "zero" if spec["uninit"] else None
    if bmc_depths is None:
        bmc_depths = HBAUTO_BMC_DEPTHS if mod == "hbauto" else DEFAULT_BMC_DEPTHS

    with tempfile.TemporaryDirectory(prefix=f"hb_{mod}_") as work:
        v_local = _copy_sources([v_src], work, "v")[0]
        vhd_local = _copy_sources([vhd_src], work, "vhd")[0]
        gold_ports, gate_ports = _read_leaf_ports(
            mod, os.path.join(work, v_local), os.path.join(work, vhd_local), params, work
        )
        with open(os.path.join(work, "miter.v"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_build_comb_seq_miter(gold_ports, gate_ports))

        status = "ERROR"
        engine_used = ""
        elapsed = 0.0
        bounded_depth = None
        last_log = ""

        # Stage 1: Unbounded PDR (`abc pdr`), then k-induction (`smtbmc bitwuzla`).
        for eng_label, eng_cmd, depth, tmo in (
            ("abc pdr", "abc pdr", None, prove_timeout),
            ("smtbmc bitwuzla (prove)", "smtbmc bitwuzla", 12, min(prove_timeout, 60)),
        ):
            sby_txt = _leaf_sby_text(
                mod, v_local, vhd_local, params,
                mode="prove", engine=eng_cmd, depth=depth, setundef_val=undef_main,
            )
            st, dt, log = _run_sby(sby_txt, work, name="prove_task", timeout=tmo)
            elapsed += dt
            last_log = log
            engine_used = eng_label
            if st == "PASS":
                status = "PROVEN"
                break
            if st == "FAIL":
                status = "FAILED"
                break

        # Stage 2: Bounded BMC fallback if induction did not converge within budget.
        if status not in ("PROVEN", "FAILED"):
            bmc_eng = "smtbmc bitwuzla" if mod == "hbauto" else "btor btormc"
            for d in bmc_depths:
                sby_txt = _leaf_sby_text(
                    mod, v_local, vhd_local, params,
                    mode="bmc", engine=bmc_eng, depth=d, setundef_val=undef_main,
                )
                st, dt, log = _run_sby(sby_txt, work, name=f"bmc_{d}", timeout=bmc_timeout)
                elapsed += dt
                last_log = log
                engine_used = f"{bmc_eng} (bmc {d})"
                if st == "PASS":
                    status = "BOUNDED"
                    bounded_depth = d
                    break
                if st == "FAIL":
                    status = "FAILED"
                    break

        # Stage 3: For modules with uninitialized registers, also verify step 0..4
        # with `setundef -init -one` so any forgotten `:= '0'` is caught.
        if status in ("PROVEN", "BOUNDED") and spec["uninit"]:
            sby_txt = _leaf_sby_text(
                mod, v_local, vhd_local, params,
                mode="bmc", engine="smtbmc bitwuzla", depth=5, setundef_val="one",
            )
            st1, dt1, log1 = _run_sby(sby_txt, work, name="init_one", timeout=120)
            elapsed += dt1
            if st1 != "PASS":
                status = "FAILED"
                last_log = log1
                engine_used += " + init-one FAILED"

        return dict(
            ok=status in ("PROVEN", "BOUNDED"),
            status=status,
            bounded_depth=bounded_depth,
            engine=engine_used,
            elapsed=elapsed,
            log=last_log,
        )


# ---------------------------------------------------------------------------
# Compositional blackbox stubs for hexbus_axil_top and hexbus_axil_top_pk
# ---------------------------------------------------------------------------

def _top_stubs_verilog():
    return """\
`default_nettype none

(* blackbox *)
module bb_rxuartlite (
    input  wire [31:0] p_TIMER_BITS,
    input  wire [31:0] p_CLOCKS_PER_BAUD,
    input  wire        i_clk,
    input  wire        i_reset,
    input  wire        i_uart_rx,
    output wire        o_wr,
    output wire [7:0]  o_data
);
endmodule

module rxuartlite #(
    parameter integer TIMER_BITS = 10,
    parameter [(TIMER_BITS-1):0] CLOCKS_PER_BAUD = 868
) (
    input  wire       i_clk,
    input  wire       i_reset,
    input  wire       i_uart_rx,
    output wire       o_wr,
    output wire [7:0] o_data
);
    wire [31:0] w_tb  = TIMER_BITS;
    wire [31:0] w_cpb = CLOCKS_PER_BAUD;
    bb_rxuartlite u_bb (
        .p_TIMER_BITS      (w_tb),
        .p_CLOCKS_PER_BAUD (w_cpb),
        .i_clk             (i_clk),
        .i_reset           (i_reset),
        .i_uart_rx         (i_uart_rx),
        .o_wr              (o_wr),
        .o_data            (o_data)
    );
endmodule

(* blackbox *)
module bb_txuartlite (
    input  wire [31:0] p_TIMING_BITS,
    input  wire [31:0] p_CLOCKS_PER_BAUD,
    input  wire        i_clk,
    input  wire        i_reset,
    input  wire        i_wr,
    input  wire [7:0]  i_data,
    output wire        o_uart_tx,
    output wire        o_busy
);
endmodule

module txuartlite #(
    parameter [4:0] TIMING_BITS = 5'd24,
    parameter [(TIMING_BITS-1):0] CLOCKS_PER_BAUD = 8
) (
    input  wire       i_clk,
    input  wire       i_reset,
    input  wire       i_wr,
    input  wire [7:0] i_data,
    output wire       o_uart_tx,
    output wire       o_busy
);
    wire [31:0] w_tb  = TIMING_BITS;
    wire [31:0] w_cpb = CLOCKS_PER_BAUD;
    bb_txuartlite u_bb (
        .p_TIMING_BITS     (w_tb),
        .p_CLOCKS_PER_BAUD (w_cpb),
        .i_clk             (i_clk),
        .i_reset           (i_reset),
        .i_wr              (i_wr),
        .i_data            (i_data),
        .o_uart_tx         (o_uart_tx),
        .o_busy            (o_busy)
    );
endmodule

(* blackbox *)
module bb_hbdechex (
    input  wire       i_clk,
    input  wire       i_stb,
    input  wire [7:0] i_byte,
    output wire       o_dh_stb,
    output wire       o_reset,
    output wire [4:0] o_dh_bits
);
endmodule

module hbdechex (
    input  wire       i_clk,
    input  wire       i_stb,
    input  wire [7:0] i_byte,
    output wire       o_dh_stb,
    output wire       o_reset,
    output wire [4:0] o_dh_bits
);
    bb_hbdechex u_bb (
        .i_clk     (i_clk),
        .i_stb     (i_stb),
        .i_byte    (i_byte),
        .o_dh_stb  (o_dh_stb),
        .o_reset   (o_reset),
        .o_dh_bits (o_dh_bits)
    );
endmodule

(* blackbox *)
module bb_hbpack (
    input  wire        i_clk,
    input  wire        i_reset,
    input  wire        i_stb,
    input  wire [4:0]  i_bits,
    output wire        o_pck_stb,
    output wire [33:0] o_pck_word
);
endmodule

module hbpack (
    input  wire        i_clk,
    input  wire        i_reset,
    input  wire        i_stb,
    input  wire [4:0]  i_bits,
    output wire        o_pck_stb,
    output wire [33:0] o_pck_word
);
    bb_hbpack u_bb (
        .i_clk      (i_clk),
        .i_reset    (i_reset),
        .i_stb      (i_stb),
        .i_bits     (i_bits),
        .o_pck_stb  (o_pck_stb),
        .o_pck_word (o_pck_word)
    );
endmodule

(* blackbox *)
module bb_hbauto (
    input  wire [31:0] p_MAX_SCAN,
    input  wire [31:0] p_SCAN_AW,
    input  wire        i_clk,
    input  wire        i_reset,
    input  wire        i_cmd_stb,
    input  wire [33:0] i_cmd_word,
    output wire        o_cmd_stb,
    output wire [33:0] o_cmd_word,
    input  wire        i_exec_busy,
    input  wire        i_rsp_stb,
    input  wire [33:0] i_rsp_word,
    input  wire        i_int_busy,
    input  wire        i_idl_busy
);
endmodule

module hbauto #(
    parameter integer MAX_SCAN = 16,
    parameter integer SCAN_AW  = 4
) (
    input  wire        i_clk,
    input  wire        i_reset,
    input  wire        i_cmd_stb,
    input  wire [33:0] i_cmd_word,
    output wire        o_cmd_stb,
    output wire [33:0] o_cmd_word,
    input  wire        i_exec_busy,
    input  wire        i_rsp_stb,
    input  wire [33:0] i_rsp_word,
    input  wire        i_int_busy,
    input  wire        i_idl_busy
);
    wire [31:0] w_ms = MAX_SCAN;
    wire [31:0] w_aw = SCAN_AW;
    bb_hbauto u_bb (
        .p_MAX_SCAN  (w_ms),
        .p_SCAN_AW   (w_aw),
        .i_clk       (i_clk),
        .i_reset     (i_reset),
        .i_cmd_stb   (i_cmd_stb),
        .i_cmd_word  (i_cmd_word),
        .o_cmd_stb   (o_cmd_stb),
        .o_cmd_word  (o_cmd_word),
        .i_exec_busy (i_exec_busy),
        .i_rsp_stb   (i_rsp_stb),
        .i_rsp_word  (i_rsp_word),
        .i_int_busy  (i_int_busy),
        .i_idl_busy  (i_idl_busy)
    );
endmodule

(* blackbox *)
module bb_hbexecaxi #(
    parameter integer AW = 30
) (
    input  wire [31:0]   p_ADDRESS_WIDTH,
    input  wire          p_OPT_LOWPOWER,
    input  wire          i_clk,
    input  wire          i_reset,
    input  wire          i_cmd_stb,
    input  wire [33:0]   i_cmd_word,
    output wire          o_cmd_busy,
    output wire          o_rsp_stb,
    output wire [33:0]   o_rsp_word,
    output wire          M_AXI_AWVALID,
    input  wire          M_AXI_AWREADY,
    output wire [AW+1:0] M_AXI_AWADDR,
    output wire [2:0]    M_AXI_AWPROT,
    output wire          M_AXI_WVALID,
    input  wire          M_AXI_WREADY,
    output wire [31:0]   M_AXI_WDATA,
    output wire [3:0]    M_AXI_WSTRB,
    input  wire          M_AXI_BVALID,
    output wire          M_AXI_BREADY,
    input  wire [1:0]    M_AXI_BRESP,
    output wire          M_AXI_ARVALID,
    input  wire          M_AXI_ARREADY,
    output wire [AW+1:0] M_AXI_ARADDR,
    output wire [2:0]    M_AXI_ARPROT,
    input  wire          M_AXI_RVALID,
    output wire          M_AXI_RREADY,
    input  wire [31:0]   M_AXI_RDATA,
    input  wire [1:0]    M_AXI_RRESP
);
endmodule

module hbexecaxi #(
    parameter integer ADDRESS_WIDTH = 30,
    parameter [0:0]   OPT_LOWPOWER  = 1'b0,
    parameter integer AW = ADDRESS_WIDTH
) (
    input  wire          i_clk,
    input  wire          i_reset,
    input  wire          i_cmd_stb,
    input  wire [33:0]   i_cmd_word,
    output wire          o_cmd_busy,
    output wire          o_rsp_stb,
    output wire [33:0]   o_rsp_word,
    output wire          M_AXI_AWVALID,
    input  wire          M_AXI_AWREADY,
    output wire [AW+1:0] M_AXI_AWADDR,
    output wire [2:0]    M_AXI_AWPROT,
    output wire          M_AXI_WVALID,
    input  wire          M_AXI_WREADY,
    output wire [31:0]   M_AXI_WDATA,
    output wire [3:0]    M_AXI_WSTRB,
    input  wire          M_AXI_BVALID,
    output wire          M_AXI_BREADY,
    input  wire [1:0]    M_AXI_BRESP,
    output wire          M_AXI_ARVALID,
    input  wire          M_AXI_ARREADY,
    output wire [AW+1:0] M_AXI_ARADDR,
    output wire [2:0]    M_AXI_ARPROT,
    input  wire          M_AXI_RVALID,
    output wire          M_AXI_RREADY,
    input  wire [31:0]   M_AXI_RDATA,
    input  wire [1:0]    M_AXI_RRESP
);
    wire [31:0] w_aw = ADDRESS_WIDTH;
    wire        w_lp = OPT_LOWPOWER;
    bb_hbexecaxi #(.AW(AW)) u_bb (
        .p_ADDRESS_WIDTH (w_aw),
        .p_OPT_LOWPOWER  (w_lp),
        .i_clk           (i_clk),
        .i_reset         (i_reset),
        .i_cmd_stb       (i_cmd_stb),
        .i_cmd_word      (i_cmd_word),
        .o_cmd_busy      (o_cmd_busy),
        .o_rsp_stb       (o_rsp_stb),
        .o_rsp_word      (o_rsp_word),
        .M_AXI_AWVALID   (M_AXI_AWVALID),
        .M_AXI_AWREADY   (M_AXI_AWREADY),
        .M_AXI_AWADDR    (M_AXI_AWADDR),
        .M_AXI_AWPROT    (M_AXI_AWPROT),
        .M_AXI_WVALID    (M_AXI_WVALID),
        .M_AXI_WREADY    (M_AXI_WREADY),
        .M_AXI_WDATA     (M_AXI_WDATA),
        .M_AXI_WSTRB     (M_AXI_WSTRB),
        .M_AXI_BVALID    (M_AXI_BVALID),
        .M_AXI_BREADY    (M_AXI_BREADY),
        .M_AXI_BRESP     (M_AXI_BRESP),
        .M_AXI_ARVALID   (M_AXI_ARVALID),
        .M_AXI_ARREADY   (M_AXI_ARREADY),
        .M_AXI_ARADDR    (M_AXI_ARADDR),
        .M_AXI_ARPROT    (M_AXI_ARPROT),
        .M_AXI_RVALID    (M_AXI_RVALID),
        .M_AXI_RREADY    (M_AXI_RREADY),
        .M_AXI_RDATA     (M_AXI_RDATA),
        .M_AXI_RRESP     (M_AXI_RRESP)
    );
endmodule

(* blackbox *)
module bb_hbints (
    input  wire        i_clk,
    input  wire        i_reset,
    input  wire        i_interrupt,
    input  wire        i_stb,
    input  wire [33:0] i_word,
    output wire        o_int_busy,
    output wire        o_int_stb,
    output wire [33:0] o_int_word,
    input  wire        i_busy
);
endmodule

module hbints (
    input  wire        i_clk,
    input  wire        i_reset,
    input  wire        i_interrupt,
    input  wire        i_stb,
    input  wire [33:0] i_word,
    output wire        o_int_busy,
    output wire        o_int_stb,
    output wire [33:0] o_int_word,
    input  wire        i_busy
);
    bb_hbints u_bb (
        .i_clk       (i_clk),
        .i_reset     (i_reset),
        .i_interrupt (i_interrupt),
        .i_stb       (i_stb),
        .i_word      (i_word),
        .o_int_busy  (o_int_busy),
        .o_int_stb   (o_int_stb),
        .o_int_word  (o_int_word),
        .i_busy      (i_busy)
    );
endmodule

(* blackbox *)
module bb_hbidle (
    input  wire        i_clk,
    input  wire        i_reset,
    input  wire        i_cmd_stb,
    input  wire [33:0] i_cmd_word,
    output wire        o_idl_busy,
    output wire        o_idl_stb,
    output wire [33:0] o_idl_word,
    input  wire        i_busy
);
endmodule

module hbidle (
    input  wire        i_clk,
    input  wire        i_reset,
    input  wire        i_cmd_stb,
    input  wire [33:0] i_cmd_word,
    output wire        o_idl_busy,
    output wire        o_idl_stb,
    output wire [33:0] o_idl_word,
    input  wire        i_busy
);
    bb_hbidle u_bb (
        .i_clk      (i_clk),
        .i_reset    (i_reset),
        .i_cmd_stb  (i_cmd_stb),
        .i_cmd_word (i_cmd_word),
        .o_idl_busy (o_idl_busy),
        .o_idl_stb  (o_idl_stb),
        .o_idl_word (o_idl_word),
        .i_busy     (i_busy)
    );
endmodule

(* blackbox *)
module bb_hbdeword (
    input  wire        i_clk,
    input  wire        i_reset,
    input  wire        i_stb,
    input  wire [33:0] i_word,
    output wire        o_dw_busy,
    output wire        o_dw_stb,
    output wire [4:0]  o_dw_bits,
    input  wire        i_tx_busy
);
endmodule

module hbdeword (
    input  wire        i_clk,
    input  wire        i_reset,
    input  wire        i_stb,
    input  wire [33:0] i_word,
    output wire        o_dw_busy,
    output wire        o_dw_stb,
    output wire [4:0]  o_dw_bits,
    input  wire        i_tx_busy
);
    bb_hbdeword u_bb (
        .i_clk     (i_clk),
        .i_reset   (i_reset),
        .i_stb     (i_stb),
        .i_word    (i_word),
        .o_dw_busy (o_dw_busy),
        .o_dw_stb  (o_dw_stb),
        .o_dw_bits (o_dw_bits),
        .i_tx_busy (i_tx_busy)
    );
endmodule

(* blackbox *)
module bb_hbgenhex (
    input  wire       i_clk,
    input  wire       i_reset,
    input  wire       i_stb,
    input  wire [4:0] i_bits,
    output wire       o_gx_busy,
    output wire       o_gx_stb,
    output wire [6:0] o_gx_char,
    input  wire       i_busy
);
endmodule

module hbgenhex (
    input  wire       i_clk,
    input  wire       i_reset,
    input  wire       i_stb,
    input  wire [4:0] i_bits,
    output wire       o_gx_busy,
    output wire       o_gx_stb,
    output wire [6:0] o_gx_char,
    input  wire       i_busy
);
    bb_hbgenhex u_bb (
        .i_clk     (i_clk),
        .i_reset   (i_reset),
        .i_stb     (i_stb),
        .i_bits    (i_bits),
        .o_gx_busy (o_gx_busy),
        .o_gx_stb  (o_gx_stb),
        .o_gx_char (o_gx_char),
        .i_busy    (i_busy)
    );
endmodule

(* blackbox *)
module bb_hbnewline (
    input  wire       i_clk,
    input  wire       i_reset,
    input  wire       i_stb,
    input  wire [6:0] i_byte,
    output wire       o_nl_busy,
    output wire       o_nl_stb,
    output wire [6:0] o_nl_byte,
    input  wire       i_busy
);
endmodule

module hbnewline (
    input  wire       i_clk,
    input  wire       i_reset,
    input  wire       i_stb,
    input  wire [6:0] i_byte,
    output wire       o_nl_busy,
    output wire       o_nl_stb,
    output wire [6:0] o_nl_byte,
    input  wire       i_busy
);
    bb_hbnewline u_bb (
        .i_clk     (i_clk),
        .i_reset   (i_reset),
        .i_stb     (i_stb),
        .i_byte    (i_byte),
        .o_nl_busy (o_nl_busy),
        .o_nl_stb  (o_nl_stb),
        .o_nl_byte (o_nl_byte),
        .i_busy    (i_busy)
    );
endmodule

`default_nettype wire
"""


def _top_stubs_vhdl():
    return """\
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity rxuartlite is
    generic (
        TIMER_BITS      : integer range 3 to 24 := 10;
        CLOCKS_PER_BAUD : integer range 4 to 16777215 := 868
    );
    port (
        i_clk     : in  std_logic;
        i_reset   : in  std_logic;
        i_uart_rx : in  std_logic;
        o_wr      : out std_logic;
        o_data    : out std_logic_vector(7 downto 0)
    );
end entity rxuartlite;

architecture rtl of rxuartlite is
    component bb_rxuartlite is
        port (
            p_timer_bits      : in  std_logic_vector(31 downto 0);
            p_clocks_per_baud : in  std_logic_vector(31 downto 0);
            i_clk             : in  std_logic;
            i_reset           : in  std_logic;
            i_uart_rx         : in  std_logic;
            o_wr              : out std_logic;
            o_data            : out std_logic_vector(7 downto 0)
        );
    end component bb_rxuartlite;
    attribute syn_black_box : boolean;
    attribute syn_black_box of bb_rxuartlite : component is true;
    signal w_tb  : std_logic_vector(31 downto 0);
    signal w_cpb : std_logic_vector(31 downto 0);
begin
    w_tb  <= std_logic_vector(to_unsigned(TIMER_BITS, 32));
    w_cpb <= std_logic_vector(to_unsigned(CLOCKS_PER_BAUD, 32));
    u_bb : bb_rxuartlite
        port map (
            p_timer_bits      => w_tb,
            p_clocks_per_baud => w_cpb,
            i_clk             => i_clk,
            i_reset           => i_reset,
            i_uart_rx         => i_uart_rx,
            o_wr              => o_wr,
            o_data            => o_data
        );
end architecture rtl;

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity txuartlite is
    generic (
        TIMING_BITS     : integer range 3 to 24 := 24;
        CLOCKS_PER_BAUD : integer range 4 to 16777215 := 8
    );
    port (
        i_clk     : in  std_logic;
        i_reset   : in  std_logic;
        i_wr      : in  std_logic;
        i_data    : in  std_logic_vector(7 downto 0);
        o_uart_tx : out std_logic;
        o_busy    : out std_logic
    );
end entity txuartlite;

architecture rtl of txuartlite is
    component bb_txuartlite is
        port (
            p_timing_bits     : in  std_logic_vector(31 downto 0);
            p_clocks_per_baud : in  std_logic_vector(31 downto 0);
            i_clk             : in  std_logic;
            i_reset           : in  std_logic;
            i_wr              : in  std_logic;
            i_data            : in  std_logic_vector(7 downto 0);
            o_uart_tx         : out std_logic;
            o_busy            : out std_logic
        );
    end component bb_txuartlite;
    attribute syn_black_box : boolean;
    attribute syn_black_box of bb_txuartlite : component is true;
    signal w_tb  : std_logic_vector(31 downto 0);
    signal w_cpb : std_logic_vector(31 downto 0);
begin
    w_tb  <= std_logic_vector(to_unsigned(TIMING_BITS, 32));
    w_cpb <= std_logic_vector(to_unsigned(CLOCKS_PER_BAUD, 32));
    u_bb : bb_txuartlite
        port map (
            p_timing_bits     => w_tb,
            p_clocks_per_baud => w_cpb,
            i_clk             => i_clk,
            i_reset           => i_reset,
            i_wr              => i_wr,
            i_data            => i_data,
            o_uart_tx         => o_uart_tx,
            o_busy            => o_busy
        );
end architecture rtl;

library ieee;
use ieee.std_logic_1164.all;

entity hbdechex is
    port (
        i_clk     : in  std_logic;
        i_stb     : in  std_logic;
        i_byte    : in  std_logic_vector(7 downto 0);
        o_dh_stb  : out std_logic;
        o_reset   : out std_logic;
        o_dh_bits : out std_logic_vector(4 downto 0)
    );
end entity hbdechex;

architecture rtl of hbdechex is
    component bb_hbdechex is
        port (
            i_clk     : in  std_logic;
            i_stb     : in  std_logic;
            i_byte    : in  std_logic_vector(7 downto 0);
            o_dh_stb  : out std_logic;
            o_reset   : out std_logic;
            o_dh_bits : out std_logic_vector(4 downto 0)
        );
    end component bb_hbdechex;
    attribute syn_black_box : boolean;
    attribute syn_black_box of bb_hbdechex : component is true;
begin
    u_bb : bb_hbdechex
        port map (
            i_clk     => i_clk,
            i_stb     => i_stb,
            i_byte    => i_byte,
            o_dh_stb  => o_dh_stb,
            o_reset   => o_reset,
            o_dh_bits => o_dh_bits
        );
end architecture rtl;

library ieee;
use ieee.std_logic_1164.all;

entity hbpack is
    port (
        i_clk      : in  std_logic;
        i_reset    : in  std_logic;
        i_stb      : in  std_logic;
        i_bits     : in  std_logic_vector(4 downto 0);
        o_pck_stb  : out std_logic;
        o_pck_word : out std_logic_vector(33 downto 0)
    );
end entity hbpack;

architecture rtl of hbpack is
    component bb_hbpack is
        port (
            i_clk      : in  std_logic;
            i_reset    : in  std_logic;
            i_stb      : in  std_logic;
            i_bits     : in  std_logic_vector(4 downto 0);
            o_pck_stb  : out std_logic;
            o_pck_word : out std_logic_vector(33 downto 0)
        );
    end component bb_hbpack;
    attribute syn_black_box : boolean;
    attribute syn_black_box of bb_hbpack : component is true;
begin
    u_bb : bb_hbpack
        port map (
            i_clk      => i_clk,
            i_reset    => i_reset,
            i_stb      => i_stb,
            i_bits     => i_bits,
            o_pck_stb  => o_pck_stb,
            o_pck_word => o_pck_word
        );
end architecture rtl;

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity hbauto is
    generic (
        MAX_SCAN : positive range 1 to 256 := 16;
        SCAN_AW  : positive range 1 to 8   := 4
    );
    port (
        i_clk       : in  std_logic;
        i_reset     : in  std_logic;
        i_cmd_stb   : in  std_logic;
        i_cmd_word  : in  std_logic_vector(33 downto 0);
        o_cmd_stb   : out std_logic;
        o_cmd_word  : out std_logic_vector(33 downto 0);
        i_exec_busy : in  std_logic;
        i_rsp_stb   : in  std_logic;
        i_rsp_word  : in  std_logic_vector(33 downto 0);
        i_int_busy  : in  std_logic;
        i_idl_busy  : in  std_logic
    );
end entity hbauto;

architecture rtl of hbauto is
    component bb_hbauto is
        port (
            p_max_scan  : in  std_logic_vector(31 downto 0);
            p_scan_aw   : in  std_logic_vector(31 downto 0);
            i_clk       : in  std_logic;
            i_reset     : in  std_logic;
            i_cmd_stb   : in  std_logic;
            i_cmd_word  : in  std_logic_vector(33 downto 0);
            o_cmd_stb   : out std_logic;
            o_cmd_word  : out std_logic_vector(33 downto 0);
            i_exec_busy : in  std_logic;
            i_rsp_stb   : in  std_logic;
            i_rsp_word  : in  std_logic_vector(33 downto 0);
            i_int_busy  : in  std_logic;
            i_idl_busy  : in  std_logic
        );
    end component bb_hbauto;
    attribute syn_black_box : boolean;
    attribute syn_black_box of bb_hbauto : component is true;
    signal w_ms : std_logic_vector(31 downto 0);
    signal w_aw : std_logic_vector(31 downto 0);
begin
    w_ms <= std_logic_vector(to_unsigned(MAX_SCAN, 32));
    w_aw <= std_logic_vector(to_unsigned(SCAN_AW, 32));
    u_bb : bb_hbauto
        port map (
            p_max_scan  => w_ms,
            p_scan_aw   => w_aw,
            i_clk       => i_clk,
            i_reset     => i_reset,
            i_cmd_stb   => i_cmd_stb,
            i_cmd_word  => i_cmd_word,
            o_cmd_stb   => o_cmd_stb,
            o_cmd_word  => o_cmd_word,
            i_exec_busy => i_exec_busy,
            i_rsp_stb   => i_rsp_stb,
            i_rsp_word  => i_rsp_word,
            i_int_busy  => i_int_busy,
            i_idl_busy  => i_idl_busy
        );
end architecture rtl;

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity hbexecaxi is
    generic (
        ADDRESS_WIDTH : integer range 2 to 30 := 30;
        OPT_LOWPOWER  : boolean := false
    );
    port (
        i_clk         : in  std_logic;
        i_reset       : in  std_logic;
        i_cmd_stb     : in  std_logic;
        i_cmd_word    : in  std_logic_vector(33 downto 0);
        o_cmd_busy    : out std_logic;
        o_rsp_stb     : out std_logic;
        o_rsp_word    : out std_logic_vector(33 downto 0);
        M_AXI_AWVALID : out std_logic;
        M_AXI_AWREADY : in  std_logic;
        M_AXI_AWADDR  : out std_logic_vector(ADDRESS_WIDTH + 1 downto 0);
        M_AXI_AWPROT  : out std_logic_vector(2 downto 0);
        M_AXI_WVALID  : out std_logic;
        M_AXI_WREADY  : in  std_logic;
        M_AXI_WDATA   : out std_logic_vector(31 downto 0);
        M_AXI_WSTRB   : out std_logic_vector(3 downto 0);
        M_AXI_BVALID  : in  std_logic;
        M_AXI_BREADY  : out std_logic;
        M_AXI_BRESP   : in  std_logic_vector(1 downto 0);
        M_AXI_ARVALID : out std_logic;
        M_AXI_ARREADY : in  std_logic;
        M_AXI_ARADDR  : out std_logic_vector(ADDRESS_WIDTH + 1 downto 0);
        M_AXI_ARPROT  : out std_logic_vector(2 downto 0);
        M_AXI_RVALID  : in  std_logic;
        M_AXI_RREADY  : out std_logic;
        M_AXI_RDATA   : in  std_logic_vector(31 downto 0);
        M_AXI_RRESP   : in  std_logic_vector(1 downto 0)
    );
end entity hbexecaxi;

architecture rtl of hbexecaxi is
    component bb_hbexecaxi is
        port (
            p_address_width : in  std_logic_vector(31 downto 0);
            p_opt_lowpower  : in  std_logic;
            i_clk           : in  std_logic;
            i_reset         : in  std_logic;
            i_cmd_stb       : in  std_logic;
            i_cmd_word      : in  std_logic_vector(33 downto 0);
            o_cmd_busy      : out std_logic;
            o_rsp_stb       : out std_logic;
            o_rsp_word      : out std_logic_vector(33 downto 0);
            m_axi_awvalid   : out std_logic;
            m_axi_awready   : in  std_logic;
            m_axi_awaddr    : out std_logic_vector(ADDRESS_WIDTH + 1 downto 0);
            m_axi_awprot    : out std_logic_vector(2 downto 0);
            m_axi_wvalid    : out std_logic;
            m_axi_wready    : in  std_logic;
            m_axi_wdata     : out std_logic_vector(31 downto 0);
            m_axi_wstrb     : out std_logic_vector(3 downto 0);
            m_axi_bvalid    : in  std_logic;
            m_axi_bready    : out std_logic;
            m_axi_bresp     : in  std_logic_vector(1 downto 0);
            m_axi_arvalid   : out std_logic;
            m_axi_arready   : in  std_logic;
            m_axi_araddr    : out std_logic_vector(ADDRESS_WIDTH + 1 downto 0);
            m_axi_arprot    : out std_logic_vector(2 downto 0);
            m_axi_rvalid    : in  std_logic;
            m_axi_rready    : out std_logic;
            m_axi_rdata     : in  std_logic_vector(31 downto 0);
            m_axi_rresp     : in  std_logic_vector(1 downto 0)
        );
    end component bb_hbexecaxi;
    attribute syn_black_box : boolean;
    attribute syn_black_box of bb_hbexecaxi : component is true;
    signal w_aw : std_logic_vector(31 downto 0);
    signal w_lp : std_logic;
begin
    w_aw <= std_logic_vector(to_unsigned(ADDRESS_WIDTH, 32));
    w_lp <= '1' when OPT_LOWPOWER else '0';
    u_bb : bb_hbexecaxi
        port map (
            p_address_width => w_aw,
            p_opt_lowpower  => w_lp,
            i_clk           => i_clk,
            i_reset         => i_reset,
            i_cmd_stb       => i_cmd_stb,
            i_cmd_word      => i_cmd_word,
            o_cmd_busy      => o_cmd_busy,
            o_rsp_stb       => o_rsp_stb,
            o_rsp_word      => o_rsp_word,
            m_axi_awvalid   => M_AXI_AWVALID,
            m_axi_awready   => M_AXI_AWREADY,
            m_axi_awaddr    => M_AXI_AWADDR,
            m_axi_awprot    => M_AXI_AWPROT,
            m_axi_wvalid    => M_AXI_WVALID,
            m_axi_wready    => M_AXI_WREADY,
            m_axi_wdata     => M_AXI_WDATA,
            m_axi_wstrb     => M_AXI_WSTRB,
            m_axi_bvalid    => M_AXI_BVALID,
            m_axi_bready    => M_AXI_BREADY,
            m_axi_bresp     => M_AXI_BRESP,
            m_axi_arvalid   => M_AXI_ARVALID,
            m_axi_arready   => M_AXI_ARREADY,
            m_axi_araddr    => M_AXI_ARADDR,
            m_axi_arprot    => M_AXI_ARPROT,
            m_axi_rvalid    => M_AXI_RVALID,
            m_axi_rready    => M_AXI_RREADY,
            m_axi_rdata     => M_AXI_RDATA,
            m_axi_rresp     => M_AXI_RRESP
        );
end architecture rtl;

library ieee;
use ieee.std_logic_1164.all;

entity hbints is
    port (
        i_clk       : in  std_logic;
        i_reset     : in  std_logic;
        i_interrupt : in  std_logic;
        i_stb       : in  std_logic;
        i_word      : in  std_logic_vector(33 downto 0);
        o_int_busy  : out std_logic;
        o_int_stb   : out std_logic;
        o_int_word  : out std_logic_vector(33 downto 0);
        i_busy      : in  std_logic
    );
end entity hbints;

architecture rtl of hbints is
    component bb_hbints is
        port (
            i_clk       : in  std_logic;
            i_reset     : in  std_logic;
            i_interrupt : in  std_logic;
            i_stb       : in  std_logic;
            i_word      : in  std_logic_vector(33 downto 0);
            o_int_busy  : out std_logic;
            o_int_stb   : out std_logic;
            o_int_word  : out std_logic_vector(33 downto 0);
            i_busy      : in  std_logic
        );
    end component bb_hbints;
    attribute syn_black_box : boolean;
    attribute syn_black_box of bb_hbints : component is true;
begin
    u_bb : bb_hbints
        port map (
            i_clk       => i_clk,
            i_reset     => i_reset,
            i_interrupt => i_interrupt,
            i_stb       => i_stb,
            i_word      => i_word,
            o_int_busy  => o_int_busy,
            o_int_stb   => o_int_stb,
            o_int_word  => o_int_word,
            i_busy      => i_busy
        );
end architecture rtl;

library ieee;
use ieee.std_logic_1164.all;

entity hbidle is
    port (
        i_clk      : in  std_logic;
        i_reset    : in  std_logic;
        i_cmd_stb  : in  std_logic;
        i_cmd_word : in  std_logic_vector(33 downto 0);
        o_idl_busy : out std_logic;
        o_idl_stb  : out std_logic;
        o_idl_word : out std_logic_vector(33 downto 0);
        i_busy     : in  std_logic
    );
end entity hbidle;

architecture rtl of hbidle is
    component bb_hbidle is
        port (
            i_clk      : in  std_logic;
            i_reset    : in  std_logic;
            i_cmd_stb  : in  std_logic;
            i_cmd_word : in  std_logic_vector(33 downto 0);
            o_idl_busy : out std_logic;
            o_idl_stb  : out std_logic;
            o_idl_word : out std_logic_vector(33 downto 0);
            i_busy     : in  std_logic
        );
    end component bb_hbidle;
    attribute syn_black_box : boolean;
    attribute syn_black_box of bb_hbidle : component is true;
begin
    u_bb : bb_hbidle
        port map (
            i_clk      => i_clk,
            i_reset    => i_reset,
            i_cmd_stb  => i_cmd_stb,
            i_cmd_word => i_cmd_word,
            o_idl_busy => o_idl_busy,
            o_idl_stb  => o_idl_stb,
            o_idl_word => o_idl_word,
            i_busy     => i_busy
        );
end architecture rtl;

library ieee;
use ieee.std_logic_1164.all;

entity hbdeword is
    port (
        i_clk     : in  std_logic;
        i_reset   : in  std_logic;
        i_stb     : in  std_logic;
        i_word    : in  std_logic_vector(33 downto 0);
        o_dw_busy : out std_logic;
        o_dw_stb  : out std_logic;
        o_dw_bits : out std_logic_vector(4 downto 0);
        i_tx_busy : in  std_logic
    );
end entity hbdeword;

architecture rtl of hbdeword is
    component bb_hbdeword is
        port (
            i_clk     : in  std_logic;
            i_reset   : in  std_logic;
            i_stb     : in  std_logic;
            i_word    : in  std_logic_vector(33 downto 0);
            o_dw_busy : out std_logic;
            o_dw_stb  : out std_logic;
            o_dw_bits : out std_logic_vector(4 downto 0);
            i_tx_busy : in  std_logic
        );
    end component bb_hbdeword;
    attribute syn_black_box : boolean;
    attribute syn_black_box of bb_hbdeword : component is true;
begin
    u_bb : bb_hbdeword
        port map (
            i_clk     => i_clk,
            i_reset   => i_reset,
            i_stb     => i_stb,
            i_word    => i_word,
            o_dw_busy => o_dw_busy,
            o_dw_stb  => o_dw_stb,
            o_dw_bits => o_dw_bits,
            i_tx_busy => i_tx_busy
        );
end architecture rtl;

library ieee;
use ieee.std_logic_1164.all;

entity hbgenhex is
    port (
        i_clk     : in  std_logic;
        i_reset   : in  std_logic;
        i_stb     : in  std_logic;
        i_bits    : in  std_logic_vector(4 downto 0);
        o_gx_busy : out std_logic;
        o_gx_stb  : out std_logic;
        o_gx_char : out std_logic_vector(6 downto 0);
        i_busy    : in  std_logic
    );
end entity hbgenhex;

architecture rtl of hbgenhex is
    component bb_hbgenhex is
        port (
            i_clk     : in  std_logic;
            i_reset   : in  std_logic;
            i_stb     : in  std_logic;
            i_bits    : in  std_logic_vector(4 downto 0);
            o_gx_busy : out std_logic;
            o_gx_stb  : out std_logic;
            o_gx_char : out std_logic_vector(6 downto 0);
            i_busy    : in  std_logic
        );
    end component bb_hbgenhex;
    attribute syn_black_box : boolean;
    attribute syn_black_box of bb_hbgenhex : component is true;
begin
    u_bb : bb_hbgenhex
        port map (
            i_clk     => i_clk,
            i_reset   => i_reset,
            i_stb     => i_stb,
            i_bits    => i_bits,
            o_gx_busy => o_gx_busy,
            o_gx_stb  => o_gx_stb,
            o_gx_char => o_gx_char,
            i_busy    => i_busy
        );
end architecture rtl;

library ieee;
use ieee.std_logic_1164.all;

entity hbnewline is
    port (
        i_clk     : in  std_logic;
        i_reset   : in  std_logic;
        i_stb     : in  std_logic;
        i_byte    : in  std_logic_vector(6 downto 0);
        o_nl_busy : out std_logic;
        o_nl_stb  : out std_logic;
        o_nl_byte : out std_logic_vector(6 downto 0);
        i_busy    : in  std_logic
    );
end entity hbnewline;

architecture rtl of hbnewline is
    component bb_hbnewline is
        port (
            i_clk     : in  std_logic;
            i_reset   : in  std_logic;
            i_stb     : in  std_logic;
            i_byte    : in  std_logic_vector(6 downto 0);
            o_nl_busy : out std_logic;
            o_nl_stb  : out std_logic;
            o_nl_byte : out std_logic_vector(6 downto 0);
            i_busy    : in  std_logic
        );
    end component bb_hbnewline;
    attribute syn_black_box : boolean;
    attribute syn_black_box of bb_hbnewline : component is true;
begin
    u_bb : bb_hbnewline
        port map (
            i_clk     => i_clk,
            i_reset   => i_reset,
            i_stb     => i_stb,
            i_byte    => i_byte,
            o_nl_busy => o_nl_busy,
            o_nl_stb  => o_nl_stb,
            o_nl_byte => o_nl_byte,
            i_busy    => i_busy
        );
end architecture rtl;
"""


def _pk_stub_verilog():
    return """\
`default_nettype none

(* blackbox *)
module bb_hexbus_axil_top #(
    parameter integer C_AXI_ADDR_WIDTH = 32
) (
    input  wire [31:0]                 p_CLK_FREQ_HZ,
    input  wire [31:0]                 p_BAUD_RATE,
    input  wire [31:0]                 p_C_AXI_ADDR_WIDTH,
    input  wire                        S_AXI_ACLK,
    input  wire                        S_AXI_ARESETN,
    input  wire                        i_uart_rx,
    output wire                        o_uart_tx,
    input  wire                        i_interrupt,
    output wire                        M_AXI_AWVALID,
    input  wire                        M_AXI_AWREADY,
    output wire [C_AXI_ADDR_WIDTH-1:0] M_AXI_AWADDR,
    output wire [2:0]                  M_AXI_AWPROT,
    output wire                        M_AXI_WVALID,
    input  wire                        M_AXI_WREADY,
    output wire [31:0]                 M_AXI_WDATA,
    output wire [3:0]                  M_AXI_WSTRB,
    input  wire                        M_AXI_BVALID,
    output wire                        M_AXI_BREADY,
    input  wire [1:0]                  M_AXI_BRESP,
    output wire                        M_AXI_ARVALID,
    input  wire                        M_AXI_ARREADY,
    output wire [C_AXI_ADDR_WIDTH-1:0] M_AXI_ARADDR,
    output wire [2:0]                  M_AXI_ARPROT,
    input  wire                        M_AXI_RVALID,
    output wire                        M_AXI_RREADY,
    input  wire [31:0]                 M_AXI_RDATA,
    input  wire [1:0]                  M_AXI_RRESP,
    output wire [7:0]                  M_AXI_AWLEN,
    output wire [2:0]                  M_AXI_AWSIZE,
    output wire [1:0]                  M_AXI_AWBURST,
    output wire                        M_AXI_WLAST,
    output wire [7:0]                  M_AXI_ARLEN,
    output wire [2:0]                  M_AXI_ARSIZE,
    output wire [1:0]                  M_AXI_ARBURST
);
endmodule

module hexbus_axil_top #(
    parameter integer CLK_FREQ_HZ = 50000000,
    parameter integer BAUD_RATE = 115200,
    parameter integer C_AXI_ADDR_WIDTH = 32
) (
    input  wire                        S_AXI_ACLK,
    input  wire                        S_AXI_ARESETN,
    input  wire                        i_uart_rx,
    output wire                        o_uart_tx,
    input  wire                        i_interrupt,
    output wire                        M_AXI_AWVALID,
    input  wire                        M_AXI_AWREADY,
    output wire [C_AXI_ADDR_WIDTH-1:0] M_AXI_AWADDR,
    output wire [2:0]                  M_AXI_AWPROT,
    output wire                        M_AXI_WVALID,
    input  wire                        M_AXI_WREADY,
    output wire [31:0]                 M_AXI_WDATA,
    output wire [3:0]                  M_AXI_WSTRB,
    input  wire                        M_AXI_BVALID,
    output wire                        M_AXI_BREADY,
    input  wire [1:0]                  M_AXI_BRESP,
    output wire                        M_AXI_ARVALID,
    input  wire                        M_AXI_ARREADY,
    output wire [C_AXI_ADDR_WIDTH-1:0] M_AXI_ARADDR,
    output wire [2:0]                  M_AXI_ARPROT,
    input  wire                        M_AXI_RVALID,
    output wire                        M_AXI_RREADY,
    input  wire [31:0]                 M_AXI_RDATA,
    input  wire [1:0]                  M_AXI_RRESP,
    output wire [7:0]                  M_AXI_AWLEN,
    output wire [2:0]                  M_AXI_AWSIZE,
    output wire [1:0]                  M_AXI_AWBURST,
    output wire                        M_AXI_WLAST,
    output wire [7:0]                  M_AXI_ARLEN,
    output wire [2:0]                  M_AXI_ARSIZE,
    output wire [1:0]                  M_AXI_ARBURST
);
    wire [31:0] w_clk = CLK_FREQ_HZ;
    wire [31:0] w_bd  = BAUD_RATE;
    wire [31:0] w_aw  = C_AXI_ADDR_WIDTH;
    bb_hexbus_axil_top #(.C_AXI_ADDR_WIDTH(C_AXI_ADDR_WIDTH)) u_bb (
        .p_CLK_FREQ_HZ      (w_clk),
        .p_BAUD_RATE        (w_bd),
        .p_C_AXI_ADDR_WIDTH (w_aw),
        .S_AXI_ACLK         (S_AXI_ACLK),
        .S_AXI_ARESETN      (S_AXI_ARESETN),
        .i_uart_rx          (i_uart_rx),
        .o_uart_tx          (o_uart_tx),
        .i_interrupt        (i_interrupt),
        .M_AXI_AWVALID      (M_AXI_AWVALID),
        .M_AXI_AWREADY      (M_AXI_AWREADY),
        .M_AXI_AWADDR       (M_AXI_AWADDR),
        .M_AXI_AWPROT       (M_AXI_AWPROT),
        .M_AXI_WVALID       (M_AXI_WVALID),
        .M_AXI_WREADY       (M_AXI_WREADY),
        .M_AXI_WDATA        (M_AXI_WDATA),
        .M_AXI_WSTRB        (M_AXI_WSTRB),
        .M_AXI_BVALID       (M_AXI_BVALID),
        .M_AXI_BREADY       (M_AXI_BREADY),
        .M_AXI_BRESP        (M_AXI_BRESP),
        .M_AXI_ARVALID      (M_AXI_ARVALID),
        .M_AXI_ARREADY      (M_AXI_ARREADY),
        .M_AXI_ARADDR       (M_AXI_ARADDR),
        .M_AXI_ARPROT       (M_AXI_ARPROT),
        .M_AXI_RVALID       (M_AXI_RVALID),
        .M_AXI_RREADY       (M_AXI_RREADY),
        .M_AXI_RDATA        (M_AXI_RDATA),
        .M_AXI_RRESP        (M_AXI_RRESP),
        .M_AXI_AWLEN        (M_AXI_AWLEN),
        .M_AXI_AWSIZE       (M_AXI_AWSIZE),
        .M_AXI_AWBURST      (M_AXI_AWBURST),
        .M_AXI_WLAST        (M_AXI_WLAST),
        .M_AXI_ARLEN        (M_AXI_ARLEN),
        .M_AXI_ARSIZE       (M_AXI_ARSIZE),
        .M_AXI_ARBURST      (M_AXI_ARBURST)
    );
endmodule

`default_nettype wire
"""


def _pk_stub_vhdl():
    return """\
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity hexbus_axil_top is
    generic (
        CLK_FREQ_HZ      : positive := 50000000;
        BAUD_RATE        : positive := 115200;
        C_AXI_ADDR_WIDTH : integer range 8 to 32 := 32
    );
    port (
        S_AXI_ACLK    : in  std_logic;
        S_AXI_ARESETN : in  std_logic;
        i_uart_rx     : in  std_logic;
        o_uart_tx     : out std_logic;
        i_interrupt   : in  std_logic;
        M_AXI_AWVALID : out std_logic;
        M_AXI_AWREADY : in  std_logic;
        M_AXI_AWADDR  : out std_logic_vector(C_AXI_ADDR_WIDTH - 1 downto 0);
        M_AXI_AWPROT  : out std_logic_vector(2 downto 0);
        M_AXI_WVALID  : out std_logic;
        M_AXI_WREADY  : in  std_logic;
        M_AXI_WDATA   : out std_logic_vector(31 downto 0);
        M_AXI_WSTRB   : out std_logic_vector(3 downto 0);
        M_AXI_BVALID  : in  std_logic;
        M_AXI_BREADY  : out std_logic;
        M_AXI_BRESP   : in  std_logic_vector(1 downto 0);
        M_AXI_ARVALID : out std_logic;
        M_AXI_ARREADY : in  std_logic;
        M_AXI_ARADDR  : out std_logic_vector(C_AXI_ADDR_WIDTH - 1 downto 0);
        M_AXI_ARPROT  : out std_logic_vector(2 downto 0);
        M_AXI_RVALID  : in  std_logic;
        M_AXI_RREADY  : out std_logic;
        M_AXI_RDATA   : in  std_logic_vector(31 downto 0);
        M_AXI_RRESP   : in  std_logic_vector(1 downto 0);
        M_AXI_AWLEN   : out std_logic_vector(7 downto 0);
        M_AXI_AWSIZE  : out std_logic_vector(2 downto 0);
        M_AXI_AWBURST : out std_logic_vector(1 downto 0);
        M_AXI_WLAST   : out std_logic;
        M_AXI_ARLEN   : out std_logic_vector(7 downto 0);
        M_AXI_ARSIZE  : out std_logic_vector(2 downto 0);
        M_AXI_ARBURST : out std_logic_vector(1 downto 0)
    );
end entity hexbus_axil_top;

architecture rtl of hexbus_axil_top is
    component bb_hexbus_axil_top is
        port (
            p_clk_freq_hz      : in  std_logic_vector(31 downto 0);
            p_baud_rate        : in  std_logic_vector(31 downto 0);
            p_c_axi_addr_width : in  std_logic_vector(31 downto 0);
            s_axi_aclk         : in  std_logic;
            s_axi_aresetn      : in  std_logic;
            i_uart_rx          : in  std_logic;
            o_uart_tx          : out std_logic;
            i_interrupt        : in  std_logic;
            m_axi_awvalid      : out std_logic;
            m_axi_awready      : in  std_logic;
            m_axi_awaddr       : out std_logic_vector(C_AXI_ADDR_WIDTH - 1 downto 0);
            m_axi_awprot       : out std_logic_vector(2 downto 0);
            m_axi_wvalid       : out std_logic;
            m_axi_wready       : in  std_logic;
            m_axi_wdata        : out std_logic_vector(31 downto 0);
            m_axi_wstrb        : out std_logic_vector(3 downto 0);
            m_axi_bvalid       : in  std_logic;
            m_axi_bready       : out std_logic;
            m_axi_bresp        : in  std_logic_vector(1 downto 0);
            m_axi_arvalid      : out std_logic;
            m_axi_arready      : in  std_logic;
            m_axi_araddr       : out std_logic_vector(C_AXI_ADDR_WIDTH - 1 downto 0);
            m_axi_arprot       : out std_logic_vector(2 downto 0);
            m_axi_rvalid       : in  std_logic;
            m_axi_rready       : out std_logic;
            m_axi_rdata        : in  std_logic_vector(31 downto 0);
            m_axi_rresp        : in  std_logic_vector(1 downto 0);
            m_axi_awlen        : out std_logic_vector(7 downto 0);
            m_axi_awsize       : out std_logic_vector(2 downto 0);
            m_axi_awburst      : out std_logic_vector(1 downto 0);
            m_axi_wlast        : out std_logic;
            m_axi_arlen        : out std_logic_vector(7 downto 0);
            m_axi_arsize       : out std_logic_vector(2 downto 0);
            m_axi_arburst      : out std_logic_vector(1 downto 0)
        );
    end component bb_hexbus_axil_top;
    attribute syn_black_box : boolean;
    attribute syn_black_box of bb_hexbus_axil_top : component is true;
    signal w_clk : std_logic_vector(31 downto 0);
    signal w_bd  : std_logic_vector(31 downto 0);
    signal w_aw  : std_logic_vector(31 downto 0);
begin
    w_clk <= std_logic_vector(to_unsigned(CLK_FREQ_HZ, 32));
    w_bd  <= std_logic_vector(to_unsigned(BAUD_RATE, 32));
    w_aw  <= std_logic_vector(to_unsigned(C_AXI_ADDR_WIDTH, 32));
    u_bb : bb_hexbus_axil_top
        port map (
            p_clk_freq_hz      => w_clk,
            p_baud_rate        => w_bd,
            p_c_axi_addr_width => w_aw,
            s_axi_aclk         => S_AXI_ACLK,
            s_axi_aresetn      => S_AXI_ARESETN,
            i_uart_rx          => i_uart_rx,
            o_uart_tx          => o_uart_tx,
            i_interrupt        => i_interrupt,
            m_axi_awvalid      => M_AXI_AWVALID,
            m_axi_awready      => M_AXI_AWREADY,
            m_axi_awaddr       => M_AXI_AWADDR,
            m_axi_awprot       => M_AXI_AWPROT,
            m_axi_wvalid       => M_AXI_WVALID,
            m_axi_wready       => M_AXI_WREADY,
            m_axi_wdata        => M_AXI_WDATA,
            m_axi_wstrb        => M_AXI_WSTRB,
            m_axi_bvalid       => M_AXI_BVALID,
            m_axi_bready       => M_AXI_BREADY,
            m_axi_bresp        => M_AXI_BRESP,
            m_axi_arvalid      => M_AXI_ARVALID,
            m_axi_arready      => M_AXI_ARREADY,
            m_axi_araddr       => M_AXI_ARADDR,
            m_axi_arprot       => M_AXI_ARPROT,
            m_axi_rvalid       => M_AXI_RVALID,
            m_axi_rready       => M_AXI_RREADY,
            m_axi_rdata        => M_AXI_RDATA,
            m_axi_rresp        => M_AXI_RRESP,
            m_axi_awlen        => M_AXI_AWLEN,
            m_axi_awsize       => M_AXI_AWSIZE,
            m_axi_awburst      => M_AXI_AWBURST,
            m_axi_wlast        => M_AXI_WLAST,
            m_axi_arlen        => M_AXI_ARLEN,
            m_axi_arsize       => M_AXI_ARSIZE,
            m_axi_arburst      => M_AXI_ARBURST
        );
end architecture rtl;
"""


def _promote_blackboxes(raw_json_path, cut_json_path, top, new_top):
    """Promote every `bb_*` blackbox cell inside `top` to top-level cutpoint ports."""
    with open(raw_json_path, encoding="utf-8") as fh:
        data = json.load(fh)
    mod = data["modules"][top]
    for cname, cell in list(mod["cells"].items()):
        ctype = cell["type"]
        if not ctype.startswith("bb_"):
            continue
        for pname, pdir in cell["port_directions"].items():
            new_dir = "input" if pdir == "output" else "output"
            mod["ports"][f"{ctype}__{pname}"] = {
                "direction": new_dir,
                "bits": cell["connections"][pname],
            }
        del mod["cells"][cname]
    for mname in list(data["modules"]):
        if mname.startswith("bb_"):
            del data["modules"][mname]
    if new_top != top:
        data["modules"][new_top] = data["modules"].pop(top)
    with open(cut_json_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh)
    return data["modules"][new_top]["ports"]


def _lowercase_ports(ports):
    return {k.lower(): (info["direction"], len(info["bits"])) for k, info in ports.items()}


def _build_cut_miter(gold_ports, gate_ports):
    """Build Verilog miter comparing two cutpoint-promoted modules."""
    g_low = {k.lower(): (k, info) for k, info in gold_ports.items()}
    h_low = {k.lower(): (k, info) for k, info in gate_ports.items()}
    if _lowercase_ports(gold_ports) != _lowercase_ports(gate_ports):
        raise ValueError(f"Cutpoint port mismatch: gold={g_low.keys()} vs gate={h_low.keys()}")

    inputs, outputs = [], []
    for k_low, (g_name, info) in g_low.items():
        h_name = h_low[k_low][0]
        w = len(info["bits"])
        wspec = f"[{w - 1}:0] " if w > 1 else ""
        if info["direction"] == "input":
            inputs.append((k_low, g_name, h_name, wspec))
        else:
            outputs.append((k_low, g_name, h_name, wspec))

    lines = ["`default_nettype none", "", "module miter_top ("]
    lines.append(",\n".join(f"    input  wire {w}{k}" for k, _, _, w in inputs))
    lines += [");", ""]
    for k, _, _, w in outputs:
        lines.append(f"    wire {w}g_{k};")
        lines.append(f"    wire {w}h_{k};")
    lines.append("")
    lines.append("    gold u_gold (")
    lines.append(",\n".join(
        [f"        .{gn} ({k})" for k, gn, _, _ in inputs]
        + [f"        .{gn} (g_{k})" for k, gn, _, _ in outputs]
    ))
    lines.append("    );")
    lines.append("")
    lines.append("    gate u_gate (")
    lines.append(",\n".join(
        [f"        .{hn} ({k})" for k, _, hn, _ in inputs]
        + [f"        .{hn} (h_{k})" for k, _, hn, _ in outputs]
    ))
    lines.append("    );")
    lines.append("")
    lines.append("    always @(*) begin")
    for k, _, _, _ in outputs:
        lines.append(f"        assert (g_{k} === h_{k});")
    lines += ["    end", "", "endmodule", "`default_nettype wire", ""]
    return "\n".join(lines)


def check_top_compositional(
    params=None,
    *,
    vhdl_override=None,
    verilog_override=None,
    timeout=180,
):
    """Compositionally prove hexbus_axil_top.v == hexbus_axil_top.vhd via bb_* cutpoints."""
    params = params or {}
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="hb_top_comp_") as work:
        v_top = _copy_sources([verilog_override or _v_path("hexbus_axil_top")], work, "v")[0]
        vhd_top = _copy_sources([vhdl_override or _vhd_path("hexbus_axil_top")], work, "vhd")[0]
        with open(os.path.join(work, "stubs_v.v"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_top_stubs_verilog())
        with open(os.path.join(work, "stubs_vhd.vhd"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_top_stubs_vhdl())

        cp = hdlproof._chparams("hexbus_axil_top", params)
        cp_line = f"{cp}\n" if cp else ""
        ok, log = hdlproof.run_yosys(
            f"read_verilog -DSYNTHESIS stubs_v.v {v_top}\n"
            f"{cp_line}"
            f"prep -top hexbus_axil_top -flatten\n"
            f"opt_clean\n"
            f"write_json gold_raw.json\n",
            work,
            ghdl=False,
        )
        if not ok:
            return dict(ok=False, status="FAILED", bounded_depth=None,
                        engine="compositional", elapsed=time.monotonic() - t0, log=log)

        gen = hdlproof._generics(params)
        gen_part = f"{gen} " if gen else ""
        ok, log = hdlproof.run_yosys(
            f"ghdl --std=93c {gen_part}stubs_vhd.vhd {vhd_top} -e hexbus_axil_top\n"
            f"prep -top hexbus_axil_top -flatten\n"
            f"opt_clean\n"
            f"write_json gate_raw.json\n",
            work,
            ghdl=True,
        )
        if not ok:
            return dict(ok=False, status="FAILED", bounded_depth=None,
                        engine="compositional", elapsed=time.monotonic() - t0, log=log)

        try:
            g_ports = _promote_blackboxes(
                os.path.join(work, "gold_raw.json"),
                os.path.join(work, "gold_cut.json"),
                "hexbus_axil_top", "gold",
            )
            h_ports = _promote_blackboxes(
                os.path.join(work, "gate_raw.json"),
                os.path.join(work, "gate_cut.json"),
                "hexbus_axil_top", "gate",
            )
            miter_v = _build_cut_miter(g_ports, h_ports)
        except ValueError as exc:
            return dict(ok=False, status="FAILED", bounded_depth=None,
                        engine="compositional", elapsed=time.monotonic() - t0, log=str(exc))

        with open(os.path.join(work, "miter.v"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(miter_v)

        sby_txt = "\n".join([
            "[options]",
            "mode prove",
            "depth 1",
            "expect pass",
            "",
            "[engines]",
            "smtbmc yices",
            "",
            "[script]",
            "read_json gold_cut.json",
            "read_json gate_cut.json",
            "read_verilog -formal miter.v",
            "prep -top miter_top -flatten",
            "chformal -lower",
            "",
            "[files]",
            "gold_cut.json",
            "gate_cut.json",
            "miter.v",
            "",
        ])
        st, _, slog = _run_sby(sby_txt, work, name="comp", timeout=timeout)
        status = "PROVEN" if st == "PASS" else "FAILED"
        return dict(
            ok=status == "PROVEN",
            status=status,
            bounded_depth=None,
            engine="compositional (smtbmc yices)",
            elapsed=time.monotonic() - t0,
            log=slog,
        )


def _build_pk_vs_core_miter(core_ports, pk_ports, aw):
    """Build Verilog miter comparing direct hexbus_axil_top.vhd vs hexbus_axil_top_pk.vhd."""
    c_low = {k.lower(): (k, len(info["bits"]), info["direction"]) for k, info in core_ports.items()}
    p_low = {k.lower(): (k, len(info["bits"]), info["direction"]) for k, info in pk_ports.items()}

    # External inputs shared by both (cutpoint outputs + top inputs except MASTER_AXI_RSP)
    ext_in = []
    for k_low, (cname, w, d) in c_low.items():
        if d != "input":
            continue
        if k_low in ("m_axi_awready", "m_axi_wready", "m_axi_bresp", "m_axi_bvalid",
                     "m_axi_arready", "m_axi_rdata", "m_axi_rresp", "m_axi_rvalid"):
            continue
        assert k_low in p_low and p_low[k_low][1] == w and p_low[k_low][2] == "input", k_low
        ext_in.append((k_low, cname, p_low[k_low][0], w))

    # Cutpoint outputs (p_* + core inputs driven by wrapper) + non-AXI top outputs
    cmp_out = []
    for k_low, (cname, w, d) in c_low.items():
        if d != "output":
            continue
        if k_low.startswith("m_axi_") and k_low not in (
            "m_axi_awlen", "m_axi_awsize", "m_axi_awburst", "m_axi_wlast",
            "m_axi_arlen", "m_axi_arsize", "m_axi_arburst",
        ):
            continue
        assert k_low in p_low and p_low[k_low][1] == w and p_low[k_low][2] == "output", k_low
        cmp_out.append((k_low, cname, p_low[k_low][0], w))

    pad = 32 - aw
    aw32_c = f"c_m_axi_awaddr" if pad == 0 else f"{{{pad}'d0, c_m_axi_awaddr}}"
    ar32_c = f"c_m_axi_araddr" if pad == 0 else f"{{{pad}'d0, c_m_axi_araddr}}"

    lines = ["`default_nettype none", "", "module miter_top ("]
    decls = [f"    input  wire {f'[{w - 1}:0] ' if w > 1 else ''}{k}" for k, _, _, w in ext_in]
    decls.append("    input  wire [40:0] master_axi_rsp")
    lines.append(",\n".join(decls))
    lines += [");", ""]

    for k, _, _, w in cmp_out:
        ws = f"[{w - 1}:0] " if w > 1 else ""
        lines.append(f"    wire {ws}c_{k};")
        lines.append(f"    wire {ws}p_{k};")
    lines += [
        "    wire        c_m_axi_awvalid;",
        f"    wire [{aw - 1}:0] c_m_axi_awaddr;",
        "    wire [2:0]  c_m_axi_awprot;",
        "    wire        c_m_axi_wvalid;",
        "    wire [31:0] c_m_axi_wdata;",
        "    wire [3:0]  c_m_axi_wstrb;",
        "    wire        c_m_axi_bready;",
        "    wire        c_m_axi_arvalid;",
        f"    wire [{aw - 1}:0] c_m_axi_araddr;",
        "    wire [2:0]  c_m_axi_arprot;",
        "    wire        c_m_axi_rready;",
        "    wire [110:0] p_master_axi_req;",
        "",
        "    wire        c_m_axi_awready = master_axi_rsp[40];",
        "    wire        c_m_axi_wready  = master_axi_rsp[39];",
        "    wire [1:0]  c_m_axi_bresp   = master_axi_rsp[38:37];",
        "    wire        c_m_axi_bvalid  = master_axi_rsp[36];",
        "    wire        c_m_axi_arready = master_axi_rsp[35];",
        "    wire [31:0] c_m_axi_rdata   = master_axi_rsp[34:3];",
        "    wire [1:0]  c_m_axi_rresp   = master_axi_rsp[2:1];",
        "    wire        c_m_axi_rvalid  = master_axi_rsp[0];",
        "",
    ]

    axi_ports = (
        "m_axi_awvalid", "m_axi_awready", "m_axi_awaddr", "m_axi_awprot",
        "m_axi_wvalid", "m_axi_wready", "m_axi_wdata", "m_axi_wstrb",
        "m_axi_bvalid", "m_axi_bready", "m_axi_bresp",
        "m_axi_arvalid", "m_axi_arready", "m_axi_araddr", "m_axi_arprot",
        "m_axi_rvalid", "m_axi_rready", "m_axi_rdata", "m_axi_rresp",
    )
    c_conns = (
        [f"        .{cn} ({k})" for k, cn, _, _ in ext_in]
        + [f"        .{cn} (c_{k})" for k, cn, _, _ in cmp_out]
        + [f"        .{c_low[ap][0]} (c_{ap})" for ap in axi_ports]
    )
    p_conns = (
        [f"        .{pn} ({k})" for k, _, pn, _ in ext_in]
        + [f"        .{pn} (p_{k})" for k, _, pn, _ in cmp_out]
        + [
            f"        .{p_low['master_axi_req'][0]} (p_master_axi_req)",
            f"        .{p_low['master_axi_rsp'][0]} (master_axi_rsp)",
        ]
    )

    lines.append("    gold u_core (")
    lines.append(",\n".join(c_conns))
    lines.append("    );")
    lines.append("")
    lines.append("    gate u_pk (")
    lines.append(",\n".join(p_conns))
    lines.append("    );")
    lines.append("")
    lines.append(
        f"    wire [110:0] c_master_axi_req = {{{aw32_c}, c_m_axi_awprot, c_m_axi_awvalid, "
        f"c_m_axi_wdata, c_m_axi_wstrb, c_m_axi_wvalid, c_m_axi_bready, "
        f"{ar32_c}, c_m_axi_arprot, c_m_axi_arvalid, c_m_axi_rready}};"
    )
    lines.append("")
    lines.append("    always @(*) begin")
    lines.append("        assert (c_master_axi_req === p_master_axi_req);")
    for k, _, _, _ in cmp_out:
        lines.append(f"        assert (c_{k} === p_{k});")
    lines += ["    end", "", "endmodule", "`default_nettype wire", ""]
    return "\n".join(lines)


def check_pk_compositional(
    params=None,
    *,
    vs_verilog=True,
    pk_vhdl_override=None,
    timeout=180,
):
    """Compositionally prove hexbus_axil_top_pk.vhd via bb_hexbus_axil_top cutpoint."""
    params = params or {}
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="hb_pk_comp_") as work:
        vhd_pk = _copy_sources([pk_vhdl_override or _vhd_path("hexbus_axil_top_pk")], work, "vhdpk")[0]
        with open(os.path.join(work, "stub_top.vhd"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_pk_stub_vhdl())

        gen = hdlproof._generics(params)
        gen_part = f"{gen} " if gen else ""

        if vs_verilog:
            v_pk = _copy_sources([_v_path("hexbus_axil_top_pk")], work, "vpk")[0]
            with open(os.path.join(work, "stub_top.v"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(_pk_stub_verilog())
            ok, log = hdlproof.run_yosys(
                f"read_verilog -DSYNTHESIS stub_top.v {v_pk}\n"
                f"prep -top hexbus_axil_top_pk -flatten\n"
                f"opt_clean\n"
                f"write_json gold_raw.json\n",
                work,
                ghdl=False,
            )
            if not ok:
                return dict(ok=False, status="FAILED", bounded_depth=None,
                            engine="compositional", elapsed=time.monotonic() - t0, log=log)

            ok, log = hdlproof.run_yosys(
                f"ghdl --std=93c {gen_part}stub_top.vhd {vhd_pk} -e hexbus_axil_top_pk\n"
                f"prep -top hexbus_axil_top_pk -flatten\n"
                f"opt_clean\n"
                f"write_json gate_raw.json\n",
                work,
                ghdl=True,
            )
            if not ok:
                return dict(ok=False, status="FAILED", bounded_depth=None,
                            engine="compositional", elapsed=time.monotonic() - t0, log=log)

            try:
                g_ports = _promote_blackboxes(
                    os.path.join(work, "gold_raw.json"),
                    os.path.join(work, "gold_cut.json"),
                    "hexbus_axil_top_pk", "gold",
                )
                h_ports = _promote_blackboxes(
                    os.path.join(work, "gate_raw.json"),
                    os.path.join(work, "gate_cut.json"),
                    "hexbus_axil_top_pk", "gate",
                )
                miter_v = _build_cut_miter(g_ports, h_ports)
            except ValueError as exc:
                return dict(ok=False, status="FAILED", bounded_depth=None,
                            engine="compositional", elapsed=time.monotonic() - t0, log=str(exc))
            eng_label = "compositional vs .v (smtbmc yices)"
        else:
            ok, log = hdlproof.run_yosys(
                f"ghdl --std=93c {gen_part}stub_top.vhd -e hexbus_axil_top\n"
                f"prep -top hexbus_axil_top -flatten\n"
                f"opt_clean\n"
                f"write_json gold_raw.json\n",
                work,
                ghdl=True,
            )
            if not ok:
                return dict(ok=False, status="FAILED", bounded_depth=None,
                            engine="compositional", elapsed=time.monotonic() - t0, log=log)

            ok, log = hdlproof.run_yosys(
                f"ghdl --std=93c {gen_part}stub_top.vhd {vhd_pk} -e hexbus_axil_top_pk\n"
                f"prep -top hexbus_axil_top_pk -flatten\n"
                f"opt_clean\n"
                f"write_json gate_raw.json\n",
                work,
                ghdl=True,
            )
            if not ok:
                return dict(ok=False, status="FAILED", bounded_depth=None,
                            engine="compositional", elapsed=time.monotonic() - t0, log=log)

            g_ports = _promote_blackboxes(
                os.path.join(work, "gold_raw.json"),
                os.path.join(work, "gold_cut.json"),
                "hexbus_axil_top", "gold",
            )
            h_ports = _promote_blackboxes(
                os.path.join(work, "gate_raw.json"),
                os.path.join(work, "gate_cut.json"),
                "hexbus_axil_top_pk", "gate",
            )
            aw = params.get("C_AXI_ADDR_WIDTH", N(32))[0]
            miter_v = _build_pk_vs_core_miter(g_ports, h_ports, aw)
            eng_label = "compositional vs core.vhd (smtbmc yices)"

        with open(os.path.join(work, "miter.v"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(miter_v)

        sby_txt = "\n".join([
            "[options]",
            "mode prove",
            "depth 1",
            "expect pass",
            "",
            "[engines]",
            "smtbmc yices",
            "",
            "[script]",
            "read_json gold_cut.json",
            "read_json gate_cut.json",
            "read_verilog -formal miter.v",
            "prep -top miter_top -flatten",
            "chformal -lower",
            "",
            "[files]",
            "gold_cut.json",
            "gate_cut.json",
            "miter.v",
            "",
        ])
        st, _, slog = _run_sby(sby_txt, work, name="pk_comp", timeout=timeout)
        status = "PROVEN" if st == "PASS" else "FAILED"
        return dict(
            ok=status == "PROVEN",
            status=status,
            bounded_depth=None,
            engine=eng_label,
            elapsed=time.monotonic() - t0,
            log=slog,
        )


# ---------------------------------------------------------------------------
# Resource synthesis (full flattened Verilog vs VHDL, PolarFire MX4 = 2 LUT)
# ---------------------------------------------------------------------------

def polarfire_eff_lut(stats):
    """Owner decision: on PolarFire count each MX4 cell as 2 LUTs."""
    return stats.get("LUT", 0) + 2 * stats.get("MX4", 0)


def check_synth(mod, params=None, targets=hdlproof.DEFAULT_TARGETS):
    """Synthesize full Verilog vs VHDL for `mod` on PolarFire and Cyclone V."""
    params = params or {}
    if mod in LEAF_SPECS:
        v_files = [_v_path(mod)]
        vhd_files = [_vhd_path(mod)]
    elif mod == "hexbus_axil_top":
        v_files = [_v_path(m) for m in LEAF_ORDER] + [_v_path("hexbus_axil_top")]
        vhd_files = [_vhd_path(m) for m in LEAF_ORDER] + [_vhd_path("hexbus_axil_top")]
    elif mod == "hexbus_axil_top_pk":
        v_files = [_v_path(m) for m in LEAF_ORDER] + [_v_path("hexbus_axil_top"), _v_path("hexbus_axil_top_pk")]
        vhd_files = [_vhd_path(m) for m in LEAF_ORDER] + [_vhd_path("hexbus_axil_top"), _vhd_path("hexbus_axil_top_pk")]
    else:
        raise ValueError(f"Unknown module {mod!r}")

    with tempfile.TemporaryDirectory(prefix=f"hb_synth_{mod}_") as work:
        read_gold = hdlproof._read_verilog_cmd(mod, v_files, params)
        read_gate = hdlproof._read_vhdl_cmd(mod, vhd_files, params, work, "gate")
        res = {"module": mod}
        hdlproof._synth_both(res, mod, read_gold, read_gate, work, tries=4, targets=targets)
        for side in ("gold", "gate"):
            pf = res.get(f"{side}_polarfire", {})
            if pf:
                pf["eff_LUT"] = polarfire_eff_lut(pf)
            cv = res.get(f"{side}_cyclonev", {})
            if cv:
                cv["eff_LUT"] = cv.get("LUT", 0)
        return res


def check_blowup(synth_res):
    """Return list of blow-up errors (gate > gold * 1.5 + 4), empty if clean."""
    errs = []
    for t in hdlproof.DEFAULT_TARGETS:
        v = synth_res.get(f"gold_{t}", {})
        h = synth_res.get(f"gate_{t}", {})
        if not v or not h:
            errs.append(f"{t}: missing synthesis stats")
            continue
        for k in ("eff_LUT", "FF", "RAM"):
            if h.get(k, 0) > v.get(k, 0) * BLOWUP + 4:
                errs.append(f"{t} {k}: {v.get(k, 0)} -> {h.get(k, 0)} (> 1.5x + 4)")
        v_lc = v.get("eff_LUT", 0) + v.get("CARRY", 0)
        h_lc = h.get("eff_LUT", 0) + h.get("CARRY", 0)
        if h_lc > v_lc * BLOWUP + 4:
            errs.append(f"{t} eff_LUT+CARRY: {v_lc} -> {h_lc} (> 1.5x + 4)")
    return errs


# ---------------------------------------------------------------------------
# V1 (defaults) and V2 (parameter matrix) sets
# ---------------------------------------------------------------------------

def v1_cases():
    return [(m, {}) for m in ALL_MODULES]


def v2_cases():
    cases = []
    for m in ("hbdechex", "hbpack", "hbdeword", "hbgenhex", "hbidle", "hbnewline", "hbints"):
        cases.append((m, {}))

    for ms, aw in ((1, 1), (2, 1), (4, 2), (6, 3), (8, 3), (16, 4), (32, 5)):
        cases.append(("hbauto", {"MAX_SCAN": N(ms), "SCAN_AW": N(aw)}))

    for aw in (2, 6, 8, 12, 16, 20, 24, 30):
        for lp in (False, True):
            cases.append(("hbexecaxi", {"ADDRESS_WIDTH": N(aw), "OPT_LOWPOWER": B(lp)}))

    for tb, cpb in (
        (4, 4), (4, 8), (4, 15), (8, 16), (8, 217), (10, 868),
        (12, 2604), (16, 10416), (24, 434), (24, 868), (24, 5208), (24, 104166),
    ):
        cases.append(("rxuartlite", {"TIMER_BITS": N(tb), "CLOCKS_PER_BAUD": N(cpb)}))

    for tb, cpb in (
        (4, 4), (4, 8), (4, 15), (8, 16), (8, 217), (10, 868),
        (16, 10416), (24, 8), (24, 434), (24, 868), (24, 5208), (24, 104166),
    ):
        cases.append(("txuartlite", {"TIMING_BITS": N(tb), "CLOCKS_PER_BAUD": N(cpb)}))

    for clk, baud, aw in (
        (50_000_000, 115200, 32),
        (100_000_000, 115200, 32),
        (50_000_000, 9600, 32),
        (25_000_000, 115200, 16),
        (100_000_000, 960, 24),
        (50_000_000, 1_000_000, 8),
        (12_000_000, 3_000_000, 12),
        (66_000_000, 921600, 20),
    ):
        cases.append(("hexbus_axil_top", {
            "CLK_FREQ_HZ": N(clk), "BAUD_RATE": N(baud), "C_AXI_ADDR_WIDTH": N(aw),
        }))

    cases.append(("hexbus_axil_top_pk", {}))
    for clk, baud, aw in (
        (100_000_000, 115200, 32),
        (50_000_000, 9600, 16),
        (50_000_000, 1_000_000, 8),
        (25_000_000, 115200, 24),
    ):
        cases.append(("hexbus_axil_top_pk", {
            "CLK_FREQ_HZ": N(clk), "BAUD_RATE": N(baud), "C_AXI_ADDR_WIDTH": N(aw),
        }))
    return cases


def case_label(mod, params):
    return f"{mod} [{hdlproof.format_label(params)}]"


def check_case(mod, params=None, *, prove_timeout=DEFAULT_PROVE_TIMEOUT, bmc_timeout=DEFAULT_BMC_TIMEOUT):
    params = params or {}
    if mod in LEAF_SPECS:
        return check_leaf(mod, params, prove_timeout=prove_timeout, bmc_timeout=bmc_timeout)
    if mod == "hexbus_axil_top":
        return check_top_compositional(params)
    if mod == "hexbus_axil_top_pk":
        return check_pk_compositional(params, vs_verilog=(not params))
    raise ValueError(f"Unknown module {mod!r}")


_SWEEP_DONE_RE = re.compile(r"^\[\d+/\d+\]\s+(PROVEN|BOUNDED\(\d+\)|FAILED)(?=\s).*?\|\s+(.*)$")


def _done_sweep_labels(log_path):
    done = set()
    if log_path and os.path.exists(log_path):
        with open(log_path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = _SWEEP_DONE_RE.match(line.strip())
                if m and m.group(1) != "FAILED":
                    done.add(m.group(2))
    return done


def _run_sweep_item(item):
    mod, params, prove_timeout, bmc_timeout = item
    return mod, params, check_case(mod, params, prove_timeout=prove_timeout, bmc_timeout=bmc_timeout)


def run_sweep(
    cases,
    *,
    log_path=None,
    resume=False,
    jobs=1,
    prove_timeout=DEFAULT_PROVE_TIMEOUT,
    bmc_timeout=DEFAULT_BMC_TIMEOUT,
):
    workers = max(1, min(int(jobs or 1), 2))
    done = _done_sweep_labels(log_path) if resume else set()
    pending = [(m, p) for m, p in cases if case_label(m, p) not in done]
    print(f"sweep: {len(cases)} sets, {len(done)} already done, {len(pending)} to run (jobs={workers})", flush=True)

    failed = []
    proven_cnt = 0
    bounded_cnt = 0
    out = open(log_path, "a" if resume else "w", encoding="utf-8", newline="\n") if log_path else None
    try:
        def emit(idx, mod, params, res):
            nonlocal proven_cnt, bounded_cnt
            tag = res["status"] if res["status"] != "BOUNDED" else f"BOUNDED({res['bounded_depth']})"
            if res["status"] == "PROVEN":
                proven_cnt += 1
            elif res["status"] == "BOUNDED":
                bounded_cnt += 1
            else:
                failed.append((case_label(mod, params), res))
            line = (
                f"[{idx}/{len(pending)}] {tag} ({res['elapsed']:.1f}s) "
                f"[{res['engine']}] | {case_label(mod, params)}"
            )
            print(line, flush=True)
            if out:
                out.write(line + "\n")
                out.flush()

        if workers > 1 and len(pending) > 1:
            # Keep heavy hbauto cases at the end or sequential so memory stays bounded.
            light = [(m, p, prove_timeout, bmc_timeout) for m, p in pending if m != "hbauto"]
            heavy = [(m, p, prove_timeout, bmc_timeout) for m, p in pending if m == "hbauto"]
            idx = 0
            with ProcessPoolExecutor(max_workers=workers) as pool:
                futs = [pool.submit(_run_sweep_item, it) for it in light]
                for fut in as_completed(futs):
                    idx += 1
                    mod, params, res = fut.result()
                    emit(idx, mod, params, res)
            for it in heavy:
                idx += 1
                mod, params, res = _run_sweep_item(it)
                emit(idx, mod, params, res)
        else:
            for idx, (mod, params) in enumerate(pending, 1):
                res = check_case(mod, params, prove_timeout=prove_timeout, bmc_timeout=bmc_timeout)
                emit(idx, mod, params, res)
    finally:
        if out:
            out.close()

    print(
        f"summary: {proven_cnt} proven, {bounded_cnt} bounded, {len(failed)} failed "
        f"(out of {len(pending)} run, {len(done)} resumed)",
        flush=True,
    )
    for lbl, res in failed:
        print(f"--- FAILED: {lbl} ---\n{res['log'][-2000:]}", flush=True)
    return 1 if failed else 0


def run_synth_report(mods=None):
    mods = mods or ALL_MODULES
    bad = 0
    for mod in mods:
        r = check_synth(mod)
        errs = check_blowup(r)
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
            + (f" | BLOWUP: {'; '.join(errs)}" if errs else ""),
            flush=True,
        )
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="V1/V2 equivalence and resource checks for hexbus 1:1 VHDL.")
    ap.add_argument("--sweep", nargs="?", const=os.path.join(HERE, "sweep.log"), default=None,
                    help="Run full V2 parameter sweep and write log")
    ap.add_argument("--resume", action="store_true", help="Resume existing --sweep log")
    ap.add_argument("--jobs", type=int, default=1, help="Parallel SBY workers (clamped to <= 2)")
    ap.add_argument("--synth", action="store_true", help="Run PolarFire and Cyclone V resource report")
    ap.add_argument("--prove-timeout", type=int, default=DEFAULT_PROVE_TIMEOUT)
    ap.add_argument("--bmc-timeout", type=int, default=DEFAULT_BMC_TIMEOUT)
    ap.add_argument("modules", nargs="*", help="Optional module filter")
    args = ap.parse_args(argv)

    if args.synth:
        mods = [m for m in ALL_MODULES if not args.modules or m in args.modules]
        return run_synth_report(mods)

    if args.sweep is not None:
        cases = v2_cases()
        if args.modules:
            cases = [(m, p) for m, p in cases if m in args.modules]
        return run_sweep(
            cases,
            log_path=args.sweep,
            resume=args.resume,
            jobs=args.jobs,
            prove_timeout=args.prove_timeout,
            bmc_timeout=args.bmc_timeout,
        )

    cases = v1_cases()
    if args.modules:
        cases = [(m, p) for m, p in cases if m in args.modules]
    return run_sweep(
        cases,
        log_path=None,
        resume=False,
        jobs=args.jobs,
        prove_timeout=args.prove_timeout,
        bmc_timeout=args.bmc_timeout,
    )


if __name__ == "__main__":
    sys.exit(main())
