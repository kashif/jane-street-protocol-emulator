"""Single source of truth for the v2 Frostbite-inspired 4-tile elastic-bank ISA."""

from dataclasses import dataclass
from enum import IntEnum

from architecture.host_frames import (
    TILE_COUNT as TILE_COUNT,
    BANK_WORDS as BANK_WORDS,
    TOTAL_PROGRAM_WORDS as TOTAL_PROGRAM_WORDS,
    TILE_MAX_WORDS as TILE_MAX_WORDS,
    TILE_FIFO_DEPTH as TILE_FIFO_DEPTH,
    Command as Command,
    Response as Response,
    encode_command as encode_command,
    program_frame as program_frame,
    load_begin_frame as load_begin_frame,
    load_commit_frame as load_commit_frame,
    start_frame as start_frame,
    stop_frame as stop_frame,
    tx_push_frame as tx_push_frame,
    rx_pop_frame as rx_pop_frame,
    select_frame as select_frame,
    fifo_clear_frame as fifo_clear_frame,
    set_owner_frame as set_owner_frame,
    sync_bypass_frame as sync_bypass_frame,
    frame_bytes_msb_first as frame_bytes_msb_first,
)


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
