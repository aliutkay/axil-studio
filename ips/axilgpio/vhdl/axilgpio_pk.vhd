--------------------------------------------------------------------------------
-- Entity      : axilgpio_pk
-- Standard    : VHDL-93
-- Purpose     : Packed AXI4-Lite wrapper for axilgpio (HDL Designer block).
--               Packs S_AXI_* into SLAVE_AXI_REQ (111 bits) and SLAVE_AXI_RSP
--               (41 bits), passes all other ports through unchanged, and passes
--               generics directly to work.axilgpio (pure wiring, no registers).
--
-- Packed layout:
--   REQ [110:0] = AWADDR[110:79] AWPROT[78:76] AWVALID[75] WDATA[74:43]
--                 WSTRB[42:39] WVALID[38] BREADY[37] ARADDR[36:5] ARPROT[4:2]
--                 ARVALID[1] RREADY[0]
--   RSP [40:0]  = AWREADY[40] WREADY[39] BRESP[38:37] BVALID[36] ARREADY[35]
--                 RDATA[34:3] RRESP[2:1] RVALID[0]
--
-- Generics    : C_AXI_ADDR_WIDTH  AXI-lite address width (5 .. 32)
--               OPT_SKIDBUFFER    skid buffers on AW / W / AR (100 % throughput)
--               OPT_LOWPOWER      RDATA is zero while RVALID is low
--               NOUT              number of output bits (1 .. 32)
--               NIN               number of input bits (0 .. 32)
--               DEFAULT_OUTPUT    output bits after reset (low NOUT bits used)
--
-- Note        : C_AXI_DATA_WIDTH is fixed at 32 in the packed 111/41-bit bus
--               and passed as 32 to work.axilgpio.
--------------------------------------------------------------------------------
-- Copyright (C) 2019-2025, Gisselquist Technology, LLC
--
-- This file is part of the WB2AXIP project.
--
-- The WB2AXIP project contains free software and gateware, licensed under the
-- Apache License, Version 2.0 (the "License"). You may not use this project,
-- or this file, except in compliance with the License. You may obtain a copy
-- of the License at
--
--     http://www.apache.org/licenses/LICENSE-2.0
--
-- Unless required by applicable law or agreed to in writing, software
-- distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
-- WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
-- License for the specific language governing permissions and limitations
-- under the License.
--
-- VHDL-93 wrapper for AXIL Studio; derived work under the same licence.
--------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;

entity axilgpio_pk is
    generic (
        C_AXI_ADDR_WIDTH : positive range 5 to 32        := 5;
        OPT_SKIDBUFFER   : boolean                       := true;
        OPT_LOWPOWER     : boolean                       := false;
        NOUT             : positive range 1 to 32        := 30;
        NIN              : natural  range 0 to 32        := 5;
        DEFAULT_OUTPUT   : std_logic_vector(31 downto 0) := (others => '0')
    );
    port (
        S_AXI_ACLK    : in  std_logic;
        S_AXI_ARESETN : in  std_logic;
        o_gpio        : out std_logic_vector(NOUT-1 downto 0);
        i_gpio        : in  std_logic_vector(NIN - 1 + 1/(NIN + 1) downto 0);
        o_int         : out std_logic;
        SLAVE_AXI_REQ : in  std_logic_vector(110 downto 0);
        SLAVE_AXI_RSP : out std_logic_vector(40 downto 0)
    );
end entity axilgpio_pk;

architecture rtl of axilgpio_pk is

    signal s_awaddr  : std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0);
    signal s_awprot  : std_logic_vector(2 downto 0);
    signal s_awvalid : std_logic;
    signal s_wdata   : std_logic_vector(31 downto 0);
    signal s_wstrb   : std_logic_vector(3 downto 0);
    signal s_wvalid  : std_logic;
    signal s_bready  : std_logic;
    signal s_araddr  : std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0);
    signal s_arprot  : std_logic_vector(2 downto 0);
    signal s_arvalid : std_logic;
    signal s_rready  : std_logic;

    signal s_awready : std_logic;
    signal s_wready  : std_logic;
    signal s_bresp   : std_logic_vector(1 downto 0);
    signal s_bvalid  : std_logic;
    signal s_arready : std_logic;
    signal s_rdata   : std_logic_vector(31 downto 0);
    signal s_rresp   : std_logic_vector(1 downto 0);
    signal s_rvalid  : std_logic;

begin

    -- Unpack SLAVE_AXI_REQ [110:0] (32-bit AWADDR/ARADDR truncated to C_AXI_ADDR_WIDTH)
    s_awaddr  <= SLAVE_AXI_REQ(79 + C_AXI_ADDR_WIDTH - 1 downto 79);
    s_awprot  <= SLAVE_AXI_REQ(78 downto 76);
    s_awvalid <= SLAVE_AXI_REQ(75);
    s_wdata   <= SLAVE_AXI_REQ(74 downto 43);
    s_wstrb   <= SLAVE_AXI_REQ(42 downto 39);
    s_wvalid  <= SLAVE_AXI_REQ(38);
    s_bready  <= SLAVE_AXI_REQ(37);
    s_araddr  <= SLAVE_AXI_REQ(5 + C_AXI_ADDR_WIDTH - 1 downto 5);
    s_arprot  <= SLAVE_AXI_REQ(4 downto 2);
    s_arvalid <= SLAVE_AXI_REQ(1);
    s_rready  <= SLAVE_AXI_REQ(0);

    -- Pack SLAVE_AXI_RSP [40:0]
    SLAVE_AXI_RSP <= s_awready
                     & s_wready
                     & s_bresp
                     & s_bvalid
                     & s_arready
                     & s_rdata
                     & s_rresp
                     & s_rvalid;

    u_core : entity work.axilgpio
        generic map (
            C_AXI_ADDR_WIDTH => C_AXI_ADDR_WIDTH,
            C_AXI_DATA_WIDTH => 32,
            OPT_SKIDBUFFER   => OPT_SKIDBUFFER,
            OPT_LOWPOWER     => OPT_LOWPOWER,
            NOUT             => NOUT,
            NIN              => NIN,
            DEFAULT_OUTPUT   => DEFAULT_OUTPUT
        )
        port map (
            S_AXI_ACLK    => S_AXI_ACLK,
            S_AXI_ARESETN => S_AXI_ARESETN,
            S_AXI_AWVALID => s_awvalid,
            S_AXI_AWREADY => s_awready,
            S_AXI_AWADDR  => s_awaddr,
            S_AXI_AWPROT  => s_awprot,
            S_AXI_WVALID  => s_wvalid,
            S_AXI_WREADY  => s_wready,
            S_AXI_WDATA   => s_wdata,
            S_AXI_WSTRB   => s_wstrb,
            S_AXI_BVALID  => s_bvalid,
            S_AXI_BREADY  => s_bready,
            S_AXI_BRESP   => s_bresp,
            S_AXI_ARVALID => s_arvalid,
            S_AXI_ARREADY => s_arready,
            S_AXI_ARADDR  => s_araddr,
            S_AXI_ARPROT  => s_arprot,
            S_AXI_RVALID  => s_rvalid,
            S_AXI_RREADY  => s_rready,
            S_AXI_RDATA   => s_rdata,
            S_AXI_RRESP   => s_rresp,
            o_gpio        => o_gpio,
            i_gpio        => i_gpio,
            o_int         => o_int
        );

end architecture rtl;
