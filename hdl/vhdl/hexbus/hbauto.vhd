--------------------------------------------------------------------------------
-- Entity      : hbauto
-- Standard    : VHDL-93
-- Translated  : 1:1 from hdl/v2005/hexbus/hbauto.v (synchronous reset and
--               initial values kept for later V3 reset-refactor reference).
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
    signal cmd_stb_r        : std_logic := '0';
    signal cmd_word_r       : std_logic_vector(33 downto 0) := (others => '0');
    signal last_addr        : std_logic_vector(29 downto 0) := (others => '0');
    signal scan_mem         : scan_mem_t;
    signal scan_len         : unsigned(SCAN_AW downto 0) := (others => '0');
    signal scan_idx         : unsigned(SCAN_AW - 1 downto 0) := (others => '0');
    signal scan_active      : std_logic := '0';
    signal scan_in_sweep    : std_logic := '0';
    signal scan_need_rd     : std_logic := '0';
    signal scan_addr_loaded : std_logic := '0';
    signal period_val       : unsigned(31 downto 0) := (others => '0');
    signal period_cnt       : unsigned(31 downto 0) := (others => '0');
    signal rd_rem           : unsigned(23 downto 0) := (others => '0');
    signal rd_first         : std_logic := '0';
    signal pend_stb         : std_logic := '0';
    signal pend_word        : std_logic_vector(33 downto 0) := (others => '0');
    signal next_idx         : unsigned(SCAN_AW downto 0);
    signal rd_ready         : std_logic;
    signal ar_ready         : std_logic;
    signal scan_wr_en       : std_logic;
    signal scan_rd_data     : std_logic_vector(29 downto 0);

begin

    in_op      <= i_cmd_word(33 downto 32);
    rsp_err    <= '1' when i_rsp_stb = '1' and i_rsp_word(33 downto 29) = RSP_ERR_PFX else '0';
    next_idx   <= ('0' & scan_idx) + 1;
    rd_ready   <= (not cmd_stb_r) and (not i_exec_busy) and (not i_rsp_stb) and (not i_int_busy);
    ar_ready   <= rd_ready and (not i_idl_busy);
    scan_wr_en <= '1' when i_reset = '0' and i_cmd_stb = '1' and in_op = CMD_SPECIAL
                           and ((unsigned(i_cmd_word(31 downto 0)) = 1 and to_integer(scan_len) < MAX_SCAN)
                                or (unsigned(i_cmd_word(31 downto 0)) > 1 and scan_len = 0))
                  else '0';
    scan_rd_data <= scan_mem(to_integer(scan_idx));
    o_cmd_stb  <= cmd_stb_r;
    o_cmd_word <= cmd_word_r;

    scan_mem_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if scan_wr_en = '1' then
                scan_mem(to_integer(scan_len(SCAN_AW - 1 downto 0))) <= last_addr;
            end if;
        end if;
    end process scan_mem_proc;

    main_proc : process (i_clk)
    begin
        if rising_edge(i_clk) then
            if i_reset = '1' then
                cmd_stb_r        <= '0';
                cmd_word_r       <= (others => '0');
                last_addr        <= (others => '0');
                scan_len         <= (others => '0');
                scan_idx         <= (others => '0');
                scan_active      <= '0';
                scan_in_sweep    <= '0';
                scan_need_rd     <= '0';
                scan_addr_loaded <= '0';
                period_val       <= (others => '0');
                period_cnt       <= (others => '0');
                rd_rem           <= (others => '0');
                rd_first         <= '0';
                pend_stb         <= '0';
                pend_word        <= (others => '0');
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
                        period_cnt <= period_cnt - 1;
                    elsif scan_in_sweep = '0' then
                        period_cnt    <= period_val - 1;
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
                        if unsigned(i_cmd_word(31 downto 0)) = 0 then
                            scan_len <= (others => '0');
                        elsif unsigned(i_cmd_word(31 downto 0)) = 1 then
                            if to_integer(scan_len) < MAX_SCAN then
                                scan_len <= scan_len + 1;
                            end if;
                        else
                            if scan_len = 0 then
                                scan_len <= to_unsigned(1, SCAN_AW + 1);
                            end if;
                            period_val    <= unsigned(i_cmd_word(31 downto 0));
                            period_cnt    <= unsigned(i_cmd_word(31 downto 0)) - 1;
                            scan_active   <= '1';
                            scan_in_sweep <= '1';
                            scan_idx      <= (others => '0');
                        end if;
                    elsif in_op = CMD_RD and unsigned(i_cmd_word(23 downto 0)) > 1 then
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
                            if in_op = CMD_RD then
                                cmd_word_r <= CMD_RD & x"00000000";
                            else
                                cmd_word_r <= i_cmd_word;
                            end if;
                        else
                            pend_stb <= '1';
                            if in_op = CMD_RD then
                                pend_word <= CMD_RD & x"00000000";
                            else
                                pend_word <= i_cmd_word;
                            end if;
                        end if;
                    end if;
                elsif pend_stb = '1' then
                    if cmd_stb_r = '0' and i_exec_busy = '0' then
                        cmd_stb_r  <= '1';
                        cmd_word_r <= pend_word;
                        pend_stb   <= '0';
                    end if;
                elsif rd_rem /= 0 and rsp_err = '0' then
                    if (rd_first = '1' and ar_ready = '1') or (rd_first = '0' and rd_ready = '1') then
                        cmd_stb_r  <= '1';
                        cmd_word_r <= CMD_RD & x"00000000";
                        rd_rem     <= rd_rem - 1;
                        rd_first   <= '0';
                    end if;
                elsif scan_active = '1' and scan_in_sweep = '1' and rsp_err = '0' then
                    if scan_need_rd = '0' then
                        if scan_len = 1 and scan_addr_loaded = '1' then
                            if rd_ready = '1' then
                                cmd_stb_r     <= '1';
                                cmd_word_r    <= CMD_RD & x"00000000";
                                scan_in_sweep <= '0';
                            end if;
                        elsif cmd_stb_r = '0' and i_exec_busy = '0' then
                            cmd_stb_r        <= '1';
                            cmd_word_r       <= CMD_ADDR & scan_rd_data & "01";
                            scan_need_rd     <= '1';
                            scan_addr_loaded <= '1';
                        end if;
                    elsif ar_ready = '1' then
                        cmd_stb_r    <= '1';
                        cmd_word_r   <= CMD_RD & x"00000000";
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
    end process main_proc;

end architecture rtl;
