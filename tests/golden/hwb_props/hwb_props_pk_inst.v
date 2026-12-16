// Instantiation template for hwb_props_pk
hwb_props_pk u_hwb_props_pk (
    .S_AXI_ACLK          (),  // input
    .S_AXI_ARESETN       (),  // input
    .o_ctrl_en           (),  // output
    .i_ctrl_en_hwclr     (),  // input
    .o_ctrl_en_swmod     (),  // output
    .o_ctrl_mode         (),  // output [3:0]
    .i_ctrl_mode         (),  // input [3:0]
    .i_ctrl_mode_we      (),  // input
    .i_ctrl_mode_hwset   (),  // input
    .i_ctrl_mode_hwclr   (),  // input
    .o_ctrl_mode_swacc   (),  // output
    .o_ctrl_setb         (),  // output [3:0]
    .i_ctrl_setb_hwset   (),  // input
    .o_ctrl_tog          (),  // output [3:0]
    .i_ctrl_tog_hwclr    (),  // input
    .o_ctrl_tog_swmod    (),  // output
    .o_ctrl_sem          (),  // output
    .i_ctrl_sem          (),  // input
    .i_ctrl_sem_we       (),  // input
    .o_ctrl_sem_swmod    (),  // output
    .o_ctrl_data         (),  // output [7:0]
    .o_ctrl_data_swacc   (),  // output
    .i_evt_a             (),  // input [3:0]
    .o_evt_a             (),  // output [3:0]
    .o_evt_a_swmod       (),  // output
    .i_evt_b             (),  // input
    .i_evt_c             (),  // input [1:0]
    .o_evt_c             (),  // output [1:0]
    .o_evt_c_swmod       (),  // output
    .o_evt_c_swacc       (),  // output
    .i_evt_d             (),  // input
    .o_evt_d_swacc       (),  // output
    .o_ien_a             (),  // output [3:0]
    .o_ien_mb            (),  // output
    .o_ien_d             (),  // output
    .i_stat_lvl          (),  // input [7:0]
    .o_stat_lvl_swacc    (),  // output
    .o_irq               (),  // output
    .SLAVE_AXI_REQ       (),  // input [110:0]
    .SLAVE_AXI_RSP       ()   // output [40:0]
);
