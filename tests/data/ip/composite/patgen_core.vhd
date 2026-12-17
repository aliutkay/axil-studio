-- patgen_core: pattern generator core (stub for the HDL Designer block diagram test)
-- Entity matches the AXIL Studio prototype; the architecture only drives the outputs.

library ieee;
use ieee.std_logic_1164.all;

entity patgen_core is
    generic (
        NOUT   : positive range 1 to 32 := 8;
        ADDR_W : positive range 4 to 12 := 8
    );
    port (
        i_clk       : in  std_logic;
        i_rst_n     : in  std_logic;
        i_enable    : in  std_logic;
        i_mode      : in  std_logic_vector(1 downto 0);
        i_div       : in  std_logic_vector(15 downto 0);
        i_trig      : in  std_logic;
        i_mem_req   : in  std_logic;
        i_mem_we    : in  std_logic;
        i_mem_addr  : in  std_logic_vector(ADDR_W - 1 downto 0);
        i_mem_wdata : in  std_logic_vector(31 downto 0);
        o_busy      : out std_logic;
        o_done      : out std_logic;
        o_count     : out std_logic_vector(39 downto 0);
        o_mem_rdata : out std_logic_vector(31 downto 0);
        o_mem_ack   : out std_logic;
        o_pattern   : out std_logic_vector(NOUT - 1 downto 0);
        o_irq       : out std_logic
    );
end entity patgen_core;

architecture stub of patgen_core is
begin
    o_busy      <= '0';
    o_done      <= '0';
    o_count     <= (others => '0');
    o_mem_rdata <= (others => '0');
    o_mem_ack   <= '0';
    o_pattern   <= (others => '0');
    o_irq       <= '0';
end architecture stub;
