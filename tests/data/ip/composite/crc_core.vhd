-- crc_core: CRC over a byte stream (stub for the HDL Designer block diagram test)
-- Entity matches the AXIL Studio prototype; the architecture only drives the outputs.

library ieee;
use ieee.std_logic_1164.all;

entity crc_core is
    port (
        i_clk   : in  std_logic;
        i_rst_n : in  std_logic;
        i_clear : in  std_logic;
        i_poly  : in  std_logic_vector(15 downto 0);
        i_data  : in  std_logic_vector(7 downto 0);
        i_valid : in  std_logic;
        o_crc   : out std_logic_vector(15 downto 0)
    );
end entity crc_core;

architecture stub of crc_core is
begin
    o_crc <= (others => '0');
end architecture stub;
