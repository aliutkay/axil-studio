--------------------------------------------------------------------------------
-- Entity      : hbauto
-- Standard    : VHDL-93
-- Translated  : from hdl/v2005/hexbus/hbauto.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_hexbus_vhdl.py) is
--               ref/hbauto.vhd.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 3.5), checked equal to
--               ref/ after reset (hdl/vhdl/hexbus/hexbus_reset_v3.py).
--               rst_n comes from the system reset bridge (RST-01, RST-21);
--               i_reset is the synchronous protocol soft reset from hexbus 'T'
--               (RST-14):
--                 cmd_stb_r, last_addr, scan_len, scan_idx, scan_active,
--                 scan_in_sweep, scan_need_rd, scan_addr_loaded, period_cnt,
--                 rd_rem, rd_first, pend_stb : control, counter, pointer, and
--                             architectural address-base registers, async reset
--                             to zero on rst_n = '0' and sync cleared on
--                             i_reset = '1' (RST-09, RST-12, RST-13, RST-14).
--                 cmd_word_r, pend_word, period_val : pure datapath registers
--                             (loaded before or on the exact cycle their valid/
--                             active control bit is set), unreset in a separate
--                             clock-only process (RST-11, RST-12).
--                 scan_mem  : distributed RAM array, never reset in a dedicated
--                             single-write-port clock-only process (RST-10,
--                             RST-12).
--               No := initial values on any signal (RST-07).
--
-- Original    : hbauto.v (AXIL Studio)
-- Purpose     : Autonomous burst-read and periodic multi-address scan engine
--               inserted between hbpack and hbexecaxi.
--------------------------------------------------------------------------------
-- Copyright (C) 2017-2026, AXIL Studio / Gisselquist Technology, LLC
-- Derived from the ZipCPU hexbus debugging interface (LGPL v3).
--------------------------------------------------------------------------------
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
        rst_n       : in  std_logic;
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

    constant CMD_RD      : std_logic_vector(1 downto 0) := "00";
    constant CMD_WR      : std_logic_vector(1 downto 0) := "01";
    constant CMD_ADDR    : std_logic_vector(1 downto 0) := "10";
    constant CMD_SPECIAL : std_logic_vector(1 downto 0) := "11";
    constant RSP_ERR_PFX : std_logic_vector(4 downto 0) := "11001";

    type scan_mem_t is array (0 to MAX_SCAN - 1) of std_logic_vector(29 downto 0);

    signal in_op            : std_logic_vector(1 downto 0);
    signal rsp_err          : std_logic;
    signal cmd_is_s0        : std_logic;
    signal cmd_is_s1        : std_logic;
    signal cmd_is_gt1       : std_logic;
    signal cmd_is_burst_rd  : std_logic;
    signal cmd_stb_r        : std_logic;
    signal cmd_word_r       : std_logic_vector(33 downto 0);
    signal last_addr        : std_logic_vector(29 downto 0);
    signal scan_mem         : scan_mem_t;
    signal scan_len         : unsigned(SCAN_AW downto 0);
    signal scan_idx         : unsigned(SCAN_AW - 1 downto 0);
    signal scan_active      : std_logic;
    signal scan_in_sweep    : std_logic;
    signal scan_need_rd     : std_logic;
    signal scan_addr_loaded : std_logic;
    signal period_val       : unsigned(31 downto 0);
    signal period_cnt       : unsigned(31 downto 0);
    signal period_src       : unsigned(31 downto 0);
    signal period_dec       : unsigned(31 downto 0);
    signal rd_rem           : unsigned(23 downto 0);
    signal rd_first         : std_logic;
    signal pend_stb         : std_logic;
    signal pend_word        : std_logic_vector(33 downto 0);
    signal next_idx         : unsigned(SCAN_AW downto 0);
    signal rd_ready         : std_logic;
    signal ar_ready         : std_logic;
    signal scan_wr_en       : std_logic;
    signal scan_rd_data     : std_logic_vector(29 downto 0);

begin

    in_op           <= i_cmd_word(33 downto 32);
    rsp_err         <= '1' when i_rsp_stb = '1' and i_rsp_word(33 downto 29) = RSP_ERR_PFX else '0';
    cmd_is_s0       <= '1' when unsigned(i_cmd_word(31 downto 0)) = 0 else '0';
    cmd_is_s1       <= '1' when unsigned(i_cmd_word(31 downto 0)) = 1 else '0';
    cmd_is_gt1      <= '1' when unsigned(i_cmd_word(31 downto 0)) > 1 else '0';
    -- One decrementer for the period counter. Its three loads never come together:
    -- a command load needs i_cmd_stb = '1', the reload and the count need i_cmd_stb = '0'
    -- and period_cnt = 0 / /= 0.
    period_src      <= unsigned(i_cmd_word(31 downto 0)) when i_cmd_stb = '1' else
                       period_val when period_cnt = 0 else
                       period_cnt;
    period_dec      <= period_src - 1;
    cmd_is_burst_rd <= '1' when in_op = CMD_RD and unsigned(i_cmd_word(23 downto 0)) > 1 else '0';
    next_idx        <= ('0' & scan_idx) + 1;
    rd_ready        <= (not cmd_stb_r) and (not i_exec_busy) and (not i_rsp_stb) and (not i_int_busy);
    ar_ready        <= rd_ready and (not i_idl_busy);
    scan_wr_en      <= '1' when i_reset = '0' and i_cmd_stb = '1' and in_op = CMD_SPECIAL
                                and ((cmd_is_s1 = '1' and to_integer(scan_len) < MAX_SCAN)
                                     or (cmd_is_gt1 = '1' and scan_len = 0))
                       else '0';
    scan_rd_data    <= scan_mem(to_integer(scan_idx));
    o_cmd_stb       <= cmd_stb_r;
    o_cmd_word      <= cmd_word_r;

    -- Memory array: never reset (RST-10, RST-12)
    scan_mem_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if scan_wr_en = '1' then
                scan_mem(to_integer(scan_len(SCAN_AW - 1 downto 0))) <= last_addr;
            end if;
        end if;
    end process scan_mem_proc;

    -- Control path: async reset on rst_n = '0', sync soft reset on i_reset (RST-01, RST-09, RST-12, RST-13, RST-14)
    ctrl_proc : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            cmd_stb_r        <= '0';
            last_addr        <= (others => '0');
            scan_len         <= (others => '0');
            scan_idx         <= (others => '0');
            scan_active      <= '0';
            scan_in_sweep    <= '0';
            scan_need_rd     <= '0';
            scan_addr_loaded <= '0';
            period_cnt       <= (others => '0');
            rd_rem           <= (others => '0');
            rd_first         <= '0';
            pend_stb         <= '0';
        elsif rising_edge(i_clk) then
            if i_reset = '1' then
                cmd_stb_r        <= '0';
                last_addr        <= (others => '0');
                scan_len         <= (others => '0');
                scan_idx         <= (others => '0');
                scan_active      <= '0';
                scan_in_sweep    <= '0';
                scan_need_rd     <= '0';
                scan_addr_loaded <= '0';
                period_cnt       <= (others => '0');
                rd_rem           <= (others => '0');
                rd_first         <= '0';
                pend_stb         <= '0';
            else
                cmd_stb_r <= '0';

                if rsp_err = '1' then
                    rd_rem           <= (others => '0');
                    rd_first         <= '0';
                    scan_active      <= '0';
                    scan_in_sweep    <= '0';
                    scan_need_rd     <= '0';
                    scan_addr_loaded <= '0';
                end if;

                if scan_active = '1' and i_cmd_stb = '0' and rsp_err = '0' then
                    if period_cnt /= 0 then
                        period_cnt <= period_dec;
                    elsif scan_in_sweep = '0' then
                        period_cnt    <= period_dec;
                        scan_in_sweep <= '1';
                        scan_idx      <= (others => '0');
                        scan_need_rd  <= '0';
                    end if;
                end if;

                if i_cmd_stb = '1' then
                    rd_rem           <= (others => '0');
                    rd_first         <= '0';
                    scan_active      <= '0';
                    scan_in_sweep    <= '0';
                    scan_need_rd     <= '0';
                    scan_addr_loaded <= '0';

                    if in_op = CMD_SPECIAL then
                        if cmd_is_s0 = '1' then
                            scan_len <= (others => '0');
                        elsif cmd_is_s1 = '1' then
                            if to_integer(scan_len) < MAX_SCAN then
                                scan_len <= scan_len + 1;
                            end if;
                        else
                            if scan_len = 0 then
                                scan_len <= to_unsigned(1, SCAN_AW + 1);
                            end if;
                            period_cnt    <= period_dec;
                            scan_active   <= '1';
                            scan_in_sweep <= '1';
                            scan_idx      <= (others => '0');
                        end if;
                    elsif cmd_is_burst_rd = '1' then
                        rd_rem   <= unsigned(i_cmd_word(23 downto 0));
                        rd_first <= '1';
                    else
                        if in_op = CMD_ADDR then
                            if i_cmd_word(1) = '0' then
                                last_addr <= i_cmd_word(31 downto 2);
                            else
                                last_addr <= std_logic_vector(
                                    unsigned(last_addr) + unsigned(i_cmd_word(31 downto 2))
                                );
                            end if;
                        end if;

                        if cmd_stb_r = '0' and i_exec_busy = '0' and pend_stb = '0' then
                            cmd_stb_r <= '1';
                        else
                            pend_stb <= '1';
                        end if;
                    end if;
                elsif pend_stb = '1' then
                    if cmd_stb_r = '0' and i_exec_busy = '0' then
                        cmd_stb_r <= '1';
                        pend_stb  <= '0';
                    end if;
                elsif rd_rem /= 0 and rsp_err = '0' then
                    if (rd_first = '1' and ar_ready = '1') or (rd_first = '0' and rd_ready = '1') then
                        cmd_stb_r <= '1';
                        rd_rem    <= rd_rem - 1;
                        rd_first  <= '0';
                    end if;
                elsif scan_active = '1' and scan_in_sweep = '1' and rsp_err = '0' then
                    if scan_need_rd = '0' then
                        if scan_len = 1 and scan_addr_loaded = '1' then
                            if rd_ready = '1' then
                                cmd_stb_r     <= '1';
                                scan_in_sweep <= '0';
                            end if;
                        elsif cmd_stb_r = '0' and i_exec_busy = '0' then
                            cmd_stb_r        <= '1';
                            scan_need_rd     <= '1';
                            scan_addr_loaded <= '1';
                        end if;
                    elsif ar_ready = '1' then
                        cmd_stb_r    <= '1';
                        scan_need_rd <= '0';
                        if next_idx >= scan_len then
                            scan_idx      <= (others => '0');
                            scan_in_sweep <= '0';
                        else
                            scan_idx <= scan_idx + 1;
                        end if;
                    end if;
                end if;
            end if;
        end if;
    end process ctrl_proc;

    -- Pure datapath: unreset clock-only process (RST-11, RST-12)
    data_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '0' then
                if i_cmd_stb = '1' then
                    if in_op = CMD_SPECIAL and cmd_is_gt1 = '1' then
                        period_val <= unsigned(i_cmd_word(31 downto 0));
                    elsif in_op /= CMD_SPECIAL and cmd_is_burst_rd = '0' then
                        if cmd_stb_r = '0' and i_exec_busy = '0' and pend_stb = '0' then
                            if in_op = CMD_RD then
                                cmd_word_r <= CMD_RD & x"00000000";
                            else
                                cmd_word_r <= i_cmd_word;
                            end if;
                        else
                            if in_op = CMD_RD then
                                pend_word <= CMD_RD & x"00000000";
                            else
                                pend_word <= i_cmd_word;
                            end if;
                        end if;
                    end if;
                elsif pend_stb = '1' then
                    if cmd_stb_r = '0' and i_exec_busy = '0' then
                        cmd_word_r <= pend_word;
                    end if;
                elsif rd_rem /= 0 and rsp_err = '0' then
                    if (rd_first = '1' and ar_ready = '1') or (rd_first = '0' and rd_ready = '1') then
                        cmd_word_r <= CMD_RD & x"00000000";
                    end if;
                elsif scan_active = '1' and scan_in_sweep = '1' and rsp_err = '0' then
                    if scan_need_rd = '0' then
                        if scan_len = 1 and scan_addr_loaded = '1' then
                            if rd_ready = '1' then
                                cmd_word_r <= CMD_RD & x"00000000";
                            end if;
                        elsif cmd_stb_r = '0' and i_exec_busy = '0' then
                            cmd_word_r <= CMD_ADDR & scan_rd_data & "01";
                        end if;
                    elsif ar_ready = '1' then
                        cmd_word_r <= CMD_RD & x"00000000";
                    end if;
                end if;
            end if;
        end if;
    end process data_proc;

end architecture rtl;
