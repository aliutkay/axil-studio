--------------------------------------------------------------------------------
-- Entity      : cmd_seq_axi4
-- Standard    : VHDL-93
-- Translated  : from hdl/cmd_seq/rtl/cmd_seq_axi4.v. The 1:1 translation
--               (proven equal to the Verilog, tests/test_cmdseq_vhdl.py) is
--               ref/cmd_seq_axi4.vhd.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.4, part 2), checked
--               equal to ref/ after reset (V3, verif/cmdseq_reset_v3.py).
--               S_AXI_ARESETN comes from a reset bridge (RST-01, RST-21) and
--               resets bid_q and rid_q (slave port response IDs, driving
--               S_AXI_BID / S_AXI_RID) asynchronously to zero in id_proc
--               (RST-08, RST-09, RST-12, RST-13). All other logic sits inside
--               u_cmd_seq, which receives S_AXI_ARESETN directly. No := initial
--               values on any signal (RST-07).
--
-- Module      : cmd_seq_axi4
-- Description : cmd_seq with full AXI4 signal sets on both ports, for tools
--               whose bus definition is AXI4 and treat the burst / ID signals
--               as required (Libero SmartDesign: bus definition AXI4,
--               S_AXI = slave, M_AXI = master).
--
-- Behaviour is that of cmd_seq (AXI4-Lite): every transfer is a single beat.
--------------------------------------------------------------------------------
-- Written for AXIL Studio; contains no third-party code.
--------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;

entity cmd_seq_axi4 is
    generic (
        SELF_ID     : std_logic_vector(7 downto 0)     := x"00";
        ADDR_CHECK  : boolean                          := false;
        SELF_HI     : std_logic_vector(7 downto 0)     := x"00";
        FWD_BASE    : std_logic_vector(31 downto 0)    := x"00000000";
        FWD_MASK    : std_logic_vector(31 downto 0)    := x"00000000";
        IMEM_AW     : positive range 1 to 16           := 9;
        DMEM_AW     : positive range 1 to 13           := 8;
        PT_TIMEOUT  : positive range 1 to integer'high := 1024;
        BUS_TIMEOUT : natural range 0 to integer'high  := 1024;
        S_ID_WIDTH  : positive range 1 to 32           := 1;  -- ID width of the slave port
        M_ID_WIDTH  : positive range 1 to 32           := 1   -- ID width of the master port
    );
    port (
        S_AXI_ACLK     : in  std_logic;
        S_AXI_ARESETN  : in  std_logic;

        -- ---- slave port (upper interconnect / PC side)
        S_AXI_AWID     : in  std_logic_vector(S_ID_WIDTH-1 downto 0);
        S_AXI_AWADDR   : in  std_logic_vector(31 downto 0);
        S_AXI_AWLEN    : in  std_logic_vector(7 downto 0);
        S_AXI_AWSIZE   : in  std_logic_vector(2 downto 0);
        S_AXI_AWBURST  : in  std_logic_vector(1 downto 0);
        S_AXI_AWLOCK   : in  std_logic;
        S_AXI_AWCACHE  : in  std_logic_vector(3 downto 0);
        S_AXI_AWPROT   : in  std_logic_vector(2 downto 0);
        S_AXI_AWQOS    : in  std_logic_vector(3 downto 0);
        S_AXI_AWREGION : in  std_logic_vector(3 downto 0);
        S_AXI_AWVALID  : in  std_logic;
        S_AXI_AWREADY  : out std_logic;
        S_AXI_WDATA    : in  std_logic_vector(31 downto 0);
        S_AXI_WSTRB    : in  std_logic_vector(3 downto 0);
        S_AXI_WLAST    : in  std_logic;
        S_AXI_WVALID   : in  std_logic;
        S_AXI_WREADY   : out std_logic;
        S_AXI_BID      : out std_logic_vector(S_ID_WIDTH-1 downto 0);
        S_AXI_BRESP    : out std_logic_vector(1 downto 0);
        S_AXI_BVALID   : out std_logic;
        S_AXI_BREADY   : in  std_logic;
        S_AXI_ARID     : in  std_logic_vector(S_ID_WIDTH-1 downto 0);
        S_AXI_ARADDR   : in  std_logic_vector(31 downto 0);
        S_AXI_ARLEN    : in  std_logic_vector(7 downto 0);
        S_AXI_ARSIZE   : in  std_logic_vector(2 downto 0);
        S_AXI_ARBURST  : in  std_logic_vector(1 downto 0);
        S_AXI_ARLOCK   : in  std_logic;
        S_AXI_ARCACHE  : in  std_logic_vector(3 downto 0);
        S_AXI_ARPROT   : in  std_logic_vector(2 downto 0);
        S_AXI_ARQOS    : in  std_logic_vector(3 downto 0);
        S_AXI_ARREGION : in  std_logic_vector(3 downto 0);
        S_AXI_ARVALID  : in  std_logic;
        S_AXI_ARREADY  : out std_logic;
        S_AXI_RID      : out std_logic_vector(S_ID_WIDTH-1 downto 0);
        S_AXI_RDATA    : out std_logic_vector(31 downto 0);
        S_AXI_RRESP    : out std_logic_vector(1 downto 0);
        S_AXI_RLAST    : out std_logic;
        S_AXI_RVALID   : out std_logic;
        S_AXI_RREADY   : in  std_logic;

        -- ---- master port (lower interconnect / slaves)
        M_AXI_AWID     : out std_logic_vector(M_ID_WIDTH-1 downto 0);
        M_AXI_AWADDR   : out std_logic_vector(31 downto 0);
        M_AXI_AWLEN    : out std_logic_vector(7 downto 0);
        M_AXI_AWSIZE   : out std_logic_vector(2 downto 0);
        M_AXI_AWBURST  : out std_logic_vector(1 downto 0);
        M_AXI_AWLOCK   : out std_logic;
        M_AXI_AWCACHE  : out std_logic_vector(3 downto 0);
        M_AXI_AWPROT   : out std_logic_vector(2 downto 0);
        M_AXI_AWQOS    : out std_logic_vector(3 downto 0);
        M_AXI_AWREGION : out std_logic_vector(3 downto 0);
        M_AXI_AWVALID  : out std_logic;
        M_AXI_AWREADY  : in  std_logic;
        M_AXI_WDATA    : out std_logic_vector(31 downto 0);
        M_AXI_WSTRB    : out std_logic_vector(3 downto 0);
        M_AXI_WLAST    : out std_logic;
        M_AXI_WVALID   : out std_logic;
        M_AXI_WREADY   : in  std_logic;
        M_AXI_BID      : in  std_logic_vector(M_ID_WIDTH-1 downto 0);
        M_AXI_BRESP    : in  std_logic_vector(1 downto 0);
        M_AXI_BVALID   : in  std_logic;
        M_AXI_BREADY   : out std_logic;
        M_AXI_ARID     : out std_logic_vector(M_ID_WIDTH-1 downto 0);
        M_AXI_ARADDR   : out std_logic_vector(31 downto 0);
        M_AXI_ARLEN    : out std_logic_vector(7 downto 0);
        M_AXI_ARSIZE   : out std_logic_vector(2 downto 0);
        M_AXI_ARBURST  : out std_logic_vector(1 downto 0);
        M_AXI_ARLOCK   : out std_logic;
        M_AXI_ARCACHE  : out std_logic_vector(3 downto 0);
        M_AXI_ARPROT   : out std_logic_vector(2 downto 0);
        M_AXI_ARQOS    : out std_logic_vector(3 downto 0);
        M_AXI_ARREGION : out std_logic_vector(3 downto 0);
        M_AXI_ARVALID  : out std_logic;
        M_AXI_ARREADY  : in  std_logic;
        M_AXI_RID      : in  std_logic_vector(M_ID_WIDTH-1 downto 0);
        M_AXI_RDATA    : in  std_logic_vector(31 downto 0);
        M_AXI_RRESP    : in  std_logic_vector(1 downto 0);
        M_AXI_RLAST    : in  std_logic;
        M_AXI_RVALID   : in  std_logic;
        M_AXI_RREADY   : out std_logic;

        -- ---- sideband (see cmd_seq)
        i_sys_halt     : in  std_logic;
        i_sys_run      : in  std_logic;
        i_ev           : in  std_logic_vector(7 downto 0);
        o_ev           : out std_logic_vector(7 downto 0);
        o_irq          : out std_logic
    );
end entity cmd_seq_axi4;

architecture rtl of cmd_seq_axi4 is

    signal bid_q       : std_logic_vector(S_ID_WIDTH-1 downto 0);
    signal rid_q       : std_logic_vector(S_ID_WIDTH-1 downto 0);
    signal s_awready_i : std_logic;
    signal s_arready_i : std_logic;

begin

    -- ---- slave port: IDs of the request in progress (async reset, RST-01, RST-09, RST-12, RST-13)
    id_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            bid_q <= (others => '0');
            rid_q <= (others => '0');
        elsif rising_edge(S_AXI_ACLK) then
            if S_AXI_AWVALID = '1' and s_awready_i = '1' then
                bid_q <= S_AXI_AWID;
            end if;
            if S_AXI_ARVALID = '1' and s_arready_i = '1' then
                rid_q <= S_AXI_ARID;
            end if;
        end if;
    end process id_proc;

    S_AXI_AWREADY <= s_awready_i;
    S_AXI_ARREADY <= s_arready_i;
    S_AXI_BID     <= bid_q;
    S_AXI_RID     <= rid_q;
    S_AXI_RLAST   <= '1';

    -- ---- master port: single beats
    M_AXI_AWID     <= (others => '0');
    M_AXI_AWLEN    <= x"00";
    M_AXI_AWSIZE   <= "010";
    M_AXI_AWBURST  <= "01";
    M_AXI_AWLOCK   <= '0';
    M_AXI_AWCACHE  <= "0000";
    M_AXI_AWQOS    <= "0000";
    M_AXI_AWREGION <= "0000";
    M_AXI_WLAST    <= '1';
    M_AXI_ARID     <= (others => '0');
    M_AXI_ARLEN    <= x"00";
    M_AXI_ARSIZE   <= "010";
    M_AXI_ARBURST  <= "01";
    M_AXI_ARLOCK   <= '0';
    M_AXI_ARCACHE  <= "0000";
    M_AXI_ARQOS    <= "0000";
    M_AXI_ARREGION <= "0000";

    u_cmd_seq : entity work.cmd_seq
        generic map (
            SELF_ID     => SELF_ID,
            ADDR_CHECK  => ADDR_CHECK,
            SELF_HI     => SELF_HI,
            FWD_BASE    => FWD_BASE,
            FWD_MASK    => FWD_MASK,
            IMEM_AW     => IMEM_AW,
            DMEM_AW     => DMEM_AW,
            PT_TIMEOUT  => PT_TIMEOUT,
            BUS_TIMEOUT => BUS_TIMEOUT
        )
        port map (
            S_AXI_ACLK    => S_AXI_ACLK,
            S_AXI_ARESETN => S_AXI_ARESETN,
            S_AXI_AWVALID => S_AXI_AWVALID,
            S_AXI_AWREADY => s_awready_i,
            S_AXI_AWADDR  => S_AXI_AWADDR,
            S_AXI_AWPROT  => S_AXI_AWPROT,
            S_AXI_WVALID  => S_AXI_WVALID,
            S_AXI_WREADY  => S_AXI_WREADY,
            S_AXI_WDATA   => S_AXI_WDATA,
            S_AXI_WSTRB   => S_AXI_WSTRB,
            S_AXI_BVALID  => S_AXI_BVALID,
            S_AXI_BREADY  => S_AXI_BREADY,
            S_AXI_BRESP   => S_AXI_BRESP,
            S_AXI_ARVALID => S_AXI_ARVALID,
            S_AXI_ARREADY => s_arready_i,
            S_AXI_ARADDR  => S_AXI_ARADDR,
            S_AXI_ARPROT  => S_AXI_ARPROT,
            S_AXI_RVALID  => S_AXI_RVALID,
            S_AXI_RREADY  => S_AXI_RREADY,
            S_AXI_RDATA   => S_AXI_RDATA,
            S_AXI_RRESP   => S_AXI_RRESP,
            M_AXI_AWVALID => M_AXI_AWVALID,
            M_AXI_AWREADY => M_AXI_AWREADY,
            M_AXI_AWADDR  => M_AXI_AWADDR,
            M_AXI_AWPROT  => M_AXI_AWPROT,
            M_AXI_WVALID  => M_AXI_WVALID,
            M_AXI_WREADY  => M_AXI_WREADY,
            M_AXI_WDATA   => M_AXI_WDATA,
            M_AXI_WSTRB   => M_AXI_WSTRB,
            M_AXI_BVALID  => M_AXI_BVALID,
            M_AXI_BREADY  => M_AXI_BREADY,
            M_AXI_BRESP   => M_AXI_BRESP,
            M_AXI_ARVALID => M_AXI_ARVALID,
            M_AXI_ARREADY => M_AXI_ARREADY,
            M_AXI_ARADDR  => M_AXI_ARADDR,
            M_AXI_ARPROT  => M_AXI_ARPROT,
            M_AXI_RVALID  => M_AXI_RVALID,
            M_AXI_RREADY  => M_AXI_RREADY,
            M_AXI_RDATA   => M_AXI_RDATA,
            M_AXI_RRESP   => M_AXI_RRESP,
            i_sys_halt    => i_sys_halt,
            i_sys_run     => i_sys_run,
            i_ev          => i_ev,
            o_ev          => o_ev,
            o_irq         => o_irq
        );

end architecture rtl;
