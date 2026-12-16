// Instantiation template for cnt_fields_pk
cnt_fields_pk u_cnt_fields_pk (
    .S_AXI_ACLK          (),  // input
    .S_AXI_ARESETN       (),  // input
    .o_cnt0_evts         (),  // output [15:0]
    .i_cnt0_evts_incr    (),  // input
    .o_cnt0_evts_incrthreshold(),  // output
    .o_cnt0_evts_overflow(),  // output
    .o_cnt0_evts_swmod   (),  // output
    .o_cnt0_lvl          (),  // output [7:0]
    .i_cnt0_lvl_incr     (),  // input
    .i_cnt0_lvl_decr     (),  // input
    .o_cnt0_lvl_incrthreshold(),  // output
    .o_cnt0_lvl_decrthreshold(),  // output
    .o_cnt1_hits         (),  // output [7:0]
    .i_cnt1_hits_incr    (),  // input
    .o_cnt1_hits_overflow(),  // output
    .o_cnt1_hits_swacc   (),  // output
    .o_cnt1_down         (),  // output [3:0]
    .i_cnt1_down_decr    (),  // input
    .o_cnt1_down_decrthreshold(),  // output
    .o_cnt1_down_underflow(),  // output
    .o_cnt1_down_swmod   (),  // output
    .o_cnt1_wrap         (),  // output [7:0]
    .i_cnt1_wrap_incr    (),  // input
    .i_cnt1_wrap_decr    (),  // input
    .o_cnt1_wrap_overflow(),  // output
    .o_cnt1_wrap_underflow(),  // output
    .o_mix_ctrl          (),  // output [3:0]
    .i_mix_ctrl_hwset    (),  // input
    .o_mix_c             (),  // output [7:0]
    .i_mix_c_incr        (),  // input
    .o_mix_plain         (),  // output [3:0]
    .o_w32               (),  // output [31:0]
    .i_w32_incr          (),  // input
    .i_w32_decr          (),  // input
    .o_w32_overflow      (),  // output
    .SLAVE_AXI_REQ       (),  // input [110:0]
    .SLAVE_AXI_RSP       ()   // output [40:0]
);
