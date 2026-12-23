import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from .. import dolphin

BASE = 0x80005C00
SIZE = 0x150000


def make_dol() -> bytearray:
    """An executable with one section that holds the stock word everywhere content 1 is patched."""
    dol = bytearray(0x100 + SIZE)
    struct.pack_into(">I", dol, 0, 0x100)
    struct.pack_into(">I", dol, 72, BASE)
    struct.pack_into(">I", dol, 144, SIZE)
    stock: dict[int, int] = {}

    def record(_, address, original, patched):
        for i, word in enumerate(original):
            stock.setdefault(address + 4 * i, word)

    with mock.patch.object(dolphin, "patch_words", record):
        dolphin.patch_content1(dol)
    stock[0x8003BB98] = 0x3803FFF6  # its patch lists the word of older releases as the original
    for address, word in stock.items():
        struct.pack_into(">I", dol, 0x100 + address - BASE, word)
    return dol


def word(dol: bytes, address: int) -> int:
    return struct.unpack_from(">I", dol, 0x100 + address - BASE)[0]


def branch_target(dol: bytes, address: int) -> int:
    offset = word(dol, address) & 0x03FFFFFC
    return address + (offset - 0x04000000 if offset & 0x02000000 else offset)


class PatchTest(unittest.TestCase):
    def test_patching_twice_changes_nothing(self) -> None:
        dol = make_dol()
        dolphin.patch_content1(dol)
        once = bytes(dol)
        dolphin.patch_content1(dol)
        self.assertEqual(once, bytes(dol))

    def test_title_patched_by_an_older_release_is_upgraded(self) -> None:
        fresh, old = make_dol(), make_dol()
        dolphin.patch_content1(fresh)
        new_patches = {0x8003BB94, 0x8003BB98, 0x8003C95C, 0x8004EEB4, 0x80005D90, 0x8003C940, 0x80005D00,
                       0x80048A10, 0x80048B10}
        apply = dolphin.patch_words

        def older(dol, address, original, patched):
            if address not in new_patches:
                apply(dol, address, original, patched)

        with mock.patch.object(dolphin, "patch_words", older):
            dolphin.patch_content1(old)
        struct.pack_into(">I", old, 0x100 + 0x8003BB98 - BASE, 0x3803FED4)
        self.assertNotEqual(fresh, old)
        dolphin.patch_content1(old)
        self.assertEqual(fresh, old)

    def test_hooks_reach_their_code(self) -> None:
        dol = make_dol()
        dolphin.patch_content1(dol)
        for site, target in ((0x8003BB6C, 0x80005C00), (0x8004E41C, 0x80005C98), (0x8004CB38, 0x80005CD4),
                             (0x80048A10, 0x80005D00), (0x8003C940, 0x80005D90)):
            self.assertEqual(target, branch_target(dol, site), hex(site))
        self.assertEqual(0x8003C94C, branch_target(dol, 0x80005DA4))

    def test_other_code_is_refused(self) -> None:
        dol = make_dol()
        struct.pack_into(">I", dol, 0x100 + 0x80048A10 - BASE, 0x60000000)
        with self.assertRaises(ValueError):
            dolphin.patch_content1(dol)


class SettingsTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.user = Path(folder.name) / "Dolphin Emulator"
        self.user.mkdir()

    def test_new_user_folder_without_the_title(self) -> None:
        dolphin.configure(self.user)
        for path in ("GameSettings/NAR.ini", "Config/Dolphin.ini"):
            text = (self.user / path).read_text(encoding="utf-8")
            self.assertIn("[Core]\nRAMOverrideEnable = True\n", text)
            self.assertIn("MEM2Size = 134217728\n", text)

    def test_other_settings_are_kept(self) -> None:
        path = self.user / "Config" / "Dolphin.ini"
        path.parent.mkdir()
        path.write_text("[Core]\nMEM2Size = 67108864\nCPUThread = True\n[Display]\nFullscreen = True\n")
        dolphin.configure(self.user)
        once = path.read_text(encoding="utf-8")
        self.assertIn("MEM2Size = 134217728\nCPUThread = True\n", once)
        self.assertIn("[Display]\nFullscreen = True\n", once)
        self.assertNotIn("67108864", once)
        dolphin.configure(self.user)
        self.assertEqual(once, path.read_text(encoding="utf-8"))
        self.assertEqual([path], list(path.parent.iterdir()))

    def run_setup(self, folders: list[Path], chosen: str | None):
        utils = mock.Mock()
        utils.open_directory.return_value = chosen
        with mock.patch.dict("sys.modules", Utils=utils), mock.patch.object(dolphin, "build_wad"), \
                mock.patch.object(dolphin, "dolphin_user_dirs", return_value=folders):
            dolphin.run_setup("seed.z64", "", "keys.bin", "game.wad")
        return utils

    def test_wad_setup_configures_dolphin_before_the_title_is_installed(self) -> None:
        self.run_setup([self.user], None)
        self.assertTrue((self.user / "GameSettings/NAR.ini").is_file())

    def test_wad_setup_asks_for_the_folder_and_reports_a_missing_one(self) -> None:
        self.run_setup([], str(self.user))
        self.assertTrue((self.user / "GameSettings/NAR.ini").is_file())
        self.assertTrue(self.run_setup([], None).messagebox.call_args.kwargs["error"])


class LocateTest(unittest.TestCase):
    OOT, MM = 0x44CFA0, 0x771B50

    def locate(self, real_base: int, live: int, size_word: bool) -> dolphin.Bridge:
        base, size = dolphin.MEM1
        memory = bytearray(size)
        mailbox = real_base - base + live
        memory[mailbox:mailbox + 16] = b"OoTMM-IPC-RAM-1\0"
        if size_word:
            struct.pack_into(">I", memory, real_base - base + 0x318, dolphin.RDRAM_SIZE)

        def tick(_) -> None:
            memory[mailbox + 23] += 1

        bridge = object.__new__(dolphin.Bridge)
        bridge.header = (bytes(0x18) + b"APIPC001" + bytes(0x14)
                         + self.OOT.to_bytes(3, "big") + self.MM.to_bytes(3, "big"))
        bridge.rdram_base, bridge.base_found, bridge.next_locate = dolphin.RDRAM_BASE, False, 0.0
        bridge.dolphin = mock.Mock(read_bytes=lambda a, n: bytes(memory[a - base:a - base + n]))
        with mock.patch.object(dolphin.time, "sleep", tick):
            bridge.locate_rdram()
        return bridge

    def test_base_does_not_depend_on_the_first_live_game(self) -> None:
        for live in (self.OOT, self.MM):
            for real_base, size_word in ((dolphin.RDRAM_BASE, False), (dolphin.RDRAM_BASE, True),
                                         (0x80F1D0E0, False), (0x80900000, True)):
                with self.subTest(live=hex(live), base=hex(real_base), size_word=size_word):
                    bridge = self.locate(real_base, live, size_word)
                    self.assertTrue(bridge.base_found)
                    self.assertEqual(real_base, bridge.rdram_base)


class HeaderTest(unittest.TestCase):
    def test_header_across_a_chunk_boundary(self) -> None:
        base, size = dolphin.MEM1
        header = b"\x80\x37\x12\x40" + bytes(0x1C) + b"OOT+MM COMBO" + bytes(0x14)
        for offset in (0, (1 << 20) - 0x28, (1 << 20) - 0x10, size - 0x40):
            memory = bytearray(size)
            memory[offset:offset + 0x40] = header
            bridge = object.__new__(dolphin.Bridge)
            bridge.dolphin = mock.Mock(read_bytes=lambda a, n: bytes(memory[a - base:a - base + n]))
            self.assertEqual(header, bridge.find_header(), hex(offset))
