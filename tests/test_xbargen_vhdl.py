"""VHDL output tests for axil_studio.core.xbargen (roadmap step 3.2).

Covers:
1. Pure-Python structural checks + V4 static VHDL-93 rules (tests/test_vhdl_rules.py)
   for System Builder specs and every example project crossbar (examples/*.axproj.json).
2. Language option (xbargen.output_names / write_xbar, hdlspec.vhdl, axilgen --xbar --hdl vhdl)
   without altering default Verilog output.
3. GHDL strict VHDL-93 analysis (-Wall) + elaboration (ghdl --synth --std=93) together with
   skidbuffer.vhd, addrdecode.vhd, and axilxbar.vhd (skipped when ghdl is not installed).
4. Yosys -m ghdl synthesis (skipped when yosys -m ghdl is not installed).
5. SymbiYosys V1 equivalence against Verilog xbargen + mutation checks via
   scripts/xbargen_vhdl_eq.py (skipped when sby is not installed).
"""

import glob
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
TESTS_DIR = os.path.join(ROOT, "tests")
for _p in (ROOT, SCRIPTS, TESTS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from axil_studio.core import addrmap as A               # noqa: E402
from axil_studio.core import axilgen as G               # noqa: E402
from axil_studio.core import axilpack as PK             # noqa: E402
from axil_studio.core import hdlspec as H               # noqa: E402
from axil_studio.core import xbargen as X               # noqa: E402
from axil_studio.core.model import Project              # noqa: E402
import hdlproof                                         # noqa: E402
import test_vhdl_rules as vhdl_rules                    # noqa: E402
import xbargen_vhdl_eq as eq                            # noqa: E402

VHDL_DEPS = [
    os.path.join(ROOT, "ips", "uart", "vhdl", "skidbuffer.vhd"),
    os.path.join(ROOT, "hdl", "vhdl", "interconnect", "addrdecode.vhd"),
    os.path.join(ROOT, "hdl", "vhdl", "interconnect", "axilxbar.vhd"),
]


def _system_builder_specs():
    return [
        (
            "sb_1x1_high",
            X.XbarSpec(
                "ic_1x1",
                [X.XbarMaster("hexbus")],
                [X.XbarSlave("gpio", 0x80000000, 0xFFFFF000, span=0x10)],
                style="packed",
            ),
            dict(opt_lowpower=1, opt_linger=4, lgmaxburst=5),
        ),
        (
            "sb_1x2_signals",
            X.XbarSpec(
                "ic_1x2",
                [X.XbarMaster("hexbus")],
                [
                    X.XbarSlave("s0", 0x00000000, 0xFFFF0000, span=0x100),
                    X.XbarSlave("s1", 0x00020000, 0xFFFFF000, span=0x20),
                ],
                style="signals",
            ),
            dict(opt_lowpower=0, opt_linger=0, lgmaxburst=2),
        ),
        (
            "sb_2x1",
            X.XbarSpec(
                "ic_2x1",
                [X.XbarMaster("hexbus"), X.XbarMaster("dma")],
                [X.XbarSlave("mem", 0x40000000, 0xFFF00000, span=0x1000)],
                style="packed",
            ),
            dict(opt_lowpower=1, opt_linger=2, lgmaxburst=3),
        ),
        (
            "sb_2x2",
            X.XbarSpec(
                "ic_2x2",
                [X.XbarMaster("m0"), X.XbarMaster("m1")],
                [
                    X.XbarSlave("s0", 0x00000000, 0xFFFF0000),
                    X.XbarSlave("s1", 0x10000000, 0xFFFF0000),
                ],
                style="packed",
            ),
            dict(opt_lowpower=1, opt_linger=4, lgmaxburst=5),
        ),
        (
            "sb_3x4",
            X.XbarSpec(
                "ic_3x4",
                [X.XbarMaster("m0"), X.XbarMaster("m1"), X.XbarMaster("m2")],
                [X.XbarSlave(f"s{j}", j * 0x00100000, 0xFFF00000) for j in range(4)],
                style="packed",
            ),
            dict(opt_lowpower=0, opt_linger=3, lgmaxburst=4),
        ),
        (
            "sb_1x8",
            X.XbarSpec(
                "ic_1x8",
                [X.XbarMaster("hexbus")],
                [X.XbarSlave(f"s{j}", j * 0x10000000, 0xF0000000) for j in range(8)],
                style="packed",
            ),
            dict(opt_lowpower=1, opt_linger=4, lgmaxburst=5),
        ),
    ]


def _example_project_specs():
    out = []
    for path in sorted(glob.glob(os.path.join(ROOT, "examples", "**", "*.axproj.json"), recursive=True)):
        proj = Project.load(path)
        stem = os.path.basename(path).split(".")[0]
        for spec in H.project_xbar_specs(proj):
            if spec.slaves:
                out.append((f"ex_{stem}_{spec.module}", spec, dict(opt_lowpower=1, opt_linger=4, lgmaxburst=5)))
    return out


ALL_SPECS = _system_builder_specs() + _example_project_specs()
ALL_IDS = [cid for cid, _, _ in ALL_SPECS]
EXAMPLE_SPECS = _example_project_specs()
EXAMPLE_IDS = [cid for cid, _, _ in EXAMPLE_SPECS]


def _check_v4_text(name, text):
    raw = text.encode("utf-8")
    violations = vhdl_rules.check_ascii(name, raw)
    masked = vhdl_rules._strip_comments_and_mask_strings(text)
    violations.extend(vhdl_rules.check_no_signal_init(name, masked))
    violations.extend(vhdl_rules.check_async_reset_condition(name, masked))
    violations.extend(vhdl_rules.check_no_vhdl2008(name, masked))
    return violations


def _parse_vhdl_entity_ports(text, entity_name):
    m = re.search(
        rf"\bentity\s+{re.escape(entity_name)}\s+is\b.*?\bport\s*\((.*?)\)\s*;\s*end\s+entity",
        text,
        re.S | re.I,
    )
    assert m, f"entity {entity_name} port list not found"
    ports = []
    for item in m.group(1).split(";"):
        clean = " ".join(item.split())
        if not clean:
            continue
        # Strip inline '-- ...' comments if present before port declaration
        lines = [ln for ln in item.splitlines() if not ln.strip().startswith("--")]
        clean = " ".join(" ".join(lines).split())
        if not clean:
            continue
        pm = re.match(r"^([A-Za-z]\w*)\s*:\s*(in|out|inout)\s+(.+)$", clean, re.I)
        assert pm, f"cannot parse VHDL port: {clean!r}"
        ports.append((pm.group(1), pm.group(2).lower(), pm.group(3)))
    return ports


# ---------------------------------------------------------------------------
# Pure-Python structural, V4 static rule, and API tests
# ---------------------------------------------------------------------------


def test_examples_have_expected_crossbars():
    assert len(EXAMPLE_SPECS) >= 4
    rs485 = Project.load(os.path.join(ROOT, "examples", "cmd_seq_rs485", "rs485_terminal.axproj.json"))
    gpio_demo = Project.load(os.path.join(ROOT, "examples", "gpio_demo.axproj.json"))
    # slaves_from_project returns the top-level bus slaves
    top_slaves = X.slaves_from_project(gpio_demo)
    assert [(s.name, s.base, s.mask) for s in top_slaves] == [
        (s.name, s.base, s.mask) for s in H.project_xbar_specs(gpio_demo)[0].slaves
    ]
    assert [s.module for s in H.project_xbar_specs(rs485)] == ["axil_xbar_SEQ_MAIN", "axil_xbar_SEQ_UART"]


@pytest.mark.parametrize("cid,spec,kw", ALL_SPECS, ids=ALL_IDS)
def test_vhdl_passes_v4_static_rules(cid, spec, kw):
    vhd = X.gen_xbar_vhdl(spec, **kw)
    assert _check_v4_text(f"{spec.module}.vhd", vhd) == []
    pk = X.gen_xbar_pk_vhdl(spec, **kw)
    assert _check_v4_text(f"{spec.module}_pk.vhd", pk) == []


@pytest.mark.parametrize("cid,spec,kw", ALL_SPECS, ids=ALL_IDS)
def test_vhdl_ports_and_generics_match_verilog(cid, spec, kw):
    v = X.gen_xbar(spec, **kw)
    vhd = X.gen_xbar_vhdl(spec, **kw)
    pk_vhd = X.gen_xbar_pk_vhdl(spec, **kw)

    # Compare ports of <module>.v and <module>.vhd
    v_head = v[:v.index(");") + 2]
    v_ports = [
        (n, "in" if d == "input" else "out", (w or "").strip())
        for d, w, n in re.findall(r"^\s*(input|output)\s+wire\s*(\[[^\]]+\])?\s*(\w+)", v_head, re.M)
    ]
    vhd_ports = _parse_vhdl_entity_ports(vhd, spec.module)
    assert [(n, d) for n, d, _ in vhd_ports] == [(n, d) for n, d, _ in v_ports]
    for (vn, _, vw), (_, _, vhtype) in zip(v_ports, vhd_ports):
        if vw == "":
            assert vhtype == "std_logic", (vn, vhtype)
        elif vw == "[2:0]":
            assert vhtype == "std_logic_vector(2 downto 0)", (vn, vhtype)
        elif vw == "[1:0]":
            assert vhtype == "std_logic_vector(1 downto 0)", (vn, vhtype)
        elif vw == "[C_AXI_ADDR_WIDTH-1:0]":
            assert vhtype == "std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0)", (vn, vhtype)
        elif vw == "[C_AXI_DATA_WIDTH-1:0]":
            assert vhtype == "std_logic_vector(C_AXI_DATA_WIDTH-1 downto 0)", (vn, vhtype)
        elif vw == "[C_AXI_DATA_WIDTH/8-1:0]":
            assert vhtype == "std_logic_vector(C_AXI_DATA_WIDTH/8-1 downto 0)", (vn, vhtype)
        else:
            pytest.fail(f"Unexpected width {vw!r} on port {vn}")

    # Generics: SLAVE<j>_ADDR / SLAVE<j>_MASK are std_logic_vector(31 downto 0) with exact defaults
    for j, s in enumerate(spec.slaves):
        assert f'SLAVE{j}_ADDR       : std_logic_vector(31 downto 0) := x"{s.base:08X}";' in vhd
        assert f'SLAVE{j}_MASK       : std_logic_vector(31 downto 0) := x"{s.mask:08X}";' in vhd
        assert f'SLAVE{j}_ADDR       : std_logic_vector(31 downto 0) := x"{s.base:08X}";' in pk_vhd
        assert f'SLAVE{j}_MASK       : std_logic_vector(31 downto 0) := x"{s.mask:08X}";' in pk_vhd
        assert f"SLAVE{j}_ADDR      => SLAVE{j}_ADDR," in pk_vhd
        assert f"SLAVE{j}_MASK      => SLAVE{j}_MASK," in pk_vhd

    assert "u_axilxbar : entity work.axilxbar" in vhd
    assert f"u_xbar : entity work.{spec.module}" in pk_vhd

    # Check _pk ports and bit layout
    pk_ports = _parse_vhdl_entity_ports(pk_vhd, f"{spec.module}_pk")
    expected_pk = [("ACLK", "in", "std_logic"), ("ARESETN", "in", "std_logic")]
    for i in range(spec.nm):
        expected_pk.append((f"MASTER{i}_AXI_REQ", "in", f"std_logic_vector({PK.REQ_W - 1} downto 0)"))
        expected_pk.append((f"MASTER{i}_AXI_RSP", "out", f"std_logic_vector({PK.RSP_W - 1} downto 0)"))
    for j in range(spec.ns):
        expected_pk.append((f"SLAVE{j}_AXI_REQ", "out", f"std_logic_vector({PK.REQ_W - 1} downto 0)"))
        expected_pk.append((f"SLAVE{j}_AXI_RSP", "in", f"std_logic_vector({PK.RSP_W - 1} downto 0)"))
    assert pk_ports == expected_pk


def test_language_option_write_xbar_hdlspec_and_cli(tmp_path, monkeypatch):
    spec = X.XbarSpec(
        "my_xbar",
        [X.XbarMaster("m0")],
        [X.XbarSlave("s0", 0x0, 0xFFFFF000), X.XbarSlave("s1", 0x1000, 0xFFFFF000)],
        style="packed",
    )
    assert X.output_names(spec) == ["my_xbar.v", "my_xbar_pk.v", "my_xbar.md", "my_xbar.hdlspec.json"]
    assert X.output_names(spec, hdl="vhdl") == [
        "my_xbar.vhd", "my_xbar_pk.vhd", "my_xbar.md", "my_xbar.hdlspec.json"
    ]

    spec_sig = X.XbarSpec("my_xbar_sig", [X.XbarMaster("m0")], [X.XbarSlave("s0", 0x0, 0xFFFFF000)], style="signals")
    assert X.output_names(spec_sig, hdl="vhdl") == ["my_xbar_sig.vhd", "my_xbar_sig.md", "my_xbar_sig.hdlspec.json"]

    out_v = tmp_path / "out_v"
    out_vhd = tmp_path / "out_vhd"
    X.write_xbar(spec, str(out_v))
    X.write_xbar(spec, str(out_vhd), hdl="vhdl")

    assert sorted(p.name for p in out_v.iterdir()) == sorted(X.output_names(spec))
    assert sorted(p.name for p in out_vhd.iterdir()) == sorted(X.output_names(spec, hdl="vhdl"))
    assert (out_vhd / "my_xbar.vhd").read_text(encoding="utf-8") == X.gen_xbar_vhdl(spec)
    assert (out_vhd / "my_xbar_pk.vhd").read_text(encoding="utf-8") == X.gen_xbar_pk_vhdl(spec)
    assert (out_vhd / "my_xbar.hdlspec.json").read_text(encoding="utf-8") == (
        out_v / "my_xbar.hdlspec.json"
    ).read_text(encoding="utf-8")
    assert "my_xbar.vhd" in (out_vhd / "my_xbar.md").read_text(encoding="utf-8")

    # hdlspec API
    d = H.xbar_hdlspec(spec)
    assert H.vhdl_names(d) == ["my_xbar.vhd", "my_xbar_pk.vhd"]
    assert H.vhdl(d, "my_xbar.vhd") == X.gen_xbar_vhdl(spec)
    assert H.vhdl(d, "my_xbar_pk.vhd") == X.gen_xbar_pk_vhdl(spec)

    with pytest.raises(ValueError):
        X.output_names(spec, hdl="systemverilog")
    with pytest.raises(ValueError):
        X.write_xbar(spec, str(out_vhd), hdl="systemverilog")
    with pytest.raises(H.HdlSpecError):
        H.vhdl_names({"format": H.IP_FORMAT, "version": 1, "module": "ip0"})

    # axilgen CLI: --xbar <rs485> --hdl vhdl
    cli_out = tmp_path / "cli_vhd"
    rs485 = os.path.join(ROOT, "examples", "cmd_seq_rs485", "rs485_terminal.axproj.json")
    monkeypatch.setattr(sys, "argv", ["axilgen", "--xbar", rs485, "--hdl", "vhdl", "-o", str(cli_out)])
    G.main()
    written = sorted(p.name for p in cli_out.iterdir())
    for mod in ("axil_xbar_SEQ_MAIN", "axil_xbar_SEQ_UART"):
        assert f"{mod}.vhd" in written
        assert f"{mod}_pk.vhd" in written
        assert f"{mod}.md" in written
        assert f"{mod}.hdlspec.json" in written
        assert f"{mod}.v" not in written


# ---------------------------------------------------------------------------
# GHDL strict VHDL-93 analysis & elaboration checks
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not shutil.which("ghdl"), reason="ghdl not installed")
@pytest.mark.parametrize("cid,spec,kw", ALL_SPECS, ids=ALL_IDS)
def test_ghdl_analyze_and_elaborate(tmp_path, cid, spec, kw):
    deps = []
    for dep in VHDL_DEPS:
        name = os.path.basename(dep)
        shutil.copy2(dep, tmp_path / name)
        deps.append(name)

    mod = spec.module
    (tmp_path / f"{mod}.vhd").write_text(X.gen_xbar_vhdl(spec, **kw), encoding="utf-8", newline="\n")
    (tmp_path / f"{mod}_pk.vhd").write_text(X.gen_xbar_pk_vhdl(spec, **kw), encoding="utf-8", newline="\n")

    r = subprocess.run(
        ["ghdl", "-a", "--std=93", "-Wall"] + deps + [f"{mod}.vhd", f"{mod}_pk.vhd"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr

    for top in (mod, f"{mod}_pk"):
        r = subprocess.run(
            ["ghdl", "--synth", "--std=93", top],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, (top, r.stderr)

    # Elaborate with overridden generics (address map, OPT_LOWPOWER, OPT_LINGER, AW=16)
    r = subprocess.run(
        [
            "ghdl", "--synth", "--std=93",
            "-gC_AXI_ADDR_WIDTH=16",
            "-gSLAVE0_ADDR=00000000000000000001000000000000",
            "-gSLAVE0_MASK=11111111111111111111000000000000",
            "-gOPT_LOWPOWER=false",
            "-gOPT_LINGER=0",
            mod,
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, ("override", mod, r.stderr)


# ---------------------------------------------------------------------------
# Yosys -m ghdl synthesis checks
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not hdlproof.have_ghdl_plugin(), reason="yosys -m ghdl not installed")
@pytest.mark.parametrize("cid,spec,kw", EXAMPLE_SPECS + [_system_builder_specs()[3]], ids=EXAMPLE_IDS + ["sb_2x2"])
def test_yosys_ghdl_synthesis(tmp_path, cid, spec, kw):
    mod = spec.module
    vhd_paths = list(VHDL_DEPS)
    x_vhd = tmp_path / f"{mod}.vhd"
    x_pk_vhd = tmp_path / f"{mod}_pk.vhd"
    x_vhd.write_text(X.gen_xbar_vhdl(spec, **kw), encoding="utf-8", newline="\n")
    x_pk_vhd.write_text(X.gen_xbar_pk_vhdl(spec, **kw), encoding="utf-8", newline="\n")

    for top, files in ((mod, vhd_paths + [str(x_vhd)]), (f"{mod}_pk", vhd_paths + [str(x_vhd), str(x_pk_vhd)])):
        cmd = hdlproof._read_vhdl_cmd(top, files, {}, str(tmp_path), top)
        stats = hdlproof._synth_stats(top, cmd, str(tmp_path), f"gate_{top}", target="polarfire")
        assert stats.get("FF", 0) > 0 and stats.get("LUT", 0) > 0, (top, stats)


# ---------------------------------------------------------------------------
# SymbiYosys V1 equivalence & mutation checks against Verilog xbargen
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not eq.have_sby_ghdl(), reason="requires SymbiYosys (sby) and yosys -m ghdl")
@pytest.mark.parametrize("cid,spec,packed", eq.default_jobs(), ids=[j[0] for j in eq.default_jobs()])
def test_sby_v1_equivalence(cid, spec, packed):
    r = eq.check(spec, packed=packed)
    assert r["ok"], f"{cid} ({r['status']}, depth={r['depth']}):\n" + r["log"][-3000:]


@pytest.mark.skipif(not eq.have_sby_ghdl(), reason="requires SymbiYosys (sby) and yosys -m ghdl")
def test_sby_catches_wrapper_mutation():
    spec = dict(eq.example_cases())["rs485_terminal:axil_xbar_SEQ_UART"]
    good_vhd = X.gen_xbar_vhdl(spec)
    old = 'SLAVE0_ADDR       : std_logic_vector(31 downto 0) := x"00050000";'
    new = 'SLAVE0_ADDR       : std_logic_vector(31 downto 0) := x"00060000";'
    assert good_vhd.count(old) == 1
    r = eq.check(spec, packed=False, depth=6, vhdl_override=good_vhd.replace(old, new))
    assert r["status"] == "FAIL", f"expected FAIL on address mutation, got {r['status']}\n" + r["log"][-2000:]
