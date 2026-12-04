# Experiment 0013: programmable symbol stream

The full minimum-frame Ethernet study hit both instruction capacity and
host bandwidth limits. The opt-in symbol stream reuses the 64×16-bit
instruction store to hold a small program and packed data. The stream
instruction reads the bytes LSB first and skips the inline data at completion.
The host can preload the complete packet through the existing SPI loader.

The operation has two chosen pins, four programmable two-bit output values,
and two durations for each input bit value. Durations range from 1 to 256
system clocks. Manchester is one software configuration. The engine can
also express non-Manchester symbols with different durations and arbitrary
two-pin levels. Other pin latches and output enables retain their values.

| Encoding | Meaning |
|---|---|
| E8xx | Select the two pins |
| E2xx | Four packed two-bit levels, from zero's first phase to one's second phase |
| E9xx–ECxx | Corresponding phase lengths, stored as clocks minus one |
| E3xx | Stream the specified byte count from successive little-endian packed words |

The stream rejects zero length, out-of-bounds data and duplicate pins.
Commit length covers the instructions and inline words. Reset and a replacement
load abort the stream. The variant reassigns two NOP encodings, with DELAY
available for no-op holds.

## Digital results

A 64-byte MAC test frame with varied data and FCS fits in **51 words**,
including program setup, 36 packed words for the 72 transmitted bytes,
a positive digital trailer and an idle interval. The independent receiver
reconstructs the preamble, delimiter, header, payload and FCS through the
normal RTL and host SPI path. At 40 MHz the bit midpoint is 50 ns. At
50 MHz it is 60 ns. Both use a 100 ns bit cell.

An independent non-Manchester test uses all four output levels, unequal phase
durations, an odd byte count, different pins and packed bytes that resemble
FIFO opcodes. The test checks the waveform and the untouched FIFOs.
The same serializer sends a mixed-channel WS2812B pixel in 24 words.
The earlier timed-pin version takes 45 words for that pixel. An independent
observer decodes all 24 GRB bits and checks their pulse widths and latch gap.

This is complete transmission of a minimum-size frame in digital simulation.
An electrical link would require the relevant PHY or line interface and
physical validation, including idle/link signaling and receive behavior.
Larger frames would require more data capacity or an alternate feed path.

## Tiny Tapeout fit

The combined timed-pin, timed-pair and symbol-stream build uses the same
CMOS5L 8x4 floorplan and existing pins. IHP synthesis reports 137,584 µm²
of mapped cell area, compared with 130,556 µm² for timed pair alone.

| Combined build post-route metric | Result |
|---|---:|
| Standard-cell utilization | 14.12% |
| Worst setup slack at 50 MHz | +5.906 ns |
| Worst hold slack across configured corners | +0.109 ns |
| Detailed-router DRC violations | 0 |
| OpenROAD antenna violations | 0 |
| Magic DRC violations | 0 |
| LVS errors | 0 |
| Independent Tiny Tapeout precheck | Pass |

LibreLane completed from the routed state with the three experimental
parameters enabled. Precheck used the exact final GDS. All 43 top-level
tests pass in functional simulation of the final routed netlist, including
both Ethernet clock rates and the 24-word pixel. The corresponding source
is recorded in commit `f887e6a`.

Run the combined opt-in suite with
`make -C test TIMED_PINS=1 TIMED_PAIR=1 SYMBOL_TX=1`.

- [Microchip 10 Mbit/s Manchester and start-of-idle reference](https://ww1.microchip.com/downloads/en/DeviceDoc/00002276A.pdf)
- [Tiny Tapeout process, area and I/O constraints](https://tinytapeout.com/competitions/jane-street-tt-protocol-emulator/#the-rules)
