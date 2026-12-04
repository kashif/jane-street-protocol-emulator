/* Copyright (c) 2026 Kashif Rasul — SPDX-License-Identifier: Apache-2.0 */
`default_nettype none

// Elastic 192-word (64 + 32 + 64 + 32) program memory bank pool right-sized
// for clean <=60% CMOS5L 8x4 utilization on Metal4.
//   B0 (64w): T0 [0..63]
//   B1 (32w): T1 [0..31], or borrowed by T0 [64..95]
//   B2 (64w): T2 [0..63], or borrowed by T0 [96..159]
//   B3 (32w): T3 [0..31], or borrowed by T2 [64..95], or borrowed by T0 [160..191]
module bank_pool (
    input  wire        clk,
    input  wire        wr_en,
    input  wire [1:0]  wr_bank,
    input  wire [5:0]  wr_addr,
    input  wire [15:0] wr_data,
    input  wire        t0_uses_b1,
    input  wire        t0_uses_b2,
    input  wire        t0_uses_b3,
    input  wire        t2_uses_b3,
    input  wire [7:0]  t0_addr,
    input  wire [4:0]  t1_addr,
    input  wire [6:0]  t2_addr,
    input  wire [4:0]  t3_addr,
    output wire [15:0] t0_insn,
    output wire [15:0] t1_insn,
    output wire [15:0] t2_insn,
    output wire [15:0] t3_insn
);
    reg [15:0] bank0 [0:63];
    reg [15:0] bank1 [0:31];
    reg [15:0] bank2 [0:63];
    reg [15:0] bank3 [0:31];

    always @(posedge clk) begin
        if (wr_en) begin
            case (wr_bank)
                2'd0: bank0[wr_addr]      <= wr_data;
                2'd1: bank1[wr_addr[4:0]] <= wr_data;
                2'd2: bank2[wr_addr]      <= wr_data;
                2'd3: bank3[wr_addr[4:0]] <= wr_data;
            endcase
        end
    end

    // Map T0 linear address 0..191 into bank-local addresses:
    //   [0..63]    -> B0[addr[5:0]]
    //   [64..95]   -> B1[addr[4:0]]
    //   [96..159]  -> B2[addr[5:0] - 32]   (96 == 64 + 32)
    //   [160..191] -> B3[addr[4:0]]        (160 == 5 * 32)
    wire [5:0] t0_off_b2 = t0_addr[5:0] - 6'd32;

    wire [5:0] b0_raddr = t0_addr[5:0];
    wire [4:0] b1_raddr = t0_uses_b1 ? t0_addr[4:0] : t1_addr;
    wire [5:0] b2_raddr = t0_uses_b2 ? t0_off_b2 : t2_addr[5:0];
    wire [4:0] b3_raddr = t0_uses_b3 ? t0_addr[4:0] :
                          t2_uses_b3 ? t2_addr[4:0] : t3_addr;

    wire [15:0] b0_rd = bank0[b0_raddr];
    wire [15:0] b1_rd = bank1[b1_raddr];
    wire [15:0] b2_rd = bank2[b2_raddr];
    wire [15:0] b3_rd = bank3[b3_raddr];

    assign t0_insn = (t0_addr < 8'd64)  ? b0_rd :
                     (t0_addr < 8'd96)  ? b1_rd :
                     (t0_addr < 8'd160) ? b2_rd : b3_rd;
    assign t1_insn = b1_rd;
    assign t2_insn = t2_addr[6] ? b3_rd : b2_rd;
    assign t3_insn = b3_rd;
endmodule
