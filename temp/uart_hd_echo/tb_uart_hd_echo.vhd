--------------------------------------------------------------------------------
-- Testbench   : tb_uart_hd_echo
-- Standard    : VHDL-93 (simulation only)
-- Description : Sends two packets to uart_hd_echo_top as a 2-wire RS-485 bus
--               partner and checks that each comes back unchanged, only after
--               the line went idle, with DE high and /RE high while echoing.
--               Ends with "PASS" or an assertion failure.
--------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity tb_uart_hd_echo is
end entity tb_uart_hd_echo;

architecture sim of tb_uart_hd_echo is

    constant CPB    : integer := 16;
    constant TCLK   : time    := 10 ns;               -- 100 MHz
    constant DELAY  : time    := 1 ms;                -- ECHO_DELAY_MS => 1
    constant TBIT   : time    := CPB * TCLK;

    type t_bytes is array (natural range <>) of std_logic_vector(7 downto 0);
    constant PKT1 : t_bytes(0 to 4) := (x"48", x"45", x"4C", x"4C", x"4F");
    constant PKT2 : t_bytes(0 to 7) := (x"00", x"FF", x"A5", x"5A", x"01", x"80", x"7E", x"C3");

    signal clk    : std_logic := '0';
    signal rst_n  : std_logic := '0';
    signal rxd    : std_logic := '1';
    signal txd    : std_logic;
    signal de     : std_logic;
    signal re_n   : std_logic;
    signal done   : boolean := false;

    signal sending : boolean := false;

begin

    clk <= not clk after TCLK / 2 when not done else '0';

    dut : entity work.uart_hd_echo_top
        generic map (CLK_FREQ_HZ => 100000000, BAUD_RATE => 100000000 / CPB, LGFLEN => 4,
                     ECHO_DELAY_MS => 1, DEF_TIMING => x"00200008")
        port map (i_clk => clk, i_rst_n => rst_n, i_rxd => rxd, o_txd => txd,
                  o_de => de, o_re_n => re_n);

    -- the partner never sees DE while it is sending
    bus_check : process (clk)
    begin
        if rising_edge(clk) then
            if sending then
                assert de = '0' and re_n = '0'
                    report "DE / RE_N wrong while the partner sends: de=" & std_logic'image(de) & " re_n=" & std_logic'image(re_n) severity failure;
            end if;
            if de = '1' then
                assert re_n = '1' report "receiver on while driving" severity failure;
            end if;
        end if;
    end process bus_check;

    stim : process
        procedure send_byte(b : std_logic_vector(7 downto 0)) is
        begin
            rxd <= '0';
            wait for TBIT;
            for i in 0 to 7 loop
                rxd <= b(i);
                wait for TBIT;
            end loop;
            rxd <= '1';
            wait for TBIT;
        end procedure;

        procedure recv_byte(b : out std_logic_vector(7 downto 0)) is
        begin
            wait until txd = '0';
            assert de = '1' report "start bit without DE" severity failure;
            wait for TBIT / 2;
            for i in 0 to 7 loop
                wait for TBIT;
                b(i) := txd;
            end loop;
            wait for TBIT;
            assert txd = '1' report "stop bit missing" severity failure;
        end procedure;

        procedure check_packet(p : t_bytes) is
            variable b      : std_logic_vector(7 downto 0);
            variable t_last : time;
        begin
            sending <= true;
            for i in p'range loop
                send_byte(p(i));
            end loop;
            sending <= false;
            t_last  := now;
            -- the echo (DE) starts ECHO_DELAY_MS after the last byte
            wait until de = '1' for 2 * DELAY;
            assert de = '1' report "no echo" severity failure;
            assert now - t_last >= DELAY - 2 * TBIT and now - t_last <= DELAY + 2 us
                report "echo delay wrong: " & time'image(now - t_last) severity failure;
            report "echo delay " & time'image(now - t_last);
            for i in p'range loop
                recv_byte(b);
                assert b = p(i)
                    report "byte " & integer'image(i) & " wrong" severity failure;
            end loop;
            wait until de = '0';
            wait for 5 * TBIT;
        end procedure;
    begin
        wait for 5 * TCLK;
        rst_n <= '1';
        -- the IP holds its transmitter busy for a break time (16 bits) after
        -- reset, so DE is high for that time plus the DE tail: wait it out
        wait for 2 * TCLK;
        if de = '0' then
            wait until de = '1' for 5 * TBIT;
        end if;
        if de = '1' then
            wait until de = '0';
        end if;
        wait for 10 * TBIT;
        check_packet(PKT1);
        check_packet(PKT2);
        -- nothing more is sent
        wait for 2 * DELAY;
        assert de = '0' report "spurious transmission" severity failure;
        report "PASS";
        done <= true;
        wait;
    end process stim;

end architecture sim;
