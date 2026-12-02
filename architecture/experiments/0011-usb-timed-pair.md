# Experiment 0011: close the USB DATA0 memory gap

The opt-in timed-pair instruction sets two selected output latches together
and holds the result for 1 to 256 clocks. The compiler emits one instruction
per constant-level run. Both pins are configurable, other outputs retain
their values and the operation leaves output enables under SET_OE control.
This keeps the instruction applicable to other two-wire waveforms.

| One-byte DATA0 workload | Literal 50 MHz encoder | Timed pair |
|---|---:|---:|
| Word count across all 256 payload bytes | 84–114 | 27–35 |
| Programs within 64 words | 0/256 | 256/256 |

The model compares every driven cycle from the first SYNC edge through halt
for all 256 payloads. Independent RTL decoders check four packets, including
the largest timed-pair program and a stuffed 0xFF payload. They verify the
PID, payload, CRC-16 residue, bit timing and end of packet. All four also
pass functional simulation of the IHP-mapped synthesis netlist.

The encoding uses E4–E7 for pair values 0–3. The immediate is the hold
length minus one. The existing E8 selector configures the two pins. The
timed-pair build assigns these four NOP encodings to the new operation.
Programs can use DELAY for equivalent no-op holds.

IHP synthesis maps the timed-pair build to 130,556 µm² of cell area, 3.0%
above the 126,812 µm² timed-pin build. This variant has completed synthesis.

Run the opt-in suite with `make -C test TIMED_PINS=1 TIMED_PAIR=1`.
The change is an experimental digital transmitter. Keep USB receive,
turnaround, electrical compliance and full device support outside the
submission completion criteria.
