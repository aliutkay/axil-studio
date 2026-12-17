--------------------------------------------------------------------------------
-- Entity      : axilgpio_core
-- Standard    : VHDL-93
-- Project     : AXIL Studio, roadmap step 3.3b (GPIO pilot of D9 / D13: the bus
--               side of an IP is generated from its register map)
-- Purpose     : The core of the GPIO IP. The registers (LOAD and its SET /
--               CLEAR / TOGGLE aliases, INDATA, CHANGED, MASK, ACTIVE) live in
--               the AXI4-Lite wrapper AXIL Studio generates from the register
--               map template (axilgpio_regs.regspec.json); the core keeps what
--               is not a register:
--               - the two-clock synchronizer of the inputs (i_gpio -> o_pins:
--                 INDATA and the edge input of the CHANGED flags);
--               - ACTIVE = MASK and CHANGED (o_active, read by the wrapper);
--               - the interrupt pin, one clock after the wrapper's o_irq.
--               The outputs come straight from the wrapper's LOAD.GPIO.
--               VHDL version of axilgpio_core.v in the new reset style.
-- Reset       : docs/RESET_STANDARD.md. i_reset_n is the asynchronous
--               active-low reset from a reset bridge (RST-01); the wrapper's
--               S_AXI_ARESETN in the generated IP top.
--                 q_gpio, qq_gpio : 2-FF input synchronizer, async reset to
--                                   '0' (RST-09, RST-24).
--                 r_int           : drives the interrupt pin, async reset to
--                                   '0' (RST-09, RST-19).
--               No := initial values on any signal (RST-07).
--------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;

entity axilgpio_core is
    generic (
        NIN : positive range 1 to 32 := 5      -- input bits (with NIN = 0 there is no core)
    );
    port (
        i_clk     : in  std_logic;
        i_reset_n : in  std_logic;                          -- asynchronous, active low
        i_gpio    : in  std_logic_vector(NIN-1 downto 0);   -- input pins (asynchronous)
        o_pins    : out std_logic_vector(NIN-1 downto 0);   -- synchronized: INDATA.PINS, CHANGED.TGL
        i_changed : in  std_logic_vector(NIN-1 downto 0);   -- CHANGED.TGL flags (wrapper, hw = rw)
        i_mask    : in  std_logic_vector(NIN-1 downto 0);   -- MASK.EN (wrapper)
        o_active  : out std_logic_vector(NIN-1 downto 0);   -- ACTIVE.ACT = MASK and CHANGED
        i_irq     : in  std_logic;                          -- wrapper's o_irq
        o_int     : out std_logic                           -- interrupt pin
    );
end entity axilgpio_core;

architecture rtl of axilgpio_core is

    signal q_gpio  : std_logic_vector(NIN-1 downto 0);
    signal qq_gpio : std_logic_vector(NIN-1 downto 0);
    signal r_int   : std_logic;

    -- keep the synchronizer flops as they are (Quartus / Libero)
    attribute altera_attribute : string;
    attribute syn_preserve     : boolean;
    attribute altera_attribute of q_gpio : signal is "-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; -name SYNCHRONIZER_IDENTIFICATION FORCED; -name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON";
    attribute altera_attribute of qq_gpio : signal is "-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; -name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON";
    attribute syn_preserve of q_gpio  : signal is true;
    attribute syn_preserve of qq_gpio : signal is true;

begin

    -- Two-clock synchronizer of the inputs
    sync_proc : process (i_clk, i_reset_n)
    begin
        if i_reset_n = '0' then
            q_gpio  <= (others => '0');
            qq_gpio <= (others => '0');
        elsif rising_edge(i_clk) then
            q_gpio  <= i_gpio;
            qq_gpio <= q_gpio;
        end if;
    end process sync_proc;

    o_pins <= qq_gpio;

    o_active <= i_mask and i_changed;

    -- Interrupt pin, one clock after the flags
    int_proc : process (i_clk, i_reset_n)
    begin
        if i_reset_n = '0' then
            r_int <= '0';
        elsif rising_edge(i_clk) then
            r_int <= i_irq;
        end if;
    end process int_proc;

    o_int <= r_int;

end architecture rtl;
