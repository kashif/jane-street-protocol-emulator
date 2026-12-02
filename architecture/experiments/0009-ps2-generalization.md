# Experiment 0009: held-out PS/2 keyboard RX

The timed-pin RTL snapshot from experiment 0008 was frozen before the
workload was implemented. The receiver uses 20 words of the existing
ISA, including masked waits, loops, shifting and RX FIFO operations.
The host uploads it through SPI before the keyboard starts sending.

The independently timed cocotb keyboard varies edge spacing and
system-clock phase. The receiver leaves both lines released and captures
all 11 bits into two RX FIFO entries. Host software checks start, stop
and odd parity before returning a scan byte.
All five cases pass in RTL and in functional simulation of the IHP-routed
timed-pin netlist.

| Case | Expected observation |
|---|---|
| Valid frames | Recover scan bytes 0x1C and 0x83 |
| Flipped parity | Reject in software |
| High start bit | Reject in software |
| Low stop bit | Reject in software |

This experiment covers one device-to-host frame at a time. It omits host
transmit, continuous reception and a missing-clock timeout. Simulation
checks digital phase variation. Hardware clock-domain crossing and
electrical validation remain separate checks.

[Digilent PS/2 timing and frame reference](https://digilent.com/reference/_media/pmod%3Apmod%3ApmodPS2_rm.pdf)
