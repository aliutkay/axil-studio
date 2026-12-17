"""Unit tests for axil_studio/core/vhdlparse.py (roadmap step 1.4)."""

import os
import shutil
import subprocess
import pytest

from axil_studio.core import vhdlparse as VP
from tests.conftest import ROOT


def test_parse_uart_entities():
    phy = VP.parse_entity_file(os.path.join(ROOT, "ips", "uart", "vhdl", "axiluart_phy.vhd"))
    pk = VP.parse_entity_file(os.path.join(ROOT, "ips", "uart", "vhdl", "axiluart_phy_pk.vhd"))
    assert phy.name == "axiluart_phy"
    assert pk.name == "axiluart_phy_pk"

    expected = [
        ("INITIAL_SETUP", "std_logic_vector", 31, 0, 30),
        ("LGFLEN", "integer", None, 2, 10),
        ("HAS_TX", "boolean", None, None, None),
        ("HAS_RX", "boolean", None, None, None),
        ("HAS_DE", "boolean", None, None, None),
        ("HAS_RE", "boolean", None, None, None),
        ("HAS_FLOW", "boolean", None, None, None),
        ("DEF_CTRL", "std_logic_vector", 32, 0, 31),
        ("DEF_TIMING", "std_logic_vector", 32, 0, 31),
    ]
    for ent in (phy, pk):
        assert len(ent.generics) == 9
        for name, kind, width, rlo, rhi in expected:
            g = ent.generic(name)
            assert g is not None
            assert (g.kind, g.width, g.range_low, g.range_high) == (kind, width, rlo, rhi)

    assert phy.generic("DEF_CTRL").default == 'x"000000C2"'
    assert phy.generic("LGFLEN").default == "4"
    assert phy.port("S_AXI_AWVALID").direction == "in"
    assert phy.port("o_txd").direction == "out"
    assert pk.port("SLAVE_AXI_REQ").type_text == "std_logic_vector(110 downto 0)"
    assert pk.port("SLAVE_AXI_RSP").type_text == "std_logic_vector(40 downto 0)"
    assert pk.port("S_AXI_AWVALID") is None


def test_parse_gpio_and_reset_bridge_and_addrdecode():
    gpio_path = os.path.join(ROOT, "ips", "axilgpio", "vhdl", "axilgpio.vhd")
    if os.path.isfile(gpio_path):
        gpio = VP.parse_entity_file(gpio_path)
        assert gpio.name == "axilgpio"
        assert [g.name for g in gpio.generics] == [
            "C_AXI_ADDR_WIDTH",
            "C_AXI_DATA_WIDTH",
            "OPT_SKIDBUFFER",
            "OPT_LOWPOWER",
            "NOUT",
            "NIN",
            "DEFAULT_OUTPUT",
        ]
        assert gpio.generic("NOUT").kind == "positive"
        assert (gpio.generic("NOUT").range_low, gpio.generic("NOUT").range_high) == (1, 32)
        assert gpio.generic("NIN").kind == "natural"
        assert (gpio.generic("NIN").range_low, gpio.generic("NIN").range_high) == (0, 32)
        assert gpio.generic("OPT_SKIDBUFFER").kind == "boolean"
        assert gpio.generic("DEFAULT_OUTPUT").width == 32

    rb = VP.parse_entity_file(os.path.join(ROOT, "hdl", "vhdl", "common", "reset_bridge.vhd"))
    assert rb.name == "reset_bridge"
    depth = rb.generic("DEPTH")
    assert depth is not None
    assert depth.kind == "integer"
    assert (depth.range_low, depth.range_high) == (2, VP.INT32_MAX)
    assert depth.default == "3"
    assert [(p.name, p.direction) for p in rb.ports] == [("clk", "in"), ("arst_n", "in"), ("rst_n", "out")]

    ad = VP.parse_entity_file(os.path.join(ROOT, "hdl", "vhdl", "interconnect", "addrdecode.vhd"))
    assert ad.name == "addrdecode"
    assert ad.generic("NS").kind == "positive"
    assert (ad.generic("NS").range_low, ad.generic("NS").range_high) == (1, 64)
    assert ad.generic("DW").range_high == VP.INT32_MAX
    assert ad.generic("SLAVE_ADDR").width == 2048
    assert ad.generic("SLAVE_MASK").width == 2048
    assert ad.generic("ACCESS_ALLOWED").width == 64


def test_parse_comments_multiline_constants_and_multi_name():
    vhdl = """
    library ieee;
    use ieee.std_logic_1164.all;

    package my_pkg is
        constant C_BYTES : positive := 4;
        constant C_BITS  : natural  := C_BYTES * 8; -- 32
    end package my_pkg;

    entity demo_ent is
        -- comment with (parens) and := and ;
        generic (
            A, B : natural range 0 to 7 := 1;
            WORD : std_logic_vector(
                C_BITS - 1 downto 0 -- inline comment
            ) := (others => '0');
            N_PLUS : std_logic_vector(N downto 0);
            LABEL_STR : string := "a--b;c(d)";
            ASC : std_logic_vector(0 to 4) := "10101";
            FLAG : in boolean := false
        );
        port (
            clk, rst_n : in std_logic;
            dout : out std_logic_vector(C_BITS-1 downto 0)
        );
    end entity demo_ent;
    """
    ent = VP.parse_entity(vhdl, "DEMO_ENT", constants={"N": 5})
    assert ent.name == "demo_ent"
    assert ent.generic("a").range_high == 7
    assert ent.generic("B").default == "1"
    assert ent.generic("WORD").width == 32
    assert ent.generic("N_PLUS").width == 6
    assert ent.generic("LABEL_STR").kind == "other"
    assert ent.generic("ASC").width == 5
    assert ent.generic("ASC").direction == "to"
    assert ent.generic("FLAG").kind == "boolean"
    assert [(p.name, p.direction) for p in ent.ports] == [("clk", "in"), ("rst_n", "in"), ("dout", "out")]


def test_parse_errors():
    with pytest.raises(VP.VhdlParseError):
        VP.parse_entity("architecture rtl of x is begin end;", "x")
    with pytest.raises(VP.VhdlParseError):
        VP.parse_entity("entity a is end entity a;", "missing")
    with pytest.raises(VP.VhdlParseError):
        VP.parse_entity("entity a is generic ( X : std_logic_vector(3 to 1) ); end;")
    with pytest.raises(VP.VhdlParseError):
        VP.parse_entity("entity a is generic ( X : natural range -1 to 4 ); end;")
    with pytest.raises(VP.VhdlParseError):
        VP.parse_entity("entity a is generic ( X : positive range 0 to 4 ); end;")
    with pytest.raises(VP.VhdlParseError):
        VP.parse_entity("entity a is generic ( X : integer range 10 to 2 ); end;")
    with pytest.raises(VP.VhdlParseError):
        VP.parse_entity("entity a is generic ( X := 1 ); end;")


def test_eval_vhdl_int():
    assert VP.eval_vhdl_int("16#1B# + 2#101#") == 27 + 5
    assert VP.eval_vhdl_int("1_024 / 3") == 341
    assert VP.eval_vhdl_int("-7 / 2") == -3
    assert VP.eval_vhdl_int("-7 rem 3") == -1
    assert VP.eval_vhdl_int("-7 mod 3") == 2
    assert VP.eval_vhdl_int("abs(-9) + 2**4") == 25
    assert VP.eval_vhdl_int("N - 1 + 1/(N + 1)", {"n": 0}) == 0
    assert VP.eval_vhdl_int("N - 1 + 1/(N + 1)", {"n": 5}) == 4
    with pytest.raises(VP.VhdlParseError):
        VP.eval_vhdl_int("1 / 0")
    with pytest.raises(VP.VhdlParseError):
        VP.eval_vhdl_int("UNKNOWN + 1")


def test_literal_conversion_and_errors():
    phy = VP.parse_entity_file(os.path.join(ROOT, "ips", "uart", "vhdl", "axiluart_phy_pk.vhd"))
    g_setup = phy.generic("INITIAL_SETUP")
    g_lg = phy.generic("LGFLEN")
    g_tx = phy.generic("HAS_TX")
    g_ctrl = phy.generic("DEF_CTRL")

    # std_logic_vector: multiple-of-4 -> hex, non-multiple-of-4 -> exact binary string
    assert VP.to_vhdl_literal("32'h0001B200", g_ctrl) == 'x"0001B200"'
    assert VP.to_vhdl_literal("32'h000000c2", g_ctrl) == 'x"000000C2"'
    assert VP.to_vhdl_literal(0xC2, g_ctrl) == 'x"000000C2"'
    assert VP.to_vhdl_literal("31'd434", g_setup) == f'"{434:031b}"'
    assert VP.to_vhdl_literal("31'h400001B2", g_setup) == f'"{0x400001B2:031b}"'
    assert len(VP.to_vhdl_literal("31'd434", g_setup).strip('"')) == 31

    # boolean
    assert VP.to_vhdl_literal("1'b1", g_tx) == "true"
    assert VP.to_vhdl_literal("1'b0", g_tx) == "false"
    assert VP.to_vhdl_literal(True, g_tx) == "true"
    assert VP.to_vhdl_literal("FALSE", g_tx) == "false"
    assert VP.to_vhdl_literal("1", g_tx) == "true"

    # integer / natural / positive
    assert VP.to_vhdl_literal("4'd10", g_lg) == "10"
    assert VP.to_vhdl_literal("4", g_lg) == "4"
    assert VP.to_vhdl_literal(2, g_lg) == "2"

    # 5-bit & 1-bit std_logic_vector, signed integer, std_logic
    g5 = VP.Generic("W5", "std_logic_vector", "std_logic_vector(4 downto 0)", width=5)
    g1 = VP.Generic("W1", "std_logic_vector", "std_logic_vector(0 downto 0)", width=1)
    gi = VP.Generic("SI", "integer", "integer range -4 to 4", range_low=-4, range_high=4)
    gsl = VP.Generic("SL", "std_logic", "std_logic", width=1)
    assert VP.to_vhdl_literal("5'd9", g5) == '"01001"'
    assert VP.to_vhdl_literal("1'b1", g1) == '"1"'
    assert VP.to_vhdl_literal(-4, gi) == "-4"
    assert VP.to_vhdl_literal("1'b0", gsl) == "'0'"

    # Errors: width mismatch, overflow, out of range, type mismatch, malformed
    for bad, gen in [
        ("32'h000001B2", g_setup),      # 32-bit literal for 31-bit generic
        ("31'h80000000", g_setup),      # value doesn't fit in 31 bits
        ("16'h0001", g_ctrl),           # 16-bit literal for 32-bit generic
        (-1, g_ctrl),                   # negative for std_logic_vector
        (True, g_ctrl),                 # bool for std_logic_vector
        ("2'b01", g_tx),                # 2-bit literal for boolean
        ("2", g_tx),                    # integer 2 for boolean
        ("4'd1", g_lg),                 # below min (2)
        ("4'd11", g_lg),                # above max (10)
        (True, g_lg),                   # bool for integer
        ("", g_lg),                     # empty
        ("32'b102", g_ctrl),            # invalid binary digit
        ("32'hXXXX", g_ctrl),           # X in literal
        ("0'b0", g_ctrl),               # zero width
        (3.14, g_lg),                   # float
        (-5, gi),                       # below -4
        (5, gi),                        # above 4
    ]:
        with pytest.raises(VP.VhdlValueError):
            VP.to_vhdl_literal(bad, gen)


def test_generic_map_inst_and_wrapper():
    pk = VP.parse_entity_file(os.path.join(ROOT, "ips", "uart", "vhdl", "axiluart_phy_pk.vhd"))
    params = {
        "INITIAL_SETUP": "31'h400001B2",
        "LGFLEN": "4'd10",
        "HAS_TX": "1'b1",
        "HAS_RX": "1'b0",
        "HAS_DE": "1'b1",
        "HAS_RE": "1'b0",
        "HAS_FLOW": "1'b1",
        "DEF_CTRL": "32'h00000046",
        "DEF_TIMING": "32'h00010002",
    }
    gmap = VP.format_generic_map(pk, params)
    assert f'INITIAL_SETUP => "{0x400001B2:031b}"' in gmap
    assert "LGFLEN        => 10" in gmap
    assert "HAS_RX        => false" in gmap
    assert 'DEF_CTRL      => x"00000046"' in gmap

    wrapper = VP.gen_vhdl_wrapper(pk, "uart1_pk", params, summary="50 MHz, 1 µs, Türkçe")
    assert "entity uart1_pk is" in wrapper
    assert "u_core : entity work.axiluart_phy_pk" in wrapper
    assert wrapper.isascii()

    with pytest.raises(VP.VhdlValueError):
        VP.format_generic_map(pk, {"NO_SUCH_GENERIC": 1})

    gpio_path = os.path.join(ROOT, "ips", "axilgpio", "vhdl", "axilgpio.vhd")
    if os.path.isfile(gpio_path):
        gpio = VP.parse_entity_file(gpio_path)
        w = VP.gen_vhdl_wrapper(gpio, "leds_axi", {"NOUT": 4, "NIN": 0, "DEFAULT_OUTPUT": "32'h00000005"})
        assert "o_gpio        : out std_logic_vector(3 downto 0)" in w
        assert "i_gpio        : in  std_logic_vector(0 downto 0)" in w


def test_gen_vhdl_pack_wrapper(tmp_path):
    gpio_path = os.path.join(ROOT, "ips", "axilgpio", "vhdl", "axilgpio.vhd")
    if os.path.isfile(gpio_path):
        ent = VP.parse_entity_file(gpio_path)
        assert VP.axi_groups(ent) == ["S"]
        w = VP.gen_vhdl_pack_wrapper(ent, "gpio_custom_pk", {"NOUT": 4, "DEFAULT_OUTPUT": "32'h00000005"})
        assert "entity gpio_custom_pk is" in w
        assert "u_core : entity work.axilgpio" in w
        assert "SLAVE_AXI_REQ" in w and "SLAVE_AXI_RSP" in w
        assert "NOUT           => 4" in w or "NOUT          => 4" in w
        assert 'DEFAULT_OUTPUT => x"00000005"' in w
        assert w.isascii()

    # Master + Slave AXI groups with fixed and pass-through generics
    m_src = (
        "library ieee;\nuse ieee.std_logic_1164.all;\n"
        "entity m_and_s is\n"
        "    generic (C_AXI_ADDR_WIDTH : integer := 16; BAUD : integer := 115200);\n"
        "    port (\n"
        "        ACLK : in std_logic; ARESETN : in std_logic;\n"
        "        S_AXI_AWVALID : in std_logic; S_AXI_AWREADY : out std_logic;\n"
        "        S_AXI_AWADDR : in std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0);\n"
        "        S_AXI_AWPROT : in std_logic_vector(2 downto 0);\n"
        "        S_AXI_WVALID : in std_logic; S_AXI_WREADY : out std_logic;\n"
        "        S_AXI_WDATA : in std_logic_vector(31 downto 0); S_AXI_WSTRB : in std_logic_vector(3 downto 0);\n"
        "        S_AXI_BVALID : out std_logic; S_AXI_BREADY : in std_logic; S_AXI_BRESP : out std_logic_vector(1 downto 0);\n"
        "        S_AXI_ARVALID : in std_logic; S_AXI_ARREADY : out std_logic;\n"
        "        S_AXI_ARADDR : in std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0);\n"
        "        S_AXI_ARPROT : in std_logic_vector(2 downto 0);\n"
        "        S_AXI_RVALID : out std_logic; S_AXI_RREADY : in std_logic;\n"
        "        S_AXI_RDATA : out std_logic_vector(31 downto 0); S_AXI_RRESP : out std_logic_vector(1 downto 0);\n"
        "        M_AXI_AWVALID : out std_logic; M_AXI_AWREADY : in std_logic;\n"
        "        M_AXI_AWADDR : out std_logic_vector(31 downto 0); M_AXI_AWPROT : out std_logic_vector(2 downto 0);\n"
        "        M_AXI_WVALID : out std_logic; M_AXI_WREADY : in std_logic;\n"
        "        M_AXI_WDATA : out std_logic_vector(31 downto 0); M_AXI_WSTRB : out std_logic_vector(3 downto 0);\n"
        "        M_AXI_BVALID : in std_logic; M_AXI_BREADY : out std_logic; M_AXI_BRESP : in std_logic_vector(1 downto 0);\n"
        "        M_AXI_ARVALID : out std_logic; M_AXI_ARREADY : in std_logic;\n"
        "        M_AXI_ARADDR : out std_logic_vector(31 downto 0); M_AXI_ARPROT : out std_logic_vector(2 downto 0);\n"
        "        M_AXI_RVALID : in std_logic; M_AXI_RREADY : out std_logic;\n"
        "        M_AXI_RDATA : in std_logic_vector(31 downto 0); M_AXI_RRESP : in std_logic_vector(1 downto 0)\n"
        "    );\nend entity m_and_s;\n"
        "architecture rtl of m_and_s is\nbegin\n"
        "    S_AXI_AWREADY <= '0'; S_AXI_WREADY <= '0'; S_AXI_BVALID <= '0'; S_AXI_BRESP <= \"00\";\n"
        "    S_AXI_ARREADY <= '0'; S_AXI_RVALID <= '0'; S_AXI_RDATA <= (others => '0'); S_AXI_RRESP <= \"00\";\n"
        "    M_AXI_AWVALID <= '0'; M_AXI_AWADDR <= (others => '0'); M_AXI_AWPROT <= \"000\";\n"
        "    M_AXI_WVALID <= '0'; M_AXI_WDATA <= (others => '0'); M_AXI_WSTRB <= \"0000\"; M_AXI_BREADY <= '0';\n"
        "    M_AXI_ARVALID <= '0'; M_AXI_ARADDR <= (others => '0'); M_AXI_ARPROT <= \"000\"; M_AXI_RREADY <= '0';\n"
        "end architecture rtl;\n"
    )
    f = tmp_path / "m_and_s.vhd"
    f.write_text(m_src, encoding="utf-8")
    ms_ent = VP.parse_entity_file(str(f))
    w_ms = VP.gen_vhdl_pack_wrapper(ms_ent, "m_and_s_pk", {"BAUD": 9600})
    assert "SLAVE_AXI_REQ" in w_ms and "MASTER_AXI_REQ" in w_ms
    assert "C_AXI_ADDR_WIDTH : integer range 1 to 32 := 16" in w_ms
    assert "std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0)" in w_ms
    assert "BAUD             => 9600" in w_ms or "BAUD => 9600" in w_ms
    ghdl = shutil.which("ghdl")
    if ghdl:
        pk_f = tmp_path / "m_and_s_pk.vhd"
        pk_f.write_text(w_ms, encoding="ascii")
        work = tmp_path / "work"
        work.mkdir()
        ar = subprocess.run([ghdl, "-a", "--std=93", "-Wall", f"--workdir={work}", str(f), str(pk_f)],
                            capture_output=True, text=True)
        assert ar.returncode == 0 and not ar.stderr.strip(), ar.stdout + ar.stderr
        er = subprocess.run([ghdl, "-e", "--std=93", f"--workdir={work}", "m_and_s_pk"],
                            cwd=work, capture_output=True, text=True)
        assert er.returncode == 0 and not er.stderr.strip(), er.stdout + er.stderr
