/* Copyright (c) 2026 Kashif Rasul — SPDX-License-Identifier: Apache-2.0 */
`default_nettype none

// Receive-only, single-clock-domain MSB-first Mode-0 SPI front end
// (natively compatible with RP2350 PL022 hardware SPI).
// Frames are 32 bits, sampled on synchronized SCLK rising edges while CS is low,
// and accepted when CS rises with exactly 32 clocks observed.
module host_spi_msb (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        mosi,
    input  wire        cs,
    input  wire        sclk,
    output reg  [31:0] frame_data,
    output reg         frame_valid
);
    reg [2:0]  mosi_sync;
    reg [2:0]  cs_sync;
    reg [2:0]  sclk_sync;
    reg        sclk_d;
    reg [31:0] shift_reg;
    reg [5:0]  bit_count;

    wire sclk_rise = sclk_sync[2] && !sclk_d;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mosi_sync   <= 3'd0;
            cs_sync     <= 3'b111;
            sclk_sync   <= 3'd0;
            sclk_d      <= 1'b0;
            shift_reg   <= 32'd0;
            bit_count   <= 6'd0;
            frame_data  <= 32'd0;
            frame_valid <= 1'b0;
        end else begin
            mosi_sync   <= {mosi_sync[1:0], mosi};
            cs_sync     <= {cs_sync[1:0], cs};
            sclk_sync   <= {sclk_sync[1:0], sclk};
            sclk_d      <= sclk_sync[2];
            frame_valid <= 1'b0;

            if (cs_sync[2]) begin
                if (bit_count == 6'd32) begin
                    frame_data  <= shift_reg;
                    frame_valid <= 1'b1;
                end
                bit_count <= 6'd0;
            end else if (sclk_rise && (bit_count < 6'd33)) begin
                if (bit_count < 6'd32)
                    shift_reg <= {shift_reg[30:0], mosi_sync[2]};
                bit_count <= bit_count + 6'd1;
            end
        end
    end
endmodule
