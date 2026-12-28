`default_nettype none
`timescale 1ns / 1ps

module pio_tb;
    reg clk;
    reg rst_n;
    reg prog_we;
    reg [5:0] prog_addr;
    reg [15:0] prog_data;
    reg start;
    reg stop_execution;
    reg abort_execution;
    reg [6:0] program_words;
    reg [7:0] pin_in;
    reg host_tx_we;
    reg [7:0] host_tx_data;
    reg host_rx_pop;
    reg tx_clear;
    reg rx_clear;
    wire [7:0] host_rx_data;
    wire tx_empty, tx_full, rx_empty, rx_full;
    wire [7:0] pin_out;
    wire [7:0] pin_oe;
    wire [7:0] sample_data;
    wire [6:0] pc;
    wire running;
    wire halted;
    wire wait_timeout;

    initial begin
        $dumpfile("pio_tb.fst");
        $dumpvars(0, pio_tb);
    end

    pio_engine dut (
        .clk(clk), .rst_n(rst_n),
        .prog_we(prog_we), .prog_addr(prog_addr), .prog_data(prog_data),
        .start(start), .stop_execution(stop_execution),
        .abort_execution(abort_execution), .pin_in(pin_in),
        .program_words(program_words),
        .host_tx_we(host_tx_we), .host_tx_data(host_tx_data),
        .host_rx_pop(host_rx_pop), .host_rx_data(host_rx_data),
        .tx_clear(tx_clear), .rx_clear(rx_clear),
        .tx_empty(tx_empty), .tx_full(tx_full),
        .rx_empty(rx_empty), .rx_full(rx_full),
        .pin_out(pin_out), .pin_oe(pin_oe), .sample_data(sample_data),
        .pc(pc), .running(running), .halted(halted),
        .wait_timeout(wait_timeout)
    );
endmodule
