"""Reserved held-out protocols implemented on the frozen v2 ISA without RTL changes.

1. ARM SWD (Serial Wire Debug) 32-bit read with bidirectional turnaround,
   autonomous conditional WAIT retry, FAULT abort, and 32-bit data + parity capture.
2. Bosch CAN 2.0A open-drain NRZ transmitter with dynamic 5-bit bit-stuffing
   computed in firmware across arbitrary TX FIFO payloads with zero bit-period jitter.
"""

from architecture.v2_isa import JmpCond
from software.v2_assembler import ProgramBuilder


def swd_read(
    request: int = 0xA5,
    *,
    swdio_pin: int = 0,
    swclk_pin: int = 1,
    half_ticks: int = 2,
    clocks_per_tick: int = 1,
) -> list[int]:
    """Autonomous ARM SWD 32-bit read with TRN, conditional WAIT retry, FAULT abort, and parity.

    RX FIFO output:
      - On OK: 4 data bytes (LSB-first 32-bit word) + 1 status byte (0x01 if parity==0, 0x81 if parity==1).
      - On FAULT / protocol error: 1 status byte (0xFF).
    """
    if not 0 <= request <= 0xFF:
        raise ValueError("SWD request must fit 8 bits")
    swdio, swclk = 1 << swdio_pin, 1 << swclk_pin
    b = ProgramBuilder()
    b.set_div(clocks_per_tick)
    b.set_shift_cfg(msb_first=False, open_drain=False, sideset_open_drain=False)
    b.set_pin_mask(swdio)

    b.label("attempt")
    # Load `request` into tx_shift (tx_shift is 0 on start and after 8 LSB shifts).
    b.mov_tx_to_rx()
    b.xor_rx(request)
    b.mov_rx_to_tx()

    # Drive 8-bit LSB-first SWD request.
    b.set_out(0)
    b.set_oe(swdio | swclk)
    b.set_loop(8, reg=0)
    b.label("req_loop")
    b.shift_out(swdio_pin, dur=half_ticks, clk_pin=swclk_pin, clk_val=0)
    b.shift_in(swdio_pin, dur=max(1, half_ticks - 1), clk_pin=swclk_pin, clk_val=1)
    b.loop_jnz("req_loop", reg=0)

    # 1-clock Turnaround (host releases SWDIO, clocks SWCLK low then high).
    b.set_out(0)
    b.set_oe(swclk, dur=half_ticks)
    b.set_out(swclk, dur=half_ticks)

    # ACK bit 0 (OK): clock low, clock high, sample SWDIO.
    b.set_out(0, dur=half_ticks)
    b.set_out(swclk, dur=1)
    b.sample(swdio, dur=max(1, half_ticks - 1))
    b.jmp("ack_ok_check", JmpCond.SAMPLE_NZ)

    # ACK[0] == 0 -> check ACK[1] (WAIT): clock low, clock high, sample SWDIO.
    b.set_out(0, dur=half_ticks)
    b.set_out(swclk, dur=1)
    b.sample(swdio, dur=max(1, half_ticks - 1))
    b.jmp("ack_wait_retry", JmpCond.SAMPLE_NZ)

    # Neither OK nor WAIT -> clock ACK[2] (FAULT), TRN, push 0xFF error byte, halt.
    b.set_out(0, dur=half_ticks)
    b.set_out(swclk, dur=half_ticks)
    b.set_out(0, dur=half_ticks)
    b.set_out(swclk, dur=half_ticks)
    b.mov_tx_to_rx()
    b.xor_rx(0xFF)
    b.push_rx()
    b.halt()

    # WAIT: clock ACK[2], 1-clock TRN back to host, then retry request autonomously!
    b.label("ack_wait_retry")
    b.set_out(0, dur=half_ticks)
    b.set_out(swclk, dur=half_ticks)
    b.set_out(0, dur=half_ticks)
    b.set_out(swclk, dur=half_ticks)
    b.jmp("attempt")

    # ACK[0] == 1 (OK): finish clocking ACK[1] and ACK[2].
    b.label("ack_ok_check")
    b.set_loop(2, reg=0)
    b.label("ack_tail")
    b.set_out(0, dur=half_ticks)
    b.set_out(swclk, dur=max(1, half_ticks - 1))
    b.loop_jnz("ack_tail", reg=0)

    # Read 32 data bits (4 bytes LSB-first) into RX FIFO.
    b.set_loop(4, reg=1)
    b.label("word_loop")
    b.set_loop(8, reg=0)
    b.label("data_loop")
    b.set_out(0, dur=half_ticks)
    b.shift_in(swdio_pin, dur=max(1, half_ticks - 1), clk_pin=swclk_pin, clk_val=1)
    b.loop_jnz("data_loop", reg=0)
    b.push_rx()
    b.loop_jnz("word_loop", reg=1)

    # Read 1 target parity bit + 1-clock TRN, push parity status byte (0x01 or 0x81).
    b.mov_tx_to_rx()
    b.set_out(0, dur=half_ticks)
    b.shift_in(swdio_pin, dur=half_ticks, clk_pin=swclk_pin, clk_val=1)
    b.xor_rx(0x01)
    b.push_rx()
    b.set_out(0, dur=half_ticks)
    b.set_out(swclk, dur=half_ticks)
    b.halt()
    return b.build()


def can_nrz_stuffed_tx(
    *,
    tx_pin: int = 0,
    clocks_per_tick: int = 5,
    bit_ticks: int = 10,
) -> list[int]:
    """Open-drain CAN 2.0A NRZ transmitter with zero-jitter dynamic 5-bit bit-stuffing.

    Default clocks_per_tick=5, bit_ticks=10 yields exactly 1.000 Mbit/s at 50 MHz.
    Emits SOF (dominant 0), every byte in TX FIFO (MSB-first) with dynamic complementary
    stuff bits after any run of 5 identical bits (including across byte boundaries),
    then 7 recessive EOF bits and halts.
    """
    if bit_ticks < 10:
        raise ValueError("bit_ticks must be >= 10 for zero-jitter byte-boundary equalization")
    tx_mask = 1 << tx_pin
    b = ProgramBuilder()
    b.set_div(clocks_per_tick)
    b.set_shift_cfg(msb_first=True, open_drain=True)
    b.set_out(0)
    b.set_oe(0, dur=bit_ticks)  # idle recessive (1)

    # SOF = dominant 0. Overhead before first shift_out = 5 ticks (set_loop + jmp + load_tx + set_loop + jmp).
    b.set_oe(tx_mask, dur=bit_ticks - 5)
    b.set_loop(4, reg=1)

    # --- State A: last bit was DOMINANT (0) ---
    b.label("next_byte_last0")
    b.jmp("eof", JmpCond.TX_EMPTY)
    b.load_tx()
    b.set_loop(8, reg=0)
    b.label("bit_last0")
    b.jmp("send1_from0", JmpCond.OUT_BIT_ONE)
    # Emit 0 after 0:
    b.shift_out(tx_pin, dur=bit_ticks - 7)
    b.loop_jnz("continue_last0", reg=1)
    # 5 consecutive 0s -> finish 5th bit (6 ticks left), emit stuff bit '1' (recessive), go to State B!
    b.delay(6)
    b.set_oe(0, dur=bit_ticks - 7)
    b.set_loop(4, reg=1)
    b.loop_jnz("intra_to_last1", reg=0)
    b.jmp("next_byte_last1")

    b.label("continue_last0")
    b.loop_jnz("intra_to_last0", reg=0)
    b.jmp("next_byte_last0")

    b.label("send1_from0")
    b.shift_out(tx_pin, dur=bit_ticks - 7)
    b.set_loop(4, reg=1)
    b.loop_jnz("intra_to_last1", reg=0)
    b.jmp("next_byte_last1")

    # Equalize intra-byte loop path (+3 delay + 1 jmp = +4) to match byte-boundary path.
    b.label("intra_to_last0")
    b.delay(3)
    b.jmp("bit_last0")

    # --- State B: last bit was RECESSIVE (1) ---
    b.label("next_byte_last1")
    b.jmp("eof", JmpCond.TX_EMPTY)
    b.load_tx()
    b.set_loop(8, reg=0)
    b.label("bit_last1")
    b.jmp("send1_from1", JmpCond.OUT_BIT_ONE)
    # Emit 0 after 1:
    b.shift_out(tx_pin, dur=bit_ticks - 7)
    b.set_loop(4, reg=1)
    b.loop_jnz("intra_to_last0", reg=0)
    b.jmp("next_byte_last0")

    b.label("send1_from1")
    # Emit 1 after 1:
    b.shift_out(tx_pin, dur=bit_ticks - 7)
    b.loop_jnz("continue_last1", reg=1)
    # 5 consecutive 1s -> finish 5th bit (6 ticks left), emit stuff bit '0' (dominant), go to State A!
    b.delay(6)
    b.set_oe(tx_mask, dur=bit_ticks - 7)
    b.set_loop(4, reg=1)
    b.loop_jnz("intra_to_last0", reg=0)
    b.jmp("next_byte_last0")

    b.label("continue_last1")
    b.loop_jnz("intra_to_last1", reg=0)
    b.jmp("next_byte_last1")

    b.label("intra_to_last1")
    b.delay(3)
    b.jmp("bit_last1")

    # EOF: finish last bit's 3 remaining ticks, then emit 7 recessive bits.
    b.label("eof")
    b.delay(3)
    b.set_oe(0)
    b.delay(7 * bit_ticks)
    b.halt()
    return b.build()


def ps2_rx_v2(clk_pin: int = 0, data_pin: int = 1) -> list[int]:
    """Held-out PS/2 keyboard/mouse device-to-host receiver on frozen v2 RTL.

    Receives an 11-bit PS/2 frame on falling edges of clk_pin:
      Start(0) + 8 data bits LSB-first + Odd Parity + Stop(1).
    Pushes the decoded scancode byte to RX FIFO ONLY when start, odd parity,
    and stop bits are all valid; otherwise leaves RX FIFO empty and halts.
    Uses 32 words (fits inside a single 32-word tile bank!).
    """
    clk_mask = 1 << clk_pin
    data_mask = 1 << data_pin
    b = ProgramBuilder()
    b.set_oe(0)
    b.set_shift_cfg(msb_first=False, open_drain=False)

    # Start bit on first falling clock edge: must be 0.
    b.set_expect(clk_mask)
    b.wait_mask(clk_mask)
    b.set_expect(0)
    b.wait_mask(clk_mask)
    b.sample(data_mask)
    b.jmp("done", JmpCond.SAMPLE_NZ)

    # 8 data bits LSB-first on subsequent falling clock edges.
    b.set_loop(8, reg=0)
    b.label("bit_loop")
    b.set_expect(clk_mask)
    b.wait_mask(clk_mask)
    b.set_expect(0)
    b.wait_mask(clk_mask)
    b.shift_in(data_pin)
    b.loop_jnz("bit_loop", reg=0)

    # Odd parity bit on 10th falling edge:
    # If rx_shift already has odd parity, parity bit must be 0; else must be 1.
    b.set_expect(clk_mask)
    b.wait_mask(clk_mask)
    b.set_expect(0)
    b.wait_mask(clk_mask)
    b.sample(data_mask)
    b.jmp("need_par0", JmpCond.RX_PARITY_ODD)
    b.jmp("done", JmpCond.SAMPLE_Z)
    b.jmp("check_stop")

    b.label("need_par0")
    b.jmp("done", JmpCond.SAMPLE_NZ)

    # Stop bit on 11th falling edge: must be 1.
    b.label("check_stop")
    b.set_expect(clk_mask)
    b.wait_mask(clk_mask)
    b.set_expect(0)
    b.wait_mask(clk_mask)
    b.sample(data_mask)
    b.jmp("done", JmpCond.SAMPLE_Z)
    b.push_rx()

    b.label("done")
    b.halt()
    return b.build()


def onewire_reset_write_read(
    *,
    dq_pin: int = 0,
    clocks_per_tick: int = 1,
    reset_low_ticks: int = 48,
    presence_wait_ticks: int = 7,
    recovery_ticks: int = 41,
    slot_low_ticks: int = 1,
    slot_hold_ticks: int = 6,
    slot_rec_ticks: int = 2,
    read_sample_ticks: int = 2,
) -> list[int]:
    """Held-out 1-Wire open-drain reset/presence + 1-byte write + 1-byte read (frozen v2 ISA).

    RX FIFO output:
      - byte 0: raw sampled DQ mask during presence window (0x00 if target pulled low)
      - byte 1: byte read LSB-first from target (only if a TX byte was queued)
    """
    dq = 1 << dq_pin
    b = ProgramBuilder()
    b.set_div(clocks_per_tick)
    b.set_shift_cfg(msb_first=False, open_drain=True)

    # Open-drain bus: output latch stays 0; OE=1 pulls low, OE=0 releases to pull-up.
    b.set_out(0)
    b.set_oe(dq)
    b.delay(reset_low_ticks)
    b.set_oe(0)
    b.delay(presence_wait_ticks)
    b.sample(dq)
    b.mov_sample_to_rx()
    b.push_rx()
    b.delay(recovery_ticks)

    # If TX FIFO is empty, stop after presence detect.
    b.jmp("done", JmpCond.TX_EMPTY)
    b.load_tx()

    # Write 8 bits LSB-first (open-drain shift_out: 0 drives low, 1 releases high).
    b.set_loop(8, reg=0)
    b.label("wr_loop")
    b.set_oe(dq, dur=slot_low_ticks)
    b.shift_out(dq_pin, dur=slot_hold_ticks)
    b.set_oe(0, dur=slot_rec_ticks)
    b.loop_jnz("wr_loop", reg=0)

    # Read 8 bits LSB-first.
    b.set_loop(8, reg=0)
    b.label("rd_loop")
    b.set_oe(dq, dur=slot_low_ticks)
    b.set_oe(0, dur=read_sample_ticks)
    b.shift_in(dq_pin, dur=slot_hold_ticks)
    b.delay(slot_rec_ticks)
    b.loop_jnz("rd_loop", reg=0)
    b.push_rx()

    b.label("done")
    b.set_oe(0)
    b.halt()
    return b.build()


def jtag_read_idcode(
    *,
    tck_pin: int = 0,
    tms_pin: int = 1,
    tdi_pin: int = 2,
    tdo_pin: int = 3,
    clocks_per_tick: int = 1,
    half_ticks: int = 2,
) -> list[int]:
    """Held-out IEEE 1149.1 JTAG TAP IDCODE reader on the frozen v2 ISA.

    Walks: Test-Logic-Reset (5x TMS=1) -> Run-Test/Idle (0) -> Select-DR-Scan (1)
    -> Capture-DR (0) -> Shift-DR (0), captures 32 bits LSB-first from TDO into
    4 RX FIFO bytes, then returns through Exit1-DR (1) -> Update-DR (1) -> Run-Test/Idle (0).
    """
    tck, tms, tdi = 1 << tck_pin, 1 << tms_pin, 1 << tdi_pin
    b = ProgramBuilder()
    b.set_div(clocks_per_tick)
    b.set_shift_cfg(msb_first=False, open_drain=False, sideset_open_drain=False)
    b.set_out(0)
    b.set_oe(tck | tms | tdi)

    def tms_pulse(val: int) -> None:
        base = tms if val else 0
        b.set_out(base, dur=half_ticks)
        b.set_out(base | tck, dur=half_ticks)

    # 5 clocks TMS=1 guarantees Test-Logic-Reset (IEEE 1149.1 selects IDCODE).
    b.set_loop(5, reg=0)
    b.label("tlr_loop")
    b.set_out(tms, dur=half_ticks)
    b.set_out(tms | tck, dur=max(1, half_ticks - 1))
    b.loop_jnz("tlr_loop", reg=0)

    # Navigate TLR -> RTI -> Select-DR-Scan -> Capture-DR -> Shift-DR.
    for bit in (0, 1, 0, 0):
        tms_pulse(bit)

    # Shift in 31 bits LSB-first with TMS=0 (stays in Shift-DR), then the 32nd bit
    # with TMS=1 to transition cleanly Shift-DR -> Exit1-DR (exact IEEE 1149.1).
    b.set_loop(3, reg=1)
    b.label("byte_loop")
    b.set_loop(8, reg=0)
    b.label("bit_loop")
    b.set_out(0, dur=half_ticks)
    b.shift_in(tdo_pin, dur=max(1, half_ticks - 1), clk_pin=tck_pin, clk_val=1)
    b.loop_jnz("bit_loop", reg=0)
    b.push_rx()
    b.loop_jnz("byte_loop", reg=1)

    b.set_loop(7, reg=0)
    b.label("last_byte_loop")
    b.set_out(0, dur=half_ticks)
    b.shift_in(tdo_pin, dur=max(1, half_ticks - 1), clk_pin=tck_pin, clk_val=1)
    b.loop_jnz("last_byte_loop", reg=0)
    # 32nd bit sampled on rising TCK while TMS=1 moves Shift-DR -> Exit1-DR.
    b.set_out(tms, dur=half_ticks)
    b.shift_in(tdo_pin, dur=half_ticks, clk_pin=tck_pin, clk_val=1)
    b.push_rx()

    # Exit1-DR -> Update-DR -> Run-Test/Idle, then release pins.
    for bit in (1, 0):
        tms_pulse(bit)
    b.set_oe(0)
    b.halt()
    return b.build()
