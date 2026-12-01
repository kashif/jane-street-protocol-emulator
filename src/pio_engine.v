/* Copyright (c) 2026 Kashif Rasul — SPDX-License-Identifier: Apache-2.0 */
`default_nettype none

module pio_engine (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        prog_we,
    input  wire [5:0]  prog_addr,
    input  wire [15:0] prog_data,
    input  wire        start,
    input  wire        abort_execution,
    input  wire [6:0]  program_words,
    input  wire [7:0]  pin_in,
    input  wire        host_tx_we,
    input  wire [7:0]  host_tx_data,
    input  wire        host_rx_pop,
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

    reg [7:0] tx_mem [0:3];
    reg [1:0] tx_wr_ptr, tx_rd_ptr;
    reg [2:0] tx_count;
    reg [7:0] rx_mem [0:3];
    reg [1:0] rx_wr_ptr, rx_rd_ptr;
    reg [2:0] rx_count;

    wire [15:0] instruction = imem[pc[5:0]];
    wire [3:0] opcode = instruction[15:12];
    wire [3:0] delay = instruction[11:8];
    wire [7:0] immediate = instruction[7:0];
    wire wait_matches = ((pin_in & immediate) == (expect_value & immediate));
    wire pc_out_of_range = (pc >= program_words);
    // FIFO strobes must follow the same execution priority as the datapath.
    wire engine_ready = running && !abort_execution && !prog_we && !start &&
                        !pc_out_of_range && (hold_count == 0);
    wire tx_push = host_tx_we && !tx_full;
    wire tx_pop = engine_ready && (opcode == OP_LOAD_TX) && !tx_empty;
    wire rx_push = engine_ready && (opcode == OP_PUSH_RX) && !rx_full;
    wire rx_pop = host_rx_pop && !rx_empty;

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
        end else if (abort_execution) begin
            running <= 0;
            halted <= 0;
            pin_oe <= 0;
            hold_count <= 0;
            sample_pending <= 0;
            wait_active <= 0;
        end else if (prog_we) begin
            imem[prog_addr] <= prog_data;
            running <= 0;
            halted <= 0;
            pin_oe <= 0;
            hold_count <= 0;
            sample_pending <= 0;
            wait_active <= 0;
        end else if (start) begin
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
                running <= 0;
                halted <= 1;
                pin_oe <= 0;
                hold_count <= 0;
                sample_pending <= 0;
                wait_active <= 0;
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
                        hold_count <= delay;
                        if (delay == 0) pc <= pc + 1'b1;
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
                        if (!tx_empty) begin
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
                        if (!rx_full)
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
                    default: begin
                        running <= 0;
                        halted <= 1;
                        pin_oe <= 0;
                    end
                endcase
            end
        end
    end
endmodule
