## How it works

The design is a programmable, cycle-deterministic protocol engine. A
receive-only host SPI interface loads a 64-word instruction memory, supplies
TX bytes, starts execution and selects one of five parallel responses. The PIO
engine controls the value and output-enable of all eight bidirectional pins.

Host SPI uses ui[0] as MOSI, ui[1] as active-low CS and ui[2] as SCLK. Frames
have exactly 32 rising SCLK edges while CS is low, least-significant bit first.
The receiver accepts a frame when CS rises and discards short or overlong
frames. Hold CS high between frames for at least four system clocks and keep
CS low through the last full SCLK pulse. SCLK must remain slow enough to cross
the three-stage synchronizer. RTL tests cover asynchronous phase offsets and
SCLK rates through clk/6, which is 8.33 MHz with the specified 50 MHz system
clock. Physical hardware should retain margin until post-route and silicon
timing are known.

| Command | Frame fields |
|---|---|
| 0 PROGRAM | [27:22] address, [21:6] 16-bit instruction |
| 1 START | Start at instruction address zero |
| 2 TX_PUSH | [7:0] byte |
| 3 SELECT | [2:0] response selector |
| 4 RX_POP | Remove the oldest received byte |
| 5 LOAD_BEGIN | [6:0] expected program length, from 1 through 64 |
| 6 LOAD_COMMIT | Arm the program only after a complete valid load |

## Instruction set

Instructions use [15:12] for the opcode, [11:8] for a timing field from 0 to
15, and [7:0] for an immediate value. Timed instructions take one clock plus
the timing field. WAIT_MASK uses zero for an indefinite wait. LOAD_TX and
PUSH_RX wait for FIFO availability. Jump, loop branch, flag clear and halt
ignore the timing field.

| Opcode | Operation |
|---:|---|
| 0 | Set pin output values |
| 1 | Set pin output enables |
| 2 | Sample masked pin inputs |
| 3 | Delay |
| 4 | Jump |
| 5 | Set expected input value |
| 6 | Wait for masked input, optionally timing out |
| 7 | Load one byte from the TX FIFO |
| 8 | Shift one bit to a selected pin |
| 9 | Shift one bit from a selected pin |
| A | Push the shift register into the RX FIFO |
| B | Set loop count |
| C | Decrement loop count and jump while nonzero |
| D | Clear timeout flag |
| E | No operation |
| F | Halt and release all protocol pins |

The TX and RX FIFOs each hold four bytes. LOAD_BEGIN stops execution, releases
all pin output enables and invalidates the previous program. PROGRAM writes
must then arrive contiguously from address zero. LOAD_COMMIT arms the program
only when the declared number of words arrived without an address error. START
is ignored until a program is armed. Execution halts safely if the program
counter leaves the committed length. START clears execution state but preserves
FIFO contents.

## Responses

uo[7:0] carries the response selected by command 3:

| Selector | Response |
|---:|---|
| 0 | status |
| 1 | last masked input sample |
| 2 | oldest RX FIFO byte |
| 3 | seven-bit program counter (64 indicates fall-through past a full program) |
| 4 | loader status |

Status is {running, halted, wait_timeout, tx_full, tx_empty, rx_full, rx_empty,
zero}. After reset the status is 0x0A because both FIFOs are empty.

Loader status is {load_error, load_active, program_ready, five zeros}. A new
LOAD_BEGIN clears a prior load error.

## Verification

Run PATH="$PWD/.venv/bin:$PATH" make test from the repository root. The suite
checks the architecture and host-software contracts, compares standalone RTL
against the independent cycle model, sends real SPI frames through the Tiny
Tapeout top level, and independently decodes its UART, SPI mode-0 and
clock-stretching I2C behavior.

## External hardware

Open-drain buses such as I2C require pull-up resistors. Protocols with electrical
standards outside CMOS logic levels, such as CAN, require an external
transceiver. The host interface is receive-only SPI; responses are read in
parallel on uo[7:0].
