--------------------------------------------------------------------------------
-- Entity      : tiny_reg (V3 passing gate: async reset, no initial value)
-- Standard    : VHDL-93
-- Purpose     : Minimal V3 passing example for scripts/hdlproof.py tests.
--------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;

entity tiny_reg is
    port (
        clk   : in  std_logic;
        rst_n : in  std_logic;
        en    : in  std_logic;
        d_in  : in  std_logic_vector(3 downto 0);
        q_out : out std_logic_vector(3 downto 0)
    );
end entity tiny_reg;

architecture rtl of tiny_reg is
    signal reg_q : std_logic_vector(3 downto 0);
begin

    async_proc : process (clk, rst_n)
    begin
        if rst_n = '0' then
            reg_q <= "0101";
        elsif rising_edge(clk) then
            if en = '1' then
                reg_q <= d_in;
            end if;
        end if;
    end process async_proc;

    q_out <= reg_q;

end architecture rtl;
