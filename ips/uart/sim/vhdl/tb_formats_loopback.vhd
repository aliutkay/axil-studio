--------------------------------------------------------------------------------
-- Entity      : tb_formats_loopback
-- Standard    : VHDL-93 (strict --std=93 -Wall, 7-bit ASCII only)
-- Description : Self-checking VHDL-93 testbench for axiluart_phy mirroring
--               ips/uart/tests/tb/tb_formats_loopback.v. Sends gapless 100-byte
--               TX->RX loopback bursts across 5E1, 6O2, 7N1, 8N2, 8E1, 7O1
--               formats with TX_EN gated through PHY_CTRL, then checks every
--               received byte, per-byte error bit, and sticky status bit.
--------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity tb_formats_loopback is
end entity tb_formats_loopback;

architecture sim of tb_formats_loopback is

    constant C_CLK_PERIOD    : time := 10 ns;
    constant C_INITIAL_SETUP : std_logic_vector(30 downto 0) := std_logic_vector(to_unsigned(16, 31));
    constant C_LGFLEN        : positive := 8;
    constant C_DEF_TIMING    : std_logic_vector(31 downto 0) := (others => '0');
    constant C_BURST_LEN     : natural := 100;

    constant C_ADDR_SETUP    : std_logic_vector(4 downto 0) := "00000";
    constant C_ADDR_RXREG    : std_logic_vector(4 downto 0) := "01000";
    constant C_ADDR_TXREG    : std_logic_vector(4 downto 0) := "01100";
    constant C_ADDR_PHY_CTRL : std_logic_vector(4 downto 0) := "10000";

    constant C_CTRL_HOLD     : std_logic_vector(31 downto 0) := x"80000082";
    constant C_CTRL_RUN      : std_logic_vector(31 downto 0) := x"800000C2";

    type t_fmt_rec is record
        setup : std_logic_vector(31 downto 0);
        mask  : std_logic_vector(7 downto 0);
    end record;
    type t_fmt_arr is array (0 to 5) of t_fmt_rec;

    constant C_FORMATS : t_fmt_arr := (
        0 => (setup => x"35000010", mask => x"1F"),  -- 5E1
        1 => (setup => x"2C000010", mask => x"3F"),  -- 6O2
        2 => (setup => x"10000010", mask => x"7F"),  -- 7N1
        3 => (setup => x"08000010", mask => x"FF"),  -- 8N2
        4 => (setup => x"05000010", mask => x"FF"),  -- 8E1
        5 => (setup => x"14000010", mask => x"7F")   -- 7O1
    );

    signal clk      : std_logic;
    signal rstn     : std_logic;
    signal sim_done : boolean;

    signal awvalid  : std_logic;
    signal awready  : std_logic;
    signal awaddr   : std_logic_vector(4 downto 0);
    signal wvalid   : std_logic;
    signal wready   : std_logic;
    signal wdata    : std_logic_vector(31 downto 0);
    signal bvalid   : std_logic;
    signal bready   : std_logic;
    signal bresp    : std_logic_vector(1 downto 0);

    signal arvalid  : std_logic;
    signal arready  : std_logic;
    signal araddr   : std_logic_vector(4 downto 0);
    signal rvalid   : std_logic;
    signal rready   : std_logic;
    signal rdata    : std_logic_vector(31 downto 0);
    signal rresp    : std_logic_vector(1 downto 0);

    signal txd      : std_logic;

begin

    u_dut : entity work.axiluart_phy
        generic map (
            INITIAL_SETUP => C_INITIAL_SETUP,
            LGFLEN        => C_LGFLEN,
            HAS_RE        => false,
            DEF_TIMING    => C_DEF_TIMING
        )
        port map (
            S_AXI_ACLK        => clk,
            S_AXI_ARESETN     => rstn,
            S_AXI_AWVALID     => awvalid,
            S_AXI_AWREADY     => awready,
            S_AXI_AWADDR      => awaddr,
            S_AXI_AWPROT      => "000",
            S_AXI_WVALID      => wvalid,
            S_AXI_WREADY      => wready,
            S_AXI_WDATA       => wdata,
            S_AXI_WSTRB       => "1111",
            S_AXI_BVALID      => bvalid,
            S_AXI_BREADY      => bready,
            S_AXI_BRESP       => bresp,
            S_AXI_ARVALID     => arvalid,
            S_AXI_ARREADY     => arready,
            S_AXI_ARADDR      => araddr,
            S_AXI_ARPROT      => "000",
            S_AXI_RVALID      => rvalid,
            S_AXI_RREADY      => rready,
            S_AXI_RDATA       => rdata,
            S_AXI_RRESP       => rresp,
            o_txd             => txd,
            i_rxd             => txd,
            o_de              => open,
            o_re_n            => open,
            o_rts_n           => open,
            i_cts_n           => '0',
            o_uart_rx_int     => open,
            o_uart_tx_int     => open,
            o_uart_rxfifo_int => open,
            o_uart_txfifo_int => open
        );

    clk_proc : process
    begin
        while not sim_done loop
            clk <= '0';
            wait for C_CLK_PERIOD / 2;
            clk <= '1';
            wait for C_CLK_PERIOD / 2;
        end loop;
        wait;
    end process clk_proc;

    watchdog_proc : process
    begin
        wait on sim_done for 5 ms;
        if not sim_done then
            assert false
                report "tb_formats_loopback: FAILED (timeout)"
                severity failure;
        end if;
        wait;
    end process watchdog_proc;

    stim_proc : process
        type t_byte_arr is array (0 to C_BURST_LEN - 1) of std_logic_vector(7 downto 0);

        procedure wait_clks(n : in natural) is
        begin
            for k in 1 to n loop
                wait until rising_edge(clk);
            end loop;
        end procedure wait_clks;

        procedure axi_write(
            a        : in    std_logic_vector(4 downto 0);
            d        : in    std_logic_vector(31 downto 0);
            err_cnt  : inout natural
        ) is
            variable aw_done : boolean;
            variable w_done  : boolean;
        begin
            wait until rising_edge(clk);
            awaddr  <= a;
            wdata   <= d;
            awvalid <= '1';
            wvalid  <= '1';
            bready  <= '1';
            aw_done := false;
            w_done  := false;
            while not (aw_done and w_done) loop
                wait until rising_edge(clk);
                if (not aw_done) and (awready = '1') then
                    awvalid <= '0';
                    aw_done := true;
                end if;
                if (not w_done) and (wready = '1') then
                    wvalid <= '0';
                    w_done := true;
                end if;
            end loop;
            loop
                wait until rising_edge(clk);
                exit when bvalid = '1';
            end loop;
            if bresp /= "00" then
                err_cnt := err_cnt + 1;
            end if;
            bready <= '0';
            wait until rising_edge(clk);
        end procedure axi_write;

        procedure axi_read(
            a       : in    std_logic_vector(4 downto 0);
            d       : out   std_logic_vector(31 downto 0);
            err_cnt : inout natural
        ) is
        begin
            wait until rising_edge(clk);
            araddr  <= a;
            arvalid <= '1';
            rready  <= '1';
            loop
                wait until rising_edge(clk);
                exit when arready = '1';
            end loop;
            arvalid <= '0';
            loop
                wait until rising_edge(clk);
                exit when rvalid = '1';
            end loop;
            d := rdata;
            if rresp /= "00" then
                err_cnt := err_cnt + 1;
            end if;
            rready <= '0';
            wait until rising_edge(clk);
        end procedure axi_read;

        variable exp_bytes : t_byte_arr;
        variable v         : std_logic_vector(31 downto 0);
        variable tx_word   : std_logic_vector(31 downto 0);
        variable got       : natural;
        variable fmt_errs  : natural;
        variable total_err : natural;
    begin
        sim_done  <= false;
        rstn      <= '0';
        awvalid   <= '0';
        awaddr    <= (others => '0');
        wvalid    <= '0';
        wdata     <= (others => '0');
        bready    <= '0';
        arvalid   <= '0';
        araddr    <= (others => '0');
        rready    <= '0';
        total_err := 0;

        wait_clks(5);
        rstn <= '1';
        wait_clks(50);

        for f in 0 to 5 loop
            fmt_errs := 0;
            axi_write(C_ADDR_SETUP, C_FORMATS(f).setup, fmt_errs);
            wait_clks(400);

            axi_write(C_ADDR_PHY_CTRL, C_CTRL_HOLD, fmt_errs);
            for i in 0 to C_BURST_LEN - 1 loop
                exp_bytes(i) := std_logic_vector(to_unsigned((i * 53 + 7) mod 256, 8))
                                and C_FORMATS(f).mask;
                tx_word := x"000000" & exp_bytes(i);
                axi_write(C_ADDR_TXREG, tx_word, fmt_errs);
            end loop;
            axi_write(C_ADDR_PHY_CTRL, C_CTRL_RUN, fmt_errs);

            wait_clks(C_BURST_LEN * 13 * 16 + 500);

            got := 0;
            for i in 0 to C_BURST_LEN loop
                axi_read(C_ADDR_RXREG, v, fmt_errs);
                if v(8) = '0' then
                    if (got >= C_BURST_LEN) or (v(7 downto 0) /= exp_bytes(got)) or (v(14 downto 13) /= "00") then
                        fmt_errs := fmt_errs + 1;
                    end if;
                    got := got + 1;
                end if;
            end loop;

            if (got /= C_BURST_LEN) or (v(8) /= '1') or (v(12 downto 9) /= "0000") then
                fmt_errs := fmt_errs + 1;
            end if;

            report "format idx " & integer'image(f)
                & ": received " & integer'image(got) & "/" & integer'image(C_BURST_LEN)
                & ", errors " & integer'image(fmt_errs)
                severity note;

            if fmt_errs /= 0 then
                total_err := total_err + 1;
            end if;
        end loop;

        sim_done <= true;
        if total_err = 0 then
            report "tb_formats_loopback: PASSED (6 formats, 600 bytes, 0 errors)"
                severity note;
        else
            assert false
                report "tb_formats_loopback: FAILED (" & integer'image(total_err) & " format(s) with errors)"
                severity failure;
        end if;
        wait;
    end process stim_proc;

end architecture sim;
