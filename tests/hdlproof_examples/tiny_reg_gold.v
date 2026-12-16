// Minimal Verilog-2005 gold matching tiny_reg_gold.vhd for V1 unit tests.
module tiny_reg (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       en,
    input  wire [3:0] d_in,
    output wire [3:0] q_out
);
    reg [3:0] reg_q = 4'b0101;

    always @(posedge clk) begin
        if (!rst_n)
            reg_q <= 4'b0101;
        else if (en)
            reg_q <= d_in;
    end

    assign q_out = reg_q;
endmodule
