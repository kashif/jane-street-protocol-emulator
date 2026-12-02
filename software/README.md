# Host software

The protocol_engine.py module is the shared authority for the provisional
16-bit instruction encoding and 32-bit host commands. The examples.py module
provides initial UART, SPI mode-0 and I2C workload programs.

The host interface receives 32-bit SPI frames least-significant bit first.
Configure a hardware SPI controller for LSB-first operation and transmit the
four bytes returned by frame_bytes_lsb_first in one CS-low transaction, or use
frame_bits_lsb_first with a bit-banged transport. Release CS to accept the
frame and keep it high for at least four system clocks between transactions.

Example:

    from software.examples import uart_tx
    from software.protocol_engine import ProtocolEngineHost

    host = ProtocolEngineHost(send_frame)
    host.load_program(uart_tx(0xA5))
    host.start()

The send_frame callback is board-specific and receives one unsigned 32-bit
integer.

load_program sends LOAD_BEGIN, contiguous PROGRAM frames and LOAD_COMMIT as one
logical transaction. The hardware ignores START until that transaction commits
successfully.

The [held-out examples](held_out.py) add a standard-speed 1-Wire read slot,
JTAG data-register scans and WS2812B-V5/W pulse generation at 50 MHz. Pass
their instruction lists to the same `load_program` method. JTAG assigns
`uio[0:3]` to TCK, TMS, TDI and TDO respectively. The other examples use
`uio[0]`. The [experiment log](../architecture/experiments/0007-held-out-protocols.md)
lists the tested transactions and program-size limits.

`software.ps2.receive_frame()` assembles a one-frame PS/2 keyboard receiver
with data on `uio[0]` and clock on `uio[1]`. Load it through the same SPI
interface. After halt, read and pop the two RX entries in order and pass
them to `software.ps2.decode_frame()` to check framing and parity.

The low-speed USB transmit experiment assembles ACK and NAK with
`software.usb_ls.handshake()`. For a timed-pair build, use
`software.usb_ls.data0_timed_pair(byte)` to assemble a one-byte DATA0
waveform at 50 MHz. The examples expose digital D+ and D− on `uio[0]`
and `uio[1]` for simulation.

`software.ethernet_10bt.preamble_sfd()` assembles an 11-word 10 Mbit/s
Manchester preamble and delimiter. Select 40 or 50 MHz to match the
simulation clock. The complementary logic-level pair uses `uio[0:1]`.
See [experiment 0012](../architecture/experiments/0012-ethernet-10bt.md)
for the complete-frame model and the current memory limit.

The opt-in symbol-stream build adds
`software.ethernet_10bt.minimum_frame_program(payload, clock_mhz=50)`.
It packs a complete Ethernet transmit example with a 46-byte payload.
`software.symbol_stream.symbol_stream()` exposes the same hardware for
other two-phase line codes. Assign the pair's output enables in the program,
then select the pins, packed data and two (level, clocks) phases for each bit
value. The serializer continues at the first instruction after the packed
words.

`software.stream_examples.ws2812b_stream_pixel(grb)` configures the same
serializer for a three-channel WS2812B pixel at 50 MHz.
