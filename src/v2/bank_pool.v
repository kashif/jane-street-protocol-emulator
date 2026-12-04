/* Copyright (c) 2026 Kashif Rasul — SPDX-License-Identifier: Apache-2.0 */
`default_nettype none

// Elastic 4 x 64 x 16-bit (256-word) program memory bank pool.
// Supports four concurrent 64-word tiles, two 128-word tiles (T0+T2),
// or one 256-word super-tile (T0) with zero multi-port storage overhead.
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
    input  wire [5:0]  t1_addr,
    input  wire [6:0]  t2_addr,
    input  wire [5:0]  t3_addr,
    output wire [15:0] t0_insn,
    output wire [15:0] t1_insn,
    output wire [15:0] t2_insn,
    output wire [15:0] t3_insn
);
    reg [15:0] bank0 [0:63];
    reg [15:0] bank1 [0:63];
    reg [15:0] bank2 [0:63];
    reg [15:0] bank3 [0:63];

    always @(posedge clk) begin
        if (wr_en) begin
            case (wr_bank)
                2'd0: bank0[wr_addr] <= wr_data;
                2'd1: bank1[wr_addr] <= wr_data;
                2'd2: bank2[wr_addr] <= wr_data;
                2'd3: bank3[wr_addr] <= wr_data;
            endcase
        end
    end

    wire [5:0] b0_raddr = t0_addr[5:0];
    wire [5:0] b1_raddr = t0_uses_b1 ? t0_addr[5:0] : t1_addr;
    wire [5:0] b2_raddr = t0_uses_b2 ? t0_addr[5:0] : t2_addr[5:0];
    wire [5:0] b3_raddr = t0_uses_b3 ? t0_addr[5:0] :
                          t2_uses_b3 ? t2_addr[5:0] : t3_addr;

    wire [15:0] b0_rd = bank0[b0_raddr];
    wire [15:0] b1_rd = bank1[b1_raddr];
    wire [15:0] b2_rd = bank2[b2_raddr];
    wire [15:0] b3_rd = bank3[b3_raddr];

    assign t0_insn = (t0_addr[7:6] == 2'd0) ? b0_rd :
                     (t0_addr[7:6] == 2'd1) ? b1_rd :
                     (t0_addr[7:6] == 2'd2) ? b2_rd : b3_rd;
    assign t1_insn = b1_rd;
    assign t2_insn = t2_addr[6] ? b3_rd : b2_rd;
    assign t3_insn = b3_rd;
endmodule
