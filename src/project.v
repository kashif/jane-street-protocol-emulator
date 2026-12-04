/* Copyright (c) 2026 Kashif Rasul — SPDX-License-Identifier: Apache-2.0 */
`default_nettype none

// Frostbite-inspired 4-tile pin-owned protocol emulator cluster.
// Four independent tiles share an elastic 192-word (64 + 32 + 64 + 32) bank pool,
// 64 B of local TX/RX FIFOs, a 16-bit cycle counter for 1-clock edge timestamping,
// and a 4-bit inter-tile event/trigger bus, configured over MSB-first Mode-0 SPI.
module tt_um_kashif_protocol_emulator #(
    parameter FIFO_BITS = 3  // 8-byte TX/RX FIFOs per tile (64 B total)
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
    localparam [3:0] CMD_PROGRAM     = 4'h0;
    localparam [3:0] CMD_START       = 4'h1;
    localparam [3:0] CMD_TX_PUSH     = 4'h2;
    localparam [3:0] CMD_SELECT      = 4'h3;
    localparam [3:0] CMD_RX_POP      = 4'h4;
    localparam [3:0] CMD_LOAD_BEGIN  = 4'h5;
    localparam [3:0] CMD_LOAD_COMMIT = 4'h6;
    localparam [3:0] CMD_STOP        = 4'h7;
    localparam [3:0] CMD_FIFO_CLEAR  = 4'h8;
    localparam [3:0] CMD_SET_OWNER   = 4'h9;
    localparam [3:0] CMD_SYNC_BYPASS = 4'hA;

    wire [31:0] frame_data;
    wire        frame_valid;
    wire [3:0]  command  = frame_data[31:28];
    wire [1:0]  tile_sel = frame_data[27:26];

    host_spi_msb u_host_spi (
        .clk(clk), .rst_n(rst_n),
        .mosi(ui_in[0]), .cs(ui_in[1]), .sclk(ui_in[2]),
        .frame_data(frame_data), .frame_valid(frame_valid)
    );

    // 2-FF input synchronizer on uio_in (default active) + shared 16-bit cycle timer.
    reg [7:0]  uio_in_sync0, uio_in_sync1, pin_sync_bypass;
    reg [15:0] cycle_cnt;
    reg [3:0]  evt_flags;

    wire [3:0] evt_set_0, evt_set_1, evt_set_2, evt_set_3;
    wire [3:0] evt_clr_0, evt_clr_1, evt_clr_2, evt_clr_3;
    wire [3:0] all_evt_set = evt_set_0 | evt_set_1 | evt_set_2 | evt_set_3;
    wire [3:0] all_evt_clr = evt_clr_0 | evt_clr_1 | evt_clr_2 | evt_clr_3;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            uio_in_sync0    <= 8'd0;
            uio_in_sync1    <= 8'd0;
            pin_sync_bypass <= 8'd0;
            cycle_cnt       <= 16'd0;
            evt_flags       <= 4'd0;
        end else begin
            uio_in_sync0 <= uio_in;
            uio_in_sync1 <= uio_in_sync0;
            cycle_cnt    <= cycle_cnt + 16'd1;
            evt_flags    <= (evt_flags | all_evt_set) & ~all_evt_clr;
            if (frame_valid && (command == CMD_SYNC_BYPASS))
                pin_sync_bypass <= frame_data[7:0];
        end
    end
    wire [7:0] synced_pin_in = (pin_sync_bypass & uio_in) |
                               (~pin_sync_bypass & uio_in_sync1);

    // Per-tile loader state and disjoint pin ownership masks.
    reg       load_active_0, program_ready_0, load_error_0;
    reg       load_active_1, program_ready_1, load_error_1;
    reg       load_active_2, program_ready_2, load_error_2;
    reg       load_active_3, program_ready_3, load_error_3;
    reg [8:0] expected_words_0, words_loaded_0;
    reg [8:0] expected_words_1, words_loaded_1;
    reg [8:0] expected_words_2, words_loaded_2;
    reg [8:0] expected_words_3, words_loaded_3;
    reg [7:0] owner_mask_0, owner_mask_1, owner_mask_2, owner_mask_3;

    wire [7:0] t0_out, t0_oe, t0_sample, t0_rx_data;
    wire [7:0] t1_out, t1_oe, t1_sample, t1_rx_data;
    wire [7:0] t2_out, t2_oe, t2_sample, t2_rx_data;
    wire [7:0] t3_out, t3_oe, t3_sample, t3_rx_data;
    wire [8:0] t0_pc, t1_pc, t2_pc, t3_pc;
    wire t0_running, t0_halted, t0_timeout, t0_tx_empty, t0_tx_full, t0_rx_empty, t0_rx_full;
    wire t1_running, t1_halted, t1_timeout, t1_tx_empty, t1_tx_full, t1_rx_empty, t1_rx_full;
    wire t2_running, t2_halted, t2_timeout, t2_tx_empty, t2_tx_full, t2_rx_empty, t2_rx_full;
    wire t3_running, t3_halted, t3_timeout, t3_tx_empty, t3_tx_full, t3_rx_empty, t3_rx_full;

    // Elastic bank-borrowing ownership flags (B0=64, B1=32, B2=64, B3=32 -> 192w pool).
    wire t0_uses_b1 = (load_active_0 || program_ready_0) && (expected_words_0 > 9'd64);
    wire t0_uses_b2 = (load_active_0 || program_ready_0) && (expected_words_0 > 9'd96);
    wire t0_uses_b3 = (load_active_0 || program_ready_0) && (expected_words_0 > 9'd160);
    wire t2_uses_b3 = (load_active_2 || program_ready_2) && (expected_words_2 > 9'd64);

    // Load-begin length & elastic bank availability checks.
    wire [8:0] req_len = frame_data[8:0];
    wire t0_len_ok = (req_len >= 9'd1) && (req_len <= 9'd192) &&
                     !((req_len > 9'd64)  && (t1_running || load_active_1)) &&
                     !((req_len > 9'd96)  && (t2_running || load_active_2)) &&
                     !((req_len > 9'd160) && (t3_running || load_active_3));
    wire t1_len_ok = (req_len >= 9'd1) && (req_len <= 9'd32) && !t0_uses_b1;
    wire t2_len_ok = (req_len >= 9'd1) && (req_len <= 9'd96) && !t0_uses_b2 &&
                     !((req_len > 9'd64) && (t0_uses_b3 || t3_running || load_active_3));
    wire t3_len_ok = (req_len >= 9'd1) && (req_len <= 9'd32) && !t0_uses_b3 && !t2_uses_b3;

    wire [7:0]  prog_addr_in = frame_data[25:18];
    wire [15:0] prog_word_in = frame_data[17:2];

    wire prog_valid_0 = load_active_0 && !load_error_0 &&
                        (words_loaded_0 < expected_words_0) && (prog_addr_in == words_loaded_0[7:0]);
    wire prog_valid_1 = load_active_1 && !load_error_1 &&
                        (words_loaded_1 < expected_words_1) && (prog_addr_in == words_loaded_1[7:0]);
    wire prog_valid_2 = load_active_2 && !load_error_2 &&
                        (words_loaded_2 < expected_words_2) && (prog_addr_in == words_loaded_2[7:0]);
    wire prog_valid_3 = load_active_3 && !load_error_3 &&
                        (words_loaded_3 < expected_words_3) && (prog_addr_in == words_loaded_3[7:0]);

    wire t0_prog_we = frame_valid && (tile_sel == 2'd0) && (command == CMD_PROGRAM) && prog_valid_0;
    wire t1_prog_we = frame_valid && (tile_sel == 2'd1) && (command == CMD_PROGRAM) && prog_valid_1;
    wire t2_prog_we = frame_valid && (tile_sel == 2'd2) && (command == CMD_PROGRAM) && prog_valid_2;
    wire t3_prog_we = frame_valid && (tile_sel == 2'd3) && (command == CMD_PROGRAM) && prog_valid_3;

    // Map tile-relative program address into the 192-word (64/32/64/32) elastic pool.
    wire [7:0] t0_wr_off_b2 = prog_addr_in - 8'd96;
    wire [7:0] t0_wr_off_b3 = prog_addr_in - 8'd160;
    wire       pool_wr_en = t0_prog_we || t1_prog_we || t2_prog_we || t3_prog_we;
    wire [1:0] pool_wr_bank = (tile_sel == 2'd0) ? (
                                  (prog_addr_in < 8'd64)  ? 2'd0 :
                                  (prog_addr_in < 8'd96)  ? 2'd1 :
                                  (prog_addr_in < 8'd160) ? 2'd2 : 2'd3
                              ) :
                              (tile_sel == 2'd1) ? 2'd1 :
                              (tile_sel == 2'd2) ? (prog_addr_in[6] ? 2'd3 : 2'd2) :
                                                   2'd3;
    wire [5:0] pool_wr_addr = (tile_sel == 2'd0) ? (
                                  (prog_addr_in < 8'd64)  ? prog_addr_in[5:0] :
                                  (prog_addr_in < 8'd96)  ? {1'b0, prog_addr_in[4:0]} :
                                  (prog_addr_in < 8'd160) ? t0_wr_off_b2[5:0] :
                                                            {1'b0, t0_wr_off_b3[4:0]}
                              ) : prog_addr_in[5:0];

    wire [7:0]  t0_faddr, t1_faddr, t2_faddr, t3_faddr;
    wire [15:0] t0_finsn, t1_finsn, t2_finsn, t3_finsn;

    bank_pool u_bank_pool (
        .clk(clk),
        .wr_en(pool_wr_en), .wr_bank(pool_wr_bank), .wr_addr(pool_wr_addr), .wr_data(prog_word_in),
        .t0_uses_b1(t0_uses_b1), .t0_uses_b2(t0_uses_b2), .t0_uses_b3(t0_uses_b3), .t2_uses_b3(t2_uses_b3),
        .t0_addr(t0_faddr), .t1_addr(t1_faddr[4:0]), .t2_addr(t2_faddr[6:0]), .t3_addr(t3_faddr[4:0]),
        .t0_insn(t0_finsn), .t1_insn(t1_finsn), .t2_insn(t2_finsn), .t3_insn(t3_finsn)
    );

    // Tile control strobes.
    wire t0_start = frame_valid && (command == CMD_START) && frame_data[0] && program_ready_0 && !load_active_0;
    wire t1_start = frame_valid && (command == CMD_START) && frame_data[1] && program_ready_1 && !load_active_1;
    wire t2_start = frame_valid && (command == CMD_START) && frame_data[2] && program_ready_2 && !load_active_2;
    wire t3_start = frame_valid && (command == CMD_START) && frame_data[3] && program_ready_3 && !load_active_3;

    wire stop_all = (frame_data[3:0] == 4'd0);
    wire t0_stop = frame_valid && (command == CMD_STOP) && (stop_all || frame_data[0]);
    wire t1_stop = frame_valid && (command == CMD_STOP) && (stop_all || frame_data[1]);
    wire t2_stop = frame_valid && (command == CMD_STOP) && (stop_all || frame_data[2]);
    wire t3_stop = frame_valid && (command == CMD_STOP) && (stop_all || frame_data[3]);

    wire is_load_cmd = (command == CMD_LOAD_BEGIN) || (command == CMD_LOAD_COMMIT);
    wire t0_abort = frame_valid && (tile_sel == 2'd0) && is_load_cmd;
    wire t1_abort = frame_valid && (tile_sel == 2'd1) && is_load_cmd;
    wire t2_abort = frame_valid && (tile_sel == 2'd2) && is_load_cmd;
    wire t3_abort = frame_valid && (tile_sel == 2'd3) && is_load_cmd;

    wire clear_both = (frame_data[1:0] == 2'b00);
    wire t0_tx_we  = frame_valid && (tile_sel == 2'd0) && (command == CMD_TX_PUSH);
    wire t1_tx_we  = frame_valid && (tile_sel == 2'd1) && (command == CMD_TX_PUSH);
    wire t2_tx_we  = frame_valid && (tile_sel == 2'd2) && (command == CMD_TX_PUSH);
    wire t3_tx_we  = frame_valid && (tile_sel == 2'd3) && (command == CMD_TX_PUSH);
    wire t0_rx_pop = frame_valid && (tile_sel == 2'd0) && (command == CMD_RX_POP);
    wire t1_rx_pop = frame_valid && (tile_sel == 2'd1) && (command == CMD_RX_POP);
    wire t2_rx_pop = frame_valid && (tile_sel == 2'd2) && (command == CMD_RX_POP);
    wire t3_rx_pop = frame_valid && (tile_sel == 2'd3) && (command == CMD_RX_POP);

    wire t0_tx_clr = frame_valid && (tile_sel == 2'd0) && (command == CMD_FIFO_CLEAR) && (clear_both || frame_data[0]);
    wire t0_rx_clr = frame_valid && (tile_sel == 2'd0) && (command == CMD_FIFO_CLEAR) && (clear_both || frame_data[1]);
    wire t1_tx_clr = frame_valid && (tile_sel == 2'd1) && (command == CMD_FIFO_CLEAR) && (clear_both || frame_data[0]);
    wire t1_rx_clr = frame_valid && (tile_sel == 2'd1) && (command == CMD_FIFO_CLEAR) && (clear_both || frame_data[1]);
    wire t2_tx_clr = frame_valid && (tile_sel == 2'd2) && (command == CMD_FIFO_CLEAR) && (clear_both || frame_data[0]);
    wire t2_rx_clr = frame_valid && (tile_sel == 2'd2) && (command == CMD_FIFO_CLEAR) && (clear_both || frame_data[1]);
    wire t3_tx_clr = frame_valid && (tile_sel == 2'd3) && (command == CMD_FIFO_CLEAR) && (clear_both || frame_data[0]);
    wire t3_rx_clr = frame_valid && (tile_sel == 2'd3) && (command == CMD_FIFO_CLEAR) && (clear_both || frame_data[1]);

    tile_engine #(.FIFO_BITS(FIFO_BITS)) u_tile0 (
        .clk(clk), .rst_n(rst_n),
        .fetch_addr(t0_faddr), .fetch_insn(t0_finsn),
        .start(t0_start), .stop_execution(t0_stop), .abort_execution(t0_abort),
        .program_words(expected_words_0), .pin_in(synced_pin_in),
        .cycle_cnt(cycle_cnt), .evt_flags(evt_flags),
        .evt_set_pulse(evt_set_0), .evt_clr_pulse(evt_clr_0),
        .host_tx_we(t0_tx_we), .host_tx_data(frame_data[7:0]),
        .host_rx_pop(t0_rx_pop), .tx_clear(t0_tx_clr), .rx_clear(t0_rx_clr),
        .host_rx_data(t0_rx_data),
        .tx_empty(t0_tx_empty), .tx_full(t0_tx_full), .rx_empty(t0_rx_empty), .rx_full(t0_rx_full),
        .pin_out(t0_out), .pin_oe(t0_oe), .sample_data(t0_sample),
        .pc(t0_pc), .running(t0_running), .halted(t0_halted), .wait_timeout(t0_timeout)
    );

    tile_engine #(.FIFO_BITS(FIFO_BITS)) u_tile1 (
        .clk(clk), .rst_n(rst_n),
        .fetch_addr(t1_faddr), .fetch_insn(t1_finsn),
        .start(t1_start), .stop_execution(t1_stop), .abort_execution(t1_abort),
        .program_words(expected_words_1), .pin_in(synced_pin_in),
        .cycle_cnt(cycle_cnt), .evt_flags(evt_flags),
        .evt_set_pulse(evt_set_1), .evt_clr_pulse(evt_clr_1),
        .host_tx_we(t1_tx_we), .host_tx_data(frame_data[7:0]),
        .host_rx_pop(t1_rx_pop), .tx_clear(t1_tx_clr), .rx_clear(t1_rx_clr),
        .host_rx_data(t1_rx_data),
        .tx_empty(t1_tx_empty), .tx_full(t1_tx_full), .rx_empty(t1_rx_empty), .rx_full(t1_rx_full),
        .pin_out(t1_out), .pin_oe(t1_oe), .sample_data(t1_sample),
        .pc(t1_pc), .running(t1_running), .halted(t1_halted), .wait_timeout(t1_timeout)
    );

    tile_engine #(.FIFO_BITS(FIFO_BITS)) u_tile2 (
        .clk(clk), .rst_n(rst_n),
        .fetch_addr(t2_faddr), .fetch_insn(t2_finsn),
        .start(t2_start), .stop_execution(t2_stop), .abort_execution(t2_abort),
        .program_words(expected_words_2), .pin_in(synced_pin_in),
        .cycle_cnt(cycle_cnt), .evt_flags(evt_flags),
        .evt_set_pulse(evt_set_2), .evt_clr_pulse(evt_clr_2),
        .host_tx_we(t2_tx_we), .host_tx_data(frame_data[7:0]),
        .host_rx_pop(t2_rx_pop), .tx_clear(t2_tx_clr), .rx_clear(t2_rx_clr),
        .host_rx_data(t2_rx_data),
        .tx_empty(t2_tx_empty), .tx_full(t2_tx_full), .rx_empty(t2_rx_empty), .rx_full(t2_rx_full),
        .pin_out(t2_out), .pin_oe(t2_oe), .sample_data(t2_sample),
        .pc(t2_pc), .running(t2_running), .halted(t2_halted), .wait_timeout(t2_timeout)
    );

    tile_engine #(.FIFO_BITS(FIFO_BITS)) u_tile3 (
        .clk(clk), .rst_n(rst_n),
        .fetch_addr(t3_faddr), .fetch_insn(t3_finsn),
        .start(t3_start), .stop_execution(t3_stop), .abort_execution(t3_abort),
        .program_words(expected_words_3), .pin_in(synced_pin_in),
        .cycle_cnt(cycle_cnt), .evt_flags(evt_flags),
        .evt_set_pulse(evt_set_3), .evt_clr_pulse(evt_clr_3),
        .host_tx_we(t3_tx_we), .host_tx_data(frame_data[7:0]),
        .host_rx_pop(t3_rx_pop), .tx_clear(t3_tx_clr), .rx_clear(t3_rx_clr),
        .host_rx_data(t3_rx_data),
        .tx_empty(t3_tx_empty), .tx_full(t3_tx_full), .rx_empty(t3_rx_empty), .rx_full(t3_rx_full),
        .pin_out(t3_out), .pin_oe(t3_oe), .sample_data(t3_sample),
        .pc(t3_pc), .running(t3_running), .halted(t3_halted), .wait_timeout(t3_timeout)
    );

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            load_active_0 <= 1'b0; program_ready_0 <= 1'b0; load_error_0 <= 1'b0;
            expected_words_0 <= 9'd0; words_loaded_0 <= 9'd0; owner_mask_0 <= 8'hFF;

            load_active_1 <= 1'b0; program_ready_1 <= 1'b0; load_error_1 <= 1'b0;
            expected_words_1 <= 9'd0; words_loaded_1 <= 9'd0; owner_mask_1 <= 8'h00;

            load_active_2 <= 1'b0; program_ready_2 <= 1'b0; load_error_2 <= 1'b0;
            expected_words_2 <= 9'd0; words_loaded_2 <= 9'd0; owner_mask_2 <= 8'h00;

            load_active_3 <= 1'b0; program_ready_3 <= 1'b0; load_error_3 <= 1'b0;
            expected_words_3 <= 9'd0; words_loaded_3 <= 9'd0; owner_mask_3 <= 8'h00;
        end else if (frame_valid) begin
            case (tile_sel)
                2'd0: case (command)
                    CMD_LOAD_BEGIN: begin
                        load_active_0    <= t0_len_ok;
                        program_ready_0  <= 1'b0;
                        load_error_0     <= !t0_len_ok;
                        expected_words_0 <= req_len;
                        words_loaded_0   <= 9'd0;
                        if (t0_len_ok) begin
                            if (req_len > 9'd64)  program_ready_1 <= 1'b0;
                            if (req_len > 9'd96)  program_ready_2 <= 1'b0;
                            if (req_len > 9'd160) program_ready_3 <= 1'b0;
                        end
                    end
                    CMD_PROGRAM: begin
                        if (prog_valid_0) words_loaded_0 <= words_loaded_0 + 9'd1;
                        else load_error_0 <= 1'b1;
                    end
                    CMD_LOAD_COMMIT: begin
                        load_active_0 <= 1'b0;
                        if (load_active_0 && !load_error_0 && (words_loaded_0 == expected_words_0)) begin
                            program_ready_0 <= 1'b1;
                            load_error_0    <= 1'b0;
                        end else begin
                            program_ready_0 <= 1'b0;
                            load_error_0    <= 1'b1;
                        end
                    end
                    CMD_SET_OWNER: begin
                        if (!t0_running && ((frame_data[7:0] & (owner_mask_1 | owner_mask_2 | owner_mask_3)) == 8'd0)) begin
                            owner_mask_0 <= frame_data[7:0];
                            load_error_0 <= 1'b0;
                        end else begin
                            load_error_0 <= 1'b1;
                        end
                    end
                    default: begin end
                endcase

                2'd1: case (command)
                    CMD_LOAD_BEGIN: begin
                        load_active_1    <= t1_len_ok;
                        program_ready_1  <= 1'b0;
                        load_error_1     <= !t1_len_ok;
                        expected_words_1 <= req_len;
                        words_loaded_1   <= 9'd0;
                    end
                    CMD_PROGRAM: begin
                        if (prog_valid_1) words_loaded_1 <= words_loaded_1 + 9'd1;
                        else load_error_1 <= 1'b1;
                    end
                    CMD_LOAD_COMMIT: begin
                        load_active_1 <= 1'b0;
                        if (load_active_1 && !load_error_1 && (words_loaded_1 == expected_words_1)) begin
                            program_ready_1 <= 1'b1;
                            load_error_1    <= 1'b0;
                        end else begin
                            program_ready_1 <= 1'b0;
                            load_error_1    <= 1'b1;
                        end
                    end
                    CMD_SET_OWNER: begin
                        if (!t1_running && ((frame_data[7:0] & (owner_mask_0 | owner_mask_2 | owner_mask_3)) == 8'd0)) begin
                            owner_mask_1 <= frame_data[7:0];
                            load_error_1 <= 1'b0;
                        end else begin
                            load_error_1 <= 1'b1;
                        end
                    end
                    default: begin end
                endcase

                2'd2: case (command)
                    CMD_LOAD_BEGIN: begin
                        load_active_2    <= t2_len_ok;
                        program_ready_2  <= 1'b0;
                        load_error_2     <= !t2_len_ok;
                        expected_words_2 <= req_len;
                        words_loaded_2   <= 9'd0;
                        if (t2_len_ok && (req_len > 9'd64))
                            program_ready_3 <= 1'b0;
                    end
                    CMD_PROGRAM: begin
                        if (prog_valid_2) words_loaded_2 <= words_loaded_2 + 9'd1;
                        else load_error_2 <= 1'b1;
                    end
                    CMD_LOAD_COMMIT: begin
                        load_active_2 <= 1'b0;
                        if (load_active_2 && !load_error_2 && (words_loaded_2 == expected_words_2)) begin
                            program_ready_2 <= 1'b1;
                            load_error_2    <= 1'b0;
                        end else begin
                            program_ready_2 <= 1'b0;
                            load_error_2    <= 1'b1;
                        end
                    end
                    CMD_SET_OWNER: begin
                        if (!t2_running && ((frame_data[7:0] & (owner_mask_0 | owner_mask_1 | owner_mask_3)) == 8'd0)) begin
                            owner_mask_2 <= frame_data[7:0];
                            load_error_2 <= 1'b0;
                        end else begin
                            load_error_2 <= 1'b1;
                        end
                    end
                    default: begin end
                endcase

                2'd3: case (command)
                    CMD_LOAD_BEGIN: begin
                        load_active_3    <= t3_len_ok;
                        program_ready_3  <= 1'b0;
                        load_error_3     <= !t3_len_ok;
                        expected_words_3 <= req_len;
                        words_loaded_3   <= 9'd0;
                    end
                    CMD_PROGRAM: begin
                        if (prog_valid_3) words_loaded_3 <= words_loaded_3 + 9'd1;
                        else load_error_3 <= 1'b1;
                    end
                    CMD_LOAD_COMMIT: begin
                        load_active_3 <= 1'b0;
                        if (load_active_3 && !load_error_3 && (words_loaded_3 == expected_words_3)) begin
                            program_ready_3 <= 1'b1;
                            load_error_3    <= 1'b0;
                        end else begin
                            program_ready_3 <= 1'b0;
                            load_error_3    <= 1'b1;
                        end
                    end
                    CMD_SET_OWNER: begin
                        if (!t3_running && ((frame_data[7:0] & (owner_mask_0 | owner_mask_1 | owner_mask_2)) == 8'd0)) begin
                            owner_mask_3 <= frame_data[7:0];
                            load_error_3 <= 1'b0;
                        end else begin
                            load_error_3 <= 1'b1;
                        end
                    end
                    default: begin end
                endcase
            endcase
        end
    end

    reg [1:0] resp_tile;
    reg [2:0] resp_sel;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            resp_tile <= 2'd0;
            resp_sel  <= 3'd0;
        end else if (frame_valid && (command == CMD_SELECT)) begin
            resp_tile <= tile_sel;
            resp_sel  <= frame_data[2:0];
        end
    end

    wire [7:0] status_0 = {t0_running, t0_halted, t0_timeout, t0_tx_full, t0_tx_empty, t0_rx_full, t0_rx_empty, 1'b0};
    wire [7:0] status_1 = {t1_running, t1_halted, t1_timeout, t1_tx_full, t1_tx_empty, t1_rx_full, t1_rx_empty, 1'b0};
    wire [7:0] status_2 = {t2_running, t2_halted, t2_timeout, t2_tx_full, t2_tx_empty, t2_rx_full, t2_rx_empty, 1'b0};
    wire [7:0] status_3 = {t3_running, t3_halted, t3_timeout, t3_tx_full, t3_tx_empty, t3_rx_full, t3_rx_empty, 1'b0};

    wire [7:0] loader_0 = {load_error_0, load_active_0, program_ready_0, 5'd0};
    wire [7:0] loader_1 = {load_error_1, load_active_1, program_ready_1, 5'd0};
    wire [7:0] loader_2 = {load_error_2, load_active_2, program_ready_2, 5'd0};
    wire [7:0] loader_3 = {load_error_3, load_active_3, program_ready_3, 5'd0};

    wire [7:0] sel_status = (resp_tile == 2'd0) ? status_0     : (resp_tile == 2'd1) ? status_1     : (resp_tile == 2'd2) ? status_2     : status_3;
    wire [7:0] sel_sample = (resp_tile == 2'd0) ? t0_sample    : (resp_tile == 2'd1) ? t1_sample    : (resp_tile == 2'd2) ? t2_sample    : t3_sample;
    wire [7:0] sel_rx     = (resp_tile == 2'd0) ? t0_rx_data   : (resp_tile == 2'd1) ? t1_rx_data   : (resp_tile == 2'd2) ? t2_rx_data   : t3_rx_data;
    wire [7:0] sel_pc     = (resp_tile == 2'd0) ? t0_pc[7:0]   : (resp_tile == 2'd1) ? t1_pc[7:0]   : (resp_tile == 2'd2) ? t2_pc[7:0]   : t3_pc[7:0];
    wire [7:0] sel_loader = (resp_tile == 2'd0) ? loader_0     : (resp_tile == 2'd1) ? loader_1     : (resp_tile == 2'd2) ? loader_2     : loader_3;
    wire [7:0] sel_owner  = (resp_tile == 2'd0) ? owner_mask_0 : (resp_tile == 2'd1) ? owner_mask_1 : (resp_tile == 2'd2) ? owner_mask_2 : owner_mask_3;

    assign uo_out = (resp_sel == 3'd0) ? sel_status :
                    (resp_sel == 3'd1) ? sel_sample :
                    (resp_sel == 3'd2) ? sel_rx :
                    (resp_sel == 3'd3) ? sel_pc :
                    (resp_sel == 3'd4) ? sel_loader :
                    (resp_sel == 3'd5) ? sel_owner :
                    (resp_sel == 3'd6) ? pin_sync_bypass :
                                         {4'd0, evt_flags};

    assign uio_oe  = (t0_oe  & owner_mask_0) | (t1_oe  & owner_mask_1) |
                     (t2_oe  & owner_mask_2) | (t3_oe  & owner_mask_3);
    assign uio_out = (t0_out & owner_mask_0) | (t1_out & owner_mask_1) |
                     (t2_out & owner_mask_2) | (t3_out & owner_mask_3);

    wire _unused = &{ena, ui_in[7:3], t0_pc[8], t1_pc[8], t2_pc[8], t3_pc[8],
                     t1_faddr[7:5], t2_faddr[7], t3_faddr[7:5],
                     t0_wr_off_b2[7:6], t0_wr_off_b3[7:5], 1'b0};

`ifdef FORMAL
    always @(*) begin
        // 1. Pairwise disjoint pin ownership across ALL 4 tiles (6 pairs).
        assert ((owner_mask_0 & owner_mask_1) == 8'd0);
        assert ((owner_mask_0 & owner_mask_2) == 8'd0);
        assert ((owner_mask_0 & owner_mask_3) == 8'd0);
        assert ((owner_mask_1 & owner_mask_2) == 8'd0);
        assert ((owner_mask_1 & owner_mask_3) == 8'd0);
        assert ((owner_mask_2 & owner_mask_3) == 8'd0);

        // 2. Elastic bank exclusion: no two tiles can ever claim the same bank.
        assert (!(t0_uses_b1 && (load_active_1 || program_ready_1)));
        assert (!(t0_uses_b2 && (load_active_2 || program_ready_2)));
        assert (!(t0_uses_b3 && (load_active_3 || program_ready_3)));
        assert (!(t2_uses_b3 && (load_active_3 || program_ready_3)));

        // 3. Pin output-enable safety per tile and at top level.
        assert (t0_running || (t0_oe == 8'd0));
        assert (t1_running || (t1_oe == 8'd0));
        assert (t2_running || (t2_oe == 8'd0));
        assert (t3_running || (t3_oe == 8'd0));
        assert ((t0_running || t1_running || t2_running || t3_running) || (uio_oe == 8'd0));

        // 4. Loader safety: active load stops tile, disarms ready, releases pins.
        assert (!load_active_0 || (!t0_running && (t0_oe == 8'd0) && !program_ready_0));
        assert (!load_active_1 || (!t1_running && (t1_oe == 8'd0) && !program_ready_1));
        assert (!load_active_2 || (!t2_running && (t2_oe == 8'd0) && !program_ready_2));
        assert (!load_active_3 || (!t3_running && (t3_oe == 8'd0) && !program_ready_3));

        // 5. Unarmed tile can never execute.
        assert (program_ready_0 || !t0_running);
        assert (program_ready_1 || !t1_running);
        assert (program_ready_2 || !t2_running);
        assert (program_ready_3 || !t3_running);

        // 6. Running and halted are mutually exclusive per tile.
        assert (!(t0_running && t0_halted));
        assert (!(t1_running && t1_halted));
        assert (!(t2_running && t2_halted));
        assert (!(t3_running && t3_halted));

        // 7. Declared length bounds whenever loading or armed.
        assert (!(load_active_0 || program_ready_0) || ((expected_words_0 >= 9'd1) && (expected_words_0 <= 9'd192)));
        assert (!(load_active_1 || program_ready_1) || ((expected_words_1 >= 9'd1) && (expected_words_1 <= 9'd32)));
        assert (!(load_active_2 || program_ready_2) || ((expected_words_2 >= 9'd1) && (expected_words_2 <= 9'd96)));
        assert (!(load_active_3 || program_ready_3) || ((expected_words_3 >= 9'd1) && (expected_words_3 <= 9'd32)));
    end
`endif
endmodule
