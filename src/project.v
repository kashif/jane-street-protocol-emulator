/* Copyright (c) 2026 Kashif Rasul — SPDX-License-Identifier: Apache-2.0 */
`default_nettype none

module tt_um_kashif_protocol_emulator (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    localparam [3:0] CMD_PROGRAM = 4'h0;
    localparam [3:0] CMD_START   = 4'h1;
    localparam [3:0] CMD_TX_PUSH = 4'h2;
    localparam [3:0] CMD_SELECT  = 4'h3;
    localparam [3:0] CMD_RX_POP  = 4'h4;

    wire [31:0] frame_data;
    wire frame_valid;
    wire [3:0] command = frame_data[31:28];
    wire prog_we = frame_valid && (command == CMD_PROGRAM);
    wire start = frame_valid && (command == CMD_START);
    wire host_tx_we = frame_valid && (command == CMD_TX_PUSH);
    wire host_rx_pop = frame_valid && (command == CMD_RX_POP);

    host_spi u_host_spi (
        .clk(clk), .rst_n(rst_n),
        .mosi(ui_in[0]), .cs(ui_in[1]), .sclk(ui_in[2]),
        .frame_data(frame_data), .frame_valid(frame_valid)
    );

    wire [7:0] pin_out;
    wire [7:0] pin_oe;
    wire [7:0] sample_data;
    wire [7:0] host_rx_data;
    wire [5:0] pc;
    wire running, halted, wait_timeout;
    wire tx_empty, tx_full, rx_empty, rx_full;

    pio_engine u_engine (
        .clk(clk), .rst_n(rst_n),
        .prog_we(prog_we), .prog_addr(frame_data[27:22]),
        .prog_data(frame_data[21:6]), .start(start),
        .pin_in(uio_in),
        .host_tx_we(host_tx_we), .host_tx_data(frame_data[7:0]),
        .host_rx_pop(host_rx_pop), .host_rx_data(host_rx_data),
        .tx_empty(tx_empty), .tx_full(tx_full),
        .rx_empty(rx_empty), .rx_full(rx_full),
        .pin_out(pin_out), .pin_oe(pin_oe), .sample_data(sample_data),
        .pc(pc), .running(running), .halted(halted),
        .wait_timeout(wait_timeout)
    );

    reg [1:0] response_select;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            response_select <= 0;
        else if (frame_valid && (command == CMD_SELECT))
            response_select <= frame_data[1:0];
    end

    wire [7:0] status = {
        running, halted, wait_timeout, tx_full,
        tx_empty, rx_full, rx_empty, 1'b0
    };
    assign uo_out = (response_select == 2'd0) ? status :
                    (response_select == 2'd1) ? sample_data :
                    (response_select == 2'd2) ? host_rx_data :
                                                {2'b0, pc};
    assign uio_out = pin_out;
    assign uio_oe = pin_oe;

    wire _unused = &{ena, ui_in[7:3], 1'b0};
endmodule
