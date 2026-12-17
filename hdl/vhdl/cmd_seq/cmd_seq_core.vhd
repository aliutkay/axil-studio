--------------------------------------------------------------------------------
-- Entity      : cmd_seq_core
-- Standard    : VHDL-93
-- Translated  : from hdl/cmd_seq/rtl/cmd_seq_core.v. The 1:1 translation
--               (proven equal to the Verilog, tests/test_cmdseq_vhdl.py) is
--               ref/cmd_seq_core.vhd. The `ifdef FORMAL section of the
--               Verilog original is not translated.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.4, part 2), checked
--               equal to ref/ after reset (V3, verif/cmdseq_reset_v3.py).
--               - rst_n (replaces rst): asynchronous active-low reset from the
--                 domain reset bridge (RST-01, RST-21). Resets all control,
--                 counter, status, output-strobe, and architectural register
--                 signals asynchronously in seq_proc (RST-09, RST-12, RST-13):
--                   state=S_IDLE, pc=0 (RST-08 compile-time constant), sp=0,
--                   fz/fn/fc/fv/ferr='0', cnt=0, dly=0, tmo=0, step_mode='0',
--                   stop_pend='0', r_d_we='0', r_wr_req='0', r_rd_req='0',
--                   r_ev_out=0 (RST-19), r_err_code=0, r_err_pc=0 (init-only
--                   in 1:1, RST-07), r_err_addr=0 (init-only in 1:1, RST-07),
--                   r_snap_p/r_irq_p/r_done_p/r_err_p='0', R(0..15)=0.
--               - reset: synchronous soft reset pulse (RST-14) in seq_proc;
--                 loads pc <= unsigned(entry) and keeps the 1:1 soft-reset
--                 register set.
--               - Unreset datapath in datapath_proc (clock-only, RST-11,
--                 RST-12): ir, didx, r_bus_addr, r_d_addr, r_d_wdata (loaded
--                 before use, outputs qualified by d_we / wr_req / rd_req).
--               - Call stack memory stk in stk_proc (clock-only, RST-10,
--                 RST-12): not reset.
--               - No := initial values on any signal (RST-07).
--
-- Module      : cmd_seq_core
-- Description : Instruction engine of cmd_seq (programmable command sequencer).
--               Fetches 64-bit instructions from I-mem, keeps R0-R15, the flags
--               and a 4-level call stack, and issues one bus request at a time.
--
-- Instruction (64 bit):
--   [63:58] OP  [57:54] RA  [53:50] RB  [49:48] MOD  [47:40] D  [39:32] DLY  [31:0] IMM
--   MOD[0] = 1: second operand is IMM, 0: R[RB]
--   MOD[1] = 1: RD result goes to D[D], 0: to R[RA]
--   Bus address = R[RB] + IMM (R0 reads 0: IMM is an absolute address)
--   DLY        = cycles to wait after the instruction completes
--
-- Conditions (BR, D field): 0 AL, 1 Z, 2 NZ, 3 LT, 4 GE, 5 ERR, 6 LO, 7 HS, 8 MI, 9 PL
--   LT / GE are signed (N xor V), LO / HS unsigned (C = no borrow), MI / PL the sign
--   of the result (wrap-safe "a - b < 0" used for timer deadlines). Other codes are
--   illegal.
-- Error codes: 1 illegal instruction, 2 bus error response, 3 access to the own
--   window, 4 call stack overflow / underflow, 5 bus timeout, 6 PC out of I-mem,
--   7 D-mem index out of range, 0x10-0xFF KILL codes.
--------------------------------------------------------------------------------
-- Written for AXIL Studio; contains no third-party code.
--------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity cmd_seq_core is
    generic (
        SELF_ID     : std_logic_vector(7 downto 0)    := x"00";
        IMEM_AW     : positive range 1 to 16          := 9;
        DMEM_AW     : positive range 1 to 13          := 8;
        BUS_TIMEOUT : natural range 0 to integer'high := 1024  -- cycles per bus transfer, 0 = none
    );
    port (
        clk       : in  std_logic;
        rst_n     : in  std_logic;  -- asynchronous reset, active low (from reset bridge, RST-01, RST-21)
        -- control (run / stop / reset / step are one-cycle pulses)
        run       : in  std_logic;
        stop      : in  std_logic;
        reset     : in  std_logic;  -- synchronous soft reset pulse (RST-14)
        step      : in  std_logic;
        sys_halt  : in  std_logic;  -- level
        sys_run   : in  std_logic;  -- pulse
        err_halt  : in  std_logic;
        entry     : in  std_logic_vector(IMEM_AW-1 downto 0);
        timer     : in  std_logic_vector(31 downto 0);
        -- I-mem (registered read: data one cycle after the address)
        imem_addr : out std_logic_vector(IMEM_AW-1 downto 0);
        imem_data : in  std_logic_vector(63 downto 0);
        -- D-mem port A (registered read)
        d_addr    : out std_logic_vector(DMEM_AW-1 downto 0);
        d_we      : out std_logic;
        d_wdata   : out std_logic_vector(31 downto 0);
        d_rdata   : in  std_logic_vector(31 downto 0);
        -- bus requests: req is held until done (or dropped to abandon the transfer)
        wr_req    : out std_logic;
        rd_req    : out std_logic;
        bus_addr  : out std_logic_vector(31 downto 0);
        wr_data   : out std_logic_vector(31 downto 0);
        wr_done   : in  std_logic;
        wr_resp   : in  std_logic_vector(1 downto 0);
        rd_done   : in  std_logic;
        rd_data   : in  std_logic_vector(31 downto 0);
        rd_resp   : in  std_logic_vector(1 downto 0);
        -- events
        ev_in     : in  std_logic_vector(7 downto 0);
        ev_out    : out std_logic_vector(7 downto 0);
        -- status
        busy      : out std_logic;
        done      : out std_logic;
        err       : out std_logic;
        paused    : out std_logic;
        pc_o      : out std_logic_vector(IMEM_AW-1 downto 0);
        flags_o   : out std_logic_vector(4 downto 0);  -- {C, V, ERR, N, Z}
        err_code  : out std_logic_vector(7 downto 0);
        err_pc    : out std_logic_vector(IMEM_AW-1 downto 0);
        err_addr  : out std_logic_vector(31 downto 0);
        snap_p    : out std_logic;
        irq_p     : out std_logic;
        done_p    : out std_logic;
        err_p     : out std_logic;
        regs_o    : out std_logic_vector(16*32-1 downto 0)
    );
end entity cmd_seq_core;

architecture rtl of cmd_seq_core is

    -- Opcodes
    constant OP_NOP   : std_logic_vector(5 downto 0) := "000000";  -- 0x00
    constant OP_END   : std_logic_vector(5 downto 0) := "000001";  -- 0x01
    constant OP_KILL  : std_logic_vector(5 downto 0) := "000010";  -- 0x02
    constant OP_WR    : std_logic_vector(5 downto 0) := "001000";  -- 0x08
    constant OP_RD    : std_logic_vector(5 downto 0) := "001001";  -- 0x09
    constant OP_LDI   : std_logic_vector(5 downto 0) := "010000";  -- 0x10
    constant OP_LDD   : std_logic_vector(5 downto 0) := "010001";  -- 0x11
    constant OP_STD   : std_logic_vector(5 downto 0) := "010010";  -- 0x12
    constant OP_MOV   : std_logic_vector(5 downto 0) := "010011";  -- 0x13
    constant OP_ADD   : std_logic_vector(5 downto 0) := "011000";  -- 0x18
    constant OP_SUB   : std_logic_vector(5 downto 0) := "011001";  -- 0x19
    constant OP_AND   : std_logic_vector(5 downto 0) := "011010";  -- 0x1A
    constant OP_OR    : std_logic_vector(5 downto 0) := "011011";  -- 0x1B
    constant OP_XOR   : std_logic_vector(5 downto 0) := "011100";  -- 0x1C
    constant OP_SHL   : std_logic_vector(5 downto 0) := "011101";  -- 0x1D
    constant OP_SHR   : std_logic_vector(5 downto 0) := "011110";  -- 0x1E
    constant OP_CMP   : std_logic_vector(5 downto 0) := "011111";  -- 0x1F
    constant OP_JMP   : std_logic_vector(5 downto 0) := "100000";  -- 0x20
    constant OP_BR    : std_logic_vector(5 downto 0) := "100001";  -- 0x21
    constant OP_LOOP  : std_logic_vector(5 downto 0) := "100010";  -- 0x22
    constant OP_CALL  : std_logic_vector(5 downto 0) := "100011";  -- 0x23
    constant OP_RET   : std_logic_vector(5 downto 0) := "100100";  -- 0x24
    constant OP_WAIT  : std_logic_vector(5 downto 0) := "101000";  -- 0x28
    constant OP_WAITT : std_logic_vector(5 downto 0) := "101001";  -- 0x29
    constant OP_TMR   : std_logic_vector(5 downto 0) := "101010";  -- 0x2A
    constant OP_SNAP  : std_logic_vector(5 downto 0) := "110000";  -- 0x30
    constant OP_FENCE : std_logic_vector(5 downto 0) := "110001";  -- 0x31
    constant OP_SEV   : std_logic_vector(5 downto 0) := "110010";  -- 0x32
    constant OP_WFE   : std_logic_vector(5 downto 0) := "110011";  -- 0x33
    constant OP_IRQ   : std_logic_vector(5 downto 0) := "110100";  -- 0x34

    -- Error codes
    constant E_ILLEGAL : std_logic_vector(7 downto 0) := x"01";
    constant E_BUS     : std_logic_vector(7 downto 0) := x"02";
    constant E_SELF    : std_logic_vector(7 downto 0) := x"03";
    constant E_STACK   : std_logic_vector(7 downto 0) := x"04";
    constant E_TIMEOUT : std_logic_vector(7 downto 0) := x"05";
    constant E_PC      : std_logic_vector(7 downto 0) := x"06";
    constant E_DIDX    : std_logic_vector(7 downto 0) := x"07";

    constant SEL_LSB : natural := 16;  -- own window: address bits [23:16] == SELF_ID

    -- States (kept as 4-bit std_logic_vector so unreachable states behave 1:1 with Verilog)
    constant S_IDLE   : std_logic_vector(3 downto 0) := "0000";  -- 0
    constant S_FETCH  : std_logic_vector(3 downto 0) := "0001";  -- 1
    constant S_DECODE : std_logic_vector(3 downto 0) := "0010";  -- 2
    constant S_BUS_WR : std_logic_vector(3 downto 0) := "0011";  -- 3
    constant S_BUS_RD : std_logic_vector(3 downto 0) := "0100";  -- 4
    constant S_LDD_A  : std_logic_vector(3 downto 0) := "0101";  -- 5
    constant S_LDD    : std_logic_vector(3 downto 0) := "0110";  -- 6
    constant S_WAIT   : std_logic_vector(3 downto 0) := "0111";  -- 7
    constant S_WAITT  : std_logic_vector(3 downto 0) := "1000";  -- 8
    constant S_WFE    : std_logic_vector(3 downto 0) := "1001";  -- 9
    constant S_DLY    : std_logic_vector(3 downto 0) := "1010";  -- 10
    constant S_PAUSE  : std_logic_vector(3 downto 0) := "1011";  -- 11
    constant S_DONE   : std_logic_vector(3 downto 0) := "1100";  -- 12
    constant S_ERROR  : std_logic_vector(3 downto 0) := "1101";  -- 13

    constant PC_LAST     : unsigned(IMEM_AW-1 downto 0) := (others => '1');
    constant C_ZERO_32   : std_logic_vector(31 downto 0) := (others => '0');
    constant C_ZERO_DHI  : std_logic_vector(31 downto DMEM_AW) := (others => '0');
    constant C_ZERO_THI  : std_logic_vector(31 downto IMEM_AW) := (others => '0');

    function bus_tmo_last return unsigned is
    begin
        if BUS_TIMEOUT = 0 then
            return to_unsigned(0, 32);
        else
            return to_unsigned(BUS_TIMEOUT - 1, 32);
        end if;
    end function bus_tmo_last;

    constant C_BUS_TMO_LAST : unsigned(31 downto 0) := bus_tmo_last;

    type reg_array_t is array (0 to 15) of std_logic_vector(31 downto 0);
    type stk_array_t is array (0 to 3) of unsigned(IMEM_AW-1 downto 0);

    -- Control, counter, status, and architectural registers (async reset in seq_proc, RST-07: no :=)
    signal state     : std_logic_vector(3 downto 0);
    signal pc        : unsigned(IMEM_AW-1 downto 0);
    signal R         : reg_array_t;
    signal sp        : unsigned(2 downto 0);
    signal fz        : std_logic;
    signal fn        : std_logic;
    signal fc        : std_logic;
    signal fv        : std_logic;
    signal ferr      : std_logic;
    signal cnt       : unsigned(31 downto 0);
    signal dly       : unsigned(7 downto 0);
    signal tmo       : unsigned(31 downto 0);
    signal step_mode : std_logic;
    signal stop_pend : std_logic;

    -- Call stack memory (clock-only in stk_proc, RST-10)
    signal stk       : stk_array_t;

    -- Pure datapath registers (clock-only in datapath_proc, RST-11, RST-12)
    signal ir         : std_logic_vector(63 downto 0);
    signal didx       : std_logic_vector(DMEM_AW-1 downto 0);
    signal r_d_addr   : std_logic_vector(DMEM_AW-1 downto 0);
    signal r_d_wdata  : std_logic_vector(31 downto 0);
    signal r_bus_addr : std_logic_vector(31 downto 0);

    -- Registered control / status output shadow signals (never read out ports in VHDL-93)
    signal r_d_we     : std_logic;
    signal r_wr_req   : std_logic;
    signal r_rd_req   : std_logic;
    signal r_ev_out   : std_logic_vector(7 downto 0);
    signal r_err_code : std_logic_vector(7 downto 0);
    signal r_err_pc   : std_logic_vector(IMEM_AW-1 downto 0);
    signal r_err_addr : std_logic_vector(31 downto 0);
    signal r_snap_p   : std_logic;
    signal r_irq_p    : std_logic;
    signal r_done_p   : std_logic;
    signal r_err_p    : std_logic;

    -- Instruction fields of the instruction being executed (after DECODE)
    signal x_ra  : std_logic_vector(3 downto 0);
    signal x_mod : std_logic_vector(1 downto 0);
    signal x_d   : std_logic_vector(7 downto 0);

    -- Fields of the fetched instruction (valid in DECODE)
    signal f_op  : std_logic_vector(5 downto 0);
    signal f_ra  : std_logic_vector(3 downto 0);
    signal f_rb  : std_logic_vector(3 downto 0);
    signal f_mod : std_logic_vector(1 downto 0);
    signal f_d   : std_logic_vector(7 downto 0);
    signal f_dly : std_logic_vector(7 downto 0);
    signal f_imm : std_logic_vector(31 downto 0);

    signal f_a        : std_logic_vector(31 downto 0);
    signal f_b        : std_logic_vector(31 downto 0);
    signal f_addr     : std_logic_vector(31 downto 0);
    signal f_self     : std_logic;
    signal f_dindexed : std_logic;
    signal f_dsum_add : unsigned(31 downto 0);
    signal f_dsum     : std_logic_vector(31 downto 0);
    signal f_d_ok     : std_logic;
    signal f_didx     : std_logic_vector(DMEM_AW-1 downto 0);
    signal f_tgt_ok   : std_logic;
    signal f_tgt      : unsigned(IMEM_AW-1 downto 0);

    -- ALU signals
    signal f_sum   : unsigned(32 downto 0);
    signal f_diff  : unsigned(32 downto 0);
    signal alu_res : std_logic_vector(31 downto 0);
    signal alu_c   : std_logic;
    signal alu_v   : std_logic;

    -- Branch condition
    signal cond_take : std_logic;
    signal cond_ok   : std_logic;

    signal timer_minus_cnt : unsigned(31 downto 0);
    signal stk_we          : std_logic;

begin

    -- Output assignments
    d_addr   <= r_d_addr;
    d_we     <= r_d_we;
    d_wdata  <= r_d_wdata;
    wr_req   <= r_wr_req;
    rd_req   <= r_rd_req;
    bus_addr <= r_bus_addr;
    ev_out   <= r_ev_out;
    err_code <= r_err_code;
    err_pc   <= r_err_pc;
    err_addr <= r_err_addr;
    snap_p   <= r_snap_p;
    irq_p    <= r_irq_p;
    done_p   <= r_done_p;
    err_p    <= r_err_p;

    x_ra  <= ir(57 downto 54);
    x_mod <= ir(49 downto 48);
    x_d   <= ir(47 downto 40);

    imem_addr <= std_logic_vector(pc);
    wr_data   <= R(to_integer(unsigned(x_ra)));
    busy      <= '0' when (state = S_IDLE or state = S_DONE or state = S_ERROR or state = S_PAUSE) else '1';
    done      <= '1' when state = S_DONE else '0';
    err       <= '1' when state = S_ERROR else '0';
    paused    <= '1' when state = S_PAUSE else '0';
    pc_o      <= std_logic_vector(pc);
    flags_o   <= fc & fv & ferr & fn & fz;

    g_regs : for gi in 0 to 15 generate
        regs_o(32*gi + 31 downto 32*gi) <= R(gi);
    end generate g_regs;

    -- Decoded fields
    f_op  <= imem_data(63 downto 58);
    f_ra  <= imem_data(57 downto 54);
    f_rb  <= imem_data(53 downto 50);
    f_mod <= imem_data(49 downto 48);
    f_d   <= imem_data(47 downto 40);
    f_dly <= imem_data(39 downto 32);
    f_imm <= imem_data(31 downto 0);

    f_a        <= R(to_integer(unsigned(f_ra)));
    f_b        <= f_imm when f_mod(0) = '1' else R(to_integer(unsigned(f_rb)));
    f_addr     <= std_logic_vector(unsigned(R(to_integer(unsigned(f_rb)))) + unsigned(f_imm));
    f_self     <= '1' when f_addr(SEL_LSB + 7 downto SEL_LSB) = SELF_ID else '0';
    f_dindexed <= f_mod(0);
    f_dsum_add <= (others => '0') when f_dindexed = '0' else
                  unsigned(R(to_integer(unsigned(f_ra)))) when f_op = OP_RD else
                  unsigned(R(to_integer(unsigned(f_rb))));
    f_dsum     <= std_logic_vector(resize(unsigned(f_d), 32) + f_dsum_add);
    f_d_ok     <= '1' when f_dsum(31 downto DMEM_AW) = C_ZERO_DHI else '0';
    f_didx     <= f_dsum(DMEM_AW-1 downto 0);
    f_tgt_ok   <= '1' when f_imm(31 downto IMEM_AW) = C_ZERO_THI else '0';
    f_tgt      <= unsigned(f_imm(IMEM_AW-1 downto 0));

    -- ALU
    f_sum  <= unsigned('0' & f_a) + unsigned('0' & f_b);
    f_diff <= unsigned('0' & f_a) - unsigned('0' & f_b);

    alu_comb : process (f_op, f_sum, f_diff, f_a, f_b)
    begin
        case f_op is
            when OP_ADD =>
                alu_res <= std_logic_vector(f_sum(31 downto 0));
            when OP_SUB | OP_CMP =>
                alu_res <= std_logic_vector(f_diff(31 downto 0));
            when OP_AND =>
                alu_res <= f_a and f_b;
            when OP_OR =>
                alu_res <= f_a or f_b;
            when OP_XOR =>
                alu_res <= f_a xor f_b;
            when OP_SHL =>
                alu_res <= std_logic_vector(shift_left(unsigned(f_a), to_integer(unsigned(f_b(4 downto 0)))));
            when others =>
                alu_res <= std_logic_vector(shift_right(unsigned(f_a), to_integer(unsigned(f_b(4 downto 0)))));
        end case;
    end process alu_comb;

    alu_c <= f_sum(32) when f_op = OP_ADD else
             (not f_diff(32)) when (f_op = OP_SUB or f_op = OP_CMP) else
             '0';
    alu_v <= '1' when (f_op = OP_ADD and (f_a(31) = f_b(31)) and (alu_res(31) /= f_a(31))) else
             '1' when ((f_op = OP_SUB or f_op = OP_CMP) and (f_a(31) /= f_b(31)) and (alu_res(31) /= f_a(31))) else
             '0';

    -- Branch condition
    cond_comb : process (f_d, fz, fn, fv, ferr, fc)
    begin
        cond_ok <= '1';
        case f_d is
            when x"00" => cond_take <= '1';
            when x"01" => cond_take <= fz;
            when x"02" => cond_take <= not fz;
            when x"03" => cond_take <= fn xor fv;
            when x"04" => cond_take <= not (fn xor fv);
            when x"05" => cond_take <= ferr;
            when x"06" => cond_take <= not fc;
            when x"07" => cond_take <= fc;
            when x"08" => cond_take <= fn;
            when x"09" => cond_take <= not fn;
            when others =>
                cond_take <= '0';
                cond_ok   <= '0';
        end case;
    end process cond_comb;

    timer_minus_cnt <= unsigned(timer) - cnt;

    -- state is S_IDLE during async reset, so rst_n need not gate stk_we
    stk_we <= '1' when (reset = '0' and state = S_DECODE and
                        f_op = OP_CALL and sp /= 4 and f_tgt_ok = '1' and pc /= PC_LAST) else '0';

    -- Call stack memory: not reset (RST-10, RST-12)
    stk_proc : process (clk)
    begin
        if rising_edge(clk) then
            if stk_we = '1' then
                stk(to_integer(sp(1 downto 0))) <= pc + 1;
            end if;
        end if;
    end process stk_proc;

    -- Pure datapath registers: loaded before use, not reset (RST-11, RST-12)
    datapath_proc : process (clk)
    begin
        if rising_edge(clk) then
            if reset = '0' then
                if state = S_DECODE then
                    ir         <= imem_data;
                    didx       <= f_didx;
                    r_bus_addr <= f_addr;
                    r_d_addr   <= f_didx;
                    r_d_wdata  <= f_a;
                elsif state = S_BUS_RD and rd_done = '1' then
                    r_d_addr  <= didx;
                    r_d_wdata <= rd_data;
                end if;
            end if;
        end if;
    end process datapath_proc;

    -- Main control state machine: every register reset asynchronously on rst_n = '0' (RST-01, RST-09, RST-12, RST-13)
    seq_proc : process (clk, rst_n)
        variable v_fin      : std_logic;
        variable v_stop_now : std_logic;
        variable v_dly_v    : unsigned(7 downto 0);
        variable v_bus_done : std_logic;
        variable v_bus_resp : std_logic_vector(1 downto 0);

        procedure fail(constant code : in std_logic_vector(7 downto 0)) is
        begin
            r_err_code <= code;
            r_err_pc   <= std_logic_vector(pc);
            r_err_p    <= '1';
            state      <= S_ERROR;
        end procedure fail;

        procedure advance is
        begin
            if pc = PC_LAST then
                fail(E_PC);
            else
                pc    <= pc + 1;
                v_fin := '1';
            end if;
        end procedure advance;

        procedure setr(constant reg_idx : in std_logic_vector(3 downto 0);
                       constant val     : in std_logic_vector(31 downto 0)) is
        begin
            if reg_idx /= "0000" then
                R(to_integer(unsigned(reg_idx))) <= val;
            end if;
        end procedure setr;
    begin
        if rst_n = '0' then
            state      <= S_IDLE;
            pc         <= (others => '0');
            sp         <= (others => '0');
            fz         <= '0';
            fn         <= '0';
            fc         <= '0';
            fv         <= '0';
            ferr       <= '0';
            cnt        <= (others => '0');
            dly        <= (others => '0');
            tmo        <= (others => '0');
            step_mode  <= '0';
            stop_pend  <= '0';
            r_d_we     <= '0';
            r_wr_req   <= '0';
            r_rd_req   <= '0';
            r_ev_out   <= (others => '0');
            r_err_code <= (others => '0');
            r_err_pc   <= (others => '0');
            r_err_addr <= (others => '0');
            r_snap_p   <= '0';
            r_irq_p    <= '0';
            r_done_p   <= '0';
            r_err_p    <= '0';
            for i in 0 to 15 loop
                R(i) <= (others => '0');
            end loop;
        elsif rising_edge(clk) then
            r_d_we   <= '0';
            r_snap_p <= '0';
            r_irq_p  <= '0';
            r_done_p <= '0';
            r_err_p  <= '0';
            r_ev_out <= (others => '0');

            v_fin      := '0';
            v_stop_now := stop or sys_halt or stop_pend;
            if state = S_DECODE then
                v_dly_v := unsigned(f_dly);
            else
                v_dly_v := dly;
            end if;
            if stop = '1' or sys_halt = '1' then
                stop_pend <= '1';
            end if;

            if reset = '1' then
                -- Soft reset is synchronous (RST-14)
                state      <= S_IDLE;
                pc         <= unsigned(entry);
                sp         <= (others => '0');
                r_wr_req   <= '0';
                r_rd_req   <= '0';
                fz         <= '0';
                fn         <= '0';
                fc         <= '0';
                fv         <= '0';
                ferr       <= '0';
                r_err_code <= (others => '0');
                step_mode  <= '0';
                stop_pend  <= '0';
                dly        <= (others => '0');
                for i in 0 to 15 loop
                    R(i) <= (others => '0');
                end loop;
            else
                case state is
                    when S_IDLE | S_DONE | S_ERROR =>
                        if (run = '1' or sys_run = '1') and sys_halt = '0' then
                            pc        <= unsigned(entry);
                            sp        <= (others => '0');
                            ferr      <= '0';
                            step_mode <= '0';
                            stop_pend <= '0';
                            state     <= S_FETCH;
                        elsif step = '1' then
                            pc        <= unsigned(entry);
                            sp        <= (others => '0');
                            ferr      <= '0';
                            step_mode <= '1';
                            stop_pend <= '0';
                            state     <= S_FETCH;
                        end if;

                    when S_PAUSE =>
                        if (run = '1' or sys_run = '1') and sys_halt = '0' then
                            step_mode <= '0';
                            stop_pend <= '0';
                            state     <= S_FETCH;
                        elsif step = '1' then
                            step_mode <= '1';
                            stop_pend <= '0';
                            state     <= S_FETCH;
                        end if;

                    when S_FETCH =>
                        if v_stop_now = '1' then
                            stop_pend <= '0';
                            state     <= S_PAUSE;
                        else
                            state <= S_DECODE;
                        end if;

                    when S_DECODE =>
                        dly <= unsigned(f_dly);
                        case f_op is
                            when OP_NOP | OP_FENCE =>
                                advance;

                            when OP_END =>
                                r_done_p <= '1';
                                state    <= S_DONE;

                            when OP_KILL =>
                                if unsigned(f_d) < 16 then
                                    fail(E_ILLEGAL);
                                else
                                    fail(f_d);
                                end if;

                            when OP_WR | OP_RD =>
                                if f_op = OP_RD and f_mod(1) = '1' and f_d_ok = '0' then
                                    fail(E_DIDX);
                                elsif f_self = '1' then
                                    r_err_addr <= f_addr;
                                    fail(E_SELF);
                                else
                                    tmo <= (others => '0');
                                    if f_op = OP_WR then
                                        r_wr_req <= '1';
                                        state    <= S_BUS_WR;
                                    else
                                        r_rd_req <= '1';
                                        state    <= S_BUS_RD;
                                    end if;
                                end if;

                            when OP_LDI =>
                                setr(f_ra, f_imm);
                                advance;

                            when OP_MOV =>
                                setr(f_ra, f_b);
                                advance;

                            when OP_TMR =>
                                setr(f_ra, timer);
                                advance;

                            when OP_LDD =>
                                if f_d_ok = '0' then
                                    fail(E_DIDX);
                                else
                                    state <= S_LDD_A;
                                end if;

                            when OP_STD =>
                                if f_d_ok = '0' then
                                    fail(E_DIDX);
                                else
                                    r_d_we <= '1';
                                    advance;
                                end if;

                            when OP_ADD | OP_SUB | OP_AND | OP_OR | OP_XOR | OP_SHL | OP_SHR | OP_CMP =>
                                if alu_res = C_ZERO_32 then
                                    fz <= '1';
                                else
                                    fz <= '0';
                                end if;
                                fn <= alu_res(31);
                                fc <= alu_c;
                                fv <= alu_v;
                                if f_op /= OP_CMP then
                                    setr(f_ra, alu_res);
                                end if;
                                advance;

                            when OP_JMP =>
                                if f_tgt_ok = '0' then
                                    fail(E_PC);
                                else
                                    pc    <= f_tgt;
                                    v_fin := '1';
                                end if;

                            when OP_BR =>
                                if cond_ok = '0' then
                                    fail(E_ILLEGAL);
                                elsif f_tgt_ok = '0' then
                                    fail(E_PC);
                                elsif cond_take = '1' then
                                    pc    <= f_tgt;
                                    v_fin := '1';
                                else
                                    advance;
                                end if;

                            when OP_LOOP =>
                                if f_ra = "0000" then
                                    fail(E_ILLEGAL);
                                elsif f_tgt_ok = '0' then
                                    fail(E_PC);
                                else
                                    R(to_integer(unsigned(f_ra))) <= std_logic_vector(unsigned(f_a) - 1);
                                    if unsigned(f_a) /= 1 then
                                        pc    <= f_tgt;
                                        v_fin := '1';
                                    else
                                        advance;
                                    end if;
                                end if;

                            when OP_CALL =>
                                if sp = 4 then
                                    fail(E_STACK);
                                elsif f_tgt_ok = '0' or pc = PC_LAST then
                                    fail(E_PC);
                                else
                                    sp    <= sp + 1;
                                    pc    <= f_tgt;
                                    v_fin := '1';
                                end if;

                            when OP_RET =>
                                if sp = 0 then
                                    fail(E_STACK);
                                else
                                    pc    <= stk(to_integer(sp(1 downto 0) - 1));
                                    sp    <= sp - 1;
                                    v_fin := '1';
                                end if;

                            when OP_WAIT =>
                                if pc = PC_LAST then
                                    fail(E_PC);
                                else
                                    cnt <= unsigned(f_b);
                                    pc  <= pc + 1;
                                    if f_b = C_ZERO_32 then
                                        v_fin := '1';
                                    else
                                        state <= S_WAIT;
                                    end if;
                                end if;

                            when OP_WAITT =>
                                if pc = PC_LAST then
                                    fail(E_PC);
                                else
                                    cnt   <= unsigned(f_b);
                                    pc    <= pc + 1;
                                    state <= S_WAITT;
                                end if;

                            when OP_WFE =>
                                if unsigned(f_d) > 7 then
                                    fail(E_ILLEGAL);
                                elsif pc = PC_LAST then
                                    fail(E_PC);
                                else
                                    pc    <= pc + 1;
                                    state <= S_WFE;
                                end if;

                            when OP_SEV =>
                                if unsigned(f_d) > 7 then
                                    fail(E_ILLEGAL);
                                else
                                    r_ev_out(to_integer(unsigned(f_d(2 downto 0)))) <= '1';
                                    advance;
                                end if;

                            when OP_SNAP =>
                                r_snap_p <= '1';
                                advance;

                            when OP_IRQ =>
                                r_irq_p <= '1';
                                advance;

                            when others =>
                                fail(E_ILLEGAL);
                        end case;

                    when S_BUS_WR | S_BUS_RD =>
                        if state = S_BUS_WR then
                            v_bus_done := wr_done;
                            v_bus_resp := wr_resp;
                        else
                            v_bus_done := rd_done;
                            v_bus_resp := rd_resp;
                        end if;
                        if v_bus_done = '1' then
                            r_wr_req <= '0';
                            r_rd_req <= '0';
                            if v_bus_resp /= "00" then
                                ferr       <= '1';
                                r_err_addr <= r_bus_addr;
                            end if;
                            if v_bus_resp /= "00" and err_halt = '1' then
                                fail(E_BUS);
                            else
                                if state = S_BUS_RD and x_mod(1) = '1' then
                                    r_d_we <= '1';
                                elsif state = S_BUS_RD then
                                    setr(x_ra, rd_data);
                                end if;
                                advance;
                            end if;
                        elsif BUS_TIMEOUT /= 0 and tmo = C_BUS_TMO_LAST then
                            r_wr_req   <= '0';
                            r_rd_req   <= '0';
                            ferr       <= '1';
                            r_err_addr <= r_bus_addr;
                            if err_halt = '1' then
                                fail(E_TIMEOUT);
                            else
                                advance;
                            end if;
                        else
                            tmo <= tmo + 1;
                        end if;

                    when S_LDD_A =>
                        state <= S_LDD;

                    when S_LDD =>
                        setr(x_ra, d_rdata);
                        advance;

                    when S_WAIT =>
                        if v_stop_now = '1' then
                            stop_pend <= '0';
                            dly       <= (others => '0');
                            state     <= S_PAUSE;
                        elsif cnt <= 1 then
                            v_fin := '1';
                        else
                            cnt <= cnt - 1;
                        end if;

                    when S_WAITT =>
                        if v_stop_now = '1' then
                            stop_pend <= '0';
                            dly       <= (others => '0');
                            state     <= S_PAUSE;
                        elsif timer_minus_cnt(31) = '0' then
                            v_fin := '1';
                        end if;

                    when S_WFE =>
                        if v_stop_now = '1' then
                            stop_pend <= '0';
                            dly       <= (others => '0');
                            state     <= S_PAUSE;
                        elsif ev_in(to_integer(unsigned(x_d(2 downto 0)))) = '1' then
                            v_fin := '1';
                        end if;

                    when S_DLY =>
                        if v_stop_now = '1' then
                            dly       <= (others => '0');
                            stop_pend <= '0';
                            state     <= S_PAUSE;
                        elsif dly <= 1 then
                            dly <= (others => '0');
                            if step_mode = '1' then
                                state <= S_PAUSE;
                            else
                                state <= S_FETCH;
                            end if;
                        else
                            dly <= dly - 1;
                        end if;

                    when others =>
                        state <= S_IDLE;
                end case;

                -- instruction complete: count DLY first
                if v_fin = '1' then
                    if v_dly_v /= 0 then
                        state <= S_DLY;
                    elsif step_mode = '1' then
                        state <= S_PAUSE;
                    else
                        state <= S_FETCH;
                    end if;
                end if;
            end if;
        end if;
    end process seq_proc;

end architecture rtl;
