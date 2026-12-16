// Instantiation template for mem_win_pk
mem_win_pk u_mem_win_pk (
    .S_AXI_ACLK          (),  // input
    .S_AXI_ARESETN       (),  // input
    .o_ctrl_en           (),  // output
    .o_xr_req            (),  // output
    .o_xr_req_is_wr      (),  // output
    .o_xr_wr_data        (),  // output [31:0]
    .o_xr_wr_biten       (),  // output [31:0]
    .i_xr_rd_ack         (),  // input
    .i_xr_rd_data        (),  // input [31:0]
    .i_xr_wr_ack         (),  // input
    .o_rom_req           (),  // output
    .o_rom_req_is_wr     (),  // output
    .o_rom_addr          (),  // output [2:0]
    .i_rom_rd_ack        (),  // input
    .i_rom_rd_data       (),  // input [31:0]
    .o_ram_req           (),  // output
    .o_ram_req_is_wr     (),  // output
    .o_ram_addr          (),  // output [3:0]
    .o_ram_wr_data       (),  // output [31:0]
    .o_ram_wr_biten      (),  // output [31:0]
    .i_ram_rd_ack        (),  // input
    .i_ram_rd_data       (),  // input [31:0]
    .i_ram_wr_ack        (),  // input
    .i_stat_st           (),  // input [3:0]
    .SLAVE_AXI_REQ       (),  // input [110:0]
    .SLAVE_AXI_RSP       ()   // output [40:0]
);
