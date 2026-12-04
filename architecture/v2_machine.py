"""Cycle-accurate reference model for the v2 Frostbite-inspired 4-tile elastic-bank cluster."""

from dataclasses import dataclass

from architecture.v2_isa import (
    BANK_WORDS,
    FifoSubOp,
    JmpCond,
    Opcode,
    SHIFT_CFG_MSB,
    SHIFT_CFG_OPEN_DRAIN,
    SHIFT_CFG_SIDESET_OD,
    SymCfgSubOp,
    SymStreamSubOp,
    TILE_COUNT,
    TILE_FIFO_DEPTH,
    TILE_MAX_WORDS,
    TOTAL_PROGRAM_WORDS,
)


@dataclass(frozen=True)
class TileSnapshot:
    pc: int
    pin_out: int
    pin_oe: int
    sample_data: int
    rx_data: int
    tx_empty: bool
    tx_full: bool
    rx_empty: bool
    rx_full: bool
    running: bool
    halted: bool
    wait_timeout: bool


class TileMachine:
    """Single pin-owned protocol tile matching src/v2/tile_engine.v cycle-for-cycle."""

    PROGRAM_WORDS = TOTAL_PROGRAM_WORDS
    FIFO_DEPTH = TILE_FIFO_DEPTH

    def __init__(self, max_words: int = TOTAL_PROGRAM_WORDS) -> None:
        self.max_words = max_words
        self.imem = [int(Opcode.HALT) << 12] * TOTAL_PROGRAM_WORDS
        self.tx_fifo: list[int] = []
        self.rx_fifo: list[int] = []
        self.reset()

    def reset(self) -> None:
        self.program_words = 0
        self.pc = 0
        self.pin_out = 0
        self.pin_oe = 0
        self.sample_data = 0
        self.sample_mask = 0
        self.sample_pending = False
        self.expect_value = 0
        self.pin_mask = 0xFF
        self.wait_active = False
        self.wait_count = 0
        self.wait_timeout = False
        self.edge_ts = 0
        self.tx_shift = 0
        self.rx_shift = 0
        self.shift_cfg = 0
        self.loop = [0, 0]
        self.div_reload = 0
        self.div_cnt = 0
        self.hold_count = 0
        self.pair_pin0 = 0
        self.pair_pin1 = 1
        self.sym_levels = 0
        self.sym_dur = [0, 0, 0, 0]
        self.stream_active = False
        self.stream_from_tx = False
        self.stream_second = False
        self.stream_finishing = False
        self.stream_addr = 0
        self.stream_bit_idx = 0
        self.stream_bytes_left = 0
        self.stream_rem = 0
        self.running = False
        self.halted = False
        self.tx_fifo.clear()
        self.rx_fifo.clear()

    def load_program(self, words: list[int]) -> None:
        if not 1 <= len(words) <= self.max_words:
            raise ValueError(f"program length {len(words)} must be in 1..{self.max_words}")
        self.imem = [int(Opcode.HALT) << 12] * TOTAL_PROGRAM_WORDS
        self.imem[: len(words)] = [w & 0xFFFF for w in words]
        self.program_words = len(words)

    def start(self) -> None:
        self.pc = 0
        self.pin_out = 0
        self.pin_oe = 0
        self.sample_data = 0
        self.sample_mask = 0
        self.sample_pending = False
        self.expect_value = 0
        self.pin_mask = 0xFF
        self.wait_active = False
        self.wait_count = 0
        self.wait_timeout = False
        self.edge_ts = 0
        self.tx_shift = 0
        self.rx_shift = 0
        self.shift_cfg = 0
        self.loop = [0, 0]
        self.div_reload = 0
        self.div_cnt = 0
        self.hold_count = 0
        self.pair_pin0 = 0
        self.pair_pin1 = 1
        self.sym_levels = 0
        self.sym_dur = [0, 0, 0, 0]
        self.stream_active = False
        self.stream_from_tx = False
        self.stream_second = False
        self.stream_finishing = False
        self.stream_addr = 0
        self.stream_bit_idx = 0
        self.stream_bytes_left = 0
        self.stream_rem = 0
        self.running = True
        self.halted = False

    def stop(self) -> None:
        self.running = False
        self.halted = True
        self.pin_oe = 0
        self.hold_count = 0
        self.sample_pending = False
        self.wait_active = False
        self.stream_active = False

    def abort(self) -> None:
        self.running = False
        self.halted = False
        self.pin_oe = 0
        self.hold_count = 0
        self.sample_pending = False
        self.wait_active = False
        self.stream_active = False

    def clear_fifos(self, *, tx: bool = True, rx: bool = True) -> None:
        if tx:
            self.tx_fifo.clear()
        if rx:
            self.rx_fifo.clear()

    def tx_push(self, value: int) -> bool:
        if len(self.tx_fifo) == self.FIFO_DEPTH:
            return False
        self.tx_fifo.append(value & 0xFF)
        return True

    def rx_pop(self) -> int | None:
        return None if not self.rx_fifo else self.rx_fifo.pop(0)

    def snapshot(self) -> TileSnapshot:
        return TileSnapshot(
            pc=self.pc,
            pin_out=self.pin_out,
            pin_oe=self.pin_oe,
            sample_data=self.sample_data,
            rx_data=self.rx_fifo[0] if self.rx_fifo else 0,
            tx_empty=not self.tx_fifo,
            tx_full=len(self.tx_fifo) == self.FIFO_DEPTH,
            rx_empty=not self.rx_fifo,
            rx_full=len(self.rx_fifo) == self.FIFO_DEPTH,
            running=self.running,
            halted=self.halted,
            wait_timeout=self.wait_timeout,
        )

    def _apply_sideset(self, imm: int) -> None:
        if not (imm & 0x80):
            return
        ss_pin = (imm >> 3) & 7
        ss_val = (imm >> 6) & 1
        ss_bit = 1 << ss_pin
        if self.shift_cfg & SHIFT_CFG_SIDESET_OD:
            self.pin_out &= ~ss_bit
            if ss_val:
                self.pin_oe &= ~ss_bit
            else:
                self.pin_oe |= ss_bit
        else:
            if ss_val:
                self.pin_out |= ss_bit
            else:
                self.pin_out &= ~ss_bit

    def _eval_cond(self, cond: int, pin_in: int, evt_flags: int) -> bool:
        if cond == JmpCond.ALWAYS:
            return True
        if cond == JmpCond.PIN_EQ:
            return (pin_in & self.pin_mask) == (self.expect_value & self.pin_mask)
        if cond == JmpCond.PIN_NE:
            return (pin_in & self.pin_mask) != (self.expect_value & self.pin_mask)
        if cond == JmpCond.TIMEOUT:
            return self.wait_timeout
        if cond == JmpCond.NOT_TIMEOUT:
            return not self.wait_timeout
        if cond == JmpCond.TX_EMPTY:
            return len(self.tx_fifo) == 0
        if cond == JmpCond.TX_NOT_EMPTY:
            return len(self.tx_fifo) > 0
        if cond == JmpCond.RX_FULL:
            return len(self.rx_fifo) == self.FIFO_DEPTH
        if cond == JmpCond.RX_BIT0:
            return bool(self.rx_shift & 1)
        if cond == JmpCond.RX_BIT7:
            return bool(self.rx_shift & 0x80)
        if cond == JmpCond.SAMPLE_NZ:
            return (self.sample_data & self.pin_mask) != 0
        if cond == JmpCond.SAMPLE_Z:
            return (self.sample_data & self.pin_mask) == 0
        if cond == JmpCond.EVT_NZ:
            return (evt_flags & (self.pin_mask & 0xF)) != 0
        if cond == JmpCond.EVT_Z:
            return (evt_flags & (self.pin_mask & 0xF)) == 0
        if cond == JmpCond.RX_PARITY_ODD:
            return (self.rx_shift.bit_count() & 1) == 1
        if cond == JmpCond.OUT_BIT_ONE:
            out_bit = (self.tx_shift >> 7) & 1 if (self.shift_cfg & SHIFT_CFG_MSB) else (self.tx_shift & 1)
            return out_bit == 1
        return False

    def _step_stream(self) -> None:
        if self.stream_from_tx:
            msb = bool(self.shift_cfg & SHIFT_CFG_MSB)
            bit_pos = (7 - (self.stream_bit_idx & 7)) if msb else (self.stream_bit_idx & 7)
            data_bit = (self.tx_shift >> bit_pos) & 1
        else:
            word = self.imem[self.stream_addr & 0xFF]
            data_bit = (word >> self.stream_bit_idx) & 1

        last_bit = (self.stream_bytes_left == 1) and ((self.stream_bit_idx & 7) == 7)
        lvl_idx = (data_bit << 1) | int(self.stream_second)
        level = (self.sym_levels >> (2 * lvl_idx)) & 3
        phase_len = self.sym_dur[lvl_idx]
        complete = (
            (self.stream_rem == 0 and self.stream_second and last_bit and phase_len == 0)
            or (self.stream_finishing and self.stream_rem == 1)
        )

        if self.stream_rem != 0:
            self.stream_rem -= 1
        else:
            m0 = 1 << self.pair_pin0
            m1 = 1 << self.pair_pin1
            self.pin_out = (
                (self.pin_out & ~(m0 | m1))
                | (m0 if (level & 1) else 0)
                | (m1 if (level & 2) else 0)
            )
            self.stream_rem = phase_len
            was_second = self.stream_second
            self.stream_second = not self.stream_second
            if was_second:
                if last_bit:
                    self.stream_finishing = True
                else:
                    if (self.stream_bit_idx & 7) == 7:
                        self.stream_bytes_left -= 1
                    if not self.stream_from_tx and self.stream_bit_idx == 15:
                        self.stream_addr = (self.stream_addr + 1) & 0xFF
                    self.stream_bit_idx = (self.stream_bit_idx + 1) & 0xF

        if complete:
            self.stream_active = False
            if self.stream_from_tx:
                self.pc += 1
            else:
                self.pc = (self.stream_addr & 0xFF) + 1

    def step_with_cluster(self, pin_in: int, *, cycle_cnt: int = 0, evt_flags: int = 0) -> tuple[TileSnapshot, int, int]:
        """Step one clock and return (snapshot, evt_set_mask, evt_clr_mask)."""
        pin_in &= 0xFF
        evt_flags &= 0xF
        cycle_cnt &= 0xFFFF
        evt_set = 0
        evt_clr = 0

        if not self.running:
            return self.snapshot(), evt_set, evt_clr

        if self.div_cnt != 0:
            self.div_cnt -= 1
            return self.snapshot(), evt_set, evt_clr
        self.div_cnt = self.div_reload

        if self.pc >= self.program_words:
            self.stop()
            return self.snapshot(), evt_set, evt_clr

        if self.stream_active:
            self._step_stream()
            return self.snapshot(), evt_set, evt_clr

        if self.hold_count != 0:
            self.hold_count -= 1
            if self.hold_count == 0:
                if self.sample_pending:
                    self.sample_data = pin_in & self.sample_mask
                self.sample_pending = False
                self.pc += 1
            return self.snapshot(), evt_set, evt_clr

        word = self.imem[self.pc & 0xFF]
        op = word >> 12
        aux = (word >> 8) & 0xF
        imm = word & 0xFF

        def hold_or_advance(cycles_m1: int) -> None:
            self.hold_count = cycles_m1
            if cycles_m1 == 0:
                self.pc += 1

        if op == Opcode.SET_OUT:
            self.pin_out = imm
            hold_or_advance(aux)
        elif op == Opcode.SET_OE:
            self.pin_oe = imm
            hold_or_advance(aux)
        elif op == Opcode.SAMPLE:
            self.sample_mask = imm
            if aux == 0:
                self.sample_data = pin_in & imm
                self.pc += 1
            else:
                self.sample_pending = True
                self.hold_count = aux
        elif op == Opcode.DELAY:
            hold_or_advance((aux << 8) | imm)
        elif op == Opcode.JMP_COND:
            if self._eval_cond(aux, pin_in, evt_flags):
                self.pc = imm
            else:
                self.pc += 1
        elif op == Opcode.SET_EXPECT:
            self.expect_value = imm
            hold_or_advance(aux)
        elif op == Opcode.WAIT_MASK:
            if (pin_in & imm) == (self.expect_value & imm):
                self.wait_active = False
                self.edge_ts = cycle_cnt
                self.pc += 1
            elif not self.wait_active:
                self.wait_active = True
                self.wait_count = aux
            elif aux != 0 and self.wait_count == 0:
                self.wait_active = False
                self.wait_timeout = True
                self.pc += 1
            elif aux != 0:
                self.wait_count -= 1
        elif op == Opcode.FIFO_OP:
            if aux == FifoSubOp.LOAD_TX:
                if self.tx_fifo:
                    self.tx_shift = self.tx_fifo.pop(0)
                    self.pc += 1
            elif aux == FifoSubOp.PUSH_RX:
                if len(self.rx_fifo) < self.FIFO_DEPTH:
                    self.rx_fifo.append(self.rx_shift)
                    self.pc += 1
            elif aux == FifoSubOp.CLEAR_FLAGS:
                self.wait_timeout = False
                self.pc += 1
            elif aux == FifoSubOp.SET_DIV_LO:
                self.div_reload = (self.div_reload & 0xF00) | imm
                self.div_cnt = self.div_reload
                self.pc += 1
            elif aux == FifoSubOp.SET_DIV_HI:
                self.div_reload = ((imm & 0xF) << 8) | (self.div_reload & 0xFF)
                self.div_cnt = self.div_reload
                self.pc += 1
            elif aux == FifoSubOp.SET_SHIFT_CFG:
                self.shift_cfg = imm & 0x7
                self.pc += 1
            elif aux == FifoSubOp.SET_PIN_MASK:
                self.pin_mask = imm
                self.pc += 1
            elif aux == FifoSubOp.MOV_TX_TO_RX:
                self.rx_shift = self.tx_shift
                self.pc += 1
            elif aux == FifoSubOp.CAPTURE_TS_LO:
                self.rx_shift = self.edge_ts & 0xFF
                self.pc += 1
            elif aux == FifoSubOp.CAPTURE_TS_HI:
                self.rx_shift = (self.edge_ts >> 8) & 0xFF
                self.pc += 1
            elif aux == FifoSubOp.SET_EVT:
                evt_set = imm & 0xF
                self.pc += 1
            elif aux == FifoSubOp.CLR_EVT:
                evt_clr = imm & 0xF
                self.pc += 1
            elif aux == FifoSubOp.WAIT_EVT:
                mask = imm & 0xF
                exp = (imm >> 4) & 0xF
                if (evt_flags & mask) == (exp & mask):
                    self.pc += 1
            elif aux == FifoSubOp.MOV_SAMPLE_TO_RX:
                self.rx_shift = self.sample_data
                self.pc += 1
            elif aux == FifoSubOp.MOV_RX_TO_TX:
                self.tx_shift = self.rx_shift
                self.pc += 1
            elif aux == FifoSubOp.XOR_RX_IMM:
                self.rx_shift = (self.rx_shift ^ imm) & 0xFF
                self.pc += 1
        elif op == Opcode.SHIFT_OUT:
            pin = imm & 7
            bit_mask = 1 << pin
            if self.shift_cfg & SHIFT_CFG_MSB:
                bit = (self.tx_shift >> 7) & 1
                self.tx_shift = (self.tx_shift << 1) & 0xFF
            else:
                bit = self.tx_shift & 1
                self.tx_shift >>= 1
            if self.shift_cfg & SHIFT_CFG_OPEN_DRAIN:
                self.pin_out &= ~bit_mask
                if bit:
                    self.pin_oe &= ~bit_mask
                else:
                    self.pin_oe |= bit_mask
            else:
                if bit:
                    self.pin_out |= bit_mask
                else:
                    self.pin_out &= ~bit_mask
                self.pin_oe |= bit_mask
            self._apply_sideset(imm)
            hold_or_advance(aux)
        elif op == Opcode.SHIFT_IN:
            pin = imm & 7
            sampled = (pin_in >> pin) & 1
            if self.shift_cfg & SHIFT_CFG_MSB:
                self.rx_shift = ((self.rx_shift << 1) | sampled) & 0xFF
            else:
                self.rx_shift = (sampled << 7) | (self.rx_shift >> 1)
            self._apply_sideset(imm)
            hold_or_advance(aux)
        elif op == Opcode.SET_LOOP:
            self.loop[aux & 1] = imm
            self.pc += 1
        elif op == Opcode.LOOP_JNZ:
            reg = aux & 1
            if self.loop[reg] > 1:
                self.loop[reg] -= 1
                self.pc = imm
            else:
                self.loop[reg] = 0
                self.pc += 1
        elif op == Opcode.HOLD_PAIR:
            m0 = 1 << self.pair_pin0
            m1 = 1 << self.pair_pin1
            self.pin_out = (
                (self.pin_out & ~(m0 | m1))
                | (m0 if (aux & 1) else 0)
                | (m1 if (aux & 2) else 0)
            )
            hold_or_advance(imm)
        elif op == Opcode.SYM_CFG:
            if aux == SymCfgSubOp.SELECT_PAIR:
                self.pair_pin0 = imm & 7
                self.pair_pin1 = (imm >> 3) & 7
            elif aux == SymCfgSubOp.LEVELS:
                self.sym_levels = imm
            elif aux in (SymCfgSubOp.T0A, SymCfgSubOp.T0B, SymCfgSubOp.T1A, SymCfgSubOp.T1B):
                self.sym_dur[aux - SymCfgSubOp.T0A] = imm
            self.pc += 1
        elif op == Opcode.SYM_STREAM:
            if aux == SymStreamSubOp.INLINE:
                data_words = (imm >> 1) + (imm & 1)
                stream_end = self.pc + 1 + data_words
                if imm != 0 and stream_end <= self.program_words and self.pair_pin0 != self.pair_pin1:
                    self.stream_active = True
                    self.stream_from_tx = False
                    self.stream_second = False
                    self.stream_finishing = False
                    self.stream_addr = (self.pc + 1) & 0xFF
                    self.stream_bit_idx = 0
                    self.stream_bytes_left = imm
                    self.stream_rem = 0
                else:
                    self.stop()
            elif aux == SymStreamSubOp.TX_BYTE:
                if self.pair_pin0 != self.pair_pin1:
                    self.stream_active = True
                    self.stream_from_tx = True
                    self.stream_second = False
                    self.stream_finishing = False
                    self.stream_addr = 0
                    self.stream_bit_idx = 0
                    self.stream_bytes_left = 1
                    self.stream_rem = 0
                else:
                    self.stop()
            else:
                self.stop()
        else:
            self.stop()

        return self.snapshot(), evt_set, evt_clr

    def step(self, pin_in: int) -> TileSnapshot:
        snap, _, _ = self.step_with_cluster(pin_in)
        return snap


class QuadTileEmulator:
    """Four pin-owned tiles sharing 4x64 elastic banks, 16-bit cycle timer, and 4-bit event bus."""

    def __init__(self) -> None:
        self.tiles = [TileMachine(TILE_MAX_WORDS[i]) for i in range(TILE_COUNT)]
        self.owner_mask = [0xFF, 0x00, 0x00, 0x00]
        self.evt_flags = 0
        self.cycle_cnt = 0

    def reset(self) -> None:
        for tile in self.tiles:
            tile.reset()
        self.owner_mask = [0xFF, 0x00, 0x00, 0x00]
        self.evt_flags = 0
        self.cycle_cnt = 0

    def set_owner(self, tile_id: int, mask: int) -> bool:
        mask &= 0xFF
        if self.tiles[tile_id].running:
            return False
        other_union = 0
        for idx in range(TILE_COUNT):
            if idx != tile_id:
                other_union |= self.owner_mask[idx]
        if mask & other_union:
            return False
        self.owner_mask[tile_id] = mask
        return True

    def load(self, tile_id: int, words: list[int]) -> None:
        self.tiles[tile_id].load_program(words)

    def start(self, tile_mask: int = 0b0001) -> None:
        for idx in range(TILE_COUNT):
            if tile_mask & (1 << idx):
                self.tiles[idx].start()

    def stop(self, tile_mask: int = 0b1111) -> None:
        for idx in range(TILE_COUNT):
            if tile_mask & (1 << idx):
                self.tiles[idx].stop()

    @property
    def uio_oe(self) -> int:
        oe = 0
        for idx in range(TILE_COUNT):
            oe |= self.tiles[idx].pin_oe & self.owner_mask[idx]
        return oe

    @property
    def uio_out(self) -> int:
        out = 0
        for idx in range(TILE_COUNT):
            out |= self.tiles[idx].pin_out & self.owner_mask[idx]
        return out

    def step(self, external_pin_in: int) -> tuple[int, int]:
        evt_set = 0
        evt_clr = 0
        cur_evt = self.evt_flags
        cur_cyc = self.cycle_cnt
        for tile in self.tiles:
            _, s, c = tile.step_with_cluster(external_pin_in, cycle_cnt=cur_cyc, evt_flags=cur_evt)
            evt_set |= s
            evt_clr |= c
        self.evt_flags = (self.evt_flags | evt_set) & (~evt_clr & 0xF)
        self.cycle_cnt = (self.cycle_cnt + 1) & 0xFFFF
        return self.uio_out, self.uio_oe


DualTileEmulator = QuadTileEmulator
