--------------------------------------------------------------------------------
-- Entity      : axilxbar
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/interconnect/axilxbar.v. The 1:1 translation
--               (proven equal to the Verilog, tests/test_axilxbar_vhdl.py) is
--               ref/axilxbar.vhd.
--               The formal section of the Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.1), checked equal to
--               ref/ after reset (hdl/vhdl/interconnect/verif/xbar_reset_v3.py).
--               S_AXI_ARESETN comes from a reset bridge (RST-01) and is the
--               asynchronous active-low reset of all control-path registers
--               (grants, linger counters, index pointers, valid/ready flags,
--               pending counters) and the rst_n of skidbuffer and addrdecode
--               (RST-04, RST-09, RST-21). Internal skid payload buffers
--               (r_bresp, r_rresp, r_rdata) are datapath and are not reset
--               (RST-11, RST-12). Output payload registers (axi_awaddr/prot,
--               axi_wdata/strb, axi_araddr/prot, axi_bresp, axi_rresp/rdata)
--               reset asynchronously to zero under OPT_LOWPOWER and are
--               clock-only unreset datapath when OPT_LOWPOWER is false
--               (two generate branches, since the reset branch may not test a
--               generic, RST-13). Dynamic conditions such as grant loss stay
--               synchronous inside the clocked branch (RST-13, RST-14). No
--               initial values (RST-07).
--
-- Original    : axilxbar.v of WB2AXIPSP (bus bridges and other odds and ends)
-- Purpose     : Create a full crossbar between NM AXI-lite sources (masters),
--               and NS AXI-lite slaves. Every master can talk to any slave,
--               provided it isn't already busy.
--
-- Performance : This core has been designed with the goal of being able to push
--               one transaction through the interconnect, from any master to
--               any slave, per clock cycle. This may perhaps be its most unique
--               feature. While throughput is good, latency is something else.
--
--               The arbiter requires a clock to switch, then another clock to
--               send data downstream. This creates a minimum two clock latency
--               up front. The return path suffers another clock of latency as
--               well, placing the minimum latency at four clocks. The minimum
--               write latency is at least one clock longer, since the write
--               data must wait for the write address before proceeding.
--
-- Usage       : To use, you must first set NM and NS to the number of masters
--               and the number of slaves you wish to connect to. You then need
--               to adjust the addresses of the slaves, found in SLAVE_ADDR.
--               Those bits that are relevant in SLAVE_ADDR must also be set in
--               SLAVE_MASK. Adjusting the data and address widths go without
--               saying.
--
--               Lower numbered masters are given priority in any "fight".
--
--               Channel grants are given on the condition that 1) they are
--               requested, 2) no other channel has a grant, 3) all of the
--               responses have been received from the current channel, and
--               4) the internal counters are not overflowing.
--
--               The core limits the number of outstanding transactions on any
--               channel to 1<<LGMAXBURST-1.
--
--               Channel grants are lost 1) after OPT_LINGER clocks of being
--               idle, or 2) when another master requests an idle (but still
--               lingering) channel assignment, or 3) once all the responses
--               have been returned to the current channel, and the current
--               master is requesting another channel.
--
--               A special slave is allocated for the case of no valid address.
--
--               Since the write channel has no address information, the write
--               data channel will always be delayed by at least one clock from
--               the write address channel.
--
--               If OPT_LOWPOWER is set, then unused values will be set to zero.
--               This can also be used to help identify relevant values within
--               any trace.
--
-- Note        : VHDL-93 generics cannot depend on other generics, so
--               SLAVE_ADDR and SLAVE_MASK have fixed 2048-bit width (supporting
--               NS * AW <= 2048, where AW = C_AXI_ADDR_WIDTH). Only the low
--               NS * AW bits are read.
--
-- Creator     : Dan Gisselquist, Ph.D., Gisselquist Technology, LLC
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
-- VHDL-93 translation for AXIL Studio; it is a derived work under the same
-- licence.
--------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity axilxbar is
    generic (
        C_AXI_DATA_WIDTH : positive range 8 to 1024 := 32;
        C_AXI_ADDR_WIDTH : positive range 1 to 64   := 32;
        -- NM is the number of master interfaces this core supports
        NM               : positive range 1 to 64   := 4;
        -- NS is the number of slave interfaces
        NS               : positive range 1 to 64   := 8;
        -- SLAVE_ADDR is a bit vector containing AW bits for each of the
        -- slaves indicating the base address of the slave (low NS*AW bits
        -- used). This goes with SLAVE_MASK below.
        SLAVE_ADDR       : std_logic_vector(2047 downto 0) :=
            x"00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_E0000000_C0000000_A0000000_80000000_60000000_40000000_10000000_00000000";
        -- SLAVE_MASK indicates which bits in the SLAVE_ADDR bit vector need
        -- to be checked to determine if a given address request maps to the
        -- given slave or not (low NS*AW bits used).
        SLAVE_MASK       : std_logic_vector(2047 downto 0) :=
            x"00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_00000000_E0000000_E0000000_E0000000_E0000000_E0000000_E0000000_F0000000_F0000000";
        -- If set, OPT_LOWPOWER will set all unused registers, both internal
        -- and external, to zero anytime their corresponding *VALID bit is clear
        OPT_LOWPOWER     : boolean := true;
        -- OPT_LINGER is the number of cycles to wait, following a transaction,
        -- before tearing down the bus grant.
        OPT_LINGER       : natural range 0 to 1024 := 4;
        -- LGMAXBURST is the log (base two) of the maximum number of requests
        -- that can be outstanding on any given channel at any given time.
        LGMAXBURST       : positive range 2 to 16 := 5
    );
    port (
        S_AXI_ACLK    : in  std_logic;
        S_AXI_ARESETN : in  std_logic;
        -- Incoming AXI4-lite slave port(s)
        S_AXI_AWVALID : in  std_logic_vector(NM-1 downto 0);
        S_AXI_AWREADY : out std_logic_vector(NM-1 downto 0);
        S_AXI_AWADDR  : in  std_logic_vector(NM*C_AXI_ADDR_WIDTH-1 downto 0);
        S_AXI_AWPROT  : in  std_logic_vector(NM*3-1 downto 0);
        --
        S_AXI_WVALID  : in  std_logic_vector(NM-1 downto 0);
        S_AXI_WREADY  : out std_logic_vector(NM-1 downto 0);
        S_AXI_WDATA   : in  std_logic_vector(NM*C_AXI_DATA_WIDTH-1 downto 0);
        S_AXI_WSTRB   : in  std_logic_vector(NM*(C_AXI_DATA_WIDTH/8)-1 downto 0);
        --
        S_AXI_BVALID  : out std_logic_vector(NM-1 downto 0);
        S_AXI_BREADY  : in  std_logic_vector(NM-1 downto 0);
        S_AXI_BRESP   : out std_logic_vector(NM*2-1 downto 0);
        --
        S_AXI_ARVALID : in  std_logic_vector(NM-1 downto 0);
        S_AXI_ARREADY : out std_logic_vector(NM-1 downto 0);
        S_AXI_ARADDR  : in  std_logic_vector(NM*C_AXI_ADDR_WIDTH-1 downto 0);
        S_AXI_ARPROT  : in  std_logic_vector(NM*3-1 downto 0);
        --
        S_AXI_RVALID  : out std_logic_vector(NM-1 downto 0);
        S_AXI_RREADY  : in  std_logic_vector(NM-1 downto 0);
        S_AXI_RDATA   : out std_logic_vector(NM*C_AXI_DATA_WIDTH-1 downto 0);
        S_AXI_RRESP   : out std_logic_vector(NM*2-1 downto 0);
        -- Outgoing AXI4-lite master port(s)
        M_AXI_AWADDR  : out std_logic_vector(NS*C_AXI_ADDR_WIDTH-1 downto 0);
        M_AXI_AWPROT  : out std_logic_vector(NS*3-1 downto 0);
        M_AXI_AWVALID : out std_logic_vector(NS-1 downto 0);
        M_AXI_AWREADY : in  std_logic_vector(NS-1 downto 0);
        --
        M_AXI_WDATA   : out std_logic_vector(NS*C_AXI_DATA_WIDTH-1 downto 0);
        M_AXI_WSTRB   : out std_logic_vector(NS*(C_AXI_DATA_WIDTH/8)-1 downto 0);
        M_AXI_WVALID  : out std_logic_vector(NS-1 downto 0);
        M_AXI_WREADY  : in  std_logic_vector(NS-1 downto 0);
        --
        M_AXI_BRESP   : in  std_logic_vector(NS*2-1 downto 0);
        M_AXI_BVALID  : in  std_logic_vector(NS-1 downto 0);
        M_AXI_BREADY  : out std_logic_vector(NS-1 downto 0);
        --
        M_AXI_ARADDR  : out std_logic_vector(NS*C_AXI_ADDR_WIDTH-1 downto 0);
        M_AXI_ARPROT  : out std_logic_vector(NS*3-1 downto 0);
        M_AXI_ARVALID : out std_logic_vector(NS-1 downto 0);
        M_AXI_ARREADY : in  std_logic_vector(NS-1 downto 0);
        --
        M_AXI_RDATA   : in  std_logic_vector(NS*C_AXI_DATA_WIDTH-1 downto 0);
        M_AXI_RRESP   : in  std_logic_vector(NS*2-1 downto 0);
        M_AXI_RVALID  : in  std_logic_vector(NS-1 downto 0);
        M_AXI_RREADY  : out std_logic_vector(NS-1 downto 0)
    );
end entity axilxbar;

architecture rtl of axilxbar is

    function clog2(n : positive) return natural is
        variable p : positive := 1;
        variable r : natural  := 0;
    begin
        while p < n loop
            p := p * 2;
            r := r + 1;
        end loop;
        return r;
    end function;

    function calc_lglinger(linger_val : natural) return positive is
    begin
        if linger_val > 1 then
            return clog2(linger_val + 1);
        end if;
        return 1;
    end function;

    function calc_lgnm(n : positive) return positive is
    begin
        if n > 1 then
            return clog2(n);
        end if;
        return 1;
    end function;

    function calc_lgns(n : positive) return positive is
    begin
        if n > 1 then
            return clog2(n + 1);
        end if;
        return 1;
    end function;

    function calc_nmfull(n : positive; lg : positive) return positive is
    begin
        if n > 1 then
            return 2 ** lg;
        end if;
        return 1;
    end function;

    function calc_nsfull(n : positive; lg : positive) return positive is
    begin
        if n > 1 then
            return 2 ** lg;
        end if;
        return 2;
    end function;

    function or_reduce(v : std_logic_vector) return std_logic is
        variable r : std_logic := '0';
    begin
        for k in v'range loop
            r := r or v(k);
        end loop;
        return r;
    end function;

    function and_reduce(v : std_logic_vector) return std_logic is
        variable r : std_logic := '1';
    begin
        for k in v'range loop
            r := r and v(k);
        end loop;
        return r;
    end function;

    -- Local parameters, derived from generics
    constant AW    : positive := C_AXI_ADDR_WIDTH;
    constant DW    : positive := C_AXI_DATA_WIDTH;
    constant STRBW : positive := C_AXI_DATA_WIDTH / 8;

    constant LGLINGER : positive := calc_lglinger(OPT_LINGER);
    constant LGNM     : positive := calc_lgnm(NM);
    constant LGNS     : positive := calc_lgns(NS);

    -- In order to use indexes, and hence fully balanced mux trees, it helps
    -- to make certain that we have a power of two based lookup. NMFULL
    -- is the number of masters in this lookup, with potentially some unused
    -- extra ones. NSFULL is defined similarly.
    constant NMFULL : positive := calc_nmfull(NM, LGNM);
    constant NSFULL : positive := calc_nsfull(NS, LGNS);

    constant INTERCONNECT_ERROR : std_logic_vector(1 downto 0) := "11";
    constant OPT_SKID_INPUT     : boolean := false;
    constant OPT_BUFFER_DECODER : boolean := true;

    type nsfull_vec_arr_nm is array (0 to NM-1) of std_logic_vector(NSFULL-1 downto 0);
    type nsfull_vec_arr_nm1 is array (0 to NM) of std_logic_vector(NSFULL-1 downto 0);
    type grant_arr_nm is array (0 to NM-1) of std_logic_vector(NS downto 0);
    type lgns_arr_nmfull is array (0 to NMFULL-1) of std_logic_vector(LGNS-1 downto 0);
    type lgnm_arr_nsfull is array (0 to NSFULL-1) of std_logic_vector(LGNM-1 downto 0);
    type addr_arr_nmfull is array (0 to NMFULL-1) of std_logic_vector(AW-1 downto 0);
    type prot_arr_nmfull is array (0 to NMFULL-1) of std_logic_vector(2 downto 0);
    type data_arr_nmfull is array (0 to NMFULL-1) of std_logic_vector(DW-1 downto 0);
    type strb_arr_nmfull is array (0 to NMFULL-1) of std_logic_vector(STRBW-1 downto 0);
    type addr_arr_nm is array (0 to NM-1) of std_logic_vector(AW-1 downto 0);
    type prot_arr_nm is array (0 to NM-1) of std_logic_vector(2 downto 0);
    type resp_arr_nm is array (0 to NM-1) of std_logic_vector(1 downto 0);
    type data_arr_nm is array (0 to NM-1) of std_logic_vector(DW-1 downto 0);
    type resp_arr_nsfull is array (0 to NSFULL-1) of std_logic_vector(1 downto 0);
    type data_arr_nsfull is array (0 to NSFULL-1) of std_logic_vector(DW-1 downto 0);
    type burst_arr_nm is array (0 to NM-1) of std_logic_vector(LGMAXBURST-1 downto 0);

    -- Internal mirrors of out ports (VHDL-93 cannot read out ports)
    signal i_s_axi_bvalid : std_logic_vector(NM-1 downto 0);
    signal i_s_axi_rvalid : std_logic_vector(NM-1 downto 0);
    signal i_m_axi_awvalid : std_logic_vector(NS-1 downto 0);
    signal i_m_axi_wvalid  : std_logic_vector(NS-1 downto 0);
    signal i_m_axi_arvalid : std_logic_vector(NS-1 downto 0);
    signal i_m_axi_rready  : std_logic_vector(NS-1 downto 0);

    -- Padded NMFULL vectors so indexing by mwindex(M)/mrindex(M) is always in bounds
    signal s_bvalid_full        : std_logic_vector(NMFULL-1 downto 0);
    signal s_bready_full        : std_logic_vector(NMFULL-1 downto 0);
    signal s_rvalid_full        : std_logic_vector(NMFULL-1 downto 0);
    signal s_rready_full        : std_logic_vector(NMFULL-1 downto 0);
    signal slave_awaccepts_full : std_logic_vector(NMFULL-1 downto 0);
    signal slave_waccepts_full  : std_logic_vector(NMFULL-1 downto 0);
    signal slave_raccepts_full  : std_logic_vector(NMFULL-1 downto 0);

    signal wrequest   : nsfull_vec_arr_nm;
    signal rrequest   : nsfull_vec_arr_nm;
    signal wrequested : nsfull_vec_arr_nm1;
    signal rrequested : nsfull_vec_arr_nm1;
    signal wgrant     : grant_arr_nm;
    signal rgrant     : grant_arr_nm;
    signal swgrant    : std_logic_vector(NM-1 downto 0);
    signal srgrant    : std_logic_vector(NM-1 downto 0);
    signal mwgrant    : std_logic_vector(NS-1 downto 0);
    signal mrgrant    : std_logic_vector(NS-1 downto 0);

    signal w_sawpending : burst_arr_nm;
    signal w_srpending  : burst_arr_nm;

    signal swfull  : std_logic_vector(NM-1 downto 0);
    signal srfull  : std_logic_vector(NM-1 downto 0);
    signal swempty : std_logic_vector(NM-1 downto 0);
    signal srempty : std_logic_vector(NM-1 downto 0);

    signal swindex : lgns_arr_nmfull;
    signal srindex : lgns_arr_nmfull;
    signal mwindex : lgnm_arr_nsfull;
    signal mrindex : lgnm_arr_nsfull;

    signal wdata_expected : std_logic_vector(NM-1 downto 0);

    -- The shadow buffers
    signal w_awvalid   : std_logic_vector(NMFULL-1 downto 0);
    signal w_wvalid    : std_logic_vector(NMFULL-1 downto 0);
    signal w_arvalid   : std_logic_vector(NMFULL-1 downto 0);
    signal dcd_awvalid : std_logic_vector(NM-1 downto 0);
    signal dcd_arvalid : std_logic_vector(NM-1 downto 0);

    signal m_awaddr : addr_arr_nmfull;
    signal m_awprot : prot_arr_nmfull;
    signal m_wdata  : data_arr_nmfull;
    signal m_wstrb  : strb_arr_nmfull;

    signal w_araddr : addr_arr_nmfull;
    signal w_arprot : prot_arr_nmfull;

    signal skd_awvalid : std_logic_vector(NM-1 downto 0);
    signal skd_awstall : std_logic_vector(NM-1 downto 0);
    signal skd_wvalid  : std_logic_vector(NM-1 downto 0);
    signal skd_arvalid : std_logic_vector(NM-1 downto 0);
    signal skd_arstall : std_logic_vector(NM-1 downto 0);
    signal skd_awaddr  : addr_arr_nm;
    signal skd_araddr  : addr_arr_nm;
    signal skd_awprot  : prot_arr_nm;
    signal skd_arprot  : prot_arr_nm;

    signal r_bvalid : std_logic_vector(NM-1 downto 0);
    signal r_bresp  : resp_arr_nm;

    signal m_awvalid : std_logic_vector(NSFULL-1 downto 0);
    signal m_awready : std_logic_vector(NSFULL-1 downto 0);
    signal m_wvalid  : std_logic_vector(NSFULL-1 downto 0);
    signal m_wready  : std_logic_vector(NSFULL-1 downto 0);
    signal m_bvalid  : std_logic_vector(NSFULL-1 downto 0);
    signal m_bresp   : resp_arr_nsfull;

    signal m_arvalid : std_logic_vector(NSFULL-1 downto 0);
    signal m_rvalid  : std_logic_vector(NSFULL-1 downto 0);
    signal m_arready : std_logic_vector(NSFULL-1 downto 0);
    signal m_rready  : std_logic_vector(NSFULL-1 downto 0);

    signal r_rvalid : std_logic_vector(NM-1 downto 0);
    signal r_rresp  : resp_arr_nm;
    signal r_rdata  : data_arr_nm;

    signal m_rdata : data_arr_nsfull;
    signal m_rresp : resp_arr_nsfull;

    signal slave_awaccepts : std_logic_vector(NM-1 downto 0);
    signal slave_waccepts  : std_logic_vector(NM-1 downto 0);
    signal slave_raccepts  : std_logic_vector(NM-1 downto 0);

begin

    S_AXI_BVALID  <= i_s_axi_bvalid;
    S_AXI_RVALID  <= i_s_axi_rvalid;
    M_AXI_AWVALID <= i_m_axi_awvalid;
    M_AXI_WVALID  <= i_m_axi_wvalid;
    M_AXI_ARVALID <= i_m_axi_arvalid;
    M_AXI_RREADY  <= i_m_axi_rready;

    process (i_s_axi_bvalid, S_AXI_BREADY, i_s_axi_rvalid, S_AXI_RREADY,
             slave_awaccepts, slave_waccepts, slave_raccepts)
    begin
        s_bvalid_full        <= (others => '0');
        s_bready_full        <= (others => '0');
        s_rvalid_full        <= (others => '0');
        s_rready_full        <= (others => '0');
        slave_awaccepts_full <= (others => '0');
        slave_waccepts_full  <= (others => '0');
        slave_raccepts_full  <= (others => '0');

        s_bvalid_full(NM-1 downto 0)        <= i_s_axi_bvalid;
        s_bready_full(NM-1 downto 0)        <= S_AXI_BREADY;
        s_rvalid_full(NM-1 downto 0)        <= i_s_axi_rvalid;
        s_rready_full(NM-1 downto 0)        <= S_AXI_RREADY;
        slave_awaccepts_full(NM-1 downto 0) <= slave_awaccepts;
        slave_waccepts_full(NM-1 downto 0)  <= slave_waccepts;
        slave_raccepts_full(NM-1 downto 0)  <= slave_raccepts;
    end process;

    ----------------------------------------------------------------------------
    -- m_[aw|w|b]*
    ----------------------------------------------------------------------------
    process (i_m_axi_awvalid, M_AXI_AWREADY, i_m_axi_wvalid, M_AXI_WREADY,
             M_AXI_BVALID, M_AXI_BRESP, M_AXI_RDATA, M_AXI_RRESP)
    begin
        m_awvalid <= (others => '1');
        m_awready <= (others => '1');
        m_wvalid  <= (others => '1');
        m_wready  <= (others => '1');
        m_bvalid  <= (others => '0');

        m_awvalid(NS-1 downto 0) <= i_m_axi_awvalid;
        m_awready(NS-1 downto 0) <= M_AXI_AWREADY;
        m_wvalid(NS-1 downto 0)  <= i_m_axi_wvalid;
        m_wready(NS-1 downto 0)  <= M_AXI_WREADY;
        m_bvalid(NS-1 downto 0)  <= M_AXI_BVALID;

        for idx_m in 0 to NS-1 loop
            m_bresp(idx_m) <= M_AXI_BRESP(idx_m*2+1 downto idx_m*2);
            m_rdata(idx_m) <= M_AXI_RDATA((idx_m+1)*DW-1 downto idx_m*DW);
            m_rresp(idx_m) <= M_AXI_RRESP(idx_m*2+1 downto idx_m*2);
        end loop;
        for idx_m in NS to NSFULL-1 loop
            m_bresp(idx_m) <= INTERCONNECT_ERROR;
            m_rdata(idx_m) <= (others => '0');
            m_rresp(idx_m) <= INTERCONNECT_ERROR;
        end loop;
    end process;

    ----------------------------------------------------------------------------
    -- DECODE_WRITE_REQUEST
    ----------------------------------------------------------------------------
    DECODE_WRITE_REQUEST : for N in 0 to NM-1 generate
        signal wdecode       : std_logic_vector(NS downto 0);
        signal r_mawvalid    : std_logic;
        signal r_mwvalid     : std_logic;
        signal awskid_iready : std_logic;
        signal awskid_idata  : std_logic_vector(AW+2 downto 0);
        signal awskid_odata  : std_logic_vector(AW+2 downto 0);
        signal wraddr_istall : std_logic;
        signal wskid_idata   : std_logic_vector(DW+STRBW-1 downto 0);
        signal wskid_odata   : std_logic_vector(DW+STRBW-1 downto 0);
        signal wskid_iready  : std_logic;
    begin
        awskid_idata  <= S_AXI_AWADDR((N+1)*AW-1 downto N*AW) & S_AXI_AWPROT(N*3+2 downto N*3);
        awskid_iready <= not skd_awstall(N);
        skd_awaddr(N) <= awskid_odata(AW+2 downto 3);
        skd_awprot(N) <= awskid_odata(2 downto 0);

        awskid : entity work.skidbuffer
            generic map (
                DW         => AW + 3,
                OPT_OUTREG => OPT_SKID_INPUT
            )
            port map (
                i_clk   => S_AXI_ACLK,
                rst_n   => S_AXI_ARESETN,
                i_valid => S_AXI_AWVALID(N),
                o_ready => S_AXI_AWREADY(N),
                i_data  => awskid_idata,
                o_valid => skd_awvalid(N),
                i_ready => awskid_iready,
                o_data  => awskid_odata
            );

        wraddr_istall <= (not dcd_awvalid(N)) or (not slave_awaccepts(N));

        wraddr : entity work.addrdecode
            generic map (
                AW             => AW,
                DW             => 3,
                NS             => NS,
                SLAVE_ADDR     => SLAVE_ADDR,
                SLAVE_MASK     => SLAVE_MASK,
                OPT_REGISTERED => OPT_BUFFER_DECODER
            )
            port map (
                i_clk    => S_AXI_ACLK,
                rst_n    => S_AXI_ARESETN,
                i_valid  => skd_awvalid(N),
                o_stall  => skd_awstall(N),
                i_addr   => skd_awaddr(N),
                i_data   => skd_awprot(N),
                o_valid  => dcd_awvalid(N),
                i_stall  => wraddr_istall,
                o_decode => wdecode,
                o_addr   => m_awaddr(N),
                o_data   => m_awprot(N)
            );

        wskid_idata  <= S_AXI_WDATA((N+1)*DW-1 downto N*DW) & S_AXI_WSTRB((N+1)*STRBW-1 downto N*STRBW);
        wskid_iready <= w_wvalid(N) and slave_waccepts(N);
        m_wdata(N)   <= wskid_odata(DW+STRBW-1 downto STRBW);
        m_wstrb(N)   <= wskid_odata(STRBW-1 downto 0);

        wskid : entity work.skidbuffer
            generic map (
                DW         => DW + STRBW,
                OPT_OUTREG => OPT_SKID_INPUT
            )
            port map (
                i_clk   => S_AXI_ACLK,
                rst_n   => S_AXI_ARESETN,
                i_valid => S_AXI_WVALID(N),
                o_ready => S_AXI_WREADY(N),
                i_data  => wskid_idata,
                o_valid => skd_wvalid(N),
                i_ready => wskid_iready,
                o_data  => wskid_odata
            );

        -- slave_awaccepts
        process (swgrant, swfull, wrequest, swindex, wgrant, m_awvalid, m_awready)
            variable v_accept : std_logic;
            variable v_idx    : natural;
        begin
            v_idx    := to_integer(unsigned(swindex(N)));
            v_accept := '1';
            if swgrant(N) = '0' then
                v_accept := '0';
            end if;
            if swfull(N) = '1' then
                v_accept := '0';
            end if;
            if wrequest(N)(v_idx) = '0' then
                v_accept := '0';
            end if;
            if wgrant(N)(NS) = '0' and m_awvalid(v_idx) = '1' and m_awready(v_idx) = '0' then
                v_accept := '0';
            end if;
            -- ERRORs are always accepted; back pressure is handled in the write side
            slave_awaccepts(N) <= v_accept;
        end process;

        -- slave_waccepts
        process (swgrant, wdata_expected, wgrant, m_wvalid, swindex, m_wready, i_s_axi_bvalid, S_AXI_BREADY)
            variable v_accept : std_logic;
            variable v_idx    : natural;
        begin
            v_idx    := to_integer(unsigned(swindex(N)));
            v_accept := '1';
            if swgrant(N) = '0' then
                v_accept := '0';
            end if;
            if wdata_expected(N) = '0' then
                v_accept := '0';
            end if;
            if wgrant(N)(NS) = '0' and m_wvalid(v_idx) = '1' and m_wready(v_idx) = '0' then
                v_accept := '0';
            end if;
            if wgrant(N)(NS) = '1' and i_s_axi_bvalid(N) = '1' and S_AXI_BREADY(N) = '0' then
                v_accept := '0';
            end if;
            slave_waccepts(N) <= v_accept;
        end process;

        -- r_mawvalid, r_mwvalid
        process (dcd_awvalid, swfull, skd_wvalid, wdecode)
        begin
            r_mawvalid <= dcd_awvalid(N) and (not swfull(N));
            r_mwvalid  <= skd_wvalid(N);
            wrequest(N) <= (others => '0');
            if swfull(N) = '0' then
                wrequest(N)(NS downto 0) <= wdecode;
            end if;
        end process;

        w_awvalid(N) <= r_mawvalid;
        w_wvalid(N)  <= r_mwvalid;
    end generate DECODE_WRITE_REQUEST;

    UNUSED_WSKID_BUFFERS : for N in NM to NMFULL-1 generate
    begin
        w_awvalid(N) <= '0';
        w_wvalid(N)  <= '0';
        m_awaddr(N)  <= (others => '0');
        m_awprot(N)  <= (others => '0');
        m_wdata(N)   <= (others => '0');
        m_wstrb(N)   <= (others => '0');
    end generate UNUSED_WSKID_BUFFERS;

    ----------------------------------------------------------------------------
    -- DECODE_READ_REQUEST
    ----------------------------------------------------------------------------
    DECODE_READ_REQUEST : for N in 0 to NM-1 generate
        signal rdecode       : std_logic_vector(NS downto 0);
        signal r_marvalid    : std_logic;
        signal arskid_iready : std_logic;
        signal arskid_idata  : std_logic_vector(AW+2 downto 0);
        signal arskid_odata  : std_logic_vector(AW+2 downto 0);
        signal rdaddr_istall : std_logic;
    begin
        arskid_idata  <= S_AXI_ARADDR((N+1)*AW-1 downto N*AW) & S_AXI_ARPROT(N*3+2 downto N*3);
        arskid_iready <= not skd_arstall(N);
        skd_araddr(N) <= arskid_odata(AW+2 downto 3);
        skd_arprot(N) <= arskid_odata(2 downto 0);

        arskid : entity work.skidbuffer
            generic map (
                DW         => AW + 3,
                OPT_OUTREG => OPT_SKID_INPUT
            )
            port map (
                i_clk   => S_AXI_ACLK,
                rst_n   => S_AXI_ARESETN,
                i_valid => S_AXI_ARVALID(N),
                o_ready => S_AXI_ARREADY(N),
                i_data  => arskid_idata,
                o_valid => skd_arvalid(N),
                i_ready => arskid_iready,
                o_data  => arskid_odata
            );

        rdaddr_istall <= (not w_arvalid(N)) or (not slave_raccepts(N));

        rdaddr : entity work.addrdecode
            generic map (
                AW             => AW,
                DW             => 3,
                NS             => NS,
                SLAVE_ADDR     => SLAVE_ADDR,
                SLAVE_MASK     => SLAVE_MASK,
                OPT_REGISTERED => OPT_BUFFER_DECODER
            )
            port map (
                i_clk    => S_AXI_ACLK,
                rst_n    => S_AXI_ARESETN,
                i_valid  => skd_arvalid(N),
                o_stall  => skd_arstall(N),
                i_addr   => skd_araddr(N),
                i_data   => skd_arprot(N),
                o_valid  => dcd_arvalid(N),
                i_stall  => rdaddr_istall,
                o_decode => rdecode,
                o_addr   => w_araddr(N),
                o_data   => w_arprot(N)
            );

        -- r_marvalid -> w_arvalid(N)
        process (dcd_arvalid, srfull, rdecode)
        begin
            r_marvalid  <= dcd_arvalid(N) and (not srfull(N));
            rrequest(N) <= (others => '0');
            if srfull(N) = '0' then
                rrequest(N)(NS downto 0) <= rdecode;
            end if;
        end process;

        w_arvalid(N) <= r_marvalid;

        -- slave_raccepts
        process (srgrant, srfull, rrequest, srindex, rgrant, m_arvalid, m_arready,
                 i_s_axi_rvalid, S_AXI_RREADY)
            variable v_accept : std_logic;
            variable v_idx    : natural;
        begin
            v_idx    := to_integer(unsigned(srindex(N)));
            v_accept := '1';
            if srgrant(N) = '0' then
                v_accept := '0';
            end if;
            if srfull(N) = '1' then
                v_accept := '0';
            end if;
            if rrequest(N)(v_idx) = '0' then
                v_accept := '0';
            end if;
            if rgrant(N)(NS) = '0' then
                if m_arvalid(v_idx) = '1' and m_arready(v_idx) = '0' then
                    v_accept := '0';
                end if;
            elsif i_s_axi_rvalid(N) = '1' and S_AXI_RREADY(N) = '0' then
                v_accept := '0';
            end if;
            slave_raccepts(N) <= v_accept;
        end process;
    end generate DECODE_READ_REQUEST;

    UNUSED_RSKID_BUFFERS : for N in NM to NMFULL-1 generate
    begin
        w_arvalid(N) <= '0';
        w_araddr(N)  <= (others => '0');
        w_arprot(N)  <= (others => '0');
    end generate UNUSED_RSKID_BUFFERS;

    ----------------------------------------------------------------------------
    -- wrequested
    ----------------------------------------------------------------------------
    DECONFLICT_WRITE_REQUESTS : process (wrequest, wgrant, swgrant, swempty)
        variable v_wrequested : nsfull_vec_arr_nm1;
    begin
        for idx_n in 0 to NM loop
            v_wrequested(idx_n) := (others => '0');
        end loop;

        for idx_m in 0 to NS-1 loop
            v_wrequested(0)(idx_m) := '0';
            for idx_n in 1 to NM-1 loop
                -- Continue to request any channel with a grant and pending operations
                if wrequest(idx_n-1)(idx_m) = '1' and wgrant(idx_n-1)(idx_m) = '1' then
                    v_wrequested(idx_n)(idx_m) := '1';
                end if;
                if wrequest(idx_n-1)(idx_m) = '1' and (swgrant(idx_n-1) = '0' or swempty(idx_n-1) = '1') then
                    v_wrequested(idx_n)(idx_m) := '1';
                end if;
                -- Otherwise, if it's already claimed, then it can't be claimed again
                if v_wrequested(idx_n-1)(idx_m) = '1' then
                    v_wrequested(idx_n)(idx_m) := '1';
                end if;
            end loop;
            v_wrequested(NM)(idx_m) := wrequest(NM-1)(idx_m) or v_wrequested(NM-1)(idx_m);
        end loop;

        wrequested <= v_wrequested;
    end process DECONFLICT_WRITE_REQUESTS;

    ----------------------------------------------------------------------------
    -- rrequested
    ----------------------------------------------------------------------------
    DECONFLICT_READ_REQUESTS : process (rrequest, rgrant, srgrant, srempty)
        variable v_rrequested : nsfull_vec_arr_nm1;
    begin
        for idx_n in 0 to NM loop
            v_rrequested(idx_n) := (others => '0');
        end loop;

        for idx_m in 0 to NS-1 loop
            v_rrequested(0)(idx_m) := '0';
            for idx_n in 1 to NM-1 loop
                -- Continue to request any channel with a grant and pending operations
                if rrequest(idx_n-1)(idx_m) = '1' and rgrant(idx_n-1)(idx_m) = '1' then
                    v_rrequested(idx_n)(idx_m) := '1';
                end if;
                if rrequest(idx_n-1)(idx_m) = '1' and (srgrant(idx_n-1) = '0' or srempty(idx_n-1) = '1') then
                    v_rrequested(idx_n)(idx_m) := '1';
                end if;
                -- Otherwise, if it's already claimed, then it can't be claimed again
                if v_rrequested(idx_n-1)(idx_m) = '1' then
                    v_rrequested(idx_n)(idx_m) := '1';
                end if;
            end loop;
            v_rrequested(NM)(idx_m) := rrequest(NM-1)(idx_m) or v_rrequested(NM-1)(idx_m);
        end loop;

        rrequested <= v_rrequested;
    end process DECONFLICT_READ_REQUESTS;

    ----------------------------------------------------------------------------
    -- mwgrant, mrgrant
    ----------------------------------------------------------------------------
    GEN_GRANT : for M in 0 to NS-1 generate
    begin
        process (wgrant)
            variable v_g : std_logic;
        begin
            v_g := '0';
            for idx_n in 0 to NM-1 loop
                if wgrant(idx_n)(M) = '1' then
                    v_g := '1';
                end if;
            end loop;
            mwgrant(M) <= v_g;
        end process;

        process (rgrant)
            variable v_g : std_logic;
        begin
            v_g := '0';
            for idx_n in 0 to NM-1 loop
                if rgrant(idx_n)(M) = '1' then
                    v_g := '1';
                end if;
            end loop;
            mrgrant(M) <= v_g;
        end process;
    end generate GEN_GRANT;

    ----------------------------------------------------------------------------
    -- ARBITRATE_WRITE_REQUESTS
    ----------------------------------------------------------------------------
    ARBITRATE_WRITE_REQUESTS : for N in 0 to NM-1 generate
        signal stay_on_channel                : std_logic;
        signal requested_channel_is_available : std_logic;
        signal leave_channel                  : std_logic;
        signal requested_index                : std_logic_vector(LGNS-1 downto 0);
        signal linger                         : std_logic;
        signal write_requests                 : std_logic_vector(NSFULL-1 downto 0);
        signal r_swindex                      : std_logic_vector(LGNS-1 downto 0);
    begin
        -- stay_on_channel
        process (wrequest, wgrant, swgrant, swempty)
            variable v_stay : std_logic;
        begin
            v_stay := or_reduce(wrequest(N)(NS downto 0) and wgrant(N));
            if swgrant(N) = '1' and swempty(N) = '0' then
                v_stay := '1';
            end if;
            stay_on_channel <= v_stay;
        end process;

        -- requested_channel_is_available
        process (wrequest, mwgrant, wrequested, w_awvalid)
            variable v_avail : std_logic;
        begin
            v_avail := or_reduce(wrequest(N)(NS-1 downto 0)
                                 and (not mwgrant)
                                 and (not wrequested(N)(NS-1 downto 0)));
            if wrequest(N)(NS) = '1' then
                v_avail := '1';
            end if;
            if NM < 2 then
                v_avail := w_awvalid(N);
            end if;
            requested_channel_is_available <= v_avail;
        end process;

        NO_LINGER : if OPT_LINGER = 0 generate
        begin
            linger <= '0';
        end generate NO_LINGER;

        WRITE_LINGER : if OPT_LINGER /= 0 generate
            signal linger_counter : unsigned(LGLINGER-1 downto 0);
            signal r_linger       : std_logic;
        begin
            process (S_AXI_ACLK, S_AXI_ARESETN)
            begin
                if S_AXI_ARESETN = '0' then
                    r_linger       <= '0';
                    linger_counter <= (others => '0');
                elsif rising_edge(S_AXI_ACLK) then
                    if wgrant(N)(NS) = '1' then
                        r_linger       <= '0';
                        linger_counter <= (others => '0');
                    elsif swempty(N) = '0' or i_s_axi_bvalid(N) = '1' then
                        linger_counter <= to_unsigned(OPT_LINGER, LGLINGER);
                        r_linger       <= '1';
                    elsif linger_counter > 0 then
                        if linger_counter > 1 then
                            r_linger <= '1';
                        else
                            r_linger <= '0';
                        end if;
                        linger_counter <= linger_counter - 1;
                    else
                        r_linger <= '0';
                    end if;
                end if;
            end process;

            linger <= r_linger;
        end generate WRITE_LINGER;

        -- leave_channel
        process (w_awvalid, linger, wrequested, r_swindex, wrequest)
            variable v_leave : std_logic;
            variable v_idx   : natural;
        begin
            v_idx   := to_integer(unsigned(r_swindex));
            v_leave := '0';
            if w_awvalid(N) = '0' and (linger = '0' or wrequested(NM)(v_idx) = '1') then
                -- Leave the channel after OPT_LINGER counts of the channel
                -- being idle, or when someone else asks for the channel
                v_leave := '1';
            end if;
            if w_awvalid(N) = '1' and wrequest(N)(v_idx) = '0' then
                -- Need to leave this channel to connect to any other channel
                v_leave := '1';
            end if;
            leave_channel <= v_leave;
        end process;

        -- wgrant, swgrant
        process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                wgrant(N)  <= (others => '0');
                swgrant(N) <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                if stay_on_channel = '0' then
                    if requested_channel_is_available = '1' then
                        -- Switching channels
                        swgrant(N) <= '1';
                        wgrant(N)  <= wrequest(N)(NS downto 0);
                    elsif leave_channel = '1' then
                        swgrant(N) <= '0';
                        wgrant(N)  <= (others => '0');
                    end if;
                end if;
            end if;
        end process;

        -- requested_index
        write_requests <= wrequest(N);

        process (write_requests)
            variable v_idx : std_logic_vector(LGNS-1 downto 0);
        begin
            v_idx := (others => '0');
            for idx_m in 0 to NS loop
                if write_requests(idx_m) = '1' then
                    v_idx := v_idx or std_logic_vector(to_unsigned(idx_m, LGNS));
                end if;
            end loop;
            requested_index <= v_idx;
        end process;

        -- swindex (control-path mux select, reset asynchronously, RST-09)
        process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                r_swindex <= (others => '0');
            elsif rising_edge(S_AXI_ACLK) then
                if stay_on_channel = '0' and requested_channel_is_available = '1' then
                    r_swindex <= requested_index;
                end if;
            end if;
        end process;

        swindex(N) <= r_swindex;
    end generate ARBITRATE_WRITE_REQUESTS;

    EMPTY_WRITE_REQUEST : for N in NM to NMFULL-1 generate
    begin
        swindex(N) <= (others => '0');
    end generate EMPTY_WRITE_REQUEST;

    ----------------------------------------------------------------------------
    -- ARBITRATE_READ_REQUESTS
    ----------------------------------------------------------------------------
    ARBITRATE_READ_REQUESTS : for N in 0 to NM-1 generate
        signal stay_on_channel                : std_logic;
        signal requested_channel_is_available : std_logic;
        signal leave_channel                  : std_logic;
        signal requested_index                : std_logic_vector(LGNS-1 downto 0);
        signal linger                         : std_logic;
        signal read_requests                  : std_logic_vector(NSFULL-1 downto 0);
        signal r_srindex                      : std_logic_vector(LGNS-1 downto 0);
    begin
        -- stay_on_channel
        process (rrequest, rgrant, srgrant, srempty)
            variable v_stay : std_logic;
        begin
            v_stay := or_reduce(rrequest(N)(NS downto 0) and rgrant(N));
            if srgrant(N) = '1' and srempty(N) = '0' then
                v_stay := '1';
            end if;
            stay_on_channel <= v_stay;
        end process;

        -- requested_channel_is_available
        process (rrequest, mrgrant, rrequested, w_arvalid)
            variable v_avail : std_logic;
        begin
            v_avail := or_reduce(rrequest(N)(NS-1 downto 0)
                                 and (not mrgrant)
                                 and (not rrequested(N)(NS-1 downto 0)));
            if rrequest(N)(NS) = '1' then
                v_avail := '1';
            end if;
            if NM < 2 then
                v_avail := w_arvalid(N);
            end if;
            requested_channel_is_available <= v_avail;
        end process;

        NO_LINGER : if OPT_LINGER = 0 generate
        begin
            linger <= '0';
        end generate NO_LINGER;

        READ_LINGER : if OPT_LINGER /= 0 generate
            signal linger_counter : unsigned(LGLINGER-1 downto 0);
            signal r_linger       : std_logic;
        begin
            process (S_AXI_ACLK, S_AXI_ARESETN)
            begin
                if S_AXI_ARESETN = '0' then
                    r_linger       <= '0';
                    linger_counter <= (others => '0');
                elsif rising_edge(S_AXI_ACLK) then
                    if rgrant(N)(NS) = '1' then
                        r_linger       <= '0';
                        linger_counter <= (others => '0');
                    elsif srempty(N) = '0' or i_s_axi_rvalid(N) = '1' then
                        linger_counter <= to_unsigned(OPT_LINGER, LGLINGER);
                        r_linger       <= '1';
                    elsif linger_counter > 0 then
                        if linger_counter > 1 then
                            r_linger <= '1';
                        else
                            r_linger <= '0';
                        end if;
                        linger_counter <= linger_counter - 1;
                    else
                        r_linger <= '0';
                    end if;
                end if;
            end process;

            linger <= r_linger;
        end generate READ_LINGER;

        -- leave_channel
        process (w_arvalid, linger, rrequested, r_srindex, rrequest)
            variable v_leave : std_logic;
            variable v_idx   : natural;
        begin
            v_idx   := to_integer(unsigned(r_srindex));
            v_leave := '0';
            if w_arvalid(N) = '0' and (linger = '0' or rrequested(NM)(v_idx) = '1') then
                -- Leave the channel after OPT_LINGER counts of the channel
                -- being idle, or when someone else asks for the channel
                v_leave := '1';
            end if;
            if w_arvalid(N) = '1' and rrequest(N)(v_idx) = '0' then
                -- Need to leave this channel to connect to any other channel
                v_leave := '1';
            end if;
            leave_channel <= v_leave;
        end process;

        -- rgrant, srgrant
        process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                rgrant(N)  <= (others => '0');
                srgrant(N) <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                if stay_on_channel = '0' then
                    if requested_channel_is_available = '1' then
                        -- Switching channels
                        srgrant(N) <= '1';
                        rgrant(N)  <= rrequest(N)(NS downto 0);
                    elsif leave_channel = '1' then
                        srgrant(N) <= '0';
                        rgrant(N)  <= (others => '0');
                    end if;
                end if;
            end if;
        end process;

        -- requested_index
        read_requests <= rrequest(N);

        process (read_requests)
            variable v_idx : std_logic_vector(LGNS-1 downto 0);
        begin
            v_idx := (others => '0');
            for idx_m in 0 to NS loop
                if read_requests(idx_m) = '1' then
                    v_idx := v_idx or std_logic_vector(to_unsigned(idx_m, LGNS));
                end if;
            end loop;
            requested_index <= v_idx;
        end process;

        -- srindex (control-path mux select, reset asynchronously, RST-09)
        process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                r_srindex <= (others => '0');
            elsif rising_edge(S_AXI_ACLK) then
                if stay_on_channel = '0' and requested_channel_is_available = '1' then
                    r_srindex <= requested_index;
                end if;
            end if;
        end process;

        srindex(N) <= r_srindex;
    end generate ARBITRATE_READ_REQUESTS;

    EMPTY_READ_REQUEST : for N in NM to NMFULL-1 generate
    begin
        srindex(N) <= (others => '0');
    end generate EMPTY_READ_REQUEST;

    ----------------------------------------------------------------------------
    -- Calculate mwindex
    ----------------------------------------------------------------------------
    SLAVE_WRITE_INDEX : for M in 0 to NS-1 generate
    begin
        ONE_MASTER : if NM <= 1 generate
        begin
            mwindex(M) <= (others => '0');
        end generate ONE_MASTER;

        MULTIPLE_MASTERS : if NM > 1 generate
            signal reswindex : std_logic_vector(LGNM-1 downto 0);
            signal r_mwindex : std_logic_vector(LGNM-1 downto 0);
        begin
            process (swgrant, swempty, wrequest, wrequested)
                variable v_idx : std_logic_vector(LGNM-1 downto 0);
            begin
                v_idx := (others => '0');
                for idx_n in 0 to NM-1 loop
                    if (swgrant(idx_n) = '0' or swempty(idx_n) = '1')
                       and (wrequest(idx_n)(M) = '1' and wrequested(idx_n)(M) = '0') then
                        v_idx := v_idx or std_logic_vector(to_unsigned(idx_n, LGNM));
                    end if;
                end loop;
                reswindex <= v_idx;
            end process;

            -- mwindex (control-path mux select, reset asynchronously, RST-09)
            process (S_AXI_ACLK, S_AXI_ARESETN)
            begin
                if S_AXI_ARESETN = '0' then
                    r_mwindex <= (others => '0');
                elsif rising_edge(S_AXI_ACLK) then
                    if mwgrant(M) = '0' then
                        r_mwindex <= reswindex;
                    end if;
                end if;
            end process;

            mwindex(M) <= r_mwindex;
        end generate MULTIPLE_MASTERS;
    end generate SLAVE_WRITE_INDEX;

    NO_WRITE_INDEX : for M in NS to NSFULL-1 generate
    begin
        mwindex(M) <= (others => '0');
    end generate NO_WRITE_INDEX;

    ----------------------------------------------------------------------------
    -- Calculate mrindex
    ----------------------------------------------------------------------------
    SLAVE_READ_INDEX : for M in 0 to NS-1 generate
    begin
        ONE_MASTER : if NM <= 1 generate
        begin
            -- If there's only one master, mrindex can always point to
            -- that master--no logic required
            mrindex(M) <= (others => '0');
        end generate ONE_MASTER;

        MULTIPLE_MASTERS : if NM > 1 generate
            signal resrindex : std_logic_vector(LGNM-1 downto 0);
            signal r_mrindex : std_logic_vector(LGNM-1 downto 0);
        begin
            process (srgrant, srempty, rrequest, rrequested)
                variable v_idx : std_logic_vector(LGNM-1 downto 0);
            begin
                v_idx := (others => '0');
                for idx_n in 0 to NM-1 loop
                    if (srgrant(idx_n) = '0' or srempty(idx_n) = '1')
                       and (rrequest(idx_n)(M) = '1' and rrequested(idx_n)(M) = '0') then
                        v_idx := v_idx or std_logic_vector(to_unsigned(idx_n, LGNM));
                    end if;
                end loop;
                resrindex <= v_idx;
            end process;

            -- mrindex (control-path mux select, reset asynchronously, RST-09)
            process (S_AXI_ACLK, S_AXI_ARESETN)
            begin
                if S_AXI_ARESETN = '0' then
                    r_mrindex <= (others => '0');
                elsif rising_edge(S_AXI_ACLK) then
                    if mrgrant(M) = '0' then
                        r_mrindex <= resrindex;
                    end if;
                end if;
            end process;

            mrindex(M) <= r_mrindex;
        end generate MULTIPLE_MASTERS;
    end generate SLAVE_READ_INDEX;

    NO_READ_INDEX : for M in NS to NSFULL-1 generate
    begin
        mrindex(M) <= (others => '0');
    end generate NO_READ_INDEX;

    ----------------------------------------------------------------------------
    -- Assign write outputs to the various slaves
    ----------------------------------------------------------------------------
    WRITE_SLAVE_OUTPUTS : for M in 0 to NS-1 generate
        signal axi_awvalid : std_logic;
        signal axi_awaddr  : std_logic_vector(AW-1 downto 0);
        signal axi_awprot  : std_logic_vector(2 downto 0);

        signal axi_wvalid : std_logic;
        signal axi_wdata  : std_logic_vector(DW-1 downto 0);
        signal axi_wstrb  : std_logic_vector(STRBW-1 downto 0);

        signal axi_bready : std_logic;

        signal sawstall : std_logic;
        signal swstall  : std_logic;
        signal mbstall  : std_logic;
    begin
        sawstall <= axi_awvalid and (not M_AXI_AWREADY(M));
        swstall  <= axi_wvalid and (not M_AXI_WREADY(M));
        mbstall  <= s_bvalid_full(to_integer(unsigned(mwindex(M))))
                    and (not s_bready_full(to_integer(unsigned(mwindex(M)))));

        -- axi_awvalid (control path, RST-09, RST-21)
        process (S_AXI_ACLK, S_AXI_ARESETN)
            variable v_idx : natural;
        begin
            if S_AXI_ARESETN = '0' then
                axi_awvalid <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                v_idx := to_integer(unsigned(mwindex(M)));
                if mwgrant(M) = '0' then
                    axi_awvalid <= '0';
                elsif sawstall = '0' then
                    axi_awvalid <= w_awvalid(v_idx) and slave_awaccepts_full(v_idx);
                end if;
            end if;
        end process;

        -- axi_awaddr, axi_awprot: reset under OPT_LOWPOWER, unreset datapath otherwise (RST-11, RST-12, RST-13)
        gen_awdata_lowpower : if OPT_LOWPOWER generate
            process (S_AXI_ACLK, S_AXI_ARESETN)
                variable v_idx : natural;
            begin
                if S_AXI_ARESETN = '0' then
                    axi_awaddr <= (others => '0');
                    axi_awprot <= (others => '0');
                elsif rising_edge(S_AXI_ACLK) then
                    v_idx := to_integer(unsigned(mwindex(M)));
                    if mwgrant(M) = '0' then
                        axi_awaddr <= (others => '0');
                        axi_awprot <= (others => '0');
                    elsif sawstall = '0' then
                        if w_awvalid(v_idx) = '1' and slave_awaccepts_full(v_idx) = '1' then
                            axi_awaddr <= m_awaddr(v_idx);
                            axi_awprot <= m_awprot(v_idx);
                        else
                            axi_awaddr <= (others => '0');
                            axi_awprot <= (others => '0');
                        end if;
                    end if;
                end if;
            end process;
        end generate;

        gen_awdata_plain : if not OPT_LOWPOWER generate
            process (S_AXI_ACLK)
                variable v_idx : natural;
            begin
                if rising_edge(S_AXI_ACLK) then
                    v_idx := to_integer(unsigned(mwindex(M)));
                    if sawstall = '0' then
                        axi_awaddr <= m_awaddr(v_idx);
                        axi_awprot <= m_awprot(v_idx);
                    end if;
                end if;
            end process;
        end generate;

        -- axi_wvalid (control path, RST-09, RST-21)
        process (S_AXI_ACLK, S_AXI_ARESETN)
            variable v_idx : natural;
        begin
            if S_AXI_ARESETN = '0' then
                axi_wvalid <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                v_idx := to_integer(unsigned(mwindex(M)));
                if mwgrant(M) = '0' then
                    axi_wvalid <= '0';
                elsif swstall = '0' then
                    axi_wvalid <= w_wvalid(v_idx) and slave_waccepts_full(v_idx);
                end if;
            end if;
        end process;

        -- axi_wdata, axi_wstrb: reset under OPT_LOWPOWER, unreset datapath otherwise (RST-11, RST-12, RST-13)
        gen_wdata_lowpower : if OPT_LOWPOWER generate
            process (S_AXI_ACLK, S_AXI_ARESETN)
                variable v_idx : natural;
            begin
                if S_AXI_ARESETN = '0' then
                    axi_wdata <= (others => '0');
                    axi_wstrb <= (others => '0');
                elsif rising_edge(S_AXI_ACLK) then
                    v_idx := to_integer(unsigned(mwindex(M)));
                    if mwgrant(M) = '0' then
                        axi_wdata <= (others => '0');
                        axi_wstrb <= (others => '0');
                    elsif swstall = '0' then
                        if w_wvalid(v_idx) = '1' and slave_waccepts_full(v_idx) = '1' then
                            axi_wdata <= m_wdata(v_idx);
                            axi_wstrb <= m_wstrb(v_idx);
                        else
                            axi_wdata <= (others => '0');
                            axi_wstrb <= (others => '0');
                        end if;
                    end if;
                end if;
            end process;
        end generate;

        gen_wdata_plain : if not OPT_LOWPOWER generate
            process (S_AXI_ACLK)
                variable v_idx : natural;
            begin
                if rising_edge(S_AXI_ACLK) then
                    v_idx := to_integer(unsigned(mwindex(M)));
                    if swstall = '0' then
                        axi_wdata <= m_wdata(v_idx);
                        axi_wstrb <= m_wstrb(v_idx);
                    end if;
                end if;
            end process;
        end generate;

        -- axi_bready (control path, RST-09)
        process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                axi_bready <= '1';
            elsif rising_edge(S_AXI_ACLK) then
                if mwgrant(M) = '0' then
                    axi_bready <= '1';
                elsif mbstall = '0' then
                    axi_bready <= '1';
                elsif M_AXI_BVALID(M) = '1' then
                    axi_bready <= '0';
                end if;
            end if;
        end process;

        i_m_axi_awvalid(M)                      <= axi_awvalid;
        M_AXI_AWADDR((M+1)*AW-1 downto M*AW)    <= axi_awaddr;
        M_AXI_AWPROT(M*3+2 downto M*3)          <= axi_awprot;

        i_m_axi_wvalid(M)                       <= axi_wvalid;
        M_AXI_WDATA((M+1)*DW-1 downto M*DW)     <= axi_wdata;
        M_AXI_WSTRB((M+1)*STRBW-1 downto M*STRBW) <= axi_wstrb;

        M_AXI_BREADY(M) <= axi_bready;
    end generate WRITE_SLAVE_OUTPUTS;

    ----------------------------------------------------------------------------
    -- Assign read outputs to the various slaves
    ----------------------------------------------------------------------------
    READ_SLAVE_OUTPUTS : for M in 0 to NS-1 generate
        signal axi_arvalid : std_logic;
        signal axi_araddr  : std_logic_vector(AW-1 downto 0);
        signal axi_arprot  : std_logic_vector(2 downto 0);

        signal axi_rready : std_logic;

        signal arstall : std_logic;
        signal srstall : std_logic;
    begin
        arstall <= axi_arvalid and (not M_AXI_ARREADY(M));
        srstall <= s_rvalid_full(to_integer(unsigned(mrindex(M))))
                   and (not s_rready_full(to_integer(unsigned(mrindex(M)))));

        -- axi_arvalid (control path, RST-09, RST-21)
        process (S_AXI_ACLK, S_AXI_ARESETN)
            variable v_idx : natural;
        begin
            if S_AXI_ARESETN = '0' then
                axi_arvalid <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                v_idx := to_integer(unsigned(mrindex(M)));
                if mrgrant(M) = '0' then
                    axi_arvalid <= '0';
                elsif arstall = '0' then
                    axi_arvalid <= w_arvalid(v_idx) and slave_raccepts_full(v_idx);
                end if;
            end if;
        end process;

        -- axi_araddr, axi_arprot: reset under OPT_LOWPOWER, unreset datapath otherwise (RST-11, RST-12, RST-13)
        gen_ardata_lowpower : if OPT_LOWPOWER generate
            process (S_AXI_ACLK, S_AXI_ARESETN)
                variable v_idx : natural;
            begin
                if S_AXI_ARESETN = '0' then
                    axi_araddr <= (others => '0');
                    axi_arprot <= (others => '0');
                elsif rising_edge(S_AXI_ACLK) then
                    v_idx := to_integer(unsigned(mrindex(M)));
                    if mrgrant(M) = '0' then
                        axi_araddr <= (others => '0');
                        axi_arprot <= (others => '0');
                    elsif arstall = '0' then
                        if w_arvalid(v_idx) = '1' and slave_raccepts_full(v_idx) = '1' then
                            if NM = 1 then
                                axi_araddr <= w_araddr(0);
                                axi_arprot <= w_arprot(0);
                            else
                                axi_araddr <= w_araddr(v_idx);
                                axi_arprot <= w_arprot(v_idx);
                            end if;
                        else
                            axi_araddr <= (others => '0');
                            axi_arprot <= (others => '0');
                        end if;
                    end if;
                end if;
            end process;
        end generate;

        gen_ardata_plain : if not OPT_LOWPOWER generate
            process (S_AXI_ACLK)
                variable v_idx : natural;
            begin
                if rising_edge(S_AXI_ACLK) then
                    v_idx := to_integer(unsigned(mrindex(M)));
                    if arstall = '0' then
                        if NM = 1 then
                            axi_araddr <= w_araddr(0);
                            axi_arprot <= w_arprot(0);
                        else
                            axi_araddr <= w_araddr(v_idx);
                            axi_arprot <= w_arprot(v_idx);
                        end if;
                    end if;
                end if;
            end process;
        end generate;

        -- axi_rready (control path, RST-09)
        process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                axi_rready <= '1';
            elsif rising_edge(S_AXI_ACLK) then
                if mrgrant(M) = '0' then
                    axi_rready <= '1';
                elsif srstall = '0' then
                    axi_rready <= '1';
                elsif M_AXI_RVALID(M) = '1' and axi_rready = '1' then
                    axi_rready <= '0';
                end if;
            end if;
        end process;

        i_m_axi_arvalid(M)                   <= axi_arvalid;
        M_AXI_ARADDR((M+1)*AW-1 downto M*AW) <= axi_araddr;
        M_AXI_ARPROT(M*3+2 downto M*3)       <= axi_arprot;

        i_m_axi_rready(M) <= axi_rready;
    end generate READ_SLAVE_OUTPUTS;

    ----------------------------------------------------------------------------
    -- Return values (write channel)
    ----------------------------------------------------------------------------
    WRITE_RETURN_CHANNEL : for N in 0 to NM-1 generate
        signal axi_bvalid   : std_logic;
        signal axi_bresp    : std_logic_vector(1 downto 0);
        signal i_axi_bvalid : std_logic;
        signal i_axi_bresp  : std_logic_vector(1 downto 0);
        signal mbstall      : std_logic;
    begin
        process (wgrant, w_wvalid, slave_waccepts, m_bvalid, swindex)
        begin
            if wgrant(N)(NS) = '1' then
                i_axi_bvalid <= w_wvalid(N) and slave_waccepts(N);
            else
                i_axi_bvalid <= m_bvalid(to_integer(unsigned(swindex(N))));
            end if;
        end process;

        i_axi_bresp <= m_bresp(to_integer(unsigned(swindex(N))));
        mbstall     <= axi_bvalid and (not S_AXI_BREADY(N));

        -- r_bvalid (control path, RST-09)
        process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                r_bvalid(N) <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                if mbstall = '1' and r_bvalid(N) = '0' and wgrant(N)(NS) = '0' then
                    r_bvalid(N) <= swgrant(N) and i_axi_bvalid;
                elsif mbstall = '0' then
                    r_bvalid(N) <= '0';
                end if;
            end if;
        end process;

        -- r_bresp: internal skid datapath, read only when r_bvalid(N) is set (RST-11, RST-12)
        process (S_AXI_ACLK)
        begin
            if rising_edge(S_AXI_ACLK) then
                if OPT_LOWPOWER and (swgrant(N) = '0' or S_AXI_BREADY(N) = '1') then
                    r_bresp(N) <= (others => '0');
                elsif r_bvalid(N) = '0' then
                    if (not OPT_LOWPOWER)
                       or (i_axi_bvalid = '1' and wgrant(N)(NS) = '0' and mbstall = '1') then
                        r_bresp(N) <= i_axi_bresp;
                    else
                        r_bresp(N) <= (others => '0');
                    end if;
                end if;
            end if;
        end process;

        -- axi_bvalid (control path, RST-09, RST-21)
        s_bvalid_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                axi_bvalid <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                if mbstall = '0' then
                    axi_bvalid <= swgrant(N) and (r_bvalid(N) or i_axi_bvalid);
                end if;
            end if;
        end process;

        -- axi_bresp: reset under OPT_LOWPOWER, unreset datapath otherwise (RST-11, RST-12, RST-13)
        gen_bresp_lowpower : if OPT_LOWPOWER generate
            process (S_AXI_ACLK, S_AXI_ARESETN)
            begin
                if S_AXI_ARESETN = '0' then
                    axi_bresp <= (others => '0');
                elsif rising_edge(S_AXI_ACLK) then
                    if swgrant(N) = '0' then
                        axi_bresp <= (others => '0');
                    elsif mbstall = '0' then
                        if r_bvalid(N) = '1' then
                            axi_bresp <= r_bresp(N);
                        elsif i_axi_bvalid = '1' then
                            axi_bresp <= i_axi_bresp;
                        else
                            axi_bresp <= (others => '0');
                        end if;

                        if wgrant(N)(NS) = '1' and i_axi_bvalid = '1' then
                            axi_bresp <= INTERCONNECT_ERROR;
                        end if;
                    end if;
                end if;
            end process;
        end generate;

        gen_bresp_plain : if not OPT_LOWPOWER generate
            process (S_AXI_ACLK)
            begin
                if rising_edge(S_AXI_ACLK) then
                    if mbstall = '0' then
                        if r_bvalid(N) = '1' then
                            axi_bresp <= r_bresp(N);
                        else
                            axi_bresp <= i_axi_bresp;
                        end if;

                        if wgrant(N)(NS) = '1' then
                            axi_bresp <= INTERCONNECT_ERROR;
                        end if;
                    end if;
                end if;
            end process;
        end generate;

        i_s_axi_bvalid(N)            <= axi_bvalid;
        S_AXI_BRESP(N*2+1 downto N*2) <= axi_bresp;
    end generate WRITE_RETURN_CHANNEL;

    ----------------------------------------------------------------------------
    -- m_?r* values
    ----------------------------------------------------------------------------
    process (i_m_axi_arvalid, M_AXI_ARREADY, M_AXI_RVALID, i_m_axi_rready)
    begin
        m_arvalid <= (others => '0');
        m_arready <= (others => '0');
        m_rvalid  <= (others => '0');
        m_rready  <= (others => '0');

        m_arvalid(NS-1 downto 0) <= i_m_axi_arvalid;
        m_arready(NS-1 downto 0) <= M_AXI_ARREADY;
        m_rvalid(NS-1 downto 0)  <= M_AXI_RVALID;
        m_rready(NS-1 downto 0)  <= i_m_axi_rready;
    end process;

    ----------------------------------------------------------------------------
    -- Return values (read channel)
    ----------------------------------------------------------------------------
    READ_RETURN_CHANNEL : for N in 0 to NM-1 generate
        signal axi_rvalid   : std_logic;
        signal axi_rresp    : std_logic_vector(1 downto 0);
        signal axi_rdata    : std_logic_vector(DW-1 downto 0);
        signal srstall      : std_logic;
        signal i_axi_rvalid : std_logic;
    begin
        process (rgrant, w_arvalid, slave_raccepts, m_rvalid, srindex)
        begin
            if rgrant(N)(NS) = '1' then
                i_axi_rvalid <= w_arvalid(N) and slave_raccepts(N);
            else
                i_axi_rvalid <= m_rvalid(to_integer(unsigned(srindex(N))));
            end if;
        end process;

        srstall <= axi_rvalid and (not S_AXI_RREADY(N));

        -- r_rvalid (control path, RST-09)
        process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                r_rvalid(N) <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                if srstall = '1' and r_rvalid(N) = '0' then
                    r_rvalid(N) <= srgrant(N) and (not rgrant(N)(NS)) and i_axi_rvalid;
                elsif srstall = '0' then
                    r_rvalid(N) <= '0';
                end if;
            end if;
        end process;

        -- r_rresp, r_rdata: internal skid datapath, read only when r_rvalid(N) is set (RST-11, RST-12)
        process (S_AXI_ACLK)
            variable v_idx : natural;
        begin
            if rising_edge(S_AXI_ACLK) then
                v_idx := to_integer(unsigned(srindex(N)));
                if OPT_LOWPOWER and (srgrant(N) = '0' or S_AXI_RREADY(N) = '1') then
                    r_rresp(N) <= (others => '0');
                    r_rdata(N) <= (others => '0');
                elsif r_rvalid(N) = '0' then
                    if (not OPT_LOWPOWER)
                       or (i_axi_rvalid = '1' and rgrant(N)(NS) = '0' and srstall = '1') then
                        if NS = 1 then
                            r_rresp(N) <= m_rresp(0);
                            r_rdata(N) <= m_rdata(0);
                        else
                            r_rresp(N) <= m_rresp(v_idx);
                            r_rdata(N) <= m_rdata(v_idx);
                        end if;
                    else
                        r_rresp(N) <= (others => '0');
                        r_rdata(N) <= (others => '0');
                    end if;
                end if;
            end if;
        end process;

        -- axi_rvalid (control path, RST-09, RST-21)
        process (S_AXI_ACLK, S_AXI_ARESETN)
        begin
            if S_AXI_ARESETN = '0' then
                axi_rvalid <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                if srstall = '0' then
                    axi_rvalid <= srgrant(N) and (r_rvalid(N) or i_axi_rvalid);
                end if;
            end if;
        end process;

        -- axi_rresp, axi_rdata: reset under OPT_LOWPOWER, unreset datapath otherwise (RST-11, RST-12, RST-13)
        gen_rdata_lowpower : if OPT_LOWPOWER generate
            process (S_AXI_ACLK, S_AXI_ARESETN)
                variable v_idx : natural;
            begin
                if S_AXI_ARESETN = '0' then
                    axi_rresp <= (others => '0');
                    axi_rdata <= (others => '0');
                elsif rising_edge(S_AXI_ACLK) then
                    v_idx := to_integer(unsigned(srindex(N)));
                    if srgrant(N) = '0' then
                        axi_rresp <= (others => '0');
                        axi_rdata <= (others => '0');
                    elsif srstall = '0' then
                        if r_rvalid(N) = '1' then
                            axi_rresp <= r_rresp(N);
                            axi_rdata <= r_rdata(N);
                        elsif i_axi_rvalid = '1' then
                            if NS = 1 then
                                axi_rresp <= m_rresp(0);
                                axi_rdata <= m_rdata(0);
                            else
                                axi_rresp <= m_rresp(v_idx);
                                axi_rdata <= m_rdata(v_idx);
                            end if;

                            if rgrant(N)(NS) = '1' then
                                axi_rresp <= INTERCONNECT_ERROR;
                            end if;
                        else
                            axi_rresp <= (others => '0');
                            axi_rdata <= (others => '0');
                        end if;
                    end if;
                end if;
            end process;
        end generate;

        gen_rdata_plain : if not OPT_LOWPOWER generate
            process (S_AXI_ACLK)
                variable v_idx : natural;
            begin
                if rising_edge(S_AXI_ACLK) then
                    v_idx := to_integer(unsigned(srindex(N)));
                    if srstall = '0' then
                        if r_rvalid(N) = '1' then
                            axi_rresp <= r_rresp(N);
                            axi_rdata <= r_rdata(N);
                        else
                            if NS = 1 then
                                axi_rresp <= m_rresp(0);
                                axi_rdata <= m_rdata(0);
                            else
                                axi_rresp <= m_rresp(v_idx);
                                axi_rdata <= m_rdata(v_idx);
                            end if;

                            if rgrant(N)(NS) = '1' then
                                axi_rresp <= INTERCONNECT_ERROR;
                            end if;
                        end if;
                    end if;
                end if;
            end process;
        end generate;

        i_s_axi_rvalid(N)                   <= axi_rvalid;
        S_AXI_RRESP(N*2+1 downto N*2)       <= axi_rresp;
        S_AXI_RDATA((N+1)*DW-1 downto N*DW) <= axi_rdata;
    end generate READ_RETURN_CHANNEL;

    ----------------------------------------------------------------------------
    -- Count pending transactions
    ----------------------------------------------------------------------------
    COUNT_PENDING : for N in 0 to NM-1 generate
        signal awpending        : unsigned(LGMAXBURST-1 downto 0);
        signal rpending         : unsigned(LGMAXBURST-1 downto 0);
        signal missing_wdata    : unsigned(LGMAXBURST-1 downto 0);
        signal r_wdata_expected : std_logic;
    begin
        process (S_AXI_ACLK, S_AXI_ARESETN)
            variable v_ev : std_logic_vector(1 downto 0);
        begin
            if S_AXI_ARESETN = '0' then
                awpending  <= (others => '0');
                swempty(N) <= '1';
                swfull(N)  <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                v_ev := (w_awvalid(N) and slave_awaccepts(N))
                        & (i_s_axi_bvalid(N) and S_AXI_BREADY(N));
                case v_ev is
                    when "01" =>
                        awpending <= awpending - 1;
                        if awpending <= 1 then
                            swempty(N) <= '1';
                        else
                            swempty(N) <= '0';
                        end if;
                        swfull(N) <= '0';
                    when "10" =>
                        awpending  <= awpending + 1;
                        swempty(N) <= '0';
                        swfull(N)  <= and_reduce(std_logic_vector(awpending(LGMAXBURST-1 downto 1)));
                    when others =>
                        null;
                end case;
            end if;
        end process;

        process (S_AXI_ACLK, S_AXI_ARESETN)
            variable v_next : unsigned(LGMAXBURST-1 downto 0);
        begin
            if S_AXI_ARESETN = '0' then
                missing_wdata <= (others => '0');
            elsif rising_edge(S_AXI_ACLK) then
                v_next := missing_wdata;
                if w_awvalid(N) = '1' and slave_awaccepts(N) = '1' then
                    v_next := v_next + 1;
                end if;
                if w_wvalid(N) = '1' and slave_waccepts(N) = '1' then
                    v_next := v_next - 1;
                end if;
                missing_wdata <= v_next;
            end if;
        end process;

        process (S_AXI_ACLK, S_AXI_ARESETN)
            variable v_ev : std_logic_vector(1 downto 0);
        begin
            if S_AXI_ARESETN = '0' then
                r_wdata_expected <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                v_ev := (w_awvalid(N) and slave_awaccepts(N))
                        & (w_wvalid(N) and slave_waccepts(N));
                case v_ev is
                    when "10" =>
                        r_wdata_expected <= '1';
                    when "01" =>
                        if missing_wdata > 1 then
                            r_wdata_expected <= '1';
                        else
                            r_wdata_expected <= '0';
                        end if;
                    when others =>
                        null;
                end case;
            end if;
        end process;

        process (S_AXI_ACLK, S_AXI_ARESETN)
            variable v_ev : std_logic_vector(1 downto 0);
        begin
            if S_AXI_ARESETN = '0' then
                rpending   <= (others => '0');
                srempty(N) <= '1';
                srfull(N)  <= '0';
            elsif rising_edge(S_AXI_ACLK) then
                v_ev := (w_arvalid(N) and slave_raccepts(N))
                        & (i_s_axi_rvalid(N) and S_AXI_RREADY(N));
                case v_ev is
                    when "01" =>
                        rpending <= rpending - 1;
                        if rpending = 1 then
                            srempty(N) <= '1';
                        else
                            srempty(N) <= '0';
                        end if;
                        srfull(N) <= '0';
                    when "10" =>
                        rpending   <= rpending + 1;
                        srfull(N)  <= and_reduce(std_logic_vector(rpending(LGMAXBURST-1 downto 1)));
                        srempty(N) <= '0';
                    when others =>
                        null;
                end case;
            end if;
        end process;

        w_sawpending(N)   <= std_logic_vector(awpending);
        w_srpending(N)    <= std_logic_vector(rpending);
        wdata_expected(N) <= r_wdata_expected;
    end generate COUNT_PENDING;

end architecture rtl;
