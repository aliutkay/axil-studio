"""Tests for axil_studio.core.axilgen_vhdl (roadmap step 3.3).

Verifies:
1. Shared hdl/vhdl/common/skidbuffer.vhd matches ips/uart/vhdl/skidbuffer.vhd.
2. Static V4 VHDL-93 rules (ASCII, no signal :=, reset-only async branch, no VHDL-2008)
   plus entity/generic/port parity with gen_verilog on every V5 map and IP .hdlspec.json.
3. Invalid specs still raise SpecError.
4. GHDL strict VHDL-93 analysis (-Wall) and elaboration across all 4 (OPT_SKIDBUFFER, OPT_LOWPOWER) pairs.
5. Yosys + GHDL plugin synthesis for every map.
6. Self-checking GHDL simulation sanity check for allkinds and err_rw.
"""

from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import axilgen_v5 as V5  # noqa: E402
import hdlproof  # noqa: E402
import test_vhdl_rules as V4  # noqa: E402
from axil_studio.core import axilgen as G  # noqa: E402
from axil_studio.core import axilgen_vhdl as GV  # noqa: E402
from axil_studio.core import hdlspec  # noqa: E402
from axil_studio.core.axilgen import FieldSpec as F, ModuleSpec, RegSpec as R, SpecError  # noqa: E402


SKID_COMMON = ROOT / "hdl" / "vhdl" / "common" / "skidbuffer.vhd"
SKID_UART = ROOT / "ips" / "uart" / "vhdl" / "skidbuffer.vhd"

def _err_rw_spec():
    return ModuleSpec(
        "v5_err_rw",
        "",
        [
            R("RWREG", 0x00, fields=[F("V", 0, 32, "RW", 0x12345678)]),
            R("ROREG", 0x04, fields=[F("S", 0, 16, "RO"), F("C", 16, 16, "CONST", 0xABCD)]),
            R("WOREG", 0x0C, fields=[F("P", 0, 4, "PULSE")]),
        ],
        err_if_bad_addr=True,
        err_if_bad_rw=True,
    )


def _all_specs():
    specs = [(f"v5:{name}", spec) for name, spec in V5.SPECS.items()]
    specs.append(("synthetic:err_rw", _err_rw_spec()))
    for path in sorted((ROOT / "tests" / "data" / "hdl").glob("*.hdlspec.json")):
        d = hdlspec.load(str(path))
        if d.get("format") == hdlspec.IP_FORMAT:
            specs.append((f"hdlspec:{path.name.removesuffix('.hdlspec.json')}", hdlspec._ip_spec(d)))
    return specs


ALL_SPECS = _all_specs()

needs_ghdl = pytest.mark.skipif(not shutil.which("ghdl"), reason="ghdl not installed")
needs_ghdl_plugin = pytest.mark.skipif(
    not hdlproof.have_ghdl_plugin(),
    reason="Yosys with the GHDL plugin (yosys -m ghdl) not installed",
)


def test_shared_skidbuffer_matches_uart():
    assert SKID_COMMON.is_file()
    assert SKID_COMMON.read_bytes() == SKID_UART.read_bytes()


def _parse_vhdl_ports(vhdl_text):
    """Extract {port_name: (dir, width)} from the generated VHDL entity."""
    m = re.search(r"\bport\s*\((.*?)\);\s*end\s+entity\b", vhdl_text, re.DOTALL | re.IGNORECASE)
    assert m, "entity port block not found"
    ports = {}
    for line in m.group(1).splitlines():
        code = line.split("--", 1)[0].strip()
        if not code:
            continue
        pm = re.match(
            r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(in|out)\s+"
            r"(std_logic_vector\s*\(\s*(.+?)\s+downto\s+0\s*\)|std_logic)\s*;?$",
            code,
            re.IGNORECASE,
        )
        assert pm, f"unparsed VHDL port line: {line!r}"
        pname = pm.group(1)
        pdir = pm.group(2).lower()
        ptype = pm.group(3).lower()
        if ptype == "std_logic":
            width = 1
        else:
            hi = pm.group(4).replace(" ", "").lower()
            width = "C_AXI_ADDR_WIDTH" if hi == "c_axi_addr_width-1" else int(hi) + 1
        ports[pname] = (pdir, width)
    return ports


def _parse_verilog_ports(verilog_text):
    """Extract {port_name: (dir, width)} from gen_verilog output."""
    m = re.search(r"\bmodule\s+\w+\s*#\s*\(.*?\)\s*\((.*?)\);\s*", verilog_text, re.DOTALL)
    assert m, "Verilog module port list not found"
    ports = {}
    for line in m.group(1).splitlines():
        code = line.split("//", 1)[0].strip().rstrip(",")
        if not code:
            continue
        pm = re.match(
            r"^(input|output)\s+(?:wire\s+)?(?:\[\s*(.+?)\s*:\s*0\s*\]\s+)?([A-Za-z_][A-Za-z0-9_]*)$",
            code,
        )
        assert pm, f"unparsed Verilog port line: {line!r}"
        pdir = "in" if pm.group(1) == "input" else "out"
        rng = pm.group(2)
        if rng is None:
            width = 1
        else:
            r = rng.replace(" ", "")
            if r == "C_AXI_ADDR_WIDTH-1":
                width = "C_AXI_ADDR_WIDTH"
            elif r == "C_AXI_DATA_WIDTH-1":
                width = 32
            elif r == "C_AXI_DATA_WIDTH/8-1":
                width = 4
            else:
                width = int(r) + 1
        ports[pm.group(3)] = (pdir, width)
    return ports


@pytest.mark.parametrize("label,spec", ALL_SPECS, ids=[s[0] for s in ALL_SPECS])
def test_v4_static_rules_and_interface_parity(label, spec, tmp_path):
    vhdl = GV.gen_vhdl(spec)
    vlog = G.gen_verilog(spec)

    # Static V4 rules on generated VHDL
    out_file = tmp_path / f"{spec.module}.vhd"
    raw = vhdl.encode("ascii")
    out_file.write_bytes(raw)
    masked = V4._strip_comments_and_mask_strings(vhdl)

    violations = (
        V4.check_ascii(out_file.name, raw)
        + V4.check_no_signal_init(out_file.name, masked)
        + V4.check_async_reset_condition(out_file.name, masked)
        + V4.check_no_vhdl2008(out_file.name, masked)
    )
    assert not violations, "\n".join(violations)

    # No i_reset invented; S_AXI_ARESETN used directly
    assert not re.search(r"\bi_reset\b", masked, re.IGNORECASE)
    # Entity name and generics
    assert re.search(rf"\bentity\s+{re.escape(spec.module)}\s+is\b", masked)
    for gname in ("C_AXI_ADDR_WIDTH", "OPT_SKIDBUFFER", "OPT_LOWPOWER"):
        assert re.search(rf"\b{gname}\b", masked)

    # Exact port parity with Verilog
    assert _parse_vhdl_ports(vhdl) == _parse_verilog_ports(vlog)


@pytest.mark.parametrize(
    "spec",
    [
        ModuleSpec("u_empty", "", []),
        ModuleSpec("u_ovl", "", [R("A", 0x00, fields=[F("X", 0, 4, "RW"), F("Y", 3, 2, "RW")])]),
        ModuleSpec("u_cnt_ro", "", [R("C", 0x00, fields=[F("C", 0, 8, "RO", counter=True)])]),
        ModuleSpec("u_ext_bw", "", [R("E", 0x00, external=True, buffer_writes=True, fields=[F("D", 0, 32, "RW")])]),
        ModuleSpec("u_mem_np2", "", [R("M", 0x00, external=True, mementries=3, fields=[F("D", 0, 32, "RW")])]),
    ],
    ids=["empty", "overlap", "counter_on_ro", "external_buffer_writes", "mementries_not_pow2"],
)
def test_invalid_spec_raises_spec_error(spec):
    with pytest.raises(SpecError):
        GV.gen_vhdl(spec)


def _ghdl_analyze(workdir, vhd_path):
    r = subprocess.run(
        ["ghdl", "-a", "--std=93", "-Wall", f"--workdir={workdir}", str(vhd_path)],
        cwd=workdir,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and not r.stderr.strip() and not r.stdout.strip(), (
        f"ghdl -a failed on {vhd_path.name}:\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}"
    )


@needs_ghdl
@pytest.mark.parametrize("label,spec", ALL_SPECS, ids=[s[0] for s in ALL_SPECS])
def test_ghdl_strict_93_and_elaboration(label, spec, tmp_path):
    _ghdl_analyze(tmp_path, SKID_COMMON)
    vhd_file = tmp_path / f"{spec.module}.vhd"
    vhd_file.write_text(GV.gen_vhdl(spec), encoding="ascii")
    _ghdl_analyze(tmp_path, vhd_file)

    for skid in ("false", "true"):
        for lowpower in ("false", "true"):
            r = subprocess.run(
                [
                    "ghdl",
                    "--synth",
                    "--std=93",
                    f"--workdir={tmp_path}",
                    f"-gOPT_SKIDBUFFER={skid}",
                    f"-gOPT_LOWPOWER={lowpower}",
                    spec.module,
                ],
                cwd=tmp_path,
                capture_output=True,
                text=True,
            )
            assert r.returncode == 0, (label, skid, lowpower, r.stderr)

    # Also check elaboration at minimum address width
    r_min = subprocess.run(
        [
            "ghdl",
            "--synth",
            "--std=93",
            f"--workdir={tmp_path}",
            f"-gC_AXI_ADDR_WIDTH={spec.min_addr_width}",
            "-gOPT_SKIDBUFFER=true",
            "-gOPT_LOWPOWER=true",
            spec.module,
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r_min.returncode == 0, (label, "min_addr_width", r_min.stderr)


@needs_ghdl_plugin
@pytest.mark.parametrize("label,spec", ALL_SPECS, ids=[s[0] for s in ALL_SPECS])
def test_yosys_ghdl_synth(label, spec, tmp_path):
    vhd_file = tmp_path / f"{spec.module}.vhd"
    vhd_file.write_text(GV.gen_vhdl(spec), encoding="ascii")

    for generics in ("", "-gOPT_SKIDBUFFER=true -gOPT_LOWPOWER=true "):
        if generics and not (label.startswith("v5:") or label == "synthetic:err_rw"):
            continue
        cmd = f"ghdl --std=93c {generics}{SKID_COMMON.as_posix()} {vhd_file.as_posix()} -e {spec.module}; synth"
        r = subprocess.run(
            ["yosys", "-m", "ghdl", "-q", "-p", cmd],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, (label, generics, r.stderr[-2000:])


@needs_ghdl
@pytest.mark.parametrize("skid,lowpower", [("false", "false"), ("true", "true")])
def test_ghdl_sim_sanity_allkinds(skid, lowpower, tmp_path):
    spec = V5.SPECS["allkinds"]
    dut_file = tmp_path / f"{spec.module}.vhd"
    dut_file.write_text(GV.gen_vhdl(spec), encoding="ascii")

    tb_vhdl = f"""library ieee;
use ieee.std_logic_1164.all;

entity tb_allkinds is
end entity tb_allkinds;

architecture sim of tb_allkinds is
    signal clk         : std_logic := '0';
    signal rst_n       : std_logic := '0';
    signal awvalid     : std_logic := '0';
    signal awready     : std_logic;
    signal awaddr      : std_logic_vector(31 downto 0) := (others => '0');
    signal wvalid      : std_logic := '0';
    signal wready      : std_logic;
    signal wdata       : std_logic_vector(31 downto 0) := (others => '0');
    signal wstrb       : std_logic_vector(3 downto 0) := (others => '0');
    signal bvalid      : std_logic;
    signal bready      : std_logic := '0';
    signal bresp       : std_logic_vector(1 downto 0);
    signal arvalid     : std_logic := '0';
    signal arready     : std_logic;
    signal araddr      : std_logic_vector(31 downto 0) := (others => '0');
    signal rvalid      : std_logic;
    signal rready      : std_logic := '0';
    signal rdata       : std_logic_vector(31 downto 0);
    signal rresp       : std_logic_vector(1 downto 0);

    signal o_ctrl_en   : std_logic;
    signal o_ctrl_mode : std_logic_vector(2 downto 0);
    signal o_ctrl_div  : std_logic_vector(15 downto 0);
    signal i_stat_busy : std_logic := '0';
    signal i_stat_lvl  : std_logic_vector(7 downto 0) := (others => '0');
    signal o_stat_rd   : std_logic;
    signal o_cmd_go    : std_logic;
    signal o_cmd_arg   : std_logic_vector(3 downto 0);
    signal o_cmd_wr    : std_logic;
    signal i_evt_done  : std_logic := '0';
    signal i_evt_err   : std_logic_vector(1 downto 0) := (others => '0');
    signal i_evt_info  : std_logic := '0';
    signal o_mix_a     : std_logic_vector(3 downto 0);
    signal i_mix_b     : std_logic_vector(1 downto 0) := (others => '0');
    signal o_mix_c     : std_logic;
    signal i_mix_d     : std_logic := '0';
    signal o_mix_f     : std_logic;
    signal o_mix_wr    : std_logic;
    signal o_mix_rd    : std_logic;
    signal o_irq       : std_logic;
    signal done        : boolean := false;
begin
    clk <= not clk after 5 ns when not done else '0';

    dut : entity work.v5_allkinds
        generic map (
            C_AXI_ADDR_WIDTH => 32,
            OPT_SKIDBUFFER   => {skid},
            OPT_LOWPOWER     => {lowpower}
        )
        port map (
            S_AXI_ACLK    => clk,
            S_AXI_ARESETN => rst_n,
            S_AXI_AWVALID => awvalid,
            S_AXI_AWREADY => awready,
            S_AXI_AWADDR  => awaddr,
            S_AXI_AWPROT  => "000",
            S_AXI_WVALID  => wvalid,
            S_AXI_WREADY  => wready,
            S_AXI_WDATA   => wdata,
            S_AXI_WSTRB   => wstrb,
            S_AXI_BVALID  => bvalid,
            S_AXI_BREADY  => bready,
            S_AXI_BRESP   => bresp,
            S_AXI_ARVALID => arvalid,
            S_AXI_ARREADY => arready,
            S_AXI_ARADDR  => araddr,
            S_AXI_ARPROT  => "000",
            S_AXI_RVALID  => rvalid,
            S_AXI_RREADY  => rready,
            S_AXI_RDATA   => rdata,
            S_AXI_RRESP   => rresp,
            o_ctrl_en     => o_ctrl_en,
            o_ctrl_mode   => o_ctrl_mode,
            o_ctrl_div    => o_ctrl_div,
            i_stat_busy   => i_stat_busy,
            i_stat_lvl    => i_stat_lvl,
            o_stat_rd     => o_stat_rd,
            o_cmd_go      => o_cmd_go,
            o_cmd_arg     => o_cmd_arg,
            o_cmd_wr      => o_cmd_wr,
            i_evt_done    => i_evt_done,
            i_evt_err     => i_evt_err,
            i_evt_info    => i_evt_info,
            o_mix_a       => o_mix_a,
            i_mix_b       => i_mix_b,
            o_mix_c       => o_mix_c,
            i_mix_d       => i_mix_d,
            o_mix_f       => o_mix_f,
            o_mix_wr      => o_mix_wr,
            o_mix_rd      => o_mix_rd,
            o_irq         => o_irq
        );

    stim : process
        procedure axi_write(addr : std_logic_vector(31 downto 0);
                            dat  : std_logic_vector(31 downto 0);
                            stb  : std_logic_vector(3 downto 0)) is
            variable aw_done : boolean := false;
            variable w_done  : boolean := false;
        begin
            wait until rising_edge(clk);
            awaddr <= addr; wdata <= dat; wstrb <= stb;
            awvalid <= '1'; wvalid <= '1'; bready <= '1';
            while not (aw_done and w_done) loop
                wait until rising_edge(clk);
                if awvalid = '1' and awready = '1' then
                    awvalid <= '0';
                    aw_done := true;
                end if;
                if wvalid = '1' and wready = '1' then
                    wvalid <= '0';
                    w_done := true;
                end if;
            end loop;
            while bvalid = '0' loop
                wait until rising_edge(clk);
            end loop;
            assert bresp = "00" report "expected OKAY bresp" severity failure;
            wait until rising_edge(clk);
            bready <= '0';
        end procedure axi_write;

        procedure axi_read(addr : std_logic_vector(31 downto 0);
                           exp  : std_logic_vector(31 downto 0)) is
        begin
            wait until rising_edge(clk);
            araddr <= addr; arvalid <= '1'; rready <= '1';
            loop
                wait until rising_edge(clk);
                exit when arready = '1';
            end loop;
            arvalid <= '0';
            while rvalid = '0' loop
                wait until rising_edge(clk);
            end loop;
            assert rresp = "00" report "expected OKAY rresp" severity failure;
            assert rdata = exp report "rdata mismatch" severity failure;
            wait until rising_edge(clk);
            rready <= '0';
        end procedure axi_read;
    begin
        wait for 3 ns;
        -- During reset: VALIDs low, reset values applied
        assert bvalid = '0' and rvalid = '0' report "VALID not low in reset" severity failure;
        assert o_ctrl_en = '1' and o_ctrl_mode = "101" and o_ctrl_div = x"1234"
            report "CTRL reset mismatch" severity failure;
        if {lowpower} then
            assert rdata = x"00000000" report "LOWPOWER RDATA not zero in reset" severity failure;
        end if;
        wait until rising_edge(clk);
        wait until rising_edge(clk);
        rst_n <= '1';
        wait until rising_edge(clk);

        -- Read CTRL reset value & unused offset 0x10
        axi_read(x"A5A5A000", x"12340051");
        axi_read(x"A5A5A010", x"00000000");

        -- Write CTRL byte 0 only (wstrb = "0001")
        axi_write(x"A5A5A000", x"FFFF0030", "0001");
        assert o_ctrl_en = '0' and o_ctrl_mode = "011" and o_ctrl_div = x"1234"
            report "CTRL byte write mismatch" severity failure;
        axi_read(x"A5A5A000", x"12340030");

        -- RO + 2-FF sync + CONST
        i_stat_busy <= '1';
        i_stat_lvl <= x"5A";
        wait until rising_edge(clk);
        wait until rising_edge(clk);
        wait until rising_edge(clk);
        axi_read(x"A5A5A004", x"A5005A01");

        -- W1C + o_irq + clear
        i_evt_done <= '1';
        wait until rising_edge(clk);
        i_evt_done <= '0';
        wait until rising_edge(clk);
        assert o_irq = '1' report "o_irq expected 1" severity failure;
        axi_read(x"A5A5A00C", x"00000001");
        axi_write(x"A5A5A00C", x"00000001", "1111");
        wait until rising_edge(clk);
        assert o_irq = '0' report "o_irq expected 0 after W1C" severity failure;

        -- PULSE field
        axi_write(x"A5A5A008", x"00000A01", "1111");
        axi_read(x"A5A5A008", x"00000000");
        assert o_cmd_go = '0' and o_cmd_arg = "0000" report "PULSE did not clear" severity failure;

        done <= true;
        wait;
    end process stim;
end architecture sim;
"""
    tb_file = tmp_path / "tb_allkinds.vhd"
    tb_file.write_text(tb_vhdl, encoding="ascii")
    _ghdl_analyze(tmp_path, SKID_COMMON)
    _ghdl_analyze(tmp_path, dut_file)
    _ghdl_analyze(tmp_path, tb_file)
    r = subprocess.run(
        ["ghdl", "--elab-run", "--std=93", f"--workdir={tmp_path}", "tb_allkinds"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, f"simulation failed:\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}"


@needs_ghdl
def test_ghdl_sim_sanity_err_rw(tmp_path):
    spec = _err_rw_spec()
    dut_file = tmp_path / f"{spec.module}.vhd"
    dut_file.write_text(GV.gen_vhdl(spec), encoding="ascii")

    tb_vhdl = """library ieee;
use ieee.std_logic_1164.all;

entity tb_err_rw is
end entity tb_err_rw;

architecture sim of tb_err_rw is
    signal clk     : std_logic := '0';
    signal rst_n   : std_logic := '0';
    signal awvalid : std_logic := '0';
    signal awready : std_logic;
    signal awaddr  : std_logic_vector(31 downto 0) := (others => '0');
    signal wvalid  : std_logic := '0';
    signal wready  : std_logic;
    signal wdata   : std_logic_vector(31 downto 0) := (others => '0');
    signal bvalid  : std_logic;
    signal bready  : std_logic := '0';
    signal bresp   : std_logic_vector(1 downto 0);
    signal arvalid : std_logic := '0';
    signal arready : std_logic;
    signal araddr  : std_logic_vector(31 downto 0) := (others => '0');
    signal rvalid  : std_logic;
    signal rready  : std_logic := '0';
    signal rdata   : std_logic_vector(31 downto 0);
    signal rresp   : std_logic_vector(1 downto 0);
    signal o_rwreg : std_logic_vector(31 downto 0);
    signal o_woreg : std_logic_vector(3 downto 0);
    signal done    : boolean := false;
begin
    clk <= not clk after 5 ns when not done else '0';

    dut : entity work.v5_err_rw
        generic map (C_AXI_ADDR_WIDTH => 32, OPT_SKIDBUFFER => true, OPT_LOWPOWER => false)
        port map (
            S_AXI_ACLK    => clk,
            S_AXI_ARESETN => rst_n,
            S_AXI_AWVALID => awvalid,
            S_AXI_AWREADY => awready,
            S_AXI_AWADDR  => awaddr,
            S_AXI_AWPROT  => "000",
            S_AXI_WVALID  => wvalid,
            S_AXI_WREADY  => wready,
            S_AXI_WDATA   => wdata,
            S_AXI_WSTRB   => "1111",
            S_AXI_BVALID  => bvalid,
            S_AXI_BREADY  => bready,
            S_AXI_BRESP   => bresp,
            S_AXI_ARVALID => arvalid,
            S_AXI_ARREADY => arready,
            S_AXI_ARADDR  => araddr,
            S_AXI_ARPROT  => "000",
            S_AXI_RVALID  => rvalid,
            S_AXI_RREADY  => rready,
            S_AXI_RDATA   => rdata,
            S_AXI_RRESP   => rresp,
            o_rwreg_v     => o_rwreg,
            i_roreg_s     => x"0042",
            o_woreg_p     => o_woreg
        );

    stim : process
        procedure check_wr(addr : std_logic_vector(31 downto 0); exp_resp : std_logic_vector(1 downto 0)) is
            variable aw_done : boolean := false;
            variable w_done  : boolean := false;
        begin
            wait until rising_edge(clk);
            awaddr <= addr; wdata <= x"DEADBEEF";
            awvalid <= '1'; wvalid <= '1'; bready <= '1';
            while not (aw_done and w_done) loop
                wait until rising_edge(clk);
                if awvalid = '1' and awready = '1' then awvalid <= '0'; aw_done := true; end if;
                if wvalid = '1' and wready = '1' then wvalid <= '0'; w_done := true; end if;
            end loop;
            while bvalid = '0' loop wait until rising_edge(clk); end loop;
            assert bresp = exp_resp report "unexpected BRESP" severity failure;
            wait until rising_edge(clk);
            bready <= '0';
        end procedure check_wr;

        procedure check_rd(addr : std_logic_vector(31 downto 0); exp_resp : std_logic_vector(1 downto 0)) is
        begin
            wait until rising_edge(clk);
            araddr <= addr; arvalid <= '1'; rready <= '1';
            loop
                wait until rising_edge(clk);
                exit when arready = '1';
            end loop;
            arvalid <= '0';
            while rvalid = '0' loop wait until rising_edge(clk); end loop;
            assert rresp = exp_resp report "unexpected RRESP" severity failure;
            wait until rising_edge(clk);
            rready <= '0';
        end procedure check_rd;
    begin
        wait until rising_edge(clk);
        rst_n <= '1';
        wait until rising_edge(clk);

        check_wr(x"00000000", "00"); -- RWREG: OKAY
        check_wr(x"00000004", "10"); -- ROREG: SLVERR
        check_wr(x"00000008", "10"); -- unused: SLVERR
        check_wr(x"0000000C", "00"); -- WOREG: OKAY

        check_rd(x"00000000", "00"); -- RWREG: OKAY
        check_rd(x"00000004", "00"); -- ROREG: OKAY
        check_rd(x"00000008", "10"); -- unused: SLVERR
        check_rd(x"0000000C", "10"); -- WOREG (PULSE only): SLVERR

        done <= true;
        wait;
    end process stim;
end architecture sim;
"""
    tb_file = tmp_path / "tb_err_rw.vhd"
    tb_file.write_text(tb_vhdl, encoding="ascii")
    _ghdl_analyze(tmp_path, SKID_COMMON)
    _ghdl_analyze(tmp_path, dut_file)
    _ghdl_analyze(tmp_path, tb_file)
    r = subprocess.run(
        ["ghdl", "--elab-run", "--std=93", f"--workdir={tmp_path}", "tb_err_rw"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, f"simulation failed:\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}"


@pytest.mark.parametrize("label,spec", ALL_SPECS, ids=[a for a, _ in ALL_SPECS])
def test_gen_pk_vhdl_v4_rules(label, spec):
    pk_src = GV.gen_pk_vhdl(spec)
    assert f"entity {spec.module}_pk is" in pk_src
    assert f"u_core : entity work.{spec.module}" in pk_src
    assert re.search(r"\bSLAVE_AXI_REQ\s*:\s*in\s+std_logic_vector\(110 downto 0\)", pk_src)
    assert re.search(r"\bSLAVE_AXI_RSP\s*:\s*out\s+std_logic_vector\(40 downto 0\)", pk_src)
    assert pk_src.isascii()
    masked = V4._strip_comments_and_mask_strings(pk_src)
    v = (V4.check_no_signal_init("<mem>", masked)
         + V4.check_async_reset_condition("<mem>", masked)
         + V4.check_no_vhdl2008("<mem>", masked))
    assert not v, (label, v)


@needs_ghdl
@pytest.mark.parametrize("label,spec", ALL_SPECS[:3], ids=[a for a, _ in ALL_SPECS[:3]])
def test_gen_pk_vhdl_ghdl(tmp_path, label, spec):
    dut_file = tmp_path / f"{spec.module}.vhd"
    pk_file = tmp_path / f"{spec.module}_pk.vhd"
    dut_file.write_text(GV.gen_vhdl(spec), encoding="ascii")
    pk_file.write_text(GV.gen_pk_vhdl(spec), encoding="ascii")
    _ghdl_analyze(tmp_path, SKID_COMMON)
    _ghdl_analyze(tmp_path, dut_file)
    _ghdl_analyze(tmp_path, pk_file)
    er = subprocess.run(
        ["ghdl", "-e", "--std=93", f"--workdir={tmp_path}", f"{spec.module}_pk"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert er.returncode == 0 and not er.stderr.strip(), er.stdout + er.stderr
