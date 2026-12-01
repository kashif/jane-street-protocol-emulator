# Experiment 0007: held-out protocols on one RTL snapshot

The provisional 16-bit ISA and the RTL used in experiment 0006 were held
fixed. Each example was assembled in Python, uploaded through the public
SPI loader and exercised at a 50 MHz system clock. The cocotb observers
resolve the bus or decode output pins independently of the PIO model.
All six held-out cases passed in RTL and in functional simulation of the
IHP-routed netlist from experiment 0006.

| Workload | Program words | Measured result |
|---|---:|---|
| 1-Wire read slot | 17 | 2 µs controller low pulse, 70 µs slot, both replies read back |
| JTAG 8-bit DR scan | 51 | Arbitrary TDI and independent TDO, with TAP reset, update and return to idle |
| JTAG 32-bit DR scan | 53 | Fixed-low TDI and 32 bits of TDO read back through four RX FIFO entries |
| WS2812B-V5/W test byte | 48 | 300/640 ns high pulses, 1.26 µs bit period and over 300 µs final low |
| WS2812B-V5/W equal-channel pixel | 50 | All 24 GRB bits decoded using a repeated-byte loop |

The PIO model places the 1-Wire sample 12 µs after slot start. The
standalone slot assumes a target is ready to respond. It omits reset,
presence detection and ROM commands.

The literal 32-bit JTAG full-duplex example takes 126 words with the
current generator. The literal WS2812B example with three distinct color
bytes takes 112 words. Both exceed the 64-word loader limit, and the host
tests check rejection. These are limits of the measured generators. A
future candidate could compare code compression, longer per-instruction
holds, or an operation that combines pin updates with serial shifting.
Use code size and waveform timing on these same cases to judge the result.

Protocol references:

- [DS18B20 standard-speed slots](https://www.analog.com/media/en/technical-documentation/data-sheets/ds18b20.pdf)
- [AMD JTAG TAP states](https://docs.amd.com/r/en-US/ug570-ultrascale-configuration/TAP-Controller-and-Architecture)
- [Worldsemi WS2812B-V5/W timing and GRB order](https://www.world-semi.com/web/userfiles/productfile/WS2812B_V5WDatasheet_V6.1_EN.pdf)
