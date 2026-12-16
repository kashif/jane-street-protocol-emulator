"""Run the board loader in CPython or MicroPython over a cocotb pipe."""

import sys
from software.rp2350_loader import FifoFull, ProtocolEmulatorHost, RP2350DemoBoardTransport


class Wire:
    def value(self, level):
        self.cs = level

    def write(self, payload):
        assert self.cs == 0
        print(int.from_bytes(payload, "big"))
        self.response = int(sys.stdin.readline())

    def read(self):
        assert self.cs == 1
        return self.response


wire = Wire()
host = ProtocolEmulatorHost(RP2350DemoBoardTransport(wire, wire, wire.read))
try:
    host.set_owner(1, 1)
except RuntimeError:
    pass
else:
    raise AssertionError("overlapping ownership accepted")
host.set_owner(0, 1)
host.set_owner(1, 2)
# LOAD_TX, MOV_TX_TO_RX, PUSH_RX, JMP 0
host.load_program(1, [0x7000, 0x7700, 0x7100, 0x4000])
data = bytes(range(32))
try:
    host.tx_push(1, data)
except FifoFull as exc:
    assert exc.accepted == 8
else:
    raise AssertionError("overflow went undetected")
host.start(2)
received = []
for offset in range(8, len(data), 8):
    received.extend(host.rx_drain(1))
    host.tx_push(1, data[offset:offset + 8])
received.extend(host.rx_drain(1))
assert bytes(received) == data
host.stop(2)
