# Host software

The protocol_engine.py module is the shared authority for the provisional
16-bit instruction encoding and 32-bit host commands. The examples.py module
provides initial UART, SPI mode-0 and I2C workload programs.

The host interface receives 32-bit SPI frames least-significant bit first.
Configure a hardware SPI controller for LSB-first operation and transmit the
four bytes returned by frame_bytes_lsb_first, or use frame_bits_lsb_first with
a bit-banged transport.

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
