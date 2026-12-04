"""Symbolic assembler and disassembler for the v2 dual-tile protocol emulator."""

from collections.abc import Iterable
from dataclasses import dataclass

from architecture.v2_isa import (
    FifoSubOp,
    JmpCond,
    Opcode,
    SHIFT_CFG_MSB,
    SHIFT_CFG_OPEN_DRAIN,
    SHIFT_CFG_SIDESET_OD,
    SymCfgSubOp,
    SymStreamSubOp,
    TOTAL_PROGRAM_WORDS,
    disassemble_word,
    encode_delay,
    encode_hold_pair,
    encode_shift_imm,
    encode_word,
)


@dataclass(frozen=True)
class _Fixup:
    index: int
    opcode: Opcode
    aux: int
    label: str


class ProgramBuilder:
    """Two-pass symbolic assembler with label resolution and bounds checks."""

    def __init__(self) -> None:
        self._words: list[int] = []
        self._labels: dict[str, int] = {}
        self._fixups: list[_Fixup] = []

    def label(self, name: str) -> "ProgramBuilder":
        if name in self._labels:
            raise ValueError(f"duplicate label: {name}")
        self._labels[name] = len(self._words)
        return self

    def emit(self, word: int) -> "ProgramBuilder":
        if not 0 <= word <= 0xFFFF:
            raise ValueError("instruction word must fit 16 bits")
        self._words.append(word)
        return self

    def set_out(self, value: int, *, dur: int = 1) -> "ProgramBuilder":
        if not 1 <= dur <= 16:
            raise ValueError("dur must be in 1..16")
        return self.emit(encode_word(Opcode.SET_OUT, dur - 1, value))

    def set_oe(self, mask: int, *, dur: int = 1) -> "ProgramBuilder":
        if not 1 <= dur <= 16:
            raise ValueError("dur must be in 1..16")
        return self.emit(encode_word(Opcode.SET_OE, dur - 1, mask))

    def sample(self, mask: int, *, dur: int = 1) -> "ProgramBuilder":
        if not 1 <= dur <= 16:
            raise ValueError("dur must be in 1..16")
        return self.emit(encode_word(Opcode.SAMPLE, dur - 1, mask))

    def delay(self, ticks: int) -> "ProgramBuilder":
        while ticks > 4096:
            self.emit(encode_delay(4096))
            ticks -= 4096
        if ticks > 0:
            self.emit(encode_delay(ticks))
        return self

    def set_expect(self, value: int, *, dur: int = 1) -> "ProgramBuilder":
        if not 1 <= dur <= 16:
            raise ValueError("dur must be in 1..16")
        return self.emit(encode_word(Opcode.SET_EXPECT, dur - 1, value))

    def wait_mask(self, mask: int, *, timeout: int = 0) -> "ProgramBuilder":
        if not 0 <= timeout <= 15:
            raise ValueError("timeout must be in 0..15 (0 = indefinite)")
        return self.emit(encode_word(Opcode.WAIT_MASK, timeout, mask))

    def jmp(self, target: str | int, cond: JmpCond = JmpCond.ALWAYS) -> "ProgramBuilder":
        if isinstance(target, str):
            self._fixups.append(_Fixup(len(self._words), Opcode.JMP_COND, int(cond), target))
            self._words.append(0)
            return self
        if not 0 <= target < TOTAL_PROGRAM_WORDS:
            raise ValueError("jump target out of range")
        return self.emit(encode_word(Opcode.JMP_COND, int(cond), target))

    def load_tx(self) -> "ProgramBuilder":
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.LOAD_TX, 0))

    def push_rx(self) -> "ProgramBuilder":
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.PUSH_RX, 0))

    def clear_flags(self) -> "ProgramBuilder":
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.CLEAR_FLAGS, 0))

    def set_div(self, clocks_per_tick: int) -> "ProgramBuilder":
        if not 1 <= clocks_per_tick <= 4096:
            raise ValueError("clocks_per_tick must be in 1..4096")
        reload = clocks_per_tick - 1
        self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.SET_DIV_LO, reload & 0xFF))
        if reload >> 8:
            self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.SET_DIV_HI, (reload >> 8) & 0xF))
        return self

    def set_shift_cfg(
        self,
        *,
        msb_first: bool = False,
        open_drain: bool = False,
        sideset_open_drain: bool = False,
    ) -> "ProgramBuilder":
        cfg = (
            (SHIFT_CFG_MSB if msb_first else 0)
            | (SHIFT_CFG_OPEN_DRAIN if open_drain else 0)
            | (SHIFT_CFG_SIDESET_OD if sideset_open_drain else 0)
        )
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.SET_SHIFT_CFG, cfg))

    def set_pin_mask(self, mask: int) -> "ProgramBuilder":
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.SET_PIN_MASK, mask))

    def mov_tx_to_rx(self) -> "ProgramBuilder":
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.MOV_TX_TO_RX, 0))

    def capture_ts_lo(self) -> "ProgramBuilder":
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.CAPTURE_TS_LO, 0))

    def capture_ts_hi(self) -> "ProgramBuilder":
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.CAPTURE_TS_HI, 0))

    def set_evt(self, mask: int) -> "ProgramBuilder":
        if not 0 <= mask <= 0xF:
            raise ValueError("event mask must fit 4 bits")
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.SET_EVT, mask))

    def clr_evt(self, mask: int) -> "ProgramBuilder":
        if not 0 <= mask <= 0xF:
            raise ValueError("event mask must fit 4 bits")
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.CLR_EVT, mask))

    def wait_evt(self, mask: int, expected: int | None = None) -> "ProgramBuilder":
        if not 0 <= mask <= 0xF:
            raise ValueError("event mask must fit 4 bits")
        exp = mask if expected is None else expected
        if not 0 <= exp <= 0xF:
            raise ValueError("expected event value must fit 4 bits")
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.WAIT_EVT, (exp << 4) | mask))

    def mov_sample_to_rx(self) -> "ProgramBuilder":
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.MOV_SAMPLE_TO_RX, 0))

    def mov_rx_to_tx(self) -> "ProgramBuilder":
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.MOV_RX_TO_TX, 0))

    def xor_rx(self, imm: int) -> "ProgramBuilder":
        return self.emit(encode_word(Opcode.FIFO_OP, FifoSubOp.XOR_RX_IMM, imm))

    def shift_out(
        self,
        pin: int,
        *,
        dur: int = 1,
        clk_pin: int | None = None,
        clk_val: int = 0,
    ) -> "ProgramBuilder":
        if not 1 <= dur <= 16:
            raise ValueError("dur must be in 1..16")
        imm = encode_shift_imm(pin, clk_pin=clk_pin, clk_val=clk_val)
        return self.emit(encode_word(Opcode.SHIFT_OUT, dur - 1, imm))

    def shift_in(
        self,
        pin: int,
        *,
        dur: int = 1,
        clk_pin: int | None = None,
        clk_val: int = 0,
    ) -> "ProgramBuilder":
        if not 1 <= dur <= 16:
            raise ValueError("dur must be in 1..16")
        imm = encode_shift_imm(pin, clk_pin=clk_pin, clk_val=clk_val)
        return self.emit(encode_word(Opcode.SHIFT_IN, dur - 1, imm))

    def set_loop(self, count: int, *, reg: int = 0) -> "ProgramBuilder":
        if reg not in (0, 1):
            raise ValueError("loop register must be 0 or 1")
        return self.emit(encode_word(Opcode.SET_LOOP, reg, count))

    def loop_jnz(self, target: str | int, *, reg: int = 0) -> "ProgramBuilder":
        if reg not in (0, 1):
            raise ValueError("loop register must be 0 or 1")
        if isinstance(target, str):
            self._fixups.append(_Fixup(len(self._words), Opcode.LOOP_JNZ, reg, target))
            self._words.append(0)
            return self
        if not 0 <= target < TOTAL_PROGRAM_WORDS:
            raise ValueError("loop target out of range")
        return self.emit(encode_word(Opcode.LOOP_JNZ, reg, target))

    def select_pair(self, pin0: int, pin1: int) -> "ProgramBuilder":
        if not (0 <= pin0 <= 7 and 0 <= pin1 <= 7) or pin0 == pin1:
            raise ValueError("pair pins must be two distinct pins in 0..7")
        return self.emit(encode_word(Opcode.SYM_CFG, SymCfgSubOp.SELECT_PAIR, (pin1 << 3) | pin0))

    def hold_pair(self, value: int, ticks: int) -> "ProgramBuilder":
        while ticks > 256:
            self.emit(encode_hold_pair(value, 256))
            ticks -= 256
        if ticks > 0:
            self.emit(encode_hold_pair(value, ticks))
        return self

    def configure_symbols(
        self,
        *,
        pins: tuple[int, int],
        zero: tuple[tuple[int, int], tuple[int, int]],
        one: tuple[tuple[int, int], tuple[int, int]],
    ) -> "ProgramBuilder":
        self.select_pair(*pins)
        levels = 0
        durations = []
        for idx, (level, ticks) in enumerate((*zero, *one)):
            if not 0 <= level <= 3 or not 1 <= ticks <= 256:
                raise ValueError("symbol phase requires level 0..3 and ticks 1..256")
            levels |= level << (2 * idx)
            durations.append(ticks - 1)
        self.emit(encode_word(Opcode.SYM_CFG, SymCfgSubOp.LEVELS, levels))
        for sub, dur_m1 in zip(
            (SymCfgSubOp.T0A, SymCfgSubOp.T0B, SymCfgSubOp.T1A, SymCfgSubOp.T1B),
            durations,
        ):
            self.emit(encode_word(Opcode.SYM_CFG, sub, dur_m1))
        return self

    def symbol_stream_inline(self, data: bytes) -> "ProgramBuilder":
        if not 1 <= len(data) <= 255:
            raise ValueError("inline symbol stream requires 1..255 bytes")
        self.emit(encode_word(Opcode.SYM_STREAM, SymStreamSubOp.INLINE, len(data)))
        for idx in range(0, len(data), 2):
            self.emit(int.from_bytes(data[idx : idx + 2], "little"))
        return self

    def symbol_stream_tx_byte(self) -> "ProgramBuilder":
        """Stream the 8 bits of tx_shift (LSB-first) using the configured 2-phase symbol table."""
        return self.emit(encode_word(Opcode.SYM_STREAM, SymStreamSubOp.TX_BYTE, 0))

    def halt(self) -> "ProgramBuilder":
        return self.emit(encode_word(Opcode.HALT, 0, 0))

    def build(self, *, max_words: int = TOTAL_PROGRAM_WORDS) -> list[int]:
        words = list(self._words)
        if not words:
            raise ValueError("program must contain at least one word")
        if len(words) > max_words:
            raise ValueError(f"program ({len(words)} words) exceeds {max_words} words")
        for fixup in self._fixups:
            if fixup.label not in self._labels:
                raise ValueError(f"undefined label: {fixup.label}")
            target = self._labels[fixup.label]
            words[fixup.index] = encode_word(fixup.opcode, fixup.aux, target)
        return words


def disassemble_v2(words: Iterable[int]) -> list[str]:
    program = list(words)
    lines: list[str] = []
    idx = 0
    while idx < len(program):
        w = program[idx]
        op = Opcode(w >> 12)
        aux = (w >> 8) & 0xF
        imm = w & 0xFF
        dec = disassemble_word(w)
        lines.append(f"{idx:03d}: 0x{w:04X}  {dec.mnemonic} {dec.args}".rstrip())
        if op == Opcode.SYM_STREAM and aux == SymStreamSubOp.INLINE:
            data_words = (imm + 1) // 2
            for off in range(1, data_words + 1):
                if idx + off >= len(program):
                    break
                dw = program[idx + off]
                lines.append(f"{idx + off:03d}: 0x{dw:04X}  .data 0x{dw:04X}")
            idx += 1 + data_words
            continue
        idx += 1
    return lines
