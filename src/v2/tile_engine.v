/* Copyright (c) 2026 Kashif Rasul — SPDX-License-Identifier: Apache-2.0 */
`default_nettype none

// Single pin-owned protocol execution tile for the v2 4-tile elastic cluster.
// Fetches instructions from external bank_pool (up to 256 words via 8-bit PC),
// includes 16-byte local TX/RX FIFOs, 12-bit clock prescaler, 16-condition
// branching, MSB/LSB + open-drain + side-set shifting, 2 nested loop counters,
// 16-bit edge-timestamp capture, 4-bit inter-tile event bus, atomic two-pin
// holds, and inline/TX-FIFO two-phase symbol streaming.
module tile_engine #(
    parameter FIFO_BITS = 4  // 16-byte TX and RX FIFOs by default
) (
    input  wire        clk,
    input  wire        rst_n,
    output wire [7:0]  fetch_addr,
    input  wire [15:0] fetch_insn,
    input  wire        start,
    input  wire        stop_execution,
    input  wire        abort_execution,
    input  wire [8:0]  program_words,
    input  wire [7:0]  pin_in,
    input  wire [15:0] cycle_cnt,
    input  wire [3:0]  evt_flags,
    output wire [3:0]  evt_set_pulse,
    output wire [3:0]  evt_clr_pulse,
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
    output reg  [8:0]  pc,
    output reg         running,
    output reg         halted,
    output reg         wait_timeout
);
    localparam integer FIFO_DEPTH = (1 << FIFO_BITS);

    localparam [3:0] OP_SET_OUT    = 4'h0;
    localparam [3:0] OP_SET_OE     = 4'h1;
    localparam [3:0] OP_SAMPLE     = 4'h2;
    localparam [3:0] OP_DELAY      = 4'h3;
    localparam [3:0] OP_JMP_COND   = 4'h4;
    localparam [3:0] OP_SET_EXPECT = 4'h5;
    localparam [3:0] OP_WAIT_MASK  = 4'h6;
    localparam [3:0] OP_FIFO_OP    = 4'h7;
    localparam [3:0] OP_SHIFT_OUT  = 4'h8;
    localparam [3:0] OP_SHIFT_IN   = 4'h9;
    localparam [3:0] OP_SET_LOOP   = 4'hA;
    localparam [3:0] OP_LOOP_JNZ   = 4'hB;
    localparam [3:0] OP_HOLD_PAIR  = 4'hC;
    localparam [3:0] OP_SYM_CFG    = 4'hD;
    localparam [3:0] OP_SYM_STREAM = 4'hE;
    localparam [3:0] OP_HALT       = 4'hF;

    localparam [3:0] COND_ALWAYS       = 4'h0;
    localparam [3:0] COND_PIN_EQ       = 4'h1;
    localparam [3:0] COND_PIN_NE       = 4'h2;
    localparam [3:0] COND_TIMEOUT      = 4'h3;
    localparam [3:0] COND_NOT_TIMEOUT  = 4'h4;
    localparam [3:0] COND_TX_EMPTY     = 4'h5;
    localparam [3:0] COND_TX_NOT_EMPTY = 4'h6;
    localparam [3:0] COND_RX_FULL      = 4'h7;
    localparam [3:0] COND_RX_BIT0      = 4'h8;
    localparam [3:0] COND_RX_BIT7      = 4'h9;
    localparam [3:0] COND_SAMPLE_NZ    = 4'hA;
    localparam [3:0] COND_SAMPLE_Z     = 4'hB;
    localparam [3:0] COND_EVT_NZ       = 4'hC;
    localparam [3:0] COND_EVT_Z        = 4'hD;
    localparam [3:0] COND_RX_PARITY_ODD = 4'hE;
    localparam [3:0] COND_OUT_BIT_ONE  = 4'hF;

    localparam [3:0] FIFO_LOAD_TX        = 4'h0;
    localparam [3:0] FIFO_PUSH_RX        = 4'h1;
    localparam [3:0] FIFO_CLEAR_FLAGS    = 4'h2;
    localparam [3:0] FIFO_SET_DIV_LO     = 4'h3;
    localparam [3:0] FIFO_SET_DIV_HI     = 4'h4;
    localparam [3:0] FIFO_SET_SHIFT_CFG  = 4'h5;
    localparam [3:0] FIFO_SET_PIN_MASK   = 4'h6;
    localparam [3:0] FIFO_MOV_TX_TO_RX   = 4'h7;
    localparam [3:0] FIFO_CAPTURE_TS_LO  = 4'h8;
    localparam [3:0] FIFO_CAPTURE_TS_HI  = 4'h9;
    localparam [3:0] FIFO_SET_EVT        = 4'hA;
    localparam [3:0] FIFO_CLR_EVT        = 4'hB;
    localparam [3:0] FIFO_WAIT_EVT       = 4'hC;
    localparam [3:0] FIFO_MOV_SAMPLE_RX  = 4'hD;
    localparam [3:0] FIFO_MOV_RX_TO_TX   = 4'hE;
    localparam [3:0] FIFO_XOR_RX_IMM     = 4'hF;

    localparam [3:0] SYM_SELECT_PAIR = 4'h0;
    localparam [3:0] SYM_LEVELS      = 4'h1;
    localparam [3:0] SYM_T0A         = 4'h2;
    localparam [3:0] SYM_T0B         = 4'h3;
    localparam [3:0] SYM_T1A         = 4'h4;
    localparam [3:0] SYM_T1B         = 4'h5;

    localparam [3:0] STREAM_INLINE  = 4'h0;
    localparam [3:0] STREAM_TX_BYTE = 4'h4;

    reg [7:0]           tx_mem [0:FIFO_DEPTH-1];
    reg [FIFO_BITS-1:0] tx_wr_ptr, tx_rd_ptr;
    reg [FIFO_BITS:0]   tx_count;
    reg [7:0]           rx_mem [0:FIFO_DEPTH-1];
    reg [FIFO_BITS-1:0] rx_wr_ptr, rx_rd_ptr;
    reg [FIFO_BITS:0]   rx_count;

    reg [11:0] div_reload, div_cnt;
    reg [11:0] hold_count;
    reg        sample_pending;
    reg [7:0]  sample_mask;
    reg [7:0]  expect_value;
    reg [7:0]  pin_mask;
    reg        wait_active;
    reg [3:0]  wait_count;
    reg [15:0] edge_ts;
    reg [7:0]  tx_shift, rx_shift;
    reg [2:0]  shift_cfg;
    reg [7:0]  loop0, loop1;

    reg [2:0]  pair_pin0, pair_pin1;
    reg [7:0]  sym_levels;
    reg [7:0]  sym_t0a, sym_t0b, sym_t1a, sym_t1b;
    reg        stream_active, stream_from_tx, stream_second, stream_finishing;
    reg [7:0]  stream_addr;
    reg [3:0]  stream_bit_idx;
    reg [7:0]  stream_bytes_left, stream_rem;

    assign fetch_addr = (stream_active && !stream_from_tx) ? stream_addr : pc[7:0];
    wire [3:0]  opcode = fetch_insn[15:12];
    wire [3:0]  aux    = fetch_insn[11:8];
    wire [7:0]  imm    = fetch_insn[7:0];

    wire        tick_now = (div_cnt == 12'd0);
    wire        pc_out_of_range = (pc >= program_words);
    wire        wait_matches = ((pin_in & imm) == (expect_value & imm));
    wire        out_bit = shift_cfg[0] ? tx_shift[7] : tx_shift[0];

    wire [7:0]  pair_mask0 = 8'd1 << pair_pin0;
    wire [7:0]  pair_mask1 = 8'd1 << pair_pin1;

    wire [7:0]  stream_data_words = (imm >> 1) + {7'd0, imm[0]};
    wire [9:0]  stream_end = {1'b0, pc} + 10'd1 + {2'd0, stream_data_words};
    wire [2:0]  tx_bit_pos = shift_cfg[0] ? (3'd7 - stream_bit_idx[2:0]) : stream_bit_idx[2:0];
    wire        stream_data_bit = stream_from_tx ? tx_shift[tx_bit_pos] : fetch_insn[stream_bit_idx];
    wire        stream_last_bit = (stream_bytes_left == 8'd1) && (stream_bit_idx[2:0] == 3'd7);
    wire [1:0]  stream_lvl_idx = {stream_data_bit, stream_second};
    wire [1:0]  stream_level = sym_levels[{stream_lvl_idx, 1'b0} +: 2];
    wire [7:0]  stream_phase_len = stream_data_bit
        ? (stream_second ? sym_t1b : sym_t1a)
        : (stream_second ? sym_t0b : sym_t0a);
    wire        stream_complete =
        ((stream_rem == 8'd0) && stream_second && stream_last_bit && (stream_phase_len == 8'd0)) ||
        (stream_finishing && (stream_rem == 8'd1));

    reg cond_met;
    always @(*) begin
        case (aux)
            COND_ALWAYS:        cond_met = 1'b1;
            COND_PIN_EQ:        cond_met = ((pin_in & pin_mask) == (expect_value & pin_mask));
            COND_PIN_NE:        cond_met = ((pin_in & pin_mask) != (expect_value & pin_mask));
            COND_TIMEOUT:       cond_met = wait_timeout;
            COND_NOT_TIMEOUT:   cond_met = !wait_timeout;
            COND_TX_EMPTY:      cond_met = tx_empty;
            COND_TX_NOT_EMPTY:  cond_met = !tx_empty;
            COND_RX_FULL:       cond_met = rx_full;
            COND_RX_BIT0:       cond_met = rx_shift[0];
            COND_RX_BIT7:       cond_met = rx_shift[7];
            COND_SAMPLE_NZ:     cond_met = ((sample_data & pin_mask) != 8'd0);
            COND_SAMPLE_Z:      cond_met = ((sample_data & pin_mask) == 8'd0);
            COND_EVT_NZ:        cond_met = ((evt_flags & pin_mask[3:0]) != 4'd0);
            COND_EVT_Z:         cond_met = ((evt_flags & pin_mask[3:0]) == 4'd0);
            COND_RX_PARITY_ODD: cond_met = ^rx_shift;
            COND_OUT_BIT_ONE:   cond_met = out_bit;
            default:            cond_met = 1'b0;
        endcase
    end

    wire engine_ready = running && tick_now && !abort_execution && !stop_execution &&
                        !start && !pc_out_of_range &&
                        (hold_count == 12'd0) && !stream_active;
    wire tx_push = host_tx_we && !tx_full && !tx_clear;
    wire tx_pop  = engine_ready && (opcode == OP_FIFO_OP) && (aux == FIFO_LOAD_TX) &&
                   !tx_empty && !tx_clear;
    wire rx_push = engine_ready && (opcode == OP_FIFO_OP) && (aux == FIFO_PUSH_RX) &&
                   !rx_full && !rx_clear;
    wire rx_pop  = host_rx_pop && !rx_empty && !rx_clear;

    assign evt_set_pulse = (engine_ready && (opcode == OP_FIFO_OP) && (aux == FIFO_SET_EVT))
                           ? imm[3:0] : 4'd0;
    assign evt_clr_pulse = (engine_ready && (opcode == OP_FIFO_OP) && (aux == FIFO_CLR_EVT))
                           ? imm[3:0] : 4'd0;

    assign tx_empty = (tx_count == 0);
    assign tx_full  = (tx_count == FIFO_DEPTH[FIFO_BITS:0]);
    assign rx_empty = (rx_count == 0);
    assign rx_full  = (rx_count == FIFO_DEPTH[FIFO_BITS:0]);
    assign host_rx_data = rx_empty ? 8'd0 : rx_mem[rx_rd_ptr];

    wire [2:0] data_pin = imm[2:0];
    wire       ss_en = imm[7];
    wire       ss_val = imm[6];
    wire [2:0] ss_pin = imm[5:3];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tx_wr_ptr <= 0;
            tx_rd_ptr <= 0;
            tx_count  <= 0;
            rx_wr_ptr <= 0;
            rx_rd_ptr <= 0;
            rx_count  <= 0;
        end else begin
            if (tx_clear) begin
                tx_wr_ptr <= 0;
                tx_rd_ptr <= 0;
                tx_count  <= 0;
            end else begin
                if (tx_push) begin
                    tx_mem[tx_wr_ptr] <= host_tx_data;
                    tx_wr_ptr <= tx_wr_ptr + 1'b1;
                end
                if (tx_pop)
                    tx_rd_ptr <= tx_rd_ptr + 1'b1;
                case ({tx_push, tx_pop})
                    2'b10:   tx_count <= tx_count + 1'b1;
                    2'b01:   tx_count <= tx_count - 1'b1;
                    default: tx_count <= tx_count;
                endcase
            end

            if (rx_clear) begin
                rx_wr_ptr <= 0;
                rx_rd_ptr <= 0;
                rx_count  <= 0;
            end else begin
                if (rx_push) begin
                    rx_mem[rx_wr_ptr] <= rx_shift;
                    rx_wr_ptr <= rx_wr_ptr + 1'b1;
                end
                if (rx_pop)
                    rx_rd_ptr <= rx_rd_ptr + 1'b1;
                case ({rx_push, rx_pop})
                    2'b10:   rx_count <= rx_count + 1'b1;
                    2'b01:   rx_count <= rx_count - 1'b1;
                    default: rx_count <= rx_count;
                endcase
            end
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            div_reload        <= 12'd0;
            div_cnt           <= 12'd0;
            hold_count        <= 12'd0;
            sample_pending    <= 1'b0;
            sample_mask       <= 8'd0;
            expect_value      <= 8'd0;
            pin_mask          <= 8'hFF;
            wait_active       <= 1'b0;
            wait_count        <= 4'd0;
            edge_ts           <= 16'd0;
            tx_shift          <= 8'd0;
            rx_shift          <= 8'd0;
            shift_cfg         <= 3'd0;
            loop0             <= 8'd0;
            loop1             <= 8'd0;
            pair_pin0         <= 3'd0;
            pair_pin1         <= 3'd1;
            sym_levels        <= 8'd0;
            sym_t0a           <= 8'd0;
            sym_t0b           <= 8'd0;
            sym_t1a           <= 8'd0;
            sym_t1b           <= 8'd0;
            stream_active     <= 1'b0;
            stream_from_tx    <= 1'b0;
            stream_second     <= 1'b0;
            stream_finishing  <= 1'b0;
            stream_addr       <= 8'd0;
            stream_bit_idx    <= 4'd0;
            stream_bytes_left <= 8'd0;
            stream_rem        <= 8'd0;
            pin_out           <= 8'd0;
            pin_oe            <= 8'd0;
            sample_data       <= 8'd0;
            pc                <= 9'd0;
            running           <= 1'b0;
            halted            <= 1'b0;
            wait_timeout      <= 1'b0;
        end else if (abort_execution) begin
            stream_active  <= 1'b0;
            running        <= 1'b0;
            halted         <= 1'b0;
            pin_oe         <= 8'd0;
            hold_count     <= 12'd0;
            sample_pending <= 1'b0;
            wait_active    <= 1'b0;
        end else if (stop_execution) begin
            stream_active  <= 1'b0;
            running        <= 1'b0;
            halted         <= 1'b1;
            pin_oe         <= 8'd0;
            hold_count     <= 12'd0;
            sample_pending <= 1'b0;
            wait_active    <= 1'b0;
        end else if (start) begin
            div_reload        <= 12'd0;
            div_cnt           <= 12'd0;
            hold_count        <= 12'd0;
            sample_pending    <= 1'b0;
            sample_mask       <= 8'd0;
            expect_value      <= 8'd0;
            pin_mask          <= 8'hFF;
            wait_active       <= 1'b0;
            wait_count        <= 4'd0;
            wait_timeout      <= 1'b0;
            edge_ts           <= 16'd0;
            tx_shift          <= 8'd0;
            rx_shift          <= 8'd0;
            shift_cfg         <= 3'd0;
            loop0             <= 8'd0;
            loop1             <= 8'd0;
            pair_pin0         <= 3'd0;
            pair_pin1         <= 3'd1;
            sym_levels        <= 8'd0;
            sym_t0a           <= 8'd0;
            sym_t0b           <= 8'd0;
            sym_t1a           <= 8'd0;
            sym_t1b           <= 8'd0;
            stream_active     <= 1'b0;
            stream_from_tx    <= 1'b0;
            stream_second     <= 1'b0;
            stream_finishing  <= 1'b0;
            stream_addr       <= 8'd0;
            stream_bit_idx    <= 4'd0;
            stream_bytes_left <= 8'd0;
            stream_rem        <= 8'd0;
            pin_out           <= 8'd0;
            pin_oe            <= 8'd0;
            sample_data       <= 8'd0;
            pc                <= 9'd0;
            running           <= 1'b1;
            halted            <= 1'b0;
        end else if (running) begin
            if (!tick_now) begin
                div_cnt <= div_cnt - 12'd1;
            end else begin
                div_cnt <= div_reload;

                if (pc_out_of_range) begin
                    stream_active  <= 1'b0;
                    running        <= 1'b0;
                    halted         <= 1'b1;
                    pin_oe         <= 8'd0;
                    hold_count     <= 12'd0;
                    sample_pending <= 1'b0;
                    wait_active    <= 1'b0;
                end else if (stream_active) begin
                    if (stream_rem != 8'd0) begin
                        stream_rem <= stream_rem - 8'd1;
                    end else begin
                        pin_out <= (pin_out & ~(pair_mask0 | pair_mask1)) |
                                   (stream_level[0] ? pair_mask0 : 8'd0) |
                                   (stream_level[1] ? pair_mask1 : 8'd0);
                        stream_rem    <= stream_phase_len;
                        stream_second <= !stream_second;
                        if (stream_second) begin
                            if (stream_last_bit) begin
                                stream_finishing <= 1'b1;
                            end else begin
                                stream_bit_idx <= stream_bit_idx + 4'd1;
                                if (stream_bit_idx[2:0] == 3'd7)
                                    stream_bytes_left <= stream_bytes_left - 8'd1;
                                if (!stream_from_tx && (stream_bit_idx == 4'd15))
                                    stream_addr <= stream_addr + 8'd1;
                            end
                        end
                    end
                    if (stream_complete) begin
                        stream_active <= 1'b0;
                        pc <= stream_from_tx ? (pc + 9'd1) : ({1'b0, stream_addr} + 9'd1);
                    end
                end else if (hold_count != 12'd0) begin
                    hold_count <= hold_count - 12'd1;
                    if (hold_count == 12'd1) begin
                        if (sample_pending)
                            sample_data <= pin_in & sample_mask;
                        sample_pending <= 1'b0;
                        pc <= pc + 9'd1;
                    end
                end else begin
                    case (opcode)
                        OP_SET_OUT: begin
                            pin_out    <= imm;
                            hold_count <= {8'd0, aux};
                            if (aux == 4'd0) pc <= pc + 9'd1;
                        end
                        OP_SET_OE: begin
                            pin_oe     <= imm;
                            hold_count <= {8'd0, aux};
                            if (aux == 4'd0) pc <= pc + 9'd1;
                        end
                        OP_SAMPLE: begin
                            sample_mask <= imm;
                            if (aux == 4'd0) begin
                                sample_data <= pin_in & imm;
                                pc <= pc + 9'd1;
                            end else begin
                                sample_pending <= 1'b1;
                                hold_count <= {8'd0, aux};
                            end
                        end
                        OP_DELAY: begin
                            hold_count <= {aux, imm};
                            if ({aux, imm} == 12'd0) pc <= pc + 9'd1;
                        end
                        OP_JMP_COND: begin
                            if (cond_met)
                                pc <= {1'b0, imm};
                            else
                                pc <= pc + 9'd1;
                        end
                        OP_SET_EXPECT: begin
                            expect_value <= imm;
                            hold_count   <= {8'd0, aux};
                            if (aux == 4'd0) pc <= pc + 9'd1;
                        end
                        OP_WAIT_MASK: begin
                            if (wait_matches) begin
                                wait_active <= 1'b0;
                                edge_ts     <= cycle_cnt;
                                pc          <= pc + 9'd1;
                            end else if (!wait_active) begin
                                wait_active <= 1'b1;
                                wait_count  <= aux;
                            end else if ((aux != 4'd0) && (wait_count == 4'd0)) begin
                                wait_active  <= 1'b0;
                                wait_timeout <= 1'b1;
                                pc           <= pc + 9'd1;
                            end else if (aux != 4'd0) begin
                                wait_count <= wait_count - 4'd1;
                            end
                        end
                        OP_FIFO_OP: begin
                            case (aux)
                                FIFO_LOAD_TX: begin
                                    if (!tx_empty && !tx_clear) begin
                                        tx_shift <= tx_mem[tx_rd_ptr];
                                        pc <= pc + 9'd1;
                                    end
                                end
                                FIFO_PUSH_RX: begin
                                    if (!rx_full && !rx_clear)
                                        pc <= pc + 9'd1;
                                end
                                FIFO_CLEAR_FLAGS: begin
                                    wait_timeout <= 1'b0;
                                    pc <= pc + 9'd1;
                                end
                                FIFO_SET_DIV_LO: begin
                                    div_reload[7:0] <= imm;
                                    div_cnt <= {div_reload[11:8], imm};
                                    pc <= pc + 9'd1;
                                end
                                FIFO_SET_DIV_HI: begin
                                    div_reload[11:8] <= imm[3:0];
                                    div_cnt <= {imm[3:0], div_reload[7:0]};
                                    pc <= pc + 9'd1;
                                end
                                FIFO_SET_SHIFT_CFG: begin
                                    shift_cfg <= imm[2:0];
                                    pc <= pc + 9'd1;
                                end
                                FIFO_SET_PIN_MASK: begin
                                    pin_mask <= imm;
                                    pc <= pc + 9'd1;
                                end
                                FIFO_MOV_TX_TO_RX: begin
                                    rx_shift <= tx_shift;
                                    pc <= pc + 9'd1;
                                end
                                FIFO_CAPTURE_TS_LO: begin
                                    rx_shift <= edge_ts[7:0];
                                    pc <= pc + 9'd1;
                                end
                                FIFO_CAPTURE_TS_HI: begin
                                    rx_shift <= edge_ts[15:8];
                                    pc <= pc + 9'd1;
                                end
                                FIFO_SET_EVT, FIFO_CLR_EVT: begin
                                    pc <= pc + 9'd1;
                                end
                                FIFO_WAIT_EVT: begin
                                    if ((evt_flags & imm[3:0]) == (imm[7:4] & imm[3:0]))
                                        pc <= pc + 9'd1;
                                end
                                FIFO_MOV_SAMPLE_RX: begin
                                    rx_shift <= sample_data;
                                    pc <= pc + 9'd1;
                                end
                                FIFO_MOV_RX_TO_TX: begin
                                    tx_shift <= rx_shift;
                                    pc <= pc + 9'd1;
                                end
                                FIFO_XOR_RX_IMM: begin
                                    rx_shift <= rx_shift ^ imm;
                                    pc <= pc + 9'd1;
                                end
                                default: pc <= pc + 9'd1;
                            endcase
                        end
                        OP_SHIFT_OUT: begin
                            if (shift_cfg[0])
                                tx_shift <= {tx_shift[6:0], 1'b0};
                            else
                                tx_shift <= {1'b0, tx_shift[7:1]};
                            if (shift_cfg[1]) begin
                                pin_out[data_pin] <= 1'b0;
                                pin_oe[data_pin]  <= !out_bit;
                            end else begin
                                pin_out[data_pin] <= out_bit;
                                pin_oe[data_pin]  <= 1'b1;
                            end
                            if (ss_en) begin
                                if (shift_cfg[2]) begin
                                    pin_out[ss_pin] <= 1'b0;
                                    pin_oe[ss_pin]  <= !ss_val;
                                end else begin
                                    pin_out[ss_pin] <= ss_val;
                                end
                            end
                            hold_count <= {8'd0, aux};
                            if (aux == 4'd0) pc <= pc + 9'd1;
                        end
                        OP_SHIFT_IN: begin
                            if (shift_cfg[0])
                                rx_shift <= {rx_shift[6:0], pin_in[data_pin]};
                            else
                                rx_shift <= {pin_in[data_pin], rx_shift[7:1]};
                            if (ss_en) begin
                                if (shift_cfg[2]) begin
                                    pin_out[ss_pin] <= 1'b0;
                                    pin_oe[ss_pin]  <= !ss_val;
                                end else begin
                                    pin_out[ss_pin] <= ss_val;
                                end
                            end
                            hold_count <= {8'd0, aux};
                            if (aux == 4'd0) pc <= pc + 9'd1;
                        end
                        OP_SET_LOOP: begin
                            if (aux[0])
                                loop1 <= imm;
                            else
                                loop0 <= imm;
                            pc <= pc + 9'd1;
                        end
                        OP_LOOP_JNZ: begin
                            if (aux[0]) begin
                                if (loop1 > 8'd1) begin
                                    loop1 <= loop1 - 8'd1;
                                    pc <= {1'b0, imm};
                                end else begin
                                    loop1 <= 8'd0;
                                    pc <= pc + 9'd1;
                                end
                            end else begin
                                if (loop0 > 8'd1) begin
                                    loop0 <= loop0 - 8'd1;
                                    pc <= {1'b0, imm};
                                end else begin
                                    loop0 <= 8'd0;
                                    pc <= pc + 9'd1;
                                end
                            end
                        end
                        OP_HOLD_PAIR: begin
                            pin_out <= (pin_out & ~(pair_mask0 | pair_mask1)) |
                                       (aux[0] ? pair_mask0 : 8'd0) |
                                       (aux[1] ? pair_mask1 : 8'd0);
                            hold_count <= {4'd0, imm};
                            if (imm == 8'd0) pc <= pc + 9'd1;
                        end
                        OP_SYM_CFG: begin
                            case (aux)
                                SYM_SELECT_PAIR: begin
                                    pair_pin0 <= imm[2:0];
                                    pair_pin1 <= imm[5:3];
                                end
                                SYM_LEVELS: sym_levels <= imm;
                                SYM_T0A:    sym_t0a <= imm;
                                SYM_T0B:    sym_t0b <= imm;
                                SYM_T1A:    sym_t1a <= imm;
                                SYM_T1B:    sym_t1b <= imm;
                                default:    begin end
                            endcase
                            pc <= pc + 9'd1;
                        end
                        OP_SYM_STREAM: begin
                            if ((aux == STREAM_INLINE) && (imm != 8'd0) &&
                                (stream_end <= {1'b0, program_words}) &&
                                (pair_pin0 != pair_pin1)) begin
                                stream_active     <= 1'b1;
                                stream_from_tx    <= 1'b0;
                                stream_second     <= 1'b0;
                                stream_finishing  <= 1'b0;
                                stream_addr       <= pc[7:0] + 8'd1;
                                stream_bit_idx    <= 4'd0;
                                stream_bytes_left <= imm;
                                stream_rem        <= 8'd0;
                            end else if ((aux == STREAM_TX_BYTE) &&
                                         (pair_pin0 != pair_pin1)) begin
                                stream_active     <= 1'b1;
                                stream_from_tx    <= 1'b1;
                                stream_second     <= 1'b0;
                                stream_finishing  <= 1'b0;
                                stream_addr       <= 8'd0;
                                stream_bit_idx    <= 4'd0;
                                stream_bytes_left <= 8'd1;
                                stream_rem        <= 8'd0;
                            end else begin
                                running <= 1'b0;
                                halted  <= 1'b1;
                                pin_oe  <= 8'd0;
                            end
                        end
                        OP_HALT: begin
                            running <= 1'b0;
                            halted  <= 1'b1;
                            pin_oe  <= 8'd0;
                        end
                        default: begin
                            running <= 1'b0;
                            halted  <= 1'b1;
                            pin_oe  <= 8'd0;
                        end
                    endcase
                end
            end
        end
    end

`ifdef FORMAL
    always @(*) begin
        assert (tx_count <= FIFO_DEPTH[FIFO_BITS:0]);
        assert (rx_count <= FIFO_DEPTH[FIFO_BITS:0]);
        assert (running || (pin_oe == 8'd0));
        assert (!(running && halted));
    end
`endif
endmodule
