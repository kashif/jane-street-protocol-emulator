`default_nettype none
`timescale 1ns / 1ps

module tb_v2 ();
    initial begin
        $dumpfile("tb_v2.fst");
        $dumpvars(0, tb_v2);
        #1;
    end

    reg        clk;
    reg        rst_n;
    reg        ena;
    reg  [7:0] ui_in;
    reg  [7:0] uio_in;
    wire [7:0] uo_out;
    wire [7:0] uio_out;
    wire [7:0] uio_oe;

    tt_um_kashif_protocol_emulator_v2 dut (
        .ui_in  (ui_in),
        .uo_out (uo_out),
        .uio_in (uio_in),
        .uio_out(uio_out),
        .uio_oe (uio_oe),
        .ena    (ena),
        .clk    (clk),
        .rst_n  (rst_n)
    );

`ifndef GL_TEST
    // Direct standalone tile + 256-word memory for cycle-accurate differential fuzzing.
    reg        t_prog_we;
    reg  [7:0] t_prog_addr;
    reg [15:0] t_prog_data;
    reg        t_start;
    reg        t_stop;
    reg        t_abort;
    reg  [8:0] t_program_words;
    reg  [7:0] t_pin_in;
    reg [15:0] t_cycle_cnt;
    reg  [3:0] t_evt_flags;
    wire [3:0] t_evt_set, t_evt_clr;
    reg        t_tx_we;
    reg  [7:0] t_tx_data;
    reg        t_rx_pop;
    reg        t_tx_clr;
    reg        t_rx_clr;
    wire [7:0] t_rx_data;
    wire       t_tx_empty, t_tx_full, t_rx_empty, t_rx_full;
    wire [7:0] t_pin_out, t_pin_oe, t_sample_data;
    wire [8:0] t_pc;
    wire       t_running, t_halted, t_timeout;
    wire [7:0] t_fetch_addr;

    reg [15:0] solo_imem [0:255];
    always @(posedge clk) begin
        if (t_prog_we)
            solo_imem[t_prog_addr] <= t_prog_data;
    end
    wire [15:0] t_fetch_insn = solo_imem[t_fetch_addr];

    tile_engine u_solo (
        .clk(clk), .rst_n(rst_n),
        .fetch_addr(t_fetch_addr), .fetch_insn(t_fetch_insn),
        .start(t_start), .stop_execution(t_stop), .abort_execution(t_abort),
        .program_words(t_program_words), .pin_in(t_pin_in),
        .cycle_cnt(t_cycle_cnt), .evt_flags(t_evt_flags),
        .evt_set_pulse(t_evt_set), .evt_clr_pulse(t_evt_clr),
        .host_tx_we(t_tx_we), .host_tx_data(t_tx_data),
        .host_rx_pop(t_rx_pop), .tx_clear(t_tx_clr), .rx_clear(t_rx_clr),
        .host_rx_data(t_rx_data),
        .tx_empty(t_tx_empty), .tx_full(t_tx_full),
        .rx_empty(t_rx_empty), .rx_full(t_rx_full),
        .pin_out(t_pin_out), .pin_oe(t_pin_oe), .sample_data(t_sample_data),
        .pc(t_pc), .running(t_running), .halted(t_halted), .wait_timeout(t_timeout)
    );
`endif
endmodule
