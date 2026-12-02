# Experiment 0010: low-speed USB digital transmit

The stretch goal was an isolated, preloaded transmit waveform at a 50 MHz
system clock. The same ISA drives D+ and D− together with SET_OUT. The
assembler generates the low-speed SYNC sequence, NRZI symbols and end of
packet. It rounds symbol boundaries to the closest system-clock tick,
giving 33- or 34-clock symbols at a nominal 1.5 Mbit/s.

| Workload | Instruction words | Result |
|---|---:|---|
| ACK handshake | 52 | Independent RTL decoder recovered PID 0xD2 |
| NAK handshake | 52 | Independent RTL decoder recovered PID 0x5A |
| DATA0, all 256 one-byte payload values | 84–114 | Every literal program exceeds 64 words |

Both handshakes pass in RTL and in functional simulation of the routed
timed-pin netlist. They drive 633 clocks from the first SYNC edge through
the final J symbol, then release the pin pair. The observer checks each
symbol, the PID complement and two bit intervals of SE0 followed by J. The
128-word cycle-model control also decodes a stuffed 0xFF DATA0 packet,
including its CRC.

The result covers digital transmit timing in simulation. Electrical
compliance, receive, packet turnaround and enumeration remain untested.
The next USB experiment can compare a longer multi-pin hold instruction
with packed timed symbols, using the DATA0 size distribution as a target.
The timed-pin sign-off candidate remains separate from this study.

[USB-IF USB 2.0 base specification](https://www.usb.org/document-library/usb-20-specification)
