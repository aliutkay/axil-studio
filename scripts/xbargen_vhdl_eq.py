#!/usr/bin/env python3
"""V1 equivalence miter (SymbiYosys) between xbargen's Verilog and VHDL wrappers.

Gold = xbargen.gen_xbar / gen_xbar_pk (.v) + hdl/v2005/{common/skidbuffer,interconnect/addrdecode,interconnect/axilxbar}.v
Gate = xbargen.gen_xbar_vhdl / gen_xbar_pk_vhdl (.vhd) + hdl/vhdl/common/skidbuffer.vhd + hdl/vhdl/interconnect/{addrdecode,axilxbar}.vhd

Because the VHDL crossbar uses asynchronous reset with no initial values while the Verilog
crossbar uses synchronous reset with initial values, the miter follows step 3.1's reset rule:
ARESETN is held low for two clocks at startup, any later reset pulse lasts at least two clocks,
and all outputs are asserted equal once reset has been released for at least one clock edge.

Usage (WSL, oss-cad-suite on PATH):
    tabbypy3 scripts/xbargen_vhdl_eq.py
    tabbypy3 scripts/xbargen_vhdl_eq.py --depth 12
"""

import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from axil_studio.core import axilpack as PK          # noqa: E402
from axil_studio.core import hdlspec as H           # noqa: E402
from axil_studio.core import xbargen as X           # noqa: E402
from axil_studio.core.model import Project          # noqa: E402

VERILOG_CORES = [
    os.path.join(ROOT, "hdl", "v2005", "common", "skidbuffer.v"),
    os.path.join(ROOT, "hdl", "v2005", "interconnect", "addrdecode.v"),
    os.path.join(ROOT, "hdl", "v2005", "interconnect", "axilxbar.v"),
]

VHDL_CORES = [
    os.path.join(ROOT, "hdl", "vhdl", "common", "skidbuffer.vhd"),
    os.path.join(ROOT, "hdl", "vhdl", "interconnect", "addrdecode.vhd"),
    os.path.join(ROOT, "hdl", "vhdl", "interconnect", "axilxbar.vhd"),
]

DEFAULT_DEPTH = 12
DEFAULT_TIMEOUT = 1800
DEFAULT_ENGINE = "smtbmc bitwuzla"


def have_sby_ghdl():
    """Return True when `sby` and `yosys` with the `ghdl` plugin are available."""
    if shutil.which("sby") is None or shutil.which("yosys") is None:
        return False
    r = subprocess.run(
        ["yosys", "-q", "-p", "plugin -i ghdl; help ghdl"],
        capture_output=True,
        text=True,
    )
    return r.returncode == 0


def example_cases():
    """Return [(case_id, XbarSpec)] for every crossbar in examples/*.axproj.json."""
    pattern = os.path.join(ROOT, "examples", "**", "*.axproj.json")
    cases = []
    for path in sorted(glob.glob(pattern, recursive=True)):
        proj = Project.load(path)
        stem = os.path.basename(path).split(".")[0]
        for spec in H.project_xbar_specs(proj):
            if spec.slaves:
                cases.append((f"{stem}:{spec.module}", spec))
    return cases


def extra_cases():
    """Additional multi-master crossbar specs beyond the single-master examples."""
    mm = X.XbarSpec(
        module="xbar_mm_2x2",
        masters=[X.XbarMaster("m0"), X.XbarMaster("m1")],
        slaves=[
            X.XbarSlave("s0", 0x00000000, 0xFFFF0000),
            X.XbarSlave("s1", 0x10000000, 0xFFFF0000),
        ],
        style="packed",
    )
    return [("extra:mm_2x2", mm)]


def _verilog_width(wk):
    if wk == 1:
        return ""
    if isinstance(wk, int):
        return f"[{wk - 1}:0] "
    return {"AW": "[31:0] ", "DW": "[31:0] ", "SW": "[3:0] "}[wk]


def build_miter(spec: X.XbarSpec, packed=False, opt_lowpower=1):
    """Build Verilog miter_top comparing `gold` (Verilog) and `gate` (VHDL, lowercase ports)."""
    inputs = [("ACLK", ""), ("ARESETN", "")]
    outputs = []
    qualify = {}

    if packed:
        req_w = f"[{PK.REQ_W - 1}:0] "
        rsp_w = f"[{PK.RSP_W - 1}:0] "
        for i in range(spec.nm):
            inputs.append((f"MASTER{i}_AXI_REQ", req_w))
            outputs.append((f"MASTER{i}_AXI_RSP", rsp_w))
        for j in range(spec.ns):
            outputs.append((f"SLAVE{j}_AXI_REQ", req_w))
            inputs.append((f"SLAVE{j}_AXI_RSP", rsp_w))
    else:
        for i in range(spec.nm):
            for sig, d, wk in X.AXIL_SIGNALS:
                pname = f"MASTER{i}_AXI_{sig}"
                wspec = _verilog_width(wk)
                if d == "in":
                    inputs.append((pname, wspec))
                else:
                    outputs.append((pname, wspec))
                    if not opt_lowpower:
                        if sig == "BRESP":
                            qualify[pname] = f"MASTER{i}_AXI_BVALID"
                        elif sig in ("RDATA", "RRESP"):
                            qualify[pname] = f"MASTER{i}_AXI_RVALID"
        for j in range(spec.ns):
            for sig, d, wk in X.AXIL_SIGNALS:
                pname = f"SLAVE{j}_AXI_{sig}"
                wspec = _verilog_width(wk)
                if d == "in":
                    outputs.append((pname, wspec))
                    if not opt_lowpower:
                        if sig in ("AWADDR", "AWPROT"):
                            qualify[pname] = f"SLAVE{j}_AXI_AWVALID"
                        elif sig in ("WDATA", "WSTRB"):
                            qualify[pname] = f"SLAVE{j}_AXI_WVALID"
                        elif sig in ("ARADDR", "ARPROT"):
                            qualify[pname] = f"SLAVE{j}_AXI_ARVALID"
                else:
                    inputs.append((pname, wspec))

    L = ["`default_nettype none", "", "module miter_top ("]
    decls = [f"    input  wire {w}{n}" for n, w in inputs]
    L.append(",\n".join(decls))
    L += [");", ""]

    for n, w in outputs:
        L.append(f"    wire {w}g_{n};")
        L.append(f"    wire {w}h_{n};")
    L.append("")

    g_conns = [f"        .{n} ({n})" for n, _ in inputs] + [f"        .{n} (g_{n})" for n, _ in outputs]
    h_conns = [f"        .{n} ({n})" for n, _ in inputs] + [f"        .{n} (h_{n})" for n, _ in outputs]

    L.append("    gold u_gold (")
    L.append(",\n".join(g_conns))
    L.append("    );")
    L.append("")
    L.append("    gate u_gate (")
    L.append(",\n".join(h_conns))
    L.append("    );")
    L.append("")

    L += [
        "    // Step 3.1 reset protocol: 2 clocks of ARESETN=0 at startup,",
        "    // any later reset pulse lasts at least 2 clocks (RST-03).",
        "    reg [1:0] f_init_cnt = 2'd0;",
        "    reg       f_prev_rst_n = 1'b0;",
        "    reg       f_prev2_rst_n = 1'b0;",
        "",
        "    always @(posedge ACLK) begin",
        "        if (f_init_cnt < 2'd2)",
        "            f_init_cnt <= f_init_cnt + 2'd1;",
        "        f_prev_rst_n  <= ARESETN;",
        "        f_prev2_rst_n <= f_prev_rst_n;",
        "    end",
        "",
        "    always @(*) begin",
        "        if (f_init_cnt < 2'd2)",
        "            assume (!ARESETN);",
        "        assume (!(ARESETN && !f_prev_rst_n && f_prev2_rst_n));",
        "    end",
        "",
        "    wire f_cmp_en = ARESETN && f_prev_rst_n;",
        "",
        "    always @(*) if (f_cmp_en) begin",
    ]
    for n, _ in outputs:
        if n in qualify:
            L.append(f"        if (g_{qualify[n]}) assert (g_{n} == h_{n});")
        else:
            L.append(f"        assert (g_{n} == h_{n});")
    L += [
        "    end",
        "",
        "endmodule",
        "`default_nettype wire",
        "",
    ]
    return "\n".join(L)


def sby_text(top, v_files, vhd_files, depth=DEFAULT_DEPTH, engine=DEFAULT_ENGINE):
    v_args = " ".join(v_files)
    vhd_args = " ".join(vhd_files)
    all_files = list(v_files) + list(vhd_files) + ["miter.v"]
    return "\n".join([
        "[options]",
        "mode bmc",
        f"depth {int(depth)}",
        "",
        "[engines]",
        engine,
        "",
        "[script]",
        f"read_verilog -DSYNTHESIS {v_args}",
        f"prep -top {top} -flatten",
        "memory_map",
        "opt_clean",
        "rename -top gold",
        "design -stash gold_design",
        "",
        "plugin -i ghdl",
        f"ghdl --std=93c {vhd_args} -e {top}",
        f"prep -top {top} -flatten",
        "memory_map",
        "async2sync",
        "opt_clean",
        "setattr -unset init w:*",
        "rename -top gate",
        "design -stash gate_design",
        "",
        "design -copy-from gold_design -as gold gold",
        "design -copy-from gate_design -as gate gate",
        "read_verilog -formal miter.v",
        "prep -top miter_top -flatten",
        "chformal -lower",
        "",
        "[files]",
    ] + all_files + [""])


def check(
    spec: X.XbarSpec,
    *,
    packed=False,
    opt_lowpower=1,
    opt_linger=4,
    lgmaxburst=5,
    depth=DEFAULT_DEPTH,
    engine=DEFAULT_ENGINE,
    timeout=DEFAULT_TIMEOUT,
    vhdl_override=None,
    pk_vhdl_override=None,
):
    """Run SymbiYosys BMC equivalence check between Verilog and VHDL wrappers."""
    mod = spec.module
    top = f"{mod}_pk" if packed else mod
    with tempfile.TemporaryDirectory(prefix="xbargen_v1_") as work:
        v_files = [os.path.basename(p) for p in VERILOG_CORES] + [f"{mod}.v"]
        vhd_files = [os.path.basename(p) for p in VHDL_CORES] + [f"{mod}.vhd"]
        for p in VERILOG_CORES + VHDL_CORES:
            shutil.copy2(p, os.path.join(work, os.path.basename(p)))

        v_text = X.gen_xbar(spec, opt_lowpower=opt_lowpower, opt_linger=opt_linger, lgmaxburst=lgmaxburst)
        vhd_text = vhdl_override if vhdl_override is not None else X.gen_xbar_vhdl(
            spec, opt_lowpower=opt_lowpower, opt_linger=opt_linger, lgmaxburst=lgmaxburst
        )
        with open(os.path.join(work, f"{mod}.v"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(v_text)
        with open(os.path.join(work, f"{mod}.vhd"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(vhd_text)

        if packed:
            v_pk = X.gen_xbar_pk(spec, opt_lowpower=opt_lowpower, opt_linger=opt_linger, lgmaxburst=lgmaxburst)
            vhd_pk = pk_vhdl_override if pk_vhdl_override is not None else X.gen_xbar_pk_vhdl(
                spec, opt_lowpower=opt_lowpower, opt_linger=opt_linger, lgmaxburst=lgmaxburst
            )
            with open(os.path.join(work, f"{mod}_pk.v"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(v_pk)
            with open(os.path.join(work, f"{mod}_pk.vhd"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(vhd_pk)
            v_files.append(f"{mod}_pk.v")
            vhd_files.append(f"{mod}_pk.vhd")

        with open(os.path.join(work, "miter.v"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(build_miter(spec, packed=packed, opt_lowpower=opt_lowpower))
        with open(os.path.join(work, "eq.sby"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(sby_text(top, v_files, vhd_files, depth=depth, engine=engine))

        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                ["sby", "-f", "eq.sby"],
                cwd=work,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            log = proc.stdout + proc.stderr
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            log = out + err + f"\nTIMEOUT after {timeout}s"

        elapsed = time.monotonic() - t0
        if re.search(r"DONE \(PASS", log):
            status = "PASS"
        elif re.search(r"DONE \(FAIL", log):
            status = "FAIL"
        else:
            status = "ERROR"
        return {
            "ok": status == "PASS",
            "status": status,
            "seconds": elapsed,
            "depth": int(depth),
            "log": log,
        }


def default_jobs():
    """All example project crossbars + _pk variant(s) + 2x2 multi-master check."""
    jobs = []
    for cid, spec in example_cases():
        jobs.append((cid, spec, False))
    for cid, spec in example_cases():
        if cid in ("gpio_demo:axil_xbar", "rs485_terminal:axil_xbar_SEQ_UART"):
            jobs.append((cid + "_pk", spec, True))
    for cid, spec in extra_cases():
        jobs.append((cid, spec, False))
        jobs.append((cid + "_pk", spec, True))
    return jobs


def main(argv=None):
    ap = argparse.ArgumentParser(description="SymbiYosys V1 equivalence for xbargen VHDL vs Verilog")
    ap.add_argument("--depth", type=int, default=DEFAULT_DEPTH, help="BMC depth (default: 12)")
    ap.add_argument("--engine", default=DEFAULT_ENGINE, help="SBY engine line (default: 'smtbmc bitwuzla')")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="Per-run timeout in seconds (default: 1800)")
    ap.add_argument("filter", nargs="*", help="Optional substring filter(s) on job id")
    args = ap.parse_args(argv)

    if not have_sby_ghdl():
        print("error: requires sby and yosys with ghdl plugin", file=sys.stderr)
        return 2

    bad = 0
    for cid, spec, packed in default_jobs():
        if args.filter and not any(f in cid for f in args.filter):
            continue
        r = check(spec, packed=packed, depth=args.depth, engine=args.engine, timeout=args.timeout)
        print(f"{cid} (NM={spec.nm} NS={spec.ns} pk={packed} depth={r['depth']}): "
              f"{r['status']} ({r['seconds']:.1f}s)", flush=True)
        if not r["ok"]:
            bad += 1
            print(r["log"][-3000:], flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
