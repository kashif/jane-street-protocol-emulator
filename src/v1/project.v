/* Copyright (c) 2026 Kashif Rasul — SPDX-License-Identifier: Apache-2.0 */
`default_nettype none

module tt_um_kashif_protocol_emulator #(
    parameter TIMED_PINS = 1'b1,
    parameter TIMED_PAIR = 1'b1,
    parameter SYMBOL_TX = 1'b1
) (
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
    localparam [3:0] CMD_LOAD_BEGIN  = 4'h5;
    localparam [3:0] CMD_LOAD_COMMIT = 4'h6;
    localparam [3:0] CMD_STOP        = 4'h7;
    localparam [3:0] CMD_FIFO_CLEAR  = 4'h8;
    localparam [3:0] CMD_SYNC_BYPASS = 4'h9;

    wire [31:0] frame_data;
    wire frame_valid;
    wire [3:0] command = frame_data[31:28];
    reg load_active;
    reg program_ready;
    reg load_error;
    reg [6:0] expected_words;
    reg [6:0] words_loaded;

    wire load_length_valid = (frame_data[6:0] >= 1) &&
                             (frame_data[6:0] <= 64);
    wire program_write_valid = load_active && !load_error &&
                               (words_loaded < expected_words) &&
                               (frame_data[27:22] == words_loaded[5:0]);
    wire prog_we = frame_valid && (command == CMD_PROGRAM) &&
                   program_write_valid;
    wire start = frame_valid && (command == CMD_START) &&
                 program_ready && !load_active;
    wire stop_execution = frame_valid && (command == CMD_STOP);
    wire abort_execution = frame_valid &&
                           ((command == CMD_LOAD_BEGIN) || (command == CMD_LOAD_COMMIT));
    wire host_tx_we = frame_valid && (command == CMD_TX_PUSH);
    wire host_rx_pop = frame_valid && (command == CMD_RX_POP);
    wire fifo_clear_cmd = frame_valid && (command == CMD_FIFO_CLEAR);
    wire clear_both_fifos = (frame_data[1:0] == 2'b00);
    wire tx_clear = fifo_clear_cmd && (clear_both_fifos || frame_data[0]);
    wire rx_clear = fifo_clear_cmd && (clear_both_fifos || frame_data[1]);

    // Two-stage synchronizer for external protocol inputs, enabled on all
    // pins after reset and optionally bypassable per pin via CMD_SYNC_BYPASS.
    reg [7:0] uio_in_sync0;
    reg [7:0] uio_in_sync1;
    reg [7:0] pin_sync_bypass;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            uio_in_sync0 <= 8'd0;
            uio_in_sync1 <= 8'd0;
            pin_sync_bypass <= 8'd0;
        end else begin
            uio_in_sync0 <= uio_in;
            uio_in_sync1 <= uio_in_sync0;
            if (frame_valid && (command == CMD_SYNC_BYPASS))
                pin_sync_bypass <= frame_data[7:0];
        end
    end
    wire [7:0] synced_pin_in = (pin_sync_bypass & uio_in) |
                               (~pin_sync_bypass & uio_in_sync1);

    host_spi u_host_spi (
        .clk(clk), .rst_n(rst_n),
        .mosi(ui_in[0]), .cs(ui_in[1]), .sclk(ui_in[2]),
        .frame_data(frame_data), .frame_valid(frame_valid)
    );

    wire [7:0] pin_out;
    wire [7:0] pin_oe;
    wire [7:0] sample_data;
    wire [7:0] host_rx_data;
    wire [6:0] pc;
    wire running, halted, wait_timeout;
    wire tx_empty, tx_full, rx_empty, rx_full;

    pio_engine #(
        .TIMED_PINS(TIMED_PINS), .TIMED_PAIR(TIMED_PAIR), .SYMBOL_TX(SYMBOL_TX)
    ) u_engine (
        .clk(clk), .rst_n(rst_n),
        .prog_we(prog_we), .prog_addr(frame_data[27:22]),
        .prog_data(frame_data[21:6]), .start(start),
        .stop_execution(stop_execution),
        .abort_execution(abort_execution),
        .program_words(expected_words),
        .pin_in(synced_pin_in),
        .host_tx_we(host_tx_we), .host_tx_data(frame_data[7:0]),
        .host_rx_pop(host_rx_pop), .host_rx_data(host_rx_data),
        .tx_clear(tx_clear), .rx_clear(rx_clear),
        .tx_empty(tx_empty), .tx_full(tx_full),
        .rx_empty(rx_empty), .rx_full(rx_full),
        .pin_out(pin_out), .pin_oe(pin_oe), .sample_data(sample_data),
        .pc(pc), .running(running), .halted(halted),
        .wait_timeout(wait_timeout)
    );

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            load_active <= 0;
            program_ready <= 0;
            load_error <= 0;
            expected_words <= 0;
            words_loaded <= 0;
        end else if (frame_valid) begin
            case (command)
                CMD_LOAD_BEGIN: begin
                    load_active <= load_length_valid;
                    program_ready <= 0;
                    load_error <= !load_length_valid;
                    expected_words <= frame_data[6:0];
                    words_loaded <= 0;
                end
                CMD_PROGRAM: begin
                    if (program_write_valid)
                        words_loaded <= words_loaded + 1'b1;
                    else
                        load_error <= 1;
                end
                CMD_LOAD_COMMIT: begin
                    load_active <= 0;
                    if (load_active && !load_error &&
                        (words_loaded == expected_words)) begin
                        program_ready <= 1;
                        load_error <= 0;
                    end else begin
                        program_ready <= 0;
                        load_error <= 1;
                    end
                end
                default: begin
                    load_active <= load_active;
                end
            endcase
        end
    end

    reg [2:0] response_select;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            response_select <= 0;
        else if (frame_valid && (command == CMD_SELECT))
            response_select <= frame_data[2:0];
    end

    wire [7:0] status = {
        running, halted, wait_timeout, tx_full,
        tx_empty, rx_full, rx_empty, 1'b0
    };
    wire [7:0] loader_status = {
        load_error, load_active, program_ready, 5'b0
    };
    assign uo_out = (response_select == 3'd0) ? status :
                    (response_select == 3'd1) ? sample_data :
                    (response_select == 3'd2) ? host_rx_data :
                    (response_select == 3'd3) ? {1'b0, pc} :
                    (response_select == 3'd4) ? loader_status :
                    (response_select == 3'd5) ? pin_sync_bypass :
                                                8'd0;
    assign uio_out = pin_out;
    assign uio_oe = pin_oe;

    wire _unused = &{ena, ui_in[7:3], 1'b0};

`ifdef FORMAL
    always @(*) begin
        // 1. Every protocol pin must be high-Z whenever the engine is not running.
        assert (running || (uio_oe == 8'd0));
        // 2. Every protocol pin must be high-Z whenever halted.
        assert (!halted || (uio_oe == 8'd0));
        // 3. Active program load stops execution, disarms program_ready, and releases pins.
        assert (!load_active || (!running && (uio_oe == 8'd0) && !program_ready));
        // 4. Engine can never run without a committed valid program load.
        assert (program_ready || !running);
        // 5. running and halted are mutually exclusive.
        assert (!(running && halted));
        // 6. Declared length is strictly bounded whenever loading or armed.
        assert (!(load_active || program_ready) ||
                ((expected_words >= 7'd1) && (expected_words <= 7'd64)));
    end
`endif
endmodule
