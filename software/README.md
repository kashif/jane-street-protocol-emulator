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
