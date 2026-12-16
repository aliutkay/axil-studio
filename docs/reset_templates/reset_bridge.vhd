--------------------------------------------------------------------------------
-- Entity      : reset_bridge
-- Standard    : VHDL-93
-- Purpose     : reset bridge, asynchronous assert and synchronous deassert
--               (RST-01, RST-03, RST-24 in docs/RESET_STANDARD.md).
-- Translated  : from reset_bridge.v; the Intel / Altera source and the changes made
--               to it are listed in that file's header. The altera_attribute syntax is
--               from the Quartus help page "altera_attribute VHDL Synthesis Attribute";
--               the syn_preserve syntax is from the Synplify Pro for Microchip User Guide.
--               tests/test_reset_templates.py proves it equivalent to reset_bridge.v.
--------------------------------------------------------------------------------

library ieee;
use ieee.std_logic_1164.all;

entity reset_bridge is
    generic (
        DEPTH : integer range 2 to integer'high := 3   -- chain length, >= 2 (RST-03)
    );
    port (
        clk    : in  std_logic;               -- target clock domain
        arst_n : in  std_logic;               -- asynchronous reset in, active-low (RST-04)
        rst_n  : out std_logic                -- asynchronous assert, deassert synchronous to clk
    );
end entity reset_bridge;

architecture rtl of reset_bridge is

    signal din_s1 : std_logic;
    signal dreg   : std_logic_vector(DEPTH-2 downto 0);

    -- Quartus: keep the registers, do not merge them, mark the first one as a synchronizer (RST-24).
    attribute altera_attribute : string;
    attribute altera_attribute of din_s1 : signal is
        "-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; -name SYNCHRONIZER_IDENTIFICATION FORCED; -name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON";
    attribute altera_attribute of dreg : signal is
        "-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; -name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON";

    -- Synplify Pro (Libero): keep the registers and do not retime them (RST-24).
    -- Each tool reads its own attribute; Quartus also accepts syn_preserve as a synonym of preserve.
    attribute syn_preserve : boolean;
    attribute syn_preserve of din_s1 : signal is true;
    attribute syn_preserve of dreg   : signal is true;

begin

    -- The head of the chain takes a constant '1'; reset clears the whole chain asynchronously (RST-03).
    chain : process (clk, arst_n)
    begin
        if arst_n = '0' then
            din_s1 <= '0';
            dreg   <= (others => '0');
        elsif rising_edge(clk) then
            din_s1  <= '1';
            dreg(0) <= din_s1;
            for i in 1 to DEPTH-2 loop
                dreg(i) <= dreg(i-1);
            end loop;
        end if;
    end process chain;

    rst_n <= dreg(DEPTH-2);

end architecture rtl;
