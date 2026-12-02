# Experiment 0006: IHP physical baseline

The first CMOS5L run hardened the single-engine PIO candidate on the 8x4
Tiny Tapeout floorplan at a 20 ns clock period. It used LibreLane 3.1.0.dev4
and IHP PDK revision `89d42ee6d2fd9b50b86a1aada6fee6673c3e6008`.
The source was commit `7b0b3d7` plus the FIFO execution guard, 64-word
program bound and SPI framing fixes. The template configuration was used.

| Metric | Result |
|---|---:|
| IHP-mapped cell area at synthesis | 120,586 µm² |
| Post-route standard-cell utilization | 12.48% |
| Worst post-route setup slack | +9.486 ns |
| Worst post-route hold slack | +0.111 ns |
| Detailed-router DRC violations | 0 |
| OpenROAD antenna violations | 0 |
| LibreLane Magic DRC violations | 0 |
| LVS errors | 0 |
| Independent Tiny Tapeout precheck | Pass |
| Functional cocotb tests on the routed netlist | 12/12 |

Slack is the minimum across the configured timing corners. The functional
simulation uses IHP cell models without delay annotation. The timing result
comes from post-route static timing analysis.

The register-based instruction memory is viable at this footprint and clock
target. A different memory implementation should be evaluated against the
routed baseline using a specific area, power or workload objective.
