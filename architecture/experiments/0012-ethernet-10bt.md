# Experiment 0012: 10 Mbit/s Ethernet digital transmit

The current ISA drives a complementary pair on uio[0:1]. A loop encodes
the first 62 preamble and delimiter bits and a short literal tail completes
the delimiter. An independent pin observer decodes all eight bytes after
the program is loaded through host SPI. Both cases pass in RTL and
functional simulation of the routed IHP timed-pin netlist.

| Digital waveform | Program words | Measured result |
|---|---:|---|
| Preamble and delimiter at 50 MHz | 11 | 100 ns bits, midpoint at 60 ns |
| Preamble and delimiter at 40 MHz | 11 | 100 ns bits, midpoint at 50 ns |

These are simulated logic-level waveforms. The experiment omits the
physical line driver, magnetics, link pulses, and idle and end-of-frame
signaling. Electrical compatibility with an Ethernet link remains untested.

## Harder case: full minimum-size frame

The 64-byte MAC frame includes destination and source addresses, EtherType,
46 bytes of payload and the four-byte FCS. Including preamble and delimiter
makes a 72-byte sequence on the digital waveform. The expanded-memory
cycle model decodes all 72 bytes and checks the CRC-32 residue separately
from the host CRC implementation. The repeat-loop optimization preserves
every output cycle in each tested frame.

| Payload | Words with literal frame body | Words with uniform-bit loops |
|---|---:|---:|
| All zeros | 1,005 | 112 |
| Repeated 0x55 | 636 | 464 |
| Mixed bytes | 823 | 667 |

All three programs exceed the 64-word hardware limit. Feeding the existing
TX FIFO live also has a bandwidth gap. At SCLK=clk/6 and a 50 MHz system clock,
each 32-bit TX_PUSH frame supplies one byte in at least 3.84 µs before CS
gaps. Ethernet consumes one byte every 0.8 µs. A complete Ethernet transmit
candidate should compare a preloaded data buffer plus Manchester output
against a MAC interface to an external PHY.

- [Microchip IEEE 802.3 Manchester convention](https://onlinedocs.microchip.com/oxy/GUID-3A005322-7241-4A38-9889-70DEE3EF1259-en-US-3/GUID-717B7771-EAB8-42FF-B9B3-9F88A9897C7C.html)
- [IEEE Ethernet packet format](https://www.ieee802.org/3/EMS/public/26_01/ran_ems_01a_2601.pdf#page=5)
