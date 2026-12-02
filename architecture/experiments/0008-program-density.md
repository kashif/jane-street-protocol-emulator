# Experiment 0008: program density

Baseline `7182e76` has 64 words at 16 bits per word. The first held-out
round made two oversized programs worth investigating. The new comparison
uses uniform, alternating, partly repeated and mixed data. JTAG and
WS2812B are now tuning workloads. PS/2 RX remains held out.

| Candidate | Mixed 32-bit JTAG | Mixed GRB pixel | Model result across eight cases |
|---|---:|---:|---:|
| Literal with 64 words | 126 | 112 | 2 fit |
| Software compression with 64 words | 120 | 112 | 2 fit |
| Literal with 128 words | 126 | 112 | 8 fit |
| Timed pins with 64 words | 59 | 45 | 8 fit |

Software loops saved six words in the JTAG reset sequence and reduced the
partly repeated GRB pixel from 112 to 82 words. The 128-word model extends
addressing for branches and can run the literal programs. The timed-pin model
preserves the emitted waveform from the first edge, apart from the permitted
final WS2812B latch interval. Mixed JTAG and GRB add four and five startup
clocks respectively. JTAG returns all four expected RX bytes.

## Timed-pin RTL candidate

The optional `TIMED_PINS` parameter interprets instruction bytes E8 through
EF as timed-pin operations. E8 selects clock and sample pins. E9 through EC
configure the high and low durations of two profiles, from 1 to 256 clocks.
ED and EE drive a high-then-low pulse using the corresponding profile. EF
sets the specified output vector with the clock bit low, drives it high for
the second phase and shifts one input bit on the last high clock. Output
enables remain under the existing SET_OE instruction.

The mixed JTAG and GRB examples pass the same independent cocotb observers
as the baseline. A differential test also checks 1- and 256-clock phases,
independent clock and sample pins, and FIFO readback. The experimental
reassignment covers the long-duration NOP encodings. DELAY still provides
those holds when the parameter is enabled.

| IHP metric | Baseline | Timed pins |
|---|---:|---:|
| Mapped cell area | 120,586 µm² | 126,812 µm² |
| Mapped cells | 6,174 | 6,523 |
| Post-route standard-cell utilization | 12.48% | 13.12% |
| Worst post-route setup slack at 50 MHz | +9.486 ns | +8.134 ns |
| Worst post-route hold slack | +0.111 ns | +0.106 ns |
| Detailed-router violations | 0 | 0 |
| Router antenna violations | 0 | 0 |

All 21 opt-in cocotb cases pass in RTL and in functional simulation of the
IHP-routed netlist.

The timed-pin variant adds 5.2% mapped area and retains the 64-word store.
The 128-word control was evaluated in the cycle model. The candidate ran
through post-route STA on the same CMOS5L PDK and 8x4 configuration as
experiment 0006, with the parameter enabled in an isolated source copy.
Full GDS precheck for the candidate remains a separate gate.

Timed pins are the preferred candidate for the next evaluation. Keep the
parameter opt-in through the next generalization and physical checks.

Run the model comparison with `python -m architecture.density`. Run the
opt-in RTL suite with `make -C test TIMED_PINS=1` from the virtual environment.
