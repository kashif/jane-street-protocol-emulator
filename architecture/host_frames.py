"""SPI wire format shared by the desktop assembler and MicroPython host."""

try:
    from enum import IntEnum
except ImportError:
    IntEnum = object


TILE_COUNT = 4
BANK_WORDS = 64
TOTAL_PROGRAM_WORDS = 192  # 64 + 32 + 64 + 32 elastic bank pool right-sized for 8x4 CMOS5L
TILE_MAX_WORDS = (192, 32, 96, 32)  # T0->B0..B3, T1->B1, T2->B2..B3, T3->B3
TILE_FIFO_DEPTH = 8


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


def encode_command(command: int, tile: int = 0, payload: int = 0) -> int:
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


def select_frame(tile: int, response: int) -> int:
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
