// Instantiation template for rdl_kinds_pk
rdl_kinds_pk u_rdl_kinds_pk (
    .S_AXI_ACLK          (),  // input
    .S_AXI_ARESETN       (),  // input
    .o_ctrl_en           (),  // output
    .o_ctrl_setb         (),  // output [3:0]
    .o_ctrl_tog          (),  // output [3:0]
    .o_ctrl_sem          (),  // output
    .o_ctrl_data         (),  // output [7:0]
    .i_evt_a             (),  // input [3:0]
    .i_evt_b             (),  // input
    .i_evt_c             (),  // input [1:0]
    .i_evt_d             (),  // input
    .i_evt_e             (),  // input [2:0]
    .o_fifo_push         (),  // output [7:0]
    .i_fifo_level        (),  // input [7:0]
    .i_fifo_flags        (),  // input [1:0]
    .o_fifo_clr          (),  // output
    .o_fifo_wr           (),  // output
    .o_fifo_rd           (),  // output
    .o_outp_val          (),  // output [15:0]
    .o_setr_wr           (),  // output
    .o_view_rd           (),  // output
    .o_irq               (),  // output
    .SLAVE_AXI_REQ       (),  // input [110:0]
    .SLAVE_AXI_RSP       ()   // output [40:0]
);
