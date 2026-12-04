/* Copyright (c) 2026 Kashif Rasul — SPDX-License-Identifier: Apache-2.0 */
`default_nettype none

module pio_engine #(
    parameter TIMED_PINS = 1'b1,
    parameter TIMED_PAIR = 1'b1,
    parameter SYMBOL_TX = 1'b1
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        prog_we,
    input  wire [5:0]  prog_addr,
    input  wire [15:0] prog_data,
    input  wire        start,
    input  wire        stop_execution,
    input  wire        abort_execution,
    input  wire [6:0]  program_words,
    input  wire [7:0]  pin_in,
    input  wire        host_tx_we,
    input  wire [7:0]  host_tx_data,
    input  wire        host_rx_pop,
    input  wire        tx_clear,
    input  wire        rx_clear,
    output wire [7:0]  host_rx_data,
    output wire        tx_empty,
    output wire        tx_full,
    output wire        rx_empty,
    output wire        rx_full,
    output reg  [7:0]  pin_out,
    output reg  [7:0]  pin_oe,
    output reg  [7:0]  sample_data,
    output reg  [6:0]  pc,
    output reg         running,
    output reg         halted,
    output reg         wait_timeout
);
    localparam [3:0] OP_SET_OUT    = 4'h0;
    localparam [3:0] OP_SET_OE     = 4'h1;
    localparam [3:0] OP_SAMPLE     = 4'h2;
    localparam [3:0] OP_DELAY      = 4'h3;
    localparam [3:0] OP_JUMP       = 4'h4;
    localparam [3:0] OP_SET_EXPECT = 4'h5;
    localparam [3:0] OP_WAIT_MASK  = 4'h6;
    localparam [3:0] OP_LOAD_TX    = 4'h7;
    localparam [3:0] OP_SHIFT_OUT  = 4'h8;
    localparam [3:0] OP_SHIFT_IN   = 4'h9;
    localparam [3:0] OP_PUSH_RX    = 4'hA;
    localparam [3:0] OP_SET_LOOP   = 4'hB;
    localparam [3:0] OP_LOOP_JNZ   = 4'hC;
    localparam [3:0] OP_CLEAR      = 4'hD;
    localparam [3:0] OP_NOP        = 4'hE;
    localparam [3:0] OP_HALT       = 4'hF;

    reg [15:0] imem [0:63];
    reg [3:0] hold_count;
    reg       sample_pending;
    reg [7:0] sample_mask;
    reg [7:0] expect_value;
    reg       wait_active;
    reg [3:0] wait_count;
    reg [7:0] shift_reg;
    reg [7:0] loop_count;

    // Experimental E8-EF encoding. Phase lengths store cycles minus one.
    reg [2:0] timed_clock_pin, timed_sample_pin;
    reg [7:0] timed_high0, timed_low0, timed_high1, timed_low1;
    reg [7:0] phase_remaining, second_length;
    reg phase_active, phase_second, shift_clock;
    wire [7:0] timed_clock_mask = 8'b1 << timed_clock_pin;
    wire [7:0] timed_sample_mask = 8'b1 << timed_sample_pin;

    localparam STREAM_ENABLED = TIMED_PINS && SYMBOL_TX;
    reg stream_active, stream_second, stream_finishing;
    reg [5:0] stream_address;
    reg [3:0] stream_bit_index;
    reg [7:0] stream_bytes_left, stream_remaining;
    reg [7:0] symbol_levels;

    reg [7:0] tx_mem [0:3];
    reg [1:0] tx_wr_ptr, tx_rd_ptr;
    reg [2:0] tx_count;
    reg [7:0] rx_mem [0:3];
    reg [1:0] rx_wr_ptr, rx_rd_ptr;
    reg [2:0] rx_count;

    // While streaming, the same read port serves packed data words.
    wire [5:0] fetch_address = (STREAM_ENABLED && stream_active) ? stream_address : pc[5:0];
    wire [15:0] instruction = imem[fetch_address];
    wire [3:0] opcode = instruction[15:12];
    wire [3:0] delay = instruction[11:8];
    wire [7:0] immediate = instruction[7:0];
    wire wait_matches = ((pin_in & immediate) == (expect_value & immediate));
    wire pc_out_of_range = (pc >= program_words);
    wire [7:0] stream_data_words = (immediate >> 1) + {7'b0, immediate[0]};
    wire [7:0] stream_end = {1'b0, pc} + 8'd1 + stream_data_words;
    wire stream_last_bit = (stream_bytes_left == 1) && (stream_bit_index[2:0] == 3'd7);
    wire stream_data_bit = instruction[stream_bit_index];
    wire [1:0] stream_level_index = {stream_data_bit, stream_second};
    wire [1:0] stream_level = symbol_levels[{stream_level_index, 1'b0} +: 2];
    wire [7:0] stream_phase_length = stream_data_bit
        ? (stream_second ? timed_low1 : timed_high1)
        : (stream_second ? timed_low0 : timed_high0);
    wire stream_complete = ((stream_remaining == 0) && stream_second && stream_last_bit &&
                         (stream_phase_length == 0)) ||
                        (stream_finishing && (stream_remaining == 1));
    // FIFO strobes must follow the same execution priority as the datapath.
    wire engine_ready = running && !abort_execution && !stop_execution && !prog_we && !start &&
                        !pc_out_of_range && (hold_count == 0) &&
                        !(TIMED_PINS && phase_active) && !(STREAM_ENABLED && stream_active);
    wire tx_push = host_tx_we && !tx_full && !tx_clear;
    wire tx_pop = engine_ready && (opcode == OP_LOAD_TX) && !tx_empty && !tx_clear;
    wire rx_push = engine_ready && (opcode == OP_PUSH_RX) && !rx_full && !rx_clear;
    wire rx_pop = host_rx_pop && !rx_empty && !rx_clear;

    assign tx_empty = (tx_count == 0);
    assign tx_full = (tx_count == 4);
    assign rx_empty = (rx_count == 0);
    assign rx_full = (rx_count == 4);
    assign host_rx_data = rx_empty ? 8'd0 : rx_mem[rx_rd_ptr];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tx_wr_ptr <= 0;
            tx_rd_ptr <= 0;
            tx_count <= 0;
            rx_wr_ptr <= 0;
            rx_rd_ptr <= 0;
            rx_count <= 0;
        end else begin
            if (tx_clear) begin
                tx_wr_ptr <= 0;
                tx_rd_ptr <= 0;
                tx_count <= 0;
            end else begin
                if (tx_push) begin
                    tx_mem[tx_wr_ptr] <= host_tx_data;
                    tx_wr_ptr <= tx_wr_ptr + 1'b1;
                end
                if (tx_pop)
                    tx_rd_ptr <= tx_rd_ptr + 1'b1;
                case ({tx_push, tx_pop})
                    2'b10: tx_count <= tx_count + 1'b1;
                    2'b01: tx_count <= tx_count - 1'b1;
                    default: tx_count <= tx_count;
                endcase
            end

            if (rx_clear) begin
                rx_wr_ptr <= 0;
                rx_rd_ptr <= 0;
                rx_count <= 0;
            end else begin
                if (rx_push) begin
                    rx_mem[rx_wr_ptr] <= shift_reg;
                    rx_wr_ptr <= rx_wr_ptr + 1'b1;
                end
                if (rx_pop)
                    rx_rd_ptr <= rx_rd_ptr + 1'b1;
                case ({rx_push, rx_pop})
                    2'b10: rx_count <= rx_count + 1'b1;
                    2'b01: rx_count <= rx_count - 1'b1;
                    default: rx_count <= rx_count;
                endcase
            end
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            hold_count <= 0;
            sample_pending <= 0;
            sample_mask <= 0;
            expect_value <= 0;
            wait_active <= 0;
            wait_count <= 0;
            shift_reg <= 0;
            loop_count <= 0;
            pin_out <= 0;
            pin_oe <= 0;
            sample_data <= 0;
            pc <= 0;
            running <= 0;
            halted <= 0;
            wait_timeout <= 0;
            timed_clock_pin <= 0;
            timed_sample_pin <= 0;
            timed_high0 <= 0;
            timed_low0 <= 0;
            timed_high1 <= 0;
            timed_low1 <= 0;
            phase_active <= 0;
            phase_second <= 0;
            phase_remaining <= 0;
            second_length <= 0;
            shift_clock <= 0;
            stream_active <= 0;
            stream_second <= 0;
            stream_finishing <= 0;
            stream_address <= 0;
            stream_bit_index <= 0;
            stream_bytes_left <= 0;
            stream_remaining <= 0;
            symbol_levels <= 0;
        end else if (abort_execution) begin
            stream_active <= 0;
            phase_active <= 0;
            running <= 0;
            halted <= 0;
            pin_oe <= 0;
            hold_count <= 0;
            sample_pending <= 0;
            wait_active <= 0;
        end else if (stop_execution) begin
            stream_active <= 0;
            phase_active <= 0;
            running <= 0;
            halted <= 1;
            pin_oe <= 0;
            hold_count <= 0;
            sample_pending <= 0;
            wait_active <= 0;
        end else if (prog_we) begin
            stream_active <= 0;
            phase_active <= 0;
            imem[prog_addr] <= prog_data;
            running <= 0;
            halted <= 0;
            pin_oe <= 0;
            hold_count <= 0;
            sample_pending <= 0;
            wait_active <= 0;
        end else if (start) begin
            stream_active <= 0;
            symbol_levels <= 0;
            timed_clock_pin <= 0;
            timed_sample_pin <= 0;
            timed_high0 <= 0;
            timed_low0 <= 0;
            timed_high1 <= 0;
            timed_low1 <= 0;
            phase_active <= 0;
            hold_count <= 0;
            sample_pending <= 0;
            wait_active <= 0;
            wait_timeout <= 0;
            pin_out <= 0;
            pin_oe <= 0;
            sample_data <= 0;
            expect_value <= 0;
            shift_reg <= 0;
            loop_count <= 0;
            pc <= 0;
            running <= 1;
            halted <= 0;
        end else if (running) begin
            if (pc_out_of_range) begin
                stream_active <= 0;
                phase_active <= 0;
                running <= 0;
                halted <= 1;
                pin_oe <= 0;
                hold_count <= 0;
                sample_pending <= 0;
                wait_active <= 0;
            end else if (STREAM_ENABLED && stream_active) begin
                if (stream_remaining != 0) begin
                    stream_remaining <= stream_remaining - 1'b1;
                end else begin
                    pin_out <= (pin_out & ~(timed_clock_mask | timed_sample_mask)) |
                               (stream_level[0] ? timed_clock_mask : 8'b0) |
                               (stream_level[1] ? timed_sample_mask : 8'b0);
                    stream_remaining <= stream_phase_length;
                    stream_second <= !stream_second;
                    if (stream_second) begin
                        if (stream_last_bit) begin
                            stream_finishing <= 1;
                        end else begin
                            stream_bit_index <= stream_bit_index + 1'b1;
                            if (stream_bit_index[2:0] == 3'd7)
                                stream_bytes_left <= stream_bytes_left - 1'b1;
                            if (stream_bit_index == 4'd15)
                                stream_address <= stream_address + 1'b1;
                        end
                    end
                end
                if (stream_complete) begin
                    stream_active <= 0;
                    pc <= {1'b0, stream_address} + 7'd1;
                end
            end else if (TIMED_PINS && phase_active) begin
                if (phase_remaining == 0) begin
                    // This edge is the first clock of the second phase.
                    pin_out <= shift_clock ? (pin_out | timed_clock_mask)
                                           : (pin_out & ~timed_clock_mask);
                    phase_second <= 1;
                    phase_remaining <= second_length;
                    if (second_length == 0) begin
                        if (shift_clock)
                            shift_reg <= {pin_in[timed_sample_pin], shift_reg[7:1]};
                        phase_active <= 0;
                        pc <= pc + 1'b1;
                    end
                end else begin
                    phase_remaining <= phase_remaining - 1'b1;
                    if (phase_second && (phase_remaining == 1)) begin
                        if (shift_clock)
                            shift_reg <= {pin_in[timed_sample_pin], shift_reg[7:1]};
                        phase_active <= 0;
                        pc <= pc + 1'b1;
                    end
                end
            end else if (hold_count != 0) begin
                hold_count <= hold_count - 1'b1;
                if (hold_count == 1) begin
                    if (sample_pending)
                        sample_data <= pin_in & sample_mask;
                    sample_pending <= 0;
                    pc <= pc + 1'b1;
                end
            end else begin
                case (opcode)
                    OP_SET_OUT: begin
                        pin_out <= immediate;
                        hold_count <= delay;
                        if (delay == 0) pc <= pc + 1'b1;
                    end
                    OP_SET_OE: begin
                        pin_oe <= immediate;
                        hold_count <= delay;
                        if (delay == 0) pc <= pc + 1'b1;
                    end
                    OP_SAMPLE: begin
                        sample_mask <= immediate;
                        if (delay == 0) begin
                            sample_data <= pin_in & immediate;
                            pc <= pc + 1'b1;
                        end else begin
                            sample_pending <= 1;
                            hold_count <= delay;
                        end
                    end
                    OP_DELAY, OP_NOP: begin
                        if (STREAM_ENABLED && (opcode == OP_NOP) && (delay == 4'd2)) begin
                            symbol_levels <= immediate;
                            pc <= pc + 1'b1;
                        end else if (STREAM_ENABLED && (opcode == OP_NOP) && (delay == 4'd3)) begin
                            if ((immediate != 0) && (stream_end <= {1'b0, program_words}) &&
                                (timed_clock_pin != timed_sample_pin)) begin
                                stream_active <= 1;
                                stream_second <= 0;
                                stream_finishing <= 0;
                                stream_address <= pc[5:0] + 1'b1;
                                stream_bit_index <= 0;
                                stream_bytes_left <= immediate;
                                stream_remaining <= 0;
                            end else begin
                                running <= 0;
                                halted <= 1;
                                pin_oe <= 0;
                            end
                        end else if (TIMED_PINS && TIMED_PAIR && (opcode == OP_NOP) &&
                            (delay[3:2] == 2'b01)) begin
                            // E4-E7 set both pins on the same clock, preserve
                            // the other outputs and use the final-phase timer.
                            pin_out <= (pin_out & ~(timed_clock_mask | timed_sample_mask)) |
                                       (delay[0] ? timed_clock_mask : 8'b0) |
                                       (delay[1] ? timed_sample_mask : 8'b0);
                            phase_remaining <= immediate;
                            phase_active <= (immediate != 0);
                            phase_second <= 1;
                            shift_clock <= 0;
                            if (immediate == 0) pc <= pc + 1'b1;
                        end else if (TIMED_PINS && (opcode == OP_NOP) && delay[3]) begin
                            if (delay[2:0] < 5) begin
                                case (delay[2:0])
                                    3'd0: begin
                                        timed_clock_pin <= immediate[2:0];
                                        timed_sample_pin <= immediate[5:3];
                                    end
                                    3'd1: timed_high0 <= immediate;
                                    3'd2: timed_low0 <= immediate;
                                    3'd3: timed_high1 <= immediate;
                                    3'd4: timed_low1 <= immediate;
                                    default: begin end
                                endcase
                                pc <= pc + 1'b1;
                            end else begin
                                phase_active <= 1;
                                phase_second <= 0;
                                shift_clock <= (delay[2:0] == 7);
                                case (delay[2:0])
                                    3'd5: begin
                                        pin_out <= pin_out | timed_clock_mask;
                                        phase_remaining <= timed_high0;
                                        second_length <= timed_low0;
                                    end
                                    3'd6: begin
                                        pin_out <= pin_out | timed_clock_mask;
                                        phase_remaining <= timed_high1;
                                        second_length <= timed_low1;
                                    end
                                    default: begin
                                        pin_out <= immediate & ~timed_clock_mask;
                                        phase_remaining <= timed_low0;
                                        second_length <= timed_high0;
                                    end
                                endcase
                            end
                        end else begin
                            hold_count <= delay;
                            if (delay == 0) pc <= pc + 1'b1;
                        end
                    end
                    OP_JUMP: pc <= {1'b0, immediate[5:0]};
                    OP_SET_EXPECT: begin
                        expect_value <= immediate;
                        hold_count <= delay;
                        if (delay == 0) pc <= pc + 1'b1;
                    end
                    OP_WAIT_MASK: begin
                        if (wait_matches) begin
                            wait_active <= 0;
                            pc <= pc + 1'b1;
                        end else if (!wait_active) begin
                            wait_active <= 1;
                            wait_count <= delay;
                        end else if ((delay != 0) && (wait_count == 0)) begin
                            wait_active <= 0;
                            wait_timeout <= 1;
                            pc <= pc + 1'b1;
                        end else if (delay != 0) begin
                            wait_count <= wait_count - 1'b1;
                        end
                    end
                    OP_LOAD_TX: begin
                        if (!tx_empty && !tx_clear) begin
                            shift_reg <= tx_mem[tx_rd_ptr];
                            pc <= pc + 1'b1;
                        end
                    end
                    OP_SHIFT_OUT: begin
                        pin_out[immediate[2:0]] <= shift_reg[0];
                        pin_oe[immediate[2:0]] <= 1;
                        shift_reg <= {1'b0, shift_reg[7:1]};
                        hold_count <= delay;
                        if (delay == 0) pc <= pc + 1'b1;
                    end
                    OP_SHIFT_IN: begin
                        shift_reg <= {pin_in[immediate[2:0]], shift_reg[7:1]};
                        hold_count <= delay;
                        if (delay == 0) pc <= pc + 1'b1;
                    end
                    OP_PUSH_RX: begin
                        if (!rx_full && !rx_clear)
                            pc <= pc + 1'b1;
                    end
                    OP_SET_LOOP: begin
                        loop_count <= immediate;
                        hold_count <= delay;
                        if (delay == 0) pc <= pc + 1'b1;
                    end
                    OP_LOOP_JNZ: begin
                        if (loop_count > 1) begin
                            loop_count <= loop_count - 1'b1;
                            pc <= {1'b0, immediate[5:0]};
                        end else begin
                            loop_count <= 0;
                            pc <= pc + 1'b1;
                        end
                    end
                    OP_CLEAR: begin
                        wait_timeout <= 0;
                        pc <= pc + 1'b1;
                    end
                    OP_HALT: begin
                        running <= 0;
                        halted <= 1;
                        pin_oe <= 0;
                    end
                    default: begin
                        running <= 0;
                        halted <= 1;
                        pin_oe <= 0;
                    end
                endcase
            end
        end
    end

`ifdef FORMAL
    always @(*) begin
        // FIFO counters stay strictly within 0..4 under all push/pop/clear combinations.
        assert (tx_count <= 3'd4);
        assert (rx_count <= 3'd4);
        // Inactive or halted engine always releases every protocol pin.
        assert (running || (pin_oe == 8'd0));
        assert (!(running && halted));
    end
`endif
endmodule
