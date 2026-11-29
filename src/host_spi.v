/* Copyright (c) 2026 Kashif Rasul — SPDX-License-Identifier: Apache-2.0 */
`default_nettype none

// Receive-only, single-clock-domain SPI front end. Frames are 32 bits,
// LSB-first, sampled on synchronized SCLK rising edges while CS is low.
module host_spi (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        mosi,
    input  wire        cs,
    input  wire        sclk,
    output reg  [31:0] frame_data,
    output reg         frame_valid
);
    reg [2:0] mosi_sync;
    reg [2:0] cs_sync;
    reg [2:0] sclk_sync;
    reg       sclk_d;
    reg [31:0] shift_reg;
    reg [5:0] bit_count;

    wire sclk_rise = sclk_sync[2] && !sclk_d;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mosi_sync <= 0;
            cs_sync <= 3'b111;
            sclk_sync <= 0;
            sclk_d <= 0;
            shift_reg <= 0;
            bit_count <= 0;
            frame_data <= 0;
            frame_valid <= 0;
        end else begin
            mosi_sync <= {mosi_sync[1:0], mosi};
            cs_sync <= {cs_sync[1:0], cs};
            sclk_sync <= {sclk_sync[1:0], sclk};
            sclk_d <= sclk_sync[2];
            frame_valid <= 0;

            if (cs_sync[2]) begin
                bit_count <= 0;
            end else if (sclk_rise) begin
                shift_reg <= {mosi_sync[2], shift_reg[31:1]};
                if (bit_count == 31) begin
                    frame_data <= {mosi_sync[2], shift_reg[31:1]};
                    frame_valid <= 1;
                    bit_count <= 0;
                end else begin
                    bit_count <= bit_count + 1'b1;
                end
            end
        end
    end
endmodule
