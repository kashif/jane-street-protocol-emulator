"""Single source of truth for the v2 Frostbite-inspired 4-tile elastic-bank ISA."""

from dataclasses import dataclass
from enum import IntEnum

TILE_COUNT = 4
BANK_WORDS = 64
TOTAL_PROGRAM_WORDS = TILE_COUNT * BANK_WORDS  # 256 words across 4 elastic 64-word banks
TILE_MAX_WORDS = (256, 64, 128, 64)  # Elastic pooling: T0->B0..B3, T1->B1, T2->B2..B3, T3->B3
TILE_FIFO_DEPTH = 16


class Opcode(IntEnum):
    SET_OUT = 0x0
    SET_OE = 0x1
    SAMPLE = 0x2
    DELAY = 0x3
    JMP_COND = 0x4
    SET_EXPECT = 0x5
    WAIT_MASK = 0x6
    FIFO_OP = 0x7
    SHIFT_OUT = 0x8
    SHIFT_IN = 0x9
    SET_LOOP = 0xA
    LOOP_JNZ = 0xB
    HOLD_PAIR = 0xC
    SYM_CFG = 0xD
    SYM_STREAM = 0xE
    HALT = 0xF


class JmpCond(IntEnum):
    ALWAYS = 0x0
    PIN_EQ = 0x1
    PIN_NE = 0x2
    TIMEOUT = 0x3
    NOT_TIMEOUT = 0x4
    TX_EMPTY = 0x5
    TX_NOT_EMPTY = 0x6
    RX_FULL = 0x7
    RX_BIT0 = 0x8
    RX_BIT7 = 0x9
    SAMPLE_NZ = 0xA
    SAMPLE_Z = 0xB
    EVT_NZ = 0xC
    EVT_Z = 0xD
    RX_PARITY_ODD = 0xE
    OUT_BIT_ONE = 0xF


class FifoSubOp(IntEnum):
    LOAD_TX = 0x0
    PUSH_RX = 0x1
    CLEAR_FLAGS = 0x2
    SET_DIV_LO = 0x3
    SET_DIV_HI = 0x4
    SET_SHIFT_CFG = 0x5
    SET_PIN_MASK = 0x6
    MOV_TX_TO_RX = 0x7
    CAPTURE_TS_LO = 0x8
    CAPTURE_TS_HI = 0x9
    SET_EVT = 0xA
    CLR_EVT = 0xB
    WAIT_EVT = 0xC
    MOV_SAMPLE_TO_RX = 0xD
    MOV_RX_TO_TX = 0xE
    XOR_RX_IMM = 0xF


class SymCfgSubOp(IntEnum):
    SELECT_PAIR = 0x0
    LEVELS = 0x1
    T0A = 0x2
    T0B = 0x3
    T1A = 0x4
    T1B = 0x5


class SymStreamSubOp(IntEnum):
    INLINE = 0x0
    TX_BYTE = 0x4


class Command(IntEnum):
    PROGRAM = 0x0
    START = 0x1
    TX_PUSH = 0x2
    SELECT = 0x3
    RX_POP = 0x4
    LOAD_BEGIN = 0x5
    LOAD_COMMIT = 0x6
    STOP = 0x7
    FIFO_CLEAR = 0x8
    SET_OWNER = 0x9
    SYNC_BYPASS = 0xA


class Response(IntEnum):
    STATUS = 0
    SAMPLE = 1
    RX_DATA = 2
    PC = 3
    LOADER = 4
    OWNER_MASK = 5
    SYNC_BYPASS = 6
    EVT_FLAGS = 7


# shift_cfg bit positions:
#   bit 0: 0 = LSB-first, 1 = MSB-first
#   bit 1: 0 = push-pull (pin_out <= bit, pin_oe <= 1), 1 = open-drain (pin_out <= 0, pin_oe <= ~bit)
#   bit 2: 0 = side-set drives pin_out[clk], 1 = side-set drives pin_oe[clk] (open-drain SCL)
SHIFT_CFG_MSB = 1 << 0
SHIFT_CFG_OPEN_DRAIN = 1 << 1
SHIFT_CFG_SIDESET_OD = 1 << 2


def encode_word(opcode: Opcode | int, aux: int = 0, imm: int = 0) -> int:
    op = int(opcode)
    if not 0 <= op <= 0xF:
        raise ValueError(f"opcode out of range: {op}")
    if not 0 <= aux <= 0xF:
        raise ValueError(f"aux/delay field out of range: {aux}")
    if not 0 <= imm <= 0xFF:
        raise ValueError(f"immediate out of range: {imm}")
    return (op << 12) | (aux << 8) | imm


def encode_shift_imm(pin: int, *, clk_pin: int | None = None, clk_val: int = 0) -> int:
    if not 0 <= pin <= 7:
        raise ValueError("data pin must be in 0..7")
    if clk_pin is None:
        return pin
    if not 0 <= clk_pin <= 7:
        raise ValueError("side-set clock pin must be in 0..7")
    if clk_val not in (0, 1):
        raise ValueError("side-set clock value must be 0 or 1")
    return 0x80 | (clk_val << 6) | (clk_pin << 3) | pin


def encode_delay(ticks: int) -> int:
    if not 1 <= ticks <= 4096:
        raise ValueError("DELAY supports 1..4096 ticks")
    n = ticks - 1
    return encode_word(Opcode.DELAY, (n >> 8) & 0xF, n & 0xFF)


def encode_hold_pair(value: int, ticks: int) -> int:
    if not 0 <= value <= 3:
        raise ValueError("pair value must be in 0..3")
    if not 1 <= ticks <= 256:
        raise ValueError("HOLD_PAIR ticks must be in 1..256")
    return encode_word(Opcode.HOLD_PAIR, value, ticks - 1)


def encode_command(command: Command | int, tile: int = 0, payload: int = 0) -> int:
    cmd = int(command)
    if not 0 <= cmd <= 0xF:
        raise ValueError("command must fit 4 bits")
    if not 0 <= tile < TILE_COUNT:
        raise ValueError(f"tile must be in 0..{TILE_COUNT - 1}")
    if not 0 <= payload < (1 << 26):
        raise ValueError("payload must fit 26 bits")
    return (cmd << 28) | (tile << 26) | payload


def program_frame(tile: int, address: int, word: int) -> int:
    if not 0 <= tile < TILE_COUNT:
        raise ValueError(f"tile must be in 0..{TILE_COUNT - 1}")
    if not 0 <= address < TILE_MAX_WORDS[tile]:
        raise ValueError(f"address {address} exceeds tile {tile} limit {TILE_MAX_WORDS[tile]}")
    if not 0 <= word <= 0xFFFF:
        raise ValueError("word must fit 16 bits")
    return encode_command(Command.PROGRAM, tile, (address << 18) | (word << 2))


def load_begin_frame(tile: int, length: int) -> int:
    if not 0 <= tile < TILE_COUNT:
        raise ValueError(f"tile must be in 0..{TILE_COUNT - 1}")
    if not 1 <= length <= TILE_MAX_WORDS[tile]:
        raise ValueError(f"program length {length} must be in 1..{TILE_MAX_WORDS[tile]} for tile {tile}")
    return encode_command(Command.LOAD_BEGIN, tile, length)


def load_commit_frame(tile: int) -> int:
    return encode_command(Command.LOAD_COMMIT, tile)


def start_frame(tile_mask: int = 0b0001) -> int:
    if not 1 <= tile_mask <= 0b1111:
        raise ValueError("tile_mask must be in 1..15")
    return encode_command(Command.START, 0, tile_mask)


def stop_frame(tile_mask: int = 0b1111) -> int:
    if not 0 <= tile_mask <= 0b1111:
        raise ValueError("tile_mask must be in 0..15")
    return encode_command(Command.STOP, 0, tile_mask)


def tx_push_frame(tile: int, value: int) -> int:
    if not 0 <= value <= 0xFF:
        raise ValueError("TX byte must fit 8 bits")
    return encode_command(Command.TX_PUSH, tile, value)


def rx_pop_frame(tile: int) -> int:
    return encode_command(Command.RX_POP, tile)


def select_frame(tile: int, response: Response | int) -> int:
    r = int(response)
    if not 0 <= r <= int(Response.EVT_FLAGS):
        raise ValueError("unknown response selector")
    return encode_command(Command.SELECT, tile, r)


def fifo_clear_frame(tile: int, *, tx: bool = True, rx: bool = True) -> int:
    if not tx and not rx:
        raise ValueError("select at least one FIFO to clear")
    mask = (1 if tx else 0) | (2 if rx else 0)
    return encode_command(Command.FIFO_CLEAR, tile, mask)


def set_owner_frame(tile: int, mask: int) -> int:
    if not 0 <= mask <= 0xFF:
        raise ValueError("owner mask must fit 8 bits")
    return encode_command(Command.SET_OWNER, tile, mask)


def sync_bypass_frame(mask: int) -> int:
    if not 0 <= mask <= 0xFF:
        raise ValueError("sync bypass mask must fit 8 bits")
    return encode_command(Command.SYNC_BYPASS, 0, mask)


def frame_bytes_msb_first(frame: int) -> bytes:
    """Return big-endian bytes for standard MSB-first Mode-0 SPI (e.g., RP2350 PL022)."""
    if not 0 <= frame <= 0xFFFFFFFF:
        raise ValueError("frame must fit 32 bits")
    return frame.to_bytes(4, "big")


@dataclass(frozen=True)
class DecodedV2:
    mnemonic: str
    args: str


def disassemble_word(word: int) -> DecodedV2:
    if not 0 <= word <= 0xFFFF:
        raise ValueError("word must fit 16 bits")
    op = Opcode(word >> 12)
    aux = (word >> 8) & 0xF
    imm = word & 0xFF
    if op in (Opcode.SET_OUT, Opcode.SET_OE, Opcode.SAMPLE, Opcode.SET_EXPECT):
        dur = f" dur={aux + 1}" if aux else ""
        return DecodedV2(op.name.lower(), f"0x{imm:02X}{dur}")
    if op == Opcode.DELAY:
        return DecodedV2("delay", str(((aux << 8) | imm) + 1))
    if op == Opcode.JMP_COND:
        cond = JmpCond(aux).name.lower() if aux in JmpCond._value2member_map_ else f"cond_{aux}"
        name = "jmp" if aux == JmpCond.ALWAYS else f"jmp_{cond}"
        return DecodedV2(name, f"@{imm}")
    if op == Opcode.WAIT_MASK:
        to = f" timeout={aux}" if aux else " indefinite"
        return DecodedV2("wait_mask", f"0x{imm:02X}{to}")
    if op == Opcode.FIFO_OP:
        sub = FifoSubOp(aux).name.lower() if aux in FifoSubOp._value2member_map_ else f"fifo_{aux}"
        return DecodedV2(sub, f"0x{imm:02X}")
    if op in (Opcode.SHIFT_OUT, Opcode.SHIFT_IN):
        pin = imm & 7
        ss = f" clk={((imm >> 3) & 7)}:{((imm >> 6) & 1)}" if (imm & 0x80) else ""
        dur = f" dur={aux + 1}" if aux else ""
        return DecodedV2(op.name.lower(), f"p{pin}{ss}{dur}")
    if op == Opcode.SET_LOOP:
        return DecodedV2(f"set_loop L{aux & 1}", str(imm))
    if op == Opcode.LOOP_JNZ:
        return DecodedV2(f"loop_jnz L{aux & 1}", f"@{imm}")
    if op == Opcode.HOLD_PAIR:
        return DecodedV2(f"hold_pair {aux & 3}", str(imm + 1))
    if op == Opcode.SYM_CFG:
        sub = SymCfgSubOp(aux).name.lower() if aux in SymCfgSubOp._value2member_map_ else f"sym_cfg_{aux}"
        return DecodedV2(f"sym_{sub}", f"0x{imm:02X}")
    if op == Opcode.SYM_STREAM:
        sub = SymStreamSubOp(aux).name.lower() if aux in SymStreamSubOp._value2member_map_ else f"sym_{aux}"
        return DecodedV2(f"sym_{sub}", f"0x{imm:02X}")
    return DecodedV2("halt", "")
