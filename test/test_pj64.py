import base64
import hashlib
import json
import unittest

from .. import pj64


def make_rom_header(oot_mailbox: int = 0x44CFA0, mm_mailbox: int = 0x771B50, with_dir: bool = True) -> bytes:
    header = bytearray(0x40)
    header[0x00:0x04] = pj64.ROM_MAGIC
    if with_dir:
        header[0x18:0x20] = pj64.DIR_MAGIC
        header[0x34:0x37] = oot_mailbox.to_bytes(3, "big")
        header[0x37:0x3A] = mm_mailbox.to_bytes(3, "big")
    header[0x20:0x2C] = pj64.ROM_TITLE_PREFIX
    return bytes(header)


class FakeProcessMemory:
    def __init__(self) -> None:
        self.attached = False
        self.regions: dict[int, tuple[bytearray, int]] = {}

    def add_region(self, base: int, size: int, protect: int = pj64.PAGE_READWRITE) -> bytearray:
        buf = bytearray(size)
        self.regions[base] = (buf, protect)
        return buf

    def attach(self) -> bool:
        self.attached = True
        return True

    def is_attached(self) -> bool:
        return self.attached

    def close(self) -> None:
        self.attached = False

    def iter_regions(self):
        for base, (buf, protect) in self.regions.items():
            yield base, len(buf), protect

    def _slice(self, address: int, size: int) -> tuple[bytearray, int]:
        if not self.attached:
            raise OSError("not attached")
        for base, (buf, _) in self.regions.items():
            if base <= address and address + size <= base + len(buf):
                return buf, address - base
        raise OSError(f"unmapped address {address:#x}+{size:#x}")

    def read_raw(self, address: int, size: int) -> bytes:
        buf, offset = self._slice(address, size)
        return bytes(buf[offset:offset + size])

    def write_raw(self, address: int, data: bytes) -> None:
        buf, offset = self._slice(address, len(data))
        buf[offset:offset + len(data)] = data


class TestSwap32(unittest.TestCase):
    def test_roundtrip_and_order(self) -> None:
        original = bytes(range(16))
        swapped = pj64.swap32(original)
        self.assertEqual(swapped, bytes([3, 2, 1, 0, 7, 6, 5, 4, 11, 10, 9, 8, 15, 14, 13, 12]))
        self.assertEqual(pj64.swap32(swapped), original)

    def test_rejects_unaligned(self) -> None:
        with self.assertRaises(ValueError):
            pj64.swap32(b"\x01\x02\x03")


class TestBridge(unittest.TestCase):
    ROM_BASE = 0x10000000
    RDRAM_BASE = 0x20000000

    def make_bridge(self, *, with_dir: bool = True, place_mailbox: bool = True,
                    place_os_mem_size: bool = True) -> tuple[pj64.Bridge, FakeProcessMemory, bytearray, bytes]:
        mem = FakeProcessMemory()
        header = make_rom_header(with_dir=with_dir)
        rom = mem.add_region(self.ROM_BASE, pj64.MIN_ROM_REGION, pj64.PAGE_READONLY)
        rom[:0x40] = pj64.swap32(header)

        # Put a decoy 8 MiB region first to verify discovery picks the real N64 RDRAM.
        mem.add_region(0x18000000, pj64.RDRAM_SIZE, pj64.PAGE_READWRITE)
        rdram = mem.add_region(self.RDRAM_BASE, pj64.RDRAM_SIZE, pj64.PAGE_READWRITE)
        if place_mailbox:
            rdram[0x44CFA0:0x44CFA0 + 16] = pj64.SWAPPED_MAILBOX_MAGIC
        if place_os_mem_size:
            rdram[pj64.OS_MEM_SIZE_OFFSET:pj64.OS_MEM_SIZE_OFFSET + 4] = pj64.swap32(pj64.OS_MEM_SIZE_8MB)
        return pj64.Bridge(mem), mem, rdram, header

    def test_discovers_rom_and_rdram_via_directory(self) -> None:
        bridge, _, _, header = self.make_bridge(with_dir=True, place_mailbox=True)
        self.assertTrue(bridge.ready())
        self.assertEqual(bridge.header, header)
        self.assertEqual(bridge.rdram_base, self.RDRAM_BASE)
        self.assertTrue(bridge.rdram_verified)

    def test_discovers_rdram_without_directory(self) -> None:
        bridge, _, _, _ = self.make_bridge(with_dir=False, place_mailbox=True)
        self.assertTrue(bridge.ready())
        self.assertEqual(bridge.rdram_base, self.RDRAM_BASE)
        self.assertTrue(bridge.rdram_verified)

    def test_discovers_rdram_on_title_screen_via_os_mem_size(self) -> None:
        bridge, _, rdram, _ = self.make_bridge(with_dir=True, place_mailbox=False, place_os_mem_size=True)
        self.assertTrue(bridge.ready())
        self.assertEqual(bridge.rdram_base, self.RDRAM_BASE)
        self.assertFalse(bridge.rdram_verified)

        # Once gameplay initializes the mailbox, refresh locks it in as verified.
        rdram[0x44CFA0:0x44CFA0 + 16] = pj64.SWAPPED_MAILBOX_MAGIC
        bridge.next_locate = 0.0
        self.assertEqual(bridge.read("RDRAM", 0x44CFA0, 16), pj64.MAILBOX_MAGIC)
        self.assertTrue(bridge.rdram_verified)

    def test_aligned_and_unaligned_read_write(self) -> None:
        bridge, _, rdram, _ = self.make_bridge()
        self.assertTrue(bridge.ready())

        # Aligned write and read
        payload = bytes(range(1, 17))
        bridge.write("RDRAM", 0x1000, payload)
        self.assertEqual(bytes(rdram[0x1000:0x1010]), pj64.swap32(payload))
        self.assertEqual(bridge.read("RDRAM", 0x1000, 16), payload)

        # Unaligned write spanning multiple 32-bit words must preserve neighboring bytes
        bridge.write("RDRAM", 0x1001, b"\xAA\xBB\xCC\xDD\xEE\xFF")
        self.assertEqual(bridge.read("RDRAM", 0x1000, 8), b"\x01\xAA\xBB\xCC\xDD\xEE\xFF\x08")

        # Single-byte unaligned read and write at each byte lane
        for lane in range(4):
            bridge.write("RDRAM", 0x1020 + lane, bytes([0x90 + lane]))
        self.assertEqual(bridge.read("RDRAM", 0x1020, 4), b"\x90\x91\x92\x93")
        self.assertEqual(bridge.read("RDRAM", 0x1021, 2), b"\x91\x92")

    def test_connector_protocol_and_guard_short_circuit(self) -> None:
        bridge, _, _, header = self.make_bridge()
        self.assertTrue(bridge.ready())

        self.assertEqual(bridge.process("VERSION"), "1")
        batch = json.loads(bridge.process(json.dumps([
            {"type": "PING"},
            {"type": "SYSTEM"},
            {"type": "PREFERRED_CORES"},
            {"type": "HASH"},
            {"type": "MEMORY_SIZE", "domain": "RDRAM"},
            {"type": "MEMORY_SIZE", "domain": "ROM"},
            {"type": "LOCK"},
            {"type": "READ", "domain": "ROM", "address": 0x20, "size": 12},
            {"type": "UNLOCK"},
        ])))
        self.assertEqual(batch[0], {"type": "PONG"})
        self.assertEqual(batch[1], {"type": "SYSTEM_RESPONSE", "value": "N64"})
        self.assertEqual(batch[2], {"type": "PREFERRED_CORES_RESPONSE", "value": {"N64": "Project64"}})
        self.assertEqual(batch[3]["value"], hashlib.sha1(header).hexdigest().upper())
        self.assertEqual(batch[4]["value"], pj64.RDRAM_SIZE)
        self.assertEqual(batch[5]["value"], 0x40)
        self.assertEqual(batch[6], {"type": "LOCKED"})
        self.assertEqual(base64.b64decode(batch[7]["value"]), pj64.ROM_TITLE_PREFIX)
        self.assertEqual(batch[8], {"type": "UNLOCKED"})

        # A failing GUARD must skip subsequent WRITE requests in the same batch.
        bridge.write("RDRAM", 0x2000, b"\x11\x22\x33\x44")
        guard_batch = json.loads(bridge.process(json.dumps([
            {"type": "GUARD", "domain": "RDRAM", "address": 0x2000,
             "expected_data": base64.b64encode(b"\x99\x99\x99\x99").decode("ascii")},
            {"type": "WRITE", "domain": "RDRAM", "address": 0x2000,
             "value": base64.b64encode(b"\x55\x66\x77\x88").decode("ascii")},
        ])))
        self.assertEqual(guard_batch[0], {"type": "GUARD_RESPONSE", "value": False, "address": 0x2000})
        self.assertEqual(guard_batch[1], guard_batch[0])
        self.assertEqual(bridge.read("RDRAM", 0x2000, 4), b"\x11\x22\x33\x44")

    def test_detects_rom_change(self) -> None:
        bridge, mem, _, _ = self.make_bridge()
        self.assertTrue(bridge.ready())
        rom, _ = mem.regions[self.ROM_BASE]
        rom[:4] = b"\x00\x00\x00\x00"
        with self.assertRaises(OSError):
            bridge.handle({"type": "HASH"})
