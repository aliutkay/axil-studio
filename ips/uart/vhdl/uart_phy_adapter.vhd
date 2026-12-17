--------------------------------------------------------------------------------
-- Entity      : uart_phy_adapter
-- Standard    : VHDL-93
-- Translated  : from ips/uart/hdl/uart_phy_adapter.v. The 1:1 translation (proven
--               equal to the Verilog, tests/test_uart_vhdl.py) is
--               ref/uart_phy_adapter.vhd.
-- Reset       : docs/RESET_STANDARD.md (roadmap step 1.2), checked equal to ref/
--               after reset (bounded V3, vhdl/verif/reset_v3.py). rst_n replaces the
--               synchronous i_reset of the original (which axiluart_phy drove
--               from the bus reset): it resets the configuration and the
--               driver-enable sequencer asynchronously to their i_reset values
--               (RST-09, RST-19); the RX input synchronizer, which the original
--               only initialises, resets to "11" (idle line). No initial values
--               (RST-07).
-- Description : Line-interface adapter between a UART core and an external
--               transceiver (TTL, RS-232, RS-422, RS-485 2/4-wire, LIN or
--               tri-state-buffer single-wire). Handles driver/receiver enable,
--               duplex mode, echo suppression, line polarity and TX/RX enables.
--
--               Generics define the hardware that exists on the board;
--               PHY_CTRL / PHY_TIMING select the behaviour at run time.
--               New settings are applied while the transmitter is idle.
--
-- PHY_CTRL    : [1:0]  DE_MODE   0: DE low  1: DE high  2: DE while transmitting
--               [2]    HALF      Half duplex: receiver disabled while driving
--               [3]    ECHO      Keep receiver enabled while driving (HALF only)
--               [4]    TX_INV    Invert TX line
--               [5]    RX_INV    Invert RX line
--               [6]    TX_EN     Transmitter enable
--               [7]    RX_EN     Receiver enable
--               [31]   APPLY_NOW Apply immediately, even if the transmitter is busy
-- PHY_TIMING  : [15:0] LEAD      DE-to-start-bit delay  (clock cycles)
--               [31:16]TAIL      Stop-bit-to-DE-release (clock cycles)
-- PHY_STATUS  : [0] HAS_TX  [1] HAS_RX  [2] HAS_DE  [3] HAS_RE  [4] HAS_FLOW
--               [8] TX_ACTIVE  [9] DE  [10] RE_N  [11] PENDING  [12] CFG_ERR (W1C)
--------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity uart_phy_adapter is
    generic (
        HAS_TX     : boolean := true;
        HAS_RX     : boolean := true;
        HAS_DE     : boolean := true;
        HAS_RE     : boolean := true;
        HAS_FLOW   : boolean := false;
        DEF_CTRL   : std_logic_vector(31 downto 0) := x"000000C2";  -- TX_EN | RX_EN | DE_MODE=2
        DEF_TIMING : std_logic_vector(31 downto 0) := x"00FA0032"   -- TAIL=250, LEAD=50
    );
    port (
        i_clk            : in  std_logic;
        rst_n            : in  std_logic;   -- asynchronous reset, active low

        -- Register interface
        i_ctrl_wr        : in  std_logic;
        i_timing_wr      : in  std_logic;
        i_status_wr      : in  std_logic;
        i_wdata          : in  std_logic_vector(31 downto 0);
        o_ctrl           : out std_logic_vector(31 downto 0);
        o_timing         : out std_logic_vector(31 downto 0);
        o_status         : out std_logic_vector(31 downto 0);

        -- UART core side
        i_uart_txd       : in  std_logic;
        i_uart_tx_active : in  std_logic;
        o_uart_tx_go     : out std_logic;
        o_uart_rxd       : out std_logic;

        -- Transceiver side
        o_txd            : out std_logic;
        i_rxd            : in  std_logic;
        o_de             : out std_logic;
        o_re_n           : out std_logic
    );
end entity uart_phy_adapter;

architecture rtl of uart_phy_adapter is

    constant DE_LOW    : std_logic_vector(1 downto 0) := "00";
    constant DE_HIGH   : std_logic_vector(1 downto 0) := "01";
    constant DE_TX     : std_logic_vector(1 downto 0) := "10";
    constant CTRL_MASK : std_logic_vector(31 downto 0) := x"000000FF";
    -- PHY_CTRL bits that rst_ctrl_of sets again from the hardware (RX_EN, TX_EN, ECHO, DE_MODE).
    -- A typed constant: `not x"..."` has no single type in VHDL-2008, which Libero uses by default.
    constant CTRL_HW   : std_logic_vector(31 downto 0) := x"000000CB";

    type state_t is (S_IDLE, S_LEAD, S_ACTIVE, S_TAIL);

    function to_sl(b : boolean) return std_logic is
    begin
        if b then
            return '1';
        else
            return '0';
        end if;
    end function;

    -- DEF_CTRL limited to what the hardware has, so the value read back after reset is always one
    -- that may be written again (DE_MODE low without HAS_DE, no TX_EN / RX_EN without the
    -- transmitter / receiver, ECHO only with HALF, DE_MODE 3 never)
    function rst_ctrl_of(def : std_logic_vector(31 downto 0)) return std_logic_vector is
        variable v : std_logic_vector(31 downto 0);
    begin
        v := def and CTRL_MASK and not CTRL_HW;
        v(7) := to_sl(HAS_RX) and def(7);
        v(6) := to_sl(HAS_TX) and def(6);
        v(3) := def(3) and def(2);
        if def(1 downto 0) = "11" or not HAS_DE then
            v(1 downto 0) := DE_LOW;
        else
            v(1 downto 0) := def(1 downto 0);
        end if;
        return v;
    end function;

    constant RST_CTRL : std_logic_vector(31 downto 0) := rst_ctrl_of(DEF_CTRL);

    -- Configuration: shadow registers, validation and idle-time application
    signal act_ctrl    : std_logic_vector(31 downto 0);
    signal act_timing  : std_logic_vector(31 downto 0);
    signal pend_ctrl   : std_logic_vector(31 downto 0);
    signal pend_timing : std_logic_vector(31 downto 0);
    signal pending     : std_logic;
    signal cfg_err     : std_logic;
    signal state       : state_t;
    signal cnt         : unsigned(15 downto 0);
    signal rx_sync     : std_logic_vector(1 downto 0);

    signal new_ctrl    : std_logic_vector(31 downto 0);
    signal new_valid   : std_logic;
    signal tx_idle     : std_logic;
    signal apply_now   : std_logic;

    signal de_mode     : std_logic_vector(1 downto 0);
    signal half        : std_logic;
    signal echo        : std_logic;
    signal tx_inv      : std_logic;
    signal rx_inv      : std_logic;
    signal tx_en       : std_logic;
    signal rx_en       : std_logic;
    signal lead        : unsigned(15 downto 0);
    signal tail        : unsigned(15 downto 0);
    signal want_tx     : std_logic;
    signal driving     : std_logic;
    signal de          : std_logic;
    signal rx_blocked  : std_logic;
    signal re_n        : std_logic;

begin

    new_ctrl  <= i_wdata and CTRL_MASK;
    new_valid <= '1' when new_ctrl(1 downto 0) /= "11"
                      and (HAS_DE or new_ctrl(1 downto 0) = DE_LOW)
                      and (HAS_TX or new_ctrl(6) = '0')
                      and (HAS_RX or new_ctrl(7) = '0')
                      and (new_ctrl(3) = '0' or new_ctrl(2) = '1')
                 else '0';

    tx_idle   <= '1' when state = S_IDLE and (i_uart_tx_active = '0' or act_ctrl(6) = '0') else '0';
    apply_now <= i_ctrl_wr and i_wdata(31) and new_valid;

    config : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            act_ctrl    <= RST_CTRL;
            act_timing  <= DEF_TIMING;
            pend_ctrl   <= RST_CTRL;
            pend_timing <= DEF_TIMING;
            pending     <= '0';
            cfg_err     <= '0';
        elsif rising_edge(i_clk) then
            if i_ctrl_wr = '1' then
                if new_valid = '1' then
                    pend_ctrl <= new_ctrl;
                    pending   <= '1';
                else
                    cfg_err   <= '1';
                end if;
            end if;
            if i_timing_wr = '1' then
                pend_timing <= i_wdata;
                pending     <= '1';
            end if;
            if i_status_wr = '1' and i_wdata(12) = '1' then
                cfg_err <= '0';
            end if;

            if apply_now = '1' then
                act_ctrl <= new_ctrl;
                if i_timing_wr = '1' then
                    act_timing <= i_wdata;
                else
                    act_timing <= pend_timing;
                end if;
                pending <= '0';
            elsif pending = '1' and tx_idle = '1' and i_ctrl_wr = '0' and i_timing_wr = '0' then
                act_ctrl   <= pend_ctrl;
                act_timing <= pend_timing;
                pending    <= '0';
            end if;
        end if;
    end process;

    de_mode <= act_ctrl(1 downto 0) when HAS_DE else DE_LOW;
    half    <= act_ctrl(2);
    echo    <= act_ctrl(3);
    tx_inv  <= act_ctrl(4);
    rx_inv  <= act_ctrl(5);
    tx_en   <= to_sl(HAS_TX) and act_ctrl(6);
    rx_en   <= to_sl(HAS_RX) and act_ctrl(7);
    lead    <= unsigned(act_timing(15 downto 0));
    tail    <= unsigned(act_timing(31 downto 16));

    -- Driver enable sequencing: IDLE -> LEAD -> ACTIVE -> TAIL -> IDLE
    want_tx <= tx_en and i_uart_tx_active;

    -- DE drives a pin through de: the sequencer is reset asynchronously, so DE
    -- is at its idle level during reset (RST-19). A disabled transmitter holds
    -- it idle synchronously.
    sequencer : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            state <= S_IDLE;
            cnt   <= (others => '0');
        elsif rising_edge(i_clk) then
            if tx_en = '0' then
                state <= S_IDLE;
                cnt   <= (others => '0');
            else
                case state is
                    when S_IDLE =>
                        if want_tx = '1' then
                            if lead = 0 then
                                state <= S_ACTIVE;
                            else
                                state <= S_LEAD;
                            end if;
                            cnt <= lead;
                        end if;
                    when S_LEAD =>
                        if cnt <= 1 then
                            state <= S_ACTIVE;
                        else
                            cnt <= cnt - 1;
                        end if;
                    when S_ACTIVE =>
                        if i_uart_tx_active = '0' then
                            if tail = 0 then
                                state <= S_IDLE;
                            else
                                state <= S_TAIL;
                            end if;
                            cnt <= tail;
                        end if;
                    when S_TAIL =>
                        if want_tx = '1' then
                            state <= S_ACTIVE;
                        elsif cnt <= 1 then
                            state <= S_IDLE;
                        else
                            cnt <= cnt - 1;
                        end if;
                end case;
            end if;
        end if;
    end process;

    driving <= '0' when state = S_IDLE else '1';

    -- TX path
    o_uart_tx_go <= '1' when tx_en = '1' and state = S_ACTIVE else '0';
    o_txd        <= ((i_uart_txd or not tx_en) xor tx_inv) when HAS_TX else '1';
    de           <= '1' when de_mode = DE_HIGH or (de_mode = DE_TX and driving = '1') else '0';
    o_de         <= de;

    -- RX path: synchronize, then mask while driving in half duplex. The
    -- synchronizer starts from an idle line ("11") after reset.
    rx_sync_ff : process (i_clk, rst_n)
    begin
        if rst_n = '0' then
            rx_sync <= "11";
        elsif rising_edge(i_clk) then
            rx_sync <= rx_sync(0) & (i_rxd xor rx_inv);
        end if;
    end process;

    rx_blocked <= (not rx_en) or (half and not echo and driving);
    re_n       <= rx_blocked when HAS_RE else '0';

    o_uart_rxd <= (rx_blocked or rx_sync(1)) when HAS_RX else '1';
    o_re_n     <= re_n;

    -- Register read-back
    o_ctrl   <= act_ctrl;
    o_timing <= act_timing;
    o_status <= (31 downto 13 => '0') & cfg_err & pending & re_n & de & driving
                & "000" & to_sl(HAS_FLOW) & to_sl(HAS_RE) & to_sl(HAS_DE)
                & to_sl(HAS_RX) & to_sl(HAS_TX);

end architecture rtl;
