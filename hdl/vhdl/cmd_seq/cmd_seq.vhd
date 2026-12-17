--------------------------------------------------------------------------------
-- Entity      : cmd_seq
-- Standard    : VHDL-93
-- Translated  : from hdl/cmd_seq/rtl/cmd_seq.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_cmdseq_vhdl.py) is
--               ref/cmd_seq.vhd. The `ifdef FORMAL section of the Verilog
--               original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.4, part 2), checked
--               equal to ref/ after reset (V3, verif/cmdseq_reset_v3.py).
--               S_AXI_ARESETN comes from a reset bridge (RST-01, RST-21) and
--               drives all control processes directly (no inverted rst net,
--               RST-04, RST-13) and u_core.rst_n. Every control process resets
--               all its registers asynchronously to compile-time constants
--               (RST-08, RST-09, RST-12):
--                 - timer_proc: timer=0.
--                 - mw_proc: mw_state=M_IDLE (M_AXI_AWVALID/WVALID='0',
--                   RST-21), aw_done='0', w_done='0', mw_orphan='0',
--                   mw_done_p='0', mw_own_core='0'.
--                 - mr_proc: mr_state=M_IDLE (M_AXI_ARVALID='0', RST-21),
--                   mr_orphan='0', mr_done_p='0', mr_own_core='0'.
--                 - slave_wr_proc: sw_state=SW_IDLE, s_bvalid='0' (RST-21),
--                   s_bresp=OKAY, pt_wr_req='0', pt_wr_last='0',
--                   cmd_run/cmd_stop/cmd_reset/cmd_step='0', b_we='0',
--                   snap_en='0', pt_wr_run='0', err_halt='1', irq_en='0',
--                   entry=0, irq_stat=0, imem_ptr=0, imem_phase='0', imem_cnt=0,
--                   imem_sum=0, dmem_ptr=0, pub_bank='0', snap_cnt=0, sw_tmo=0.
--                 - slave_rd_proc: sr_state=SR_IDLE, s_rvalid='0' (RST-21),
--                   s_rresp=OKAY, pt_rd_req='0', pt_rd_last='0', sr_tmo=0.
--               Unreset memories (RST-10, RST-12): imem, dmem.
--               Unreset pure datapath / RAM output registers in separate
--               clock-only processes (RST-11, RST-12):
--                 - imem_proc / dmem_proc: core_imem_data, b_rdata,
--                   core_d_rdata.
--                 - mw_data_proc: mw_addr, mw_data, mw_strb, mw_prot, mw_resp
--                   (qualified by M_AXI_AWVALID / M_AXI_WVALID / mw_done_p).
--                 - mr_data_proc: mr_addr, mr_prot, mr_data, mr_resp
--                   (qualified by M_AXI_ARVALID / mr_done_p).
--                 - slave_wr_data_proc: sw_addr, sw_data, sw_strb, sw_prot,
--                   imem_lo, b_waddr, b_wdata (loaded before use).
--                 - slave_rd_data_proc: sr_addr, sr_prot, b_raddr, s_rdata
--                   (qualified by S_AXI_RVALID).
--               No := initial values on any signal (RST-07).
--
-- Module      : cmd_seq
-- Description : Programmable command sequencer. AXI4-Lite slave towards the
--               upper interconnect, AXI4-Lite master towards the lower one.
--
-- Address (32 bit, the same everywhere in the system):
--   [31:24] block select   SELF_HI (looked at only with ADDR_CHECK = true)
--   [23:16] IP select      SELF_ID = this block, anything else = pass-through
--   [15:0]  register offset
--------------------------------------------------------------------------------
-- Written for AXIL Studio; contains no third-party code.
--------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity cmd_seq is
    generic (
        SELF_ID     : std_logic_vector(7 downto 0)     := x"00";
        ADDR_CHECK  : boolean                          := false;  -- true: decode the whole address
        SELF_HI     : std_logic_vector(7 downto 0)     := x"00";  -- own window [31:24] (ADDR_CHECK = true)
        FWD_BASE    : std_logic_vector(31 downto 0)    := x"00000000";  -- forwarded window (ADDR_CHECK = true)
        FWD_MASK    : std_logic_vector(31 downto 0)    := x"00000000";
        IMEM_AW     : positive range 1 to 16           := 9;      -- 512 instructions
        DMEM_AW     : positive range 1 to 13           := 8;      -- 256 words per bank, two banks
        PT_TIMEOUT  : positive range 1 to integer'high := 1024;   -- cycles for a pass-through response
        BUS_TIMEOUT : natural range 0 to integer'high  := 1024    -- cycles for a sequencer transfer, 0 = none
    );
    port (
        S_AXI_ACLK    : in  std_logic;
        S_AXI_ARESETN : in  std_logic;
        -- AXI4-Lite slave (upper interconnect)
        S_AXI_AWVALID : in  std_logic;
        S_AXI_AWREADY : out std_logic;
        S_AXI_AWADDR  : in  std_logic_vector(31 downto 0);
        S_AXI_AWPROT  : in  std_logic_vector(2 downto 0);
        S_AXI_WVALID  : in  std_logic;
        S_AXI_WREADY  : out std_logic;
        S_AXI_WDATA   : in  std_logic_vector(31 downto 0);
        S_AXI_WSTRB   : in  std_logic_vector(3 downto 0);
        S_AXI_BVALID  : out std_logic;
        S_AXI_BREADY  : in  std_logic;
        S_AXI_BRESP   : out std_logic_vector(1 downto 0);
        S_AXI_ARVALID : in  std_logic;
        S_AXI_ARREADY : out std_logic;
        S_AXI_ARADDR  : in  std_logic_vector(31 downto 0);
        S_AXI_ARPROT  : in  std_logic_vector(2 downto 0);
        S_AXI_RVALID  : out std_logic;
        S_AXI_RREADY  : in  std_logic;
        S_AXI_RDATA   : out std_logic_vector(31 downto 0);
        S_AXI_RRESP   : out std_logic_vector(1 downto 0);
        -- AXI4-Lite master (lower interconnect)
        M_AXI_AWVALID : out std_logic;
        M_AXI_AWREADY : in  std_logic;
        M_AXI_AWADDR  : out std_logic_vector(31 downto 0);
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
        M_AXI_ARADDR  : out std_logic_vector(31 downto 0);
        M_AXI_ARPROT  : out std_logic_vector(2 downto 0);
        M_AXI_RVALID  : in  std_logic;
        M_AXI_RREADY  : out std_logic;
        M_AXI_RDATA   : in  std_logic_vector(31 downto 0);
        M_AXI_RRESP   : in  std_logic_vector(1 downto 0);
        -- side band
        i_sys_halt    : in  std_logic;  -- level: pause at the next instruction boundary
        i_sys_run     : in  std_logic;  -- pulse: start at ENTRY (all blocks together)
        i_ev          : in  std_logic_vector(7 downto 0);
        o_ev          : out std_logic_vector(7 downto 0);
        o_irq         : out std_logic
    );
end entity cmd_seq;

architecture rtl of cmd_seq is

    constant SEL_LSB : natural := 16;

    constant OKAY   : std_logic_vector(1 downto 0) := "00";
    constant SLVERR : std_logic_vector(1 downto 0) := "10";
    constant DECERR : std_logic_vector(1 downto 0) := "11";

    constant A_ID        : std_logic_vector(15 downto 0) := x"0000";
    constant A_CAPS      : std_logic_vector(15 downto 0) := x"0004";
    constant A_CTRL      : std_logic_vector(15 downto 0) := x"0008";
    constant A_STATUS    : std_logic_vector(15 downto 0) := x"000C";
    constant A_ENTRY     : std_logic_vector(15 downto 0) := x"0010";
    constant A_ERR_CODE  : std_logic_vector(15 downto 0) := x"0014";
    constant A_ERR_PC    : std_logic_vector(15 downto 0) := x"0018";
    constant A_ERR_ADDR  : std_logic_vector(15 downto 0) := x"001C";
    constant A_IMEM_PTR  : std_logic_vector(15 downto 0) := x"0020";
    constant A_IMEM_DATA : std_logic_vector(15 downto 0) := x"0024";
    constant A_IMEM_CNT  : std_logic_vector(15 downto 0) := x"0028";
    constant A_IMEM_SUM  : std_logic_vector(15 downto 0) := x"002C";
    constant A_DMEM_PTR  : std_logic_vector(15 downto 0) := x"0030";
    constant A_DMEM_DATA : std_logic_vector(15 downto 0) := x"0034";
    constant A_SNAP_CNT  : std_logic_vector(15 downto 0) := x"0038";
    constant A_TIMER     : std_logic_vector(15 downto 0) := x"003C";
    constant A_IRQ_STAT  : std_logic_vector(15 downto 0) := x"0040";
    constant A_REG_BASE  : std_logic_vector(15 downto 0) := x"0100";
    constant A_DMEM_BASE : std_logic_vector(15 downto 0) := x"0400";

    constant DMEM_BYTES : natural := 4 * (2**DMEM_AW);
    constant C_ID       : std_logic_vector(31 downto 0) := x"5EC00200";

    constant M_IDLE : std_logic_vector(1 downto 0) := "00";
    constant M_ADDR : std_logic_vector(1 downto 0) := "01";
    constant M_RESP : std_logic_vector(1 downto 0) := "10";

    constant SW_IDLE  : std_logic_vector(1 downto 0) := "00";
    constant SW_LOCAL : std_logic_vector(1 downto 0) := "01";
    constant SW_PT    : std_logic_vector(1 downto 0) := "10";
    constant SW_RESP  : std_logic_vector(1 downto 0) := "11";

    constant SR_IDLE  : std_logic_vector(2 downto 0) := "000";
    constant SR_LOCAL : std_logic_vector(2 downto 0) := "001";
    constant SR_DMEM  : std_logic_vector(2 downto 0) := "010";
    constant SR_DMEM2 : std_logic_vector(2 downto 0) := "011";
    constant SR_PT    : std_logic_vector(2 downto 0) := "100";
    constant SR_RESP  : std_logic_vector(2 downto 0) := "101";

    function is_self(a : std_logic_vector(31 downto 0)) return boolean is
    begin
        return (a(SEL_LSB + 7 downto SEL_LSB) = SELF_ID)
               and ((not ADDR_CHECK) or (a(31 downto 24) = SELF_HI));
    end function is_self;

    function is_fwd(a : std_logic_vector(31 downto 0)) return boolean is
    begin
        return (not ADDR_CHECK) or ((a and FWD_MASK) = FWD_BASE);
    end function is_fwd;

    function pt_tmo_le_one return std_logic is
    begin
        if PT_TIMEOUT <= 1 then
            return '1';
        else
            return '0';
        end if;
    end function pt_tmo_le_one;

    constant C_PT_TMO_LE1 : std_logic := pt_tmo_le_one;
    constant C_PT_TIMEOUT : unsigned(31 downto 0) := to_unsigned(PT_TIMEOUT, 32);

    -- Memories (unreset, RST-10, RST-07: no :=)
    constant IMEM_DEPTH : positive := 2**IMEM_AW;
    constant DMEM_DEPTH : positive := 2**(DMEM_AW + 1);

    type imem_t is array (0 to IMEM_DEPTH - 1) of std_logic_vector(63 downto 0);
    type dmem_t is array (0 to DMEM_DEPTH - 1) of std_logic_vector(31 downto 0);

    signal imem : imem_t;
    signal dmem : dmem_t;

    attribute syn_ramstyle : string;
    attribute ram_style    : string;
    attribute syn_ramstyle of imem : signal is "lsram";
    attribute ram_style    of imem : signal is "block";
    attribute syn_ramstyle of dmem : signal is "lsram";
    attribute ram_style    of dmem : signal is "block";

    -- Control and status registers (RST-07: no :=)
    signal snap_en    : std_logic;
    signal pt_wr_run  : std_logic;
    signal err_halt   : std_logic;
    signal irq_en     : std_logic;
    signal entry      : std_logic_vector(IMEM_AW-1 downto 0);
    signal cmd_run    : std_logic;
    signal cmd_stop   : std_logic;
    signal cmd_reset  : std_logic;
    signal cmd_step   : std_logic;
    signal irq_stat   : std_logic_vector(2 downto 0);
    signal timer      : unsigned(31 downto 0);
    signal snap_cnt   : unsigned(31 downto 0);
    signal pub_bank   : std_logic;
    signal imem_ptr   : unsigned(IMEM_AW downto 0);
    signal imem_phase : std_logic;
    signal imem_lo    : std_logic_vector(31 downto 0);
    signal imem_cnt   : unsigned(31 downto 0);
    signal imem_sum   : unsigned(31 downto 0);
    signal dmem_ptr   : unsigned(DMEM_AW downto 0);

    -- Core interconnect
    signal core_imem_addr : std_logic_vector(IMEM_AW-1 downto 0);
    signal core_imem_data : std_logic_vector(63 downto 0);
    signal core_d_addr    : std_logic_vector(DMEM_AW-1 downto 0);
    signal core_d_we      : std_logic;
    signal core_d_wdata   : std_logic_vector(31 downto 0);
    signal core_d_rdata   : std_logic_vector(31 downto 0);
    signal core_wr_req    : std_logic;
    signal core_rd_req    : std_logic;
    signal core_addr      : std_logic_vector(31 downto 0);
    signal core_wr_data   : std_logic_vector(31 downto 0);
    signal core_wr_done   : std_logic;
    signal core_rd_done   : std_logic;
    signal core_busy      : std_logic;
    signal core_done      : std_logic;
    signal core_err       : std_logic;
    signal core_paused    : std_logic;
    signal core_pc        : std_logic_vector(IMEM_AW-1 downto 0);
    signal core_err_pc    : std_logic_vector(IMEM_AW-1 downto 0);
    signal core_flags     : std_logic_vector(4 downto 0);
    signal core_err_code  : std_logic_vector(7 downto 0);
    signal core_err_addr  : std_logic_vector(31 downto 0);
    signal core_snap      : std_logic;
    signal core_irq       : std_logic;
    signal core_done_p    : std_logic;
    signal core_err_p     : std_logic;
    signal core_regs      : std_logic_vector(16*32-1 downto 0);

    type reg16_t is array (0 to 15) of std_logic_vector(31 downto 0);
    signal core_reg_arr : reg16_t;

    -- D-mem ports
    signal a_bank  : std_logic;
    signal a_addr  : std_logic_vector(DMEM_AW downto 0);
    signal b_we    : std_logic;
    signal b_waddr : std_logic_vector(DMEM_AW downto 0);
    signal b_raddr : std_logic_vector(DMEM_AW downto 0);
    signal b_wdata : std_logic_vector(31 downto 0);
    signal b_rdata : std_logic_vector(31 downto 0);
    signal b_addr  : std_logic_vector(DMEM_AW downto 0);

    -- Pass-through requests
    signal pt_wr_req   : std_logic;
    signal pt_rd_req   : std_logic;
    signal pt_wr_last  : std_logic;
    signal pt_rd_last  : std_logic;
    signal sw_addr     : std_logic_vector(31 downto 0);
    signal sw_data     : std_logic_vector(31 downto 0);
    signal sr_addr     : std_logic_vector(31 downto 0);
    signal sw_strb     : std_logic_vector(3 downto 0);
    signal sw_prot     : std_logic_vector(2 downto 0);
    signal sr_prot     : std_logic_vector(2 downto 0);
    signal pt_wr_block : std_logic;

    -- Master write engine
    signal mw_state     : std_logic_vector(1 downto 0);
    signal mw_own_core  : std_logic;
    signal mw_orphan    : std_logic;
    signal mw_done_p    : std_logic;
    signal aw_done      : std_logic;
    signal w_done       : std_logic;
    signal mw_addr      : std_logic_vector(31 downto 0);
    signal mw_data      : std_logic_vector(31 downto 0);
    signal mw_strb      : std_logic_vector(3 downto 0);
    signal mw_prot      : std_logic_vector(2 downto 0);
    signal mw_resp      : std_logic_vector(1 downto 0);
    signal mw_own_req   : std_logic;
    signal mw_take_core : std_logic;
    signal mw_take_pt   : std_logic;
    signal pt_wr_done   : std_logic;
    signal pt_wr_taken  : std_logic;

    -- Master read engine
    signal mr_state    : std_logic_vector(1 downto 0);
    signal mr_own_core : std_logic;
    signal mr_orphan   : std_logic;
    signal mr_done_p   : std_logic;
    signal mr_addr     : std_logic_vector(31 downto 0);
    signal mr_data     : std_logic_vector(31 downto 0);
    signal mr_prot     : std_logic_vector(2 downto 0);
    signal mr_resp     : std_logic_vector(1 downto 0);
    signal mr_own_req  : std_logic;
    signal pt_rd_done  : std_logic;

    -- Slave write path
    signal sw_state  : std_logic_vector(1 downto 0);
    signal s_bresp   : std_logic_vector(1 downto 0);
    signal s_bvalid  : std_logic;
    signal sw_tmo    : unsigned(31 downto 0);
    signal s_awready : std_logic;
    signal sw_ofs    : std_logic_vector(15 downto 0);
    signal sw_dwin   : std_logic;
    signal sw_didx   : std_logic_vector(DMEM_AW-1 downto 0);
    signal sw_ro     : std_logic;
    signal irq_set   : std_logic_vector(2 downto 0);

    -- Slave read path
    signal sr_state  : std_logic_vector(2 downto 0);
    signal s_rdata   : std_logic_vector(31 downto 0);
    signal s_rresp   : std_logic_vector(1 downto 0);
    signal s_rvalid  : std_logic;
    signal sr_tmo    : unsigned(31 downto 0);
    signal sr_ofs    : std_logic_vector(15 downto 0);
    signal sr_dwin   : std_logic;
    signal sr_didx   : std_logic_vector(DMEM_AW-1 downto 0);
    signal sr_ridx   : std_logic_vector(3 downto 0);
    signal csr_rdata : std_logic_vector(31 downto 0);
    signal csr_ok    : std_logic;
    signal imem_we   : std_logic;

begin

    g_reg_unpack : for gi in 0 to 15 generate
        core_reg_arr(gi) <= core_regs(32*gi + 31 downto 32*gi);
    end generate g_reg_unpack;

    -- ------------------------------------------------------------------ timer (RST-01, RST-09)
    timer_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            timer <= (others => '0');
        elsif rising_edge(S_AXI_ACLK) then
            timer <= timer + 1;
        end if;
    end process timer_proc;

    -- ------------------------------------------------------------------ I-mem (read-first sync, RST-10, RST-11)
    -- sw_state is SW_IDLE during async reset, so imem_we is low without gating S_AXI_ARESETN
    imem_we <= '1' when (sw_state = SW_LOCAL and sw_strb = x"F" and
                         sw_ofs = A_IMEM_DATA and core_busy = '0' and
                         core_paused = '0' and imem_ptr(IMEM_AW) = '0' and
                         imem_phase = '1') else '0';

    imem_proc : process (S_AXI_ACLK)
    begin
        if rising_edge(S_AXI_ACLK) then
            if imem_we = '1' then
                imem(to_integer(imem_ptr(IMEM_AW-1 downto 0))) <= sw_data & imem_lo;
            end if;
            core_imem_data <= imem(to_integer(unsigned(core_imem_addr)));
        end if;
    end process imem_proc;

    -- ------------------------------------------------------------------ D-mem dual-port (RST-10, RST-11)
    -- Both ports have read-first semantics (VHDL reads occur before signal update).
    -- Port B precedes Port A so Port A (core_d_we) wins on same-address collision,
    -- matching Yosys's write-port priority for the two always blocks in cmd_seq.v.
    a_bank <= (not pub_bank) when snap_en = '1' else '0';
    a_addr <= a_bank & core_d_addr;
    b_addr <= b_waddr when b_we = '1' else b_raddr;

    dmem_proc : process (S_AXI_ACLK)
    begin
        if rising_edge(S_AXI_ACLK) then
            if b_we = '1' then
                dmem(to_integer(unsigned(b_addr))) <= b_wdata;
            else
                b_rdata <= dmem(to_integer(unsigned(b_addr)));
            end if;

            if core_d_we = '1' then
                dmem(to_integer(unsigned(a_addr))) <= core_d_wdata;
            end if;
            core_d_rdata <= dmem(to_integer(unsigned(a_addr)));
        end if;
    end process dmem_proc;

    -- ------------------------------------------------------------------ master engines
    pt_wr_block <= core_busy and (not pt_wr_run);

    -- write engine
    mw_own_req   <= core_wr_req when mw_own_core = '1' else pt_wr_req;
    mw_take_core <= core_wr_req;
    mw_take_pt   <= pt_wr_req and (not pt_wr_last) and (not pt_wr_block);

    M_AXI_AWVALID <= '1' when (mw_state = M_ADDR and aw_done = '0') else '0';
    M_AXI_WVALID  <= '1' when (mw_state = M_ADDR and w_done = '0') else '0';
    M_AXI_AWADDR  <= mw_addr;
    M_AXI_AWPROT  <= mw_prot;
    M_AXI_WDATA   <= mw_data;
    M_AXI_WSTRB   <= mw_strb;
    M_AXI_BREADY  <= '1' when mw_state = M_RESP else '0';

    core_wr_done <= mw_done_p and mw_own_core and core_wr_req;
    pt_wr_done   <= mw_done_p and (not mw_own_core) and pt_wr_req;
    pt_wr_taken  <= '1' when (mw_state /= M_IDLE and mw_own_core = '0' and mw_orphan = '0') else '0';

    mw_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            mw_state    <= M_IDLE;
            aw_done     <= '0';
            w_done      <= '0';
            mw_orphan   <= '0';
            mw_done_p   <= '0';
            mw_own_core <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            mw_done_p <= '0';
            case mw_state is
                when M_IDLE =>
                    aw_done   <= '0';
                    w_done    <= '0';
                    mw_orphan <= '0';
                    if mw_done_p = '0' and mw_take_core = '1' then
                        mw_own_core <= '1';
                        mw_state    <= M_ADDR;
                    elsif mw_done_p = '0' and mw_take_pt = '1' then
                        mw_own_core <= '0';
                        mw_state    <= M_ADDR;
                    end if;

                when M_ADDR =>
                    if mw_own_req = '0' then
                        mw_orphan <= '1';
                    end if;
                    if M_AXI_AWREADY = '1' then
                        aw_done <= '1';
                    end if;
                    if M_AXI_WREADY = '1' then
                        w_done <= '1';
                    end if;
                    if (aw_done = '1' or M_AXI_AWREADY = '1') and (w_done = '1' or M_AXI_WREADY = '1') then
                        mw_state <= M_RESP;
                    end if;

                when others =>  -- M_RESP
                    if mw_own_req = '0' then
                        mw_orphan <= '1';
                    end if;
                    if M_AXI_BVALID = '1' then
                        mw_done_p <= (not mw_orphan) and mw_own_req;
                        mw_state  <= M_IDLE;
                    end if;
            end case;
        end if;
    end process mw_proc;

    -- Master write datapath: unreset (RST-11, RST-12)
    mw_data_proc : process (S_AXI_ACLK)
    begin
        if rising_edge(S_AXI_ACLK) then
            case mw_state is
                when M_IDLE =>
                    if mw_done_p = '0' and mw_take_core = '1' then
                        mw_addr <= core_addr;
                        mw_data <= core_wr_data;
                        mw_strb <= x"F";
                        mw_prot <= "000";
                    elsif mw_done_p = '0' and mw_take_pt = '1' then
                        mw_addr <= sw_addr;
                        mw_data <= sw_data;
                        mw_strb <= sw_strb;
                        mw_prot <= sw_prot;
                    end if;

                when M_ADDR =>
                    null;

                when others =>  -- M_RESP
                    if M_AXI_BVALID = '1' then
                        mw_resp <= M_AXI_BRESP;
                    end if;
            end case;
        end if;
    end process mw_data_proc;

    -- read engine
    mr_own_req <= core_rd_req when mr_own_core = '1' else pt_rd_req;

    M_AXI_ARVALID <= '1' when mr_state = M_ADDR else '0';
    M_AXI_ARADDR  <= mr_addr;
    M_AXI_ARPROT  <= mr_prot;
    M_AXI_RREADY  <= '1' when mr_state = M_RESP else '0';

    core_rd_done <= mr_done_p and mr_own_core and core_rd_req;
    pt_rd_done   <= mr_done_p and (not mr_own_core) and pt_rd_req;

    mr_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            mr_state    <= M_IDLE;
            mr_orphan   <= '0';
            mr_done_p   <= '0';
            mr_own_core <= '0';
        elsif rising_edge(S_AXI_ACLK) then
            mr_done_p <= '0';
            case mr_state is
                when M_IDLE =>
                    mr_orphan <= '0';
                    if mr_done_p = '0' and core_rd_req = '1' then
                        mr_own_core <= '1';
                        mr_state    <= M_ADDR;
                    elsif mr_done_p = '0' and pt_rd_req = '1' and pt_rd_last = '0' then
                        mr_own_core <= '0';
                        mr_state    <= M_ADDR;
                    end if;

                when M_ADDR =>
                    if mr_own_req = '0' then
                        mr_orphan <= '1';
                    end if;
                    if M_AXI_ARREADY = '1' then
                        mr_state <= M_RESP;
                    end if;

                when others =>  -- M_RESP
                    if mr_own_req = '0' then
                        mr_orphan <= '1';
                    end if;
                    if M_AXI_RVALID = '1' then
                        mr_done_p <= (not mr_orphan) and mr_own_req;
                        mr_state  <= M_IDLE;
                    end if;
            end case;
        end if;
    end process mr_proc;

    -- Master read datapath: unreset (RST-11, RST-12)
    mr_data_proc : process (S_AXI_ACLK)
    begin
        if rising_edge(S_AXI_ACLK) then
            case mr_state is
                when M_IDLE =>
                    if mr_done_p = '0' and core_rd_req = '1' then
                        mr_addr <= core_addr;
                        mr_prot <= "000";
                    elsif mr_done_p = '0' and pt_rd_req = '1' and pt_rd_last = '0' then
                        mr_addr <= sr_addr;
                        mr_prot <= sr_prot;
                    end if;

                when M_ADDR =>
                    null;

                when others =>  -- M_RESP
                    if M_AXI_RVALID = '1' then
                        mr_data <= M_AXI_RDATA;
                        mr_resp <= M_AXI_RRESP;
                    end if;
            end case;
        end if;
    end process mr_data_proc;

    -- ------------------------------------------------------------------ slave: write path
    s_awready     <= '1' when (sw_state = SW_IDLE and S_AXI_AWVALID = '1' and S_AXI_WVALID = '1') else '0';
    S_AXI_AWREADY <= s_awready;
    S_AXI_WREADY  <= s_awready;
    S_AXI_BVALID  <= s_bvalid;
    S_AXI_BRESP   <= s_bresp;

    sw_ofs  <= sw_addr(15 downto 2) & "00";
    sw_dwin <= '1' when (unsigned(sw_ofs) >= unsigned(A_DMEM_BASE))
                        and (resize(unsigned(sw_ofs), 17) < to_unsigned(1024 + DMEM_BYTES, 17)) else '0';
    sw_didx <= std_logic_vector(unsigned(sw_ofs(DMEM_AW+1 downto 2)) - unsigned(A_DMEM_BASE(DMEM_AW+1 downto 2)));
    sw_ro   <= '1' when (sw_ofs = A_ID or sw_ofs = A_CAPS or sw_ofs = A_STATUS or
                         sw_ofs = A_ERR_CODE or sw_ofs = A_ERR_PC or sw_ofs = A_ERR_ADDR or
                         sw_ofs = A_IMEM_CNT or sw_ofs = A_IMEM_SUM or sw_ofs = A_SNAP_CNT or
                         sw_ofs = A_TIMER or
                         (unsigned(sw_ofs) >= unsigned(A_REG_BASE) and
                          unsigned(sw_ofs) < unsigned(A_REG_BASE) + 64)) else '0';

    irq_set <= core_irq & core_err_p & core_done_p;

    slave_wr_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
        variable v_irq_clr : std_logic_vector(2 downto 0);
    begin
        if S_AXI_ARESETN = '0' then
            sw_state   <= SW_IDLE;
            s_bvalid   <= '0';
            s_bresp    <= OKAY;
            pt_wr_req  <= '0';
            pt_wr_last <= '0';
            cmd_run    <= '0';
            cmd_stop   <= '0';
            cmd_reset  <= '0';
            cmd_step   <= '0';
            b_we       <= '0';
            snap_en    <= '0';
            pt_wr_run  <= '0';
            err_halt   <= '1';
            irq_en     <= '0';
            entry      <= (others => '0');
            irq_stat   <= (others => '0');
            imem_ptr   <= (others => '0');
            imem_phase <= '0';
            imem_cnt   <= (others => '0');
            imem_sum   <= (others => '0');
            dmem_ptr   <= (others => '0');
            pub_bank   <= '0';
            snap_cnt   <= (others => '0');
            sw_tmo     <= (others => '0');
        elsif rising_edge(S_AXI_ACLK) then
            cmd_run   <= '0';
            cmd_stop  <= '0';
            cmd_reset <= '0';
            cmd_step  <= '0';
            b_we      <= '0';
            v_irq_clr := "000";

            if core_snap = '1' then
                snap_cnt <= snap_cnt + 1;
                if snap_en = '1' then
                    pub_bank <= not pub_bank;
                end if;
            end if;

            case sw_state is
                when SW_IDLE =>
                    if S_AXI_AWVALID = '1' and S_AXI_WVALID = '1' then
                        if is_self(S_AXI_AWADDR) then
                            sw_state <= SW_LOCAL;
                        elsif not is_fwd(S_AXI_AWADDR) then
                            s_bresp  <= DECERR;
                            s_bvalid <= '1';
                            sw_state <= SW_RESP;
                        elsif pt_wr_block = '1' then
                            s_bresp  <= SLVERR;
                            s_bvalid <= '1';
                            sw_state <= SW_RESP;
                        else
                            pt_wr_req  <= '1';
                            pt_wr_last <= C_PT_TMO_LE1;
                            sw_tmo     <= (others => '0');
                            sw_state   <= SW_PT;
                        end if;
                    end if;

                when SW_LOCAL =>
                    s_bresp <= OKAY;
                    if sw_strb /= x"F" then
                        s_bresp <= SLVERR;
                    elsif sw_ofs = A_CTRL then
                        cmd_run   <= sw_data(0);
                        cmd_stop  <= sw_data(1);
                        cmd_reset <= sw_data(2);
                        cmd_step  <= sw_data(3);
                        snap_en   <= sw_data(4);
                        pt_wr_run <= sw_data(5);
                        err_halt  <= sw_data(6);
                        irq_en    <= sw_data(7);
                    elsif sw_ofs = A_ENTRY then
                        entry <= sw_data(IMEM_AW-1 downto 0);
                    elsif sw_ofs = A_IMEM_PTR then
                        imem_ptr   <= unsigned('0' & sw_data(IMEM_AW-1 downto 0));
                        imem_phase <= '0';
                        imem_cnt   <= (others => '0');
                        imem_sum   <= (others => '0');
                    elsif sw_ofs = A_IMEM_DATA then
                        if core_busy = '1' or core_paused = '1' or imem_ptr(IMEM_AW) = '1' then
                            s_bresp <= SLVERR;
                        else
                            imem_sum <= imem_sum + unsigned(sw_data);
                            if imem_phase = '0' then
                                imem_phase <= '1';
                            else
                                imem_ptr   <= imem_ptr + 1;
                                imem_cnt   <= imem_cnt + 1;
                                imem_phase <= '0';
                            end if;
                        end if;
                    elsif sw_ofs = A_DMEM_PTR then
                        dmem_ptr <= unsigned('0' & sw_data(DMEM_AW-1 downto 0));
                    elsif sw_ofs = A_DMEM_DATA then
                        if dmem_ptr(DMEM_AW) = '1' then
                            s_bresp <= SLVERR;
                        else
                            b_we     <= '1';
                            dmem_ptr <= dmem_ptr + 1;
                        end if;
                    elsif sw_ofs = A_IRQ_STAT then
                        v_irq_clr := sw_data(2 downto 0);
                    elsif sw_dwin = '1' then
                        b_we <= '1';
                    elsif sw_ro = '1' then
                        s_bresp <= SLVERR;
                    else
                        s_bresp <= DECERR;
                    end if;
                    s_bvalid <= '1';
                    sw_state <= SW_RESP;

                when SW_PT =>
                    if pt_wr_done = '1' then
                        pt_wr_req  <= '0';
                        pt_wr_last <= '0';
                        s_bresp    <= mw_resp;
                        s_bvalid   <= '1';
                        sw_state   <= SW_RESP;
                    elsif pt_wr_taken = '0' and pt_wr_block = '1' then
                        pt_wr_req  <= '0';
                        pt_wr_last <= '0';
                        s_bresp    <= SLVERR;
                        s_bvalid   <= '1';
                        sw_state   <= SW_RESP;
                    elsif pt_wr_last = '1' then
                        pt_wr_req  <= '0';
                        pt_wr_last <= '0';
                        s_bresp    <= SLVERR;
                        s_bvalid   <= '1';
                        sw_state   <= SW_RESP;
                    else
                        sw_tmo <= sw_tmo + 1;
                        if (sw_tmo + 2) >= C_PT_TIMEOUT then
                            pt_wr_last <= '1';
                        else
                            pt_wr_last <= '0';
                        end if;
                    end if;

                when others =>  -- SW_RESP
                    if S_AXI_BREADY = '1' then
                        s_bvalid <= '0';
                        sw_state <= SW_IDLE;
                    end if;
            end case;

            irq_stat <= (irq_stat and (not v_irq_clr)) or irq_set;
        end if;
    end process slave_wr_proc;

    -- Slave write datapath: unreset (RST-11, RST-12)
    slave_wr_data_proc : process (S_AXI_ACLK)
        variable v_b_bank : std_logic;
    begin
        if rising_edge(S_AXI_ACLK) then
            if sw_state = SW_IDLE and S_AXI_AWVALID = '1' and S_AXI_WVALID = '1' then
                sw_addr <= S_AXI_AWADDR;
                sw_data <= S_AXI_WDATA;
                sw_strb <= S_AXI_WSTRB;
                sw_prot <= S_AXI_AWPROT;
            elsif sw_state = SW_LOCAL and sw_strb = x"F" then
                if snap_en = '1' then
                    v_b_bank := pub_bank;
                else
                    v_b_bank := '0';
                end if;
                if sw_ofs = A_IMEM_DATA then
                    if core_busy = '0' and core_paused = '0' and
                       imem_ptr(IMEM_AW) = '0' and imem_phase = '0' then
                        imem_lo <= sw_data;
                    end if;
                elsif sw_ofs = A_DMEM_DATA then
                    if dmem_ptr(DMEM_AW) = '0' then
                        b_waddr <= v_b_bank & std_logic_vector(dmem_ptr(DMEM_AW-1 downto 0));
                        b_wdata <= sw_data;
                    end if;
                elsif sw_dwin = '1' then
                    b_waddr <= v_b_bank & sw_didx;
                    b_wdata <= sw_data;
                end if;
            end if;
        end if;
    end process slave_wr_data_proc;

    -- ------------------------------------------------------------------ slave: read path
    S_AXI_ARREADY <= '1' when sr_state = SR_IDLE else '0';
    S_AXI_RVALID  <= s_rvalid;
    S_AXI_RDATA   <= s_rdata;
    S_AXI_RRESP   <= s_rresp;

    sr_ofs  <= sr_addr(15 downto 2) & "00";
    sr_dwin <= '1' when (unsigned(sr_ofs) >= unsigned(A_DMEM_BASE))
                        and (resize(unsigned(sr_ofs), 17) < to_unsigned(1024 + DMEM_BYTES, 17)) else '0';
    sr_didx <= std_logic_vector(unsigned(sr_ofs(DMEM_AW+1 downto 2)) - unsigned(A_DMEM_BASE(DMEM_AW+1 downto 2)));
    sr_ridx <= sr_ofs(5 downto 2);

    csr_rd_proc : process (sr_ofs, snap_en, pt_wr_run, err_halt, irq_en,
                           core_busy, core_done, core_err, core_paused, imem_phase,
                           mw_state, mw_orphan, mr_state, mr_orphan, core_flags,
                           core_pc, entry, core_err_code, core_err_pc, core_err_addr,
                           imem_ptr, imem_cnt, imem_sum, dmem_ptr, snap_cnt, timer,
                           irq_stat, core_reg_arr, sr_ridx)
    begin
        csr_rdata <= (others => '0');
        csr_ok    <= '1';
        case sr_ofs is
            when A_ID =>
                csr_rdata <= C_ID;
            when A_CAPS =>
                csr_rdata <= SELF_ID & x"10" &
                             std_logic_vector(to_unsigned(DMEM_AW, 8)) &
                             std_logic_vector(to_unsigned(IMEM_AW, 8));
            when A_CTRL =>
                csr_rdata <= x"000000" & irq_en & err_halt & pt_wr_run & snap_en & "0000";
            when A_STATUS =>
                csr_rdata(0) <= core_busy;
                csr_rdata(1) <= core_done;
                csr_rdata(2) <= core_err;
                csr_rdata(3) <= core_paused;
                csr_rdata(4) <= imem_phase;
                if mw_state /= M_IDLE and mw_orphan = '1' then
                    csr_rdata(5) <= '1';
                else
                    csr_rdata(5) <= '0';
                end if;
                if mr_state /= M_IDLE and mr_orphan = '1' then
                    csr_rdata(6) <= '1';
                else
                    csr_rdata(6) <= '0';
                end if;
                csr_rdata(12 downto 8) <= core_flags;
                csr_rdata(15 + IMEM_AW downto 16) <= core_pc;
            when A_ENTRY =>
                csr_rdata(IMEM_AW-1 downto 0) <= entry;
            when A_ERR_CODE =>
                csr_rdata(7 downto 0) <= core_err_code;
            when A_ERR_PC =>
                csr_rdata(IMEM_AW-1 downto 0) <= core_err_pc;
            when A_ERR_ADDR =>
                csr_rdata <= core_err_addr;
            when A_IMEM_PTR =>
                csr_rdata(IMEM_AW downto 0) <= std_logic_vector(imem_ptr);
            when A_IMEM_CNT =>
                csr_rdata <= std_logic_vector(imem_cnt);
            when A_IMEM_SUM =>
                csr_rdata <= std_logic_vector(imem_sum);
            when A_DMEM_PTR =>
                csr_rdata(DMEM_AW downto 0) <= std_logic_vector(dmem_ptr);
            when A_SNAP_CNT =>
                csr_rdata <= std_logic_vector(snap_cnt);
            when A_TIMER =>
                csr_rdata <= std_logic_vector(timer);
            when A_IRQ_STAT =>
                csr_rdata(2 downto 0) <= irq_stat;
            when others =>
                if unsigned(sr_ofs) >= unsigned(A_REG_BASE) and
                   unsigned(sr_ofs) < unsigned(A_REG_BASE) + 64 then
                    csr_rdata <= core_reg_arr(to_integer(unsigned(sr_ridx)));
                else
                    csr_ok <= '0';
                end if;
        end case;
    end process csr_rd_proc;

    slave_rd_proc : process (S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            sr_state   <= SR_IDLE;
            s_rvalid   <= '0';
            s_rresp    <= OKAY;
            pt_rd_req  <= '0';
            pt_rd_last <= '0';
            sr_tmo     <= (others => '0');
        elsif rising_edge(S_AXI_ACLK) then
            case sr_state is
                when SR_IDLE =>
                    if S_AXI_ARVALID = '1' then
                        if is_self(S_AXI_ARADDR) then
                            sr_state <= SR_LOCAL;
                        elsif not is_fwd(S_AXI_ARADDR) then
                            s_rresp  <= DECERR;
                            s_rvalid <= '1';
                            sr_state <= SR_RESP;
                        else
                            pt_rd_req  <= '1';
                            pt_rd_last <= C_PT_TMO_LE1;
                            sr_tmo     <= (others => '0');
                            sr_state   <= SR_PT;
                        end if;
                    end if;

                when SR_LOCAL =>
                    if sr_dwin = '1' then
                        sr_state <= SR_DMEM;
                    else
                        if csr_ok = '1' then
                            s_rresp <= OKAY;
                        else
                            s_rresp <= DECERR;
                        end if;
                        s_rvalid <= '1';
                        sr_state <= SR_RESP;
                    end if;

                when SR_DMEM =>
                    if b_we = '0' then
                        sr_state <= SR_DMEM2;
                    end if;

                when SR_DMEM2 =>
                    s_rresp  <= OKAY;
                    s_rvalid <= '1';
                    sr_state <= SR_RESP;

                when SR_PT =>
                    if pt_rd_done = '1' then
                        pt_rd_req  <= '0';
                        pt_rd_last <= '0';
                        s_rresp    <= mr_resp;
                        s_rvalid   <= '1';
                        sr_state   <= SR_RESP;
                    elsif pt_rd_last = '1' then
                        pt_rd_req  <= '0';
                        pt_rd_last <= '0';
                        s_rresp    <= SLVERR;
                        s_rvalid   <= '1';
                        sr_state   <= SR_RESP;
                    else
                        sr_tmo <= sr_tmo + 1;
                        if (sr_tmo + 2) >= C_PT_TIMEOUT then
                            pt_rd_last <= '1';
                        else
                            pt_rd_last <= '0';
                        end if;
                    end if;

                when others =>  -- SR_RESP
                    if S_AXI_RREADY = '1' then
                        s_rvalid <= '0';
                        sr_state <= SR_IDLE;
                    end if;
            end case;
        end if;
    end process slave_rd_proc;

    -- Slave read datapath: unreset (RST-11, RST-12)
    slave_rd_data_proc : process (S_AXI_ACLK)
        variable v_b_bank : std_logic;
    begin
        if rising_edge(S_AXI_ACLK) then
            case sr_state is
                when SR_IDLE =>
                    if S_AXI_ARVALID = '1' then
                        sr_addr <= S_AXI_ARADDR;
                        sr_prot <= S_AXI_ARPROT;
                        if not is_self(S_AXI_ARADDR) and not is_fwd(S_AXI_ARADDR) then
                            s_rdata <= (others => '0');
                        end if;
                    end if;

                when SR_LOCAL =>
                    if snap_en = '1' then
                        v_b_bank := pub_bank;
                    else
                        v_b_bank := '0';
                    end if;
                    if sr_dwin = '1' then
                        b_raddr <= v_b_bank & sr_didx;
                    elsif csr_ok = '1' then
                        s_rdata <= csr_rdata;
                    else
                        s_rdata <= (others => '0');
                    end if;

                when SR_DMEM2 =>
                    s_rdata <= b_rdata;

                when SR_PT =>
                    if pt_rd_done = '1' then
                        s_rdata <= mr_data;
                    elsif pt_rd_last = '1' then
                        s_rdata <= (others => '0');
                    end if;

                when others =>
                    null;
            end case;
        end if;
    end process slave_rd_data_proc;

    o_irq <= '1' when (irq_en = '1' and irq_stat /= "000") else '0';

    -- ------------------------------------------------------------------ core
    u_core : entity work.cmd_seq_core
        generic map (
            SELF_ID     => SELF_ID,
            IMEM_AW     => IMEM_AW,
            DMEM_AW     => DMEM_AW,
            BUS_TIMEOUT => BUS_TIMEOUT
        )
        port map (
            clk       => S_AXI_ACLK,
            rst_n     => S_AXI_ARESETN,
            run       => cmd_run,
            stop      => cmd_stop,
            reset     => cmd_reset,
            step      => cmd_step,
            sys_halt  => i_sys_halt,
            sys_run   => i_sys_run,
            err_halt  => err_halt,
            entry     => entry,
            timer     => std_logic_vector(timer),
            imem_addr => core_imem_addr,
            imem_data => core_imem_data,
            d_addr    => core_d_addr,
            d_we      => core_d_we,
            d_wdata   => core_d_wdata,
            d_rdata   => core_d_rdata,
            wr_req    => core_wr_req,
            rd_req    => core_rd_req,
            bus_addr  => core_addr,
            wr_data   => core_wr_data,
            wr_done   => core_wr_done,
            wr_resp   => mw_resp,
            rd_done   => core_rd_done,
            rd_data   => mr_data,
            rd_resp   => mr_resp,
            ev_in     => i_ev,
            ev_out    => o_ev,
            busy      => core_busy,
            done      => core_done,
            err       => core_err,
            paused    => core_paused,
            pc_o      => core_pc,
            flags_o   => core_flags,
            err_code  => core_err_code,
            err_pc    => core_err_pc,
            err_addr  => core_err_addr,
            snap_p    => core_snap,
            irq_p     => core_irq,
            done_p    => core_done_p,
            err_p     => core_err_p,
            regs_o    => core_regs
        );

end architecture rtl;
