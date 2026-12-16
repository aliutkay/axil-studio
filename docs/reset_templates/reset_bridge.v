// reset_bridge: reset bridge with asynchronous assert and synchronous deassert
// (RST-01, RST-03, RST-24 in docs/RESET_STANDARD.md).
//
// Source: Intel / Altera "eth_f_reset_synchronizer.v" and "eth_f_altera_std_synchronizer_nocut.v"
// (OFS ofs-fim-common, MIT licence; the originals are kept unchanged under vendor/intel/).
// This file is the synthesised part of those two modules, with these changes:
//   - the two modules are merged into one;
//   - input and output are active-low (RST-21); the Intel module takes and gives an active-high aclr;
//   - the simulation-only metastability injection and the rst_value = 1 branch are removed;
//   - the depth parameter is named DEPTH (Intel default 3).
//   - a Synplify Pro syn_preserve comment is added to each register (RST-24, Microchip flow).
// Register names (din_s1, dreg) and Quartus attributes are the same as in the Intel code.
// tests/test_reset_templates.py proves this module equivalent to the Intel module for DEPTH = 3.

module reset_bridge #(
    parameter DEPTH = 3            // chain length, >= 2 (RST-03)
) (
    input  wire clk,               // target clock domain
    input  wire arst_n,            // asynchronous reset in, active-low (combined hard reset, RST-04)
    output wire rst_n              // reset out: asynchronous assert, deassert synchronous to clk
);

    // Quartus: keep the registers, do not merge them, mark the first one as a synchronizer (RST-24).
    // Synplify Pro (Libero): syn_preserve keeps the registers and stops retiming (RST-24).
    // Each tool reads its own attribute; Quartus also accepts syn_preserve as a synonym of preserve.
    (* altera_attribute = {"-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; -name SYNCHRONIZER_IDENTIFICATION FORCED; -name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON  "} *) reg din_s1 /* synthesis syn_preserve = 1 */;

    (* altera_attribute = {"-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; -name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON"} *) reg [DEPTH-2:0] dreg /* synthesis syn_preserve = 1 */;

    // The head of the chain takes a constant 1; reset clears the whole chain asynchronously (RST-03).
    always @(posedge clk or negedge arst_n) begin
        if (arst_n == 0)
            din_s1 <= 1'b0;
        else
            din_s1 <= 1'b1;
    end

    generate if (DEPTH < 3) begin : g_short
        always @(posedge clk or negedge arst_n) begin
            if (arst_n == 0)
                dreg <= {DEPTH-1{1'b0}};
            else
                dreg <= din_s1;
        end
    end else begin : g_long
        always @(posedge clk or negedge arst_n) begin
            if (arst_n == 0)
                dreg <= {DEPTH-1{1'b0}};
            else
                dreg <= {dreg[DEPTH-3:0], din_s1};
        end
    end
    endgenerate

    assign rst_n = dreg[DEPTH-2];

endmodule
