"""Dolphin support: play the combined ROM through Majora's Mask on the Wii Virtual Console (NARE).

"OOTxMM Dolphin Setup" puts a patched ROM into the Virtual Console title installed in Dolphin's NAND. Dolphin
keeps installed titles decrypted, so no Wii keys are needed. "OOTxMM Dolphin Client" serves the BizHawk
connector protocol from Dolphin's memory and opens the normal BizHawk Client, so the OOTxMM handler runs unchanged.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import socket
import struct
import threading
import time
from pathlib import Path

from worlds.LauncherComponents import Component, Type, components, launch as launch_component

logger = logging.getLogger("Client")

TITLE_PATH = ("Wii", "title", "00010001", "4e415245", "content")  # Majora's Mask NTSC-U Virtual Console
GAME_SETTINGS = "NAR.ini"
# The patches below give the N64 ROM 64 MiB in MEM2, so Dolphin must emulate 128 MiB of MEM2.
CORE_OPTIONS = {"RAMOverrideEnable": "True", "MEM1Size": "25165824", "MEM2Size": "134217728"}
# Dolphin pauses the game with a popup on every access outside Wii memory. The N64 ignores those accesses,
# so let the game carry on as it would on the console the ROM was made for.
INTERFACE_OPTIONS = {"UsePanicHandlers": "False"}
RDRAM_BASE = 0x8081D0C0  # the emulated N64 RAM inside Wii MEM1
RDRAM_SIZE = 8 << 20
OS_MEM_SIZE_OFFSET = 0x318  # where N64 games find the size of their RAM
MEM1 = (0x80000000, 24 << 20)
PORTS = range(43055, 43060)


# --- Virtual Console title patching -------------------------------------------------------------------------

def lz10_decode(data: bytes) -> bytearray:
    if data[0] != 0x10:
        raise ValueError("content 1 is not LZ10 compressed")
    size = int.from_bytes(data[1:4], "little")
    out = bytearray()
    i = 4
    while len(out) < size:
        flags = data[i]
        i += 1
        for bit in range(8):
            if len(out) >= size:
                break
            if flags & (0x80 >> bit):
                x = data[i] << 8 | data[i + 1]
                i += 2
                start = len(out) - (x & 0xFFF) - 1
                for k in range((x >> 12) + 3):
                    out.append(out[start + k])
            else:
                out.append(data[i])
                i += 1
    return out


def lz10_encode(data: bytes) -> bytes:
    # Literal blocks only: valid LZ10, about 12% larger than the input.
    out = bytearray(b"\x10" + len(data).to_bytes(3, "little"))
    for i in range(0, len(data), 8):
        out.append(0)
        out += data[i:i + 8]
    out += bytes(-len(out) % 4)
    return bytes(out)


def dol_offset(dol: bytes, address: int) -> int:
    offsets = struct.unpack_from(">18I", dol, 0)
    addresses = struct.unpack_from(">18I", dol, 72)
    sizes = struct.unpack_from(">18I", dol, 144)
    for offset, start, size in zip(offsets, addresses, sizes):
        if size and start <= address < start + size:
            return offset + address - start
    raise ValueError(f"{address:#x} is not in the executable")


def patch_words(dol: bytearray, address: int, original: list[int], patched: list[int]) -> None:
    """Apply a patch, or accept it if it is already applied."""
    offset = dol_offset(dol, address)
    current = list(struct.unpack_from(f">{len(patched)}I", dol, offset))
    if current == patched:
        return
    if current[:len(original)] != original:
        raise ValueError(f"Unexpected code at {address:#x}: this is not the NTSC-U Majora's Mask Virtual Console")
    struct.pack_into(f">{len(patched)}I", dol, offset, *patched)


def patch_content7(dol: bytearray) -> None:
    patch_words(dol, 0x813310C4, [0x40800058], [0x48000058])


def patch_content1(dol: bytearray) -> None:
    # Room for a 64 MiB ROM: a smaller general MEM2 heap and the ROM in its own buffer at 0x93800000.
    patch_words(dol, 0x80089640, [0x3C000400], [0x3C000360])
    patch_words(dol, 0x80089650, [0x3F990400], [0x3F990360])
    patch_words(dol, 0x800528DC, [0x40800028], [0x3C009380, 0x901F0004, 0x38000000, 0x900D8F40, 0x4800004C])
    # S2DEX backgrounds: the emulator replaces every background with MM's framebuffer copy for an MM ROM ID.
    # OoT pre-rendered rooms (shops, houses) keep their image in segment 0x03; send those to the normal draw.
    patch_words(dol, 0x80070124, [0x40820044, 0x38E00000], [
        0x40820034, 0x4BFFFFA0,
        0x7CBA2B78, 0x7F23CB78, 0x7F44D378, 0x38A10058, 0x4BFFA12D,
        0x88010068, 0x28000003, 0x4082011C, 0x7F23CB78, 0x7F45D378, 0x480000F8,
        0x88010068, 0x28000003, 0x4182FF68, 0x48000004])
    patch_words(dol, 0x80070248, [0x4182001C], [0x4182FEE4])
    # GameCube controller: the D-pad was mapped to N64 L (Majora's Mask's map). Map it to the N64 D-pad, as the
    # Classic Controller table does, for the randomizer's D-pad item shortcuts.
    dpad = [0x08000000, 0x04000000, 0x02000000, 0x01000000]
    patch_words(dol, 0x8014C414, [0x00200000] * 4, dpad)
    patch_words(dol, 0x8014C46C, [0x00200000] * 4, dpad)
    # Saves: write the flash image to NAND whenever it changed, not at most once every 6 minutes.
    patch_words(dol, 0x8007E580, [0x41820034], [0x48000034])
    # Recompiled code cache: when its two fixed heaps are full, take the block from the general heap instead of
    # failing. Failing forces an eviction that can free functions still on the call stack, so the game returns into
    # freed code (invalid writes, then "Unknown instruction" at an empty address). OoTMM's larger code fills them.
    patch_words(dol, 0x8004C71C, [0x3800FFFF], [0x4BFFFF40])
    # A function left in the general heap keeps heap ID 3 after it is freed or after a failed take. The next take
    # then reads an unset block count and can retry the full general heap forever (freeze on item get, songs).
    # Treat any ID other than 1 or 2 as a new function.
    patch_words(dol, 0x8004C5D4, [0x4082000C], [0x4082FFD0])
    # MEM1 is nearly full, so large recompiled functions (general heap, MEM1 only: they call helpers with relative
    # branches) cannot be placed and the code cache cleanup never frees MEM1. Move the 7 MiB MEM1 texture/frame
    # buffer pool to MEM2, as the emulator already does for its other pool, and leave MEM1 to code.
    patch_words(dol, 0x80085228, [0x67E43000], [0x67E47000])
    # Recompiling a function (OoTMM loads and unloads overlays all the time) takes a new code block from the other
    # code heap or the general heap and never frees the old one, so after about half an hour of play every heap is
    # full and the emulator jumps to a null code pointer (freeze). The function take is wrapped, in padding of the
    # init section: it keeps a copy of the function's old block, frees that copy once the new block is taken, and
    # restores the old block when the take fails, so the cache cleanup between retries can still free it.
    patch_words(dol, 0x80005C00, [0] * 38, [
        0x9421FF80, 0x7C0802A6, 0x90010084, 0x90610008, 0x9081000C, 0x90A10010, 0x90C10014, 0x80050030,
        0x90010050, 0x80050034, 0x90010054, 0x80050000, 0x90010020, 0x80050004, 0x90010024, 0x48046911,
        0x90610018, 0x2C030000, 0x41820028, 0x80010050, 0x2C000001, 0x41800030, 0x2C000003, 0x41810028,
        0x8061000C, 0x38810020, 0x48046B29, 0x48000018, 0x80A10010, 0x80010050, 0x90050030, 0x80010054,
        0x90050034, 0x80610018, 0x80010084, 0x7C0803A6, 0x38210080, 0x4E800020])
    patch_words(dol, 0x8003BB6C, [0x480109E1], [0x4BFCA095])
    # Translating a function lists its call sites in an 8 KiB stack buffer of 1024 entries. Larger functions (the MM
    # blacksmith's update) overflow it or fail the take, and the emulator jumps to a null code pointer. Double the
    # buffer and the limit; the 64 KiB main stack has room.
    for address, original, patched in ((0x8003BA28, 0x9421DFB0, 0x9421BFB0), (0x8003BA30, 0x90012054, 0x90014054),
                                       (0x8003BA34, 0x39612050, 0x39614050), (0x8003BE0C, 0x2C000400, 0x2C000800),
                                       (0x8003BEB4, 0x39612050, 0x39614050), (0x8003BEBC, 0x80012054, 0x80014054),
                                       (0x8003BEC4, 0x38212050, 0x38214050)):
        patch_words(dol, address, [original], [patched])
    # When a take fails, the cache cleanup frees one function older than a threshold and the take is retried. The
    # threshold starts at 300 ticks (newly linked calls). The original rose by 95 per retry, up to "older than 10",
    # and could free code the game was about to return into; a fixed 300 retried forever when nothing was that old
    # (freeze). Raise it by one per retry instead: the oldest function always goes first and the retries always end.
    patch_words(dol, 0x8003BB94, [0x3B7B005F], [0x3B7B0001])
    patch_words(dol, 0x8003BB98, [0x3803FED4], [0x3803FFF6])  # undo the fixed 300 of releases up to 0.0.20
    # The periodic cleanup stays armed for as long as the translated code is over its limit (about 4 MiB), and then
    # walks the whole function tree at every update. When all of that code is in use the walks free nothing and leave
    # no time for the game's own threads (freeze). Start at 300 ticks and disarm after one complete pass; the check
    # that runs every 400 linked calls arms it again.
    patch_words(dol, 0x8003C95C, [0x3805FF38], [0x3805FED4])
    patch_words(dol, 0x8004EEB4, [0x3C7D0001], [0x48000080])
    # That check counts bytes only, but there are 4000 function slots, and an emulator with none left jumps to a null
    # code pointer. Arm the cleanup above 3000 functions too.
    patch_words(dol, 0x80005D90, [0] * 6, [0xA0030000, 0x80830004, 0x28000BB8, 0x40810008, 0x3C800100, 0x48036BA8])
    patch_words(dol, 0x8003C940, [0x80830004], [0x4BFC9450])
    # Linking a call records the call site in the called function, writes the return address, then runs the update,
    # which can free that function: the site is reset and the game later returns to an N64 address as if it were
    # translated code (crash). Run the update first, then find the function, and only then record the call site.
    patch_words(dol, 0x80005D00, [0] * 36, [
        0x80010008, 0x90010010, 0x801B0050, 0x90010014, 0x7F63DB78, 0x38810010, 0x7FA5EB78, 0x7F86E378,
        0x48036B2D, 0x2C030000, 0x40820008, 0x48042E00, 0x801B004C, 0x90010018, 0x38000000, 0x9001000C,
        0x7F63DB78, 0x80810014, 0x3884FFF8, 0x38A1000C, 0x48046BE1, 0x80010018, 0x901B004C, 0x2C030000,
        0x41820024, 0x8061000C, 0x80830004, 0x80A3002C, 0x80010008, 0x7C840050, 0x7C042840, 0x40800008,
        0x48042C94, 0x80010010, 0x90010008, 0x48042E08])
    patch_words(dol, 0x80048A10, [0x48003F21], [0x4BFBD2F0])
    patch_words(dol, 0x80048B10, [0x7F63DB78, 0x7F86E378, 0x7FA5EB78], [0x80010010, 0x90010008, 0x4800001C])
    # When N64 code is loaded over the address that splits the function tree (overlays, the pause menu), the
    # emulator moves each function across it to a new node: code pointer, jumps and callers, but not the heap ID and
    # block index. The old node is freed without its block (code pointer cleared) and the new one cannot free it
    # (unknown heap), so code heap blocks leak until every heap is full and the emulator jumps to a null code pointer
    # (freeze after pausing in the desert). Move the heap ID and block index with the code pointer.
    patch_words(dol, 0x80005C98, [0] * 15, [
        0x8061000C, 0x80810008, 0x80030004, 0x2C000000, 0x41820028, 0x90040004, 0x93E30004, 0x80030030,
        0x90040030, 0x80030034, 0x90040034, 0x3800FFFF, 0x90030030, 0x90030034, 0x4804876C])
    patch_words(dol, 0x8004E41C, [0x8061000C], [0x4BFB787C])
    # The emulator ends an N64 function at a jr past every forward branch, and reads a j only as a jump inside the
    # function. OoTMM hooks replace the closing jr ra of some vanilla functions with a tail jump to the payload (j),
    # so the function runs on into the next ones (the blacksmith's kick handler into his action functions), and an
    # entry into the merged block crashes (Mountain Smithy). End the function at a j that leaves it (backward before
    # its start, or forward beyond the emulator's 4 KiB jump range) under the same conditions as a jr.
    patch_words(dol, 0x80005CD4, [0] * 10, [
        0x7C039000, 0x41800014, 0x7C121850, 0x2C001000, 0x41810010, 0x48046E64, 0x7C03A000, 0x40800008,
        0x48046DD4, 0x4804739C])
    patch_words(dol, 0x8004CB38, [0x7C039000], [0x4BFB919C])


def u8_replace(archive: bytes, name: str, data: bytes) -> bytes:
    """Rebuild a U8 archive with one file's data replaced."""
    if archive[:4] != b"\x55\xAA\x38\x2D":
        raise ValueError("content 5 is not a U8 archive")
    root, header_size, data_start = struct.unpack_from(">III", archive, 4)
    count = struct.unpack_from(">I", archive, root + 8)[0]
    names = root + count * 12
    nodes = [list(struct.unpack_from(">III", archive, root + i * 12)) for i in range(count)]
    found = False
    out = bytearray()
    for node in nodes:
        if node[0] >> 24:
            continue  # directory
        node_name = archive[names + (node[0] & 0xFFFFFF):].split(b"\0", 1)[0].decode()
        content = data if node_name == name else archive[node[1]:node[1] + node[2]]
        found |= node_name == name
        out += bytes(-(data_start + len(out)) % 32)
        node[1], node[2] = data_start + len(out), len(content)
        out += content
    if not found:
        raise ValueError(f"content 5 has no {name}")
    head = bytearray(archive[:data_start])
    for i, node in enumerate(nodes):
        struct.pack_into(">III", head, root + i * 12, *node)
    return bytes(head + out)


def yaz0_decode(data: bytes) -> bytes:
    size = struct.unpack_from(">I", data, 4)[0]
    out = bytearray()
    i = 16
    while len(out) < size:
        flags = data[i]
        i += 1
        for bit in range(8):
            if len(out) >= size:
                break
            if flags & (0x80 >> bit):
                out.append(data[i])
                i += 1
            else:
                x = data[i] << 8 | data[i + 1]
                i += 2
                n = x >> 12
                if n == 0:
                    n = data[i] + 0x12
                    i += 1
                else:
                    n += 2
                for _ in range(n):
                    out.append(out[-(x & 0xFFF) - 1])
    return bytes(out)


# OoTMM writes some code patches over words that keep their entry in the overlay's relocation table, or (a
# patch missing its end marker) writes the next patch's header into the code. The relocated word then depends
# on where the overlay loads, and can become an opcode the Virtual Console refuses to translate: the emulator
# then jumps to address 0 and the game freezes. Each fix: (dmadata, vrom start, {offset: (found, fixed)}).
ROM_FIXES = (
    # Ruto (OoT En_Ru2): li v0,1 over a jal whose relocation stays.
    (0x7430, 0xD57A50, {0x2C60: (0x4400114C, 0x0000114C)}),
    # Kafei (MM En_Test3): li v0,1 over a jal whose relocation stays.
    (0x4F4440, 0xEA8330, {0x32F4: (0x44001854, 0x00001854)}),
    # Gabora at the Mountain Smithy (MM En_Kgy): nop over a jal whose relocation stays.
    (0x4F4440, 0xFA5B00, {0x2E74: (0x44001A0C, 0x00001A0C)}),
    # Shop items (MM En_GirlA): the Bombchu bag patch lost its end marker.
    (0x4F4440, 0xCDDC60, {0x6B0: (0x00000001, 0x00F8C821), 0x6B4: (0x80863F28, 0x832800A0),
                          0x6B8: (0x00000004, 0x918C13E3), 0x6BC: (0x918C13E3, 0x3C0E0001)}),
)


def n64_checksum(rom: bytes) -> tuple[int, int]:
    """The CIC-NUS-6105 checksum of the boot code over 0x1000-0x101000."""
    t1 = t2 = t3 = t4 = t5 = t6 = 0xDF26F436
    m = 0xFFFFFFFF
    for i in range(0x1000, 0x101000, 4):
        d = struct.unpack_from(">I", rom, i)[0]
        if (t6 + d) & m < t6:
            t4 = (t4 + 1) & m
        t6 = (t6 + d) & m
        t3 ^= d
        r = ((d << (d & 0x1F)) | (d >> (32 - (d & 0x1F)))) & m if d & 0x1F else d
        t5 = (t5 + r) & m
        t2 = t2 ^ r if t2 > d else t2 ^ t6 ^ d
        t1 = (t1 + (struct.unpack_from(">I", rom, 0x750 + (i & 0xFF))[0] ^ d)) & m
    return (t6 ^ t4 ^ t3) & m, (t5 ^ t2 ^ t1) & m


def fix_rom(rom: bytearray) -> None:
    files = []
    for dmadata, vrom, words in ROM_FIXES:
        entry = dmadata
        while struct.unpack_from(">I", rom, entry)[0] != vrom:
            entry += 16
            if entry > dmadata + 0x10000:
                break
        else:
            vs, ve, ps, pe = struct.unpack_from(">4I", rom, entry)
            data = bytearray(yaz0_decode(rom[ps:pe]) if pe else rom[ps:ps + ve - vs])
            if all(struct.unpack_from(">I", data, o)[0] == found for o, (found, _) in words.items()):
                for o, (_, fixed) in words.items():
                    struct.pack_into(">I", data, o, fixed)
                files.append((entry, data))
    if not files:
        return
    # Store the fixed files uncompressed in the empty space before the end of the ROM.
    size = sum((len(d) + 15) & ~15 for _, d in files)
    tail = len(rom) - 0x1000
    start = (tail - size) & ~0xFFF
    if any(rom[start:tail]):
        raise ValueError("This ROM has no free space for the Virtual Console fixes.")
    for entry, data in files:
        rom[start:start + len(data)] = data
        vs = struct.unpack_from(">I", rom, entry)[0]
        struct.pack_into(">4I", rom, entry, vs, vs + len(data), start, 0)
        start += (len(data) + 15) & ~15
    struct.pack_into(">II", rom, 0x10, *n64_checksum(rom))


def read_rom(rom_path: Path) -> bytes:
    rom = bytearray(rom_path.read_bytes())
    if rom[:4] != b"\x80\x37\x12\x40" or not rom[0x20:0x34].startswith(b"OOT+MM COMBO"):
        raise ValueError("Choose the patched OoTMM .z64 ROM built from your Dolphin patch.")
    rom[0x3B:0x3F] = b"NZSE"  # the Virtual Console only runs this ROM with Majora's Mask's cartridge ID
    fix_rom(rom)
    return bytes(rom)


def install(rom_path: Path, user_dir: Path) -> None:
    rom = read_rom(rom_path)

    content = user_dir.joinpath(*TITLE_PATH)
    tmd_path = content / "title.tmd"
    if not tmd_path.is_file():
        raise ValueError(f"Majora's Mask Virtual Console (NARE) is not installed in {user_dir}. "
                         "In Dolphin, use Tools > Install WAD to Wii Menu with your own Majora's Mask WAD first.")
    tmd = bytearray(tmd_path.read_bytes())
    records = {}
    for i in range(struct.unpack_from(">H", tmd, 0x1DE)[0]):
        cid, index = struct.unpack_from(">IH", tmd, 0x1E4 + 36 * i)
        records[index] = (0x1E4 + 36 * i, content / f"{cid:08x}.app")

    def update(index: int, data: bytes) -> None:
        record, path = records[index]
        write_file(path, data)
        struct.pack_into(">Q20s", tmd, record + 8, len(data), hashlib.sha1(data).digest())

    c7 = bytearray(records[7][1].read_bytes())
    patch_content7(c7)
    c1 = lz10_decode(records[1][1].read_bytes())
    patch_content1(c1)
    c5 = u8_replace(records[5][1].read_bytes(), "romc", struct.pack(">I", len(rom) << 2) + rom)
    update(7, c7)
    update(1, lz10_encode(c1))
    update(5, c5)
    write_file(tmd_path, tmd)
    configure(user_dir)


def write_file(path: Path, data: bytes) -> None:
    """Replace a file in one step, so an interrupted setup cannot leave a truncated one."""
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def configure(user_dir: Path) -> None:
    """Give the game the memory it needs, in its own settings and in Dolphin's global ones.

    Dolphin sizes memory once, for the title it boots. A WAD opened directly gets the game's own settings. From the
    Wii Menu those come too late: without the global override MEM2 stays at 64 MiB and the end of the ROM (Majora's
    Mask's data) reads as invalid memory.
    """
    set_core_options(user_dir / "GameSettings" / GAME_SETTINGS, CORE_OPTIONS)
    set_core_options(user_dir / "Config" / "Dolphin.ini", CORE_OPTIONS)
    set_core_options(user_dir / "Config" / "Dolphin.ini", INTERFACE_OPTIONS, "Interface")


def set_core_options(path: Path, options: dict[str, str], name: str = "Core") -> None:
    """Set keys in one section of a Dolphin INI file, keeping every other line as it is."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    section = None
    core_end = None
    pending = dict(options)
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if section == name:
                core_end = i
            section = stripped[1:-1]
            continue
        if section == name and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in pending:
                lines[i] = f"{key} = {pending.pop(key)}"
    if section == name and core_end is None:
        core_end = len(lines)
    added = [f"{key} = {value}" for key, value in pending.items()]
    if core_end is None:
        lines += [f"[{name}]"] + added
    else:
        lines[core_end:core_end] = added
    path.parent.mkdir(parents=True, exist_ok=True)
    write_file(path, ("\n".join(lines) + "\n").encode("utf-8"))


# --- Patched WAD, for players who have the Wii common key -----------------------------------------------------
# Started directly in Dolphin, a WAD boots Majora's Mask itself, so its 128 MiB setting applies without the
# Wii Menu. Building one re-encrypts the contents, which needs the Wii common key: the player's own key
# (keys.bin from their Wii, or the 16-byte key alone); none ships with this world.

def load_common_key(path: Path) -> bytes:
    data = path.read_bytes()
    if len(data) == 16:
        return data
    if len(data) >= 0x124:  # BootMii keys.bin: the common key is at 0x114
        return data[0x114:0x124]
    raise ValueError("The key file must be the 16-byte Wii common key or a BootMii keys.bin.")


def _libcrypto():
    import ctypes
    import ctypes.util
    import sys
    names = [str(Path(sys.executable).parent / "lib" / "libcrypto-3.dll"), "libcrypto-3-x64.dll", "libcrypto-3.dll",
             ctypes.util.find_library("crypto") or "libcrypto.so.3"]
    for name in names:
        try:
            lib = ctypes.CDLL(name)
            lib.EVP_CIPHER_CTX_new.restype = ctypes.c_void_p
            lib.EVP_aes_128_cbc.restype = ctypes.c_void_p
            return lib
        except OSError:
            continue
    raise OSError("OpenSSL's libcrypto was not found, so the WAD cannot be encrypted.")


def aes_cbc(key: bytes, iv: bytes, data: bytes, encrypt: bool) -> bytes:
    import ctypes
    lib = _libcrypto()
    ctx = ctypes.c_void_p(lib.EVP_CIPHER_CTX_new())
    try:
        if not lib.EVP_CipherInit_ex(ctx, ctypes.c_void_p(lib.EVP_aes_128_cbc()), None, key, iv, int(encrypt)):
            raise OSError("AES init failed")
        lib.EVP_CIPHER_CTX_set_padding(ctx, 0)
        out = ctypes.create_string_buffer(len(data) + 16)
        size = ctypes.c_int(0)
        if not lib.EVP_CipherUpdate(ctx, out, ctypes.byref(size), data, len(data)):
            raise OSError("AES failed")
        return out.raw[:size.value]
    finally:
        lib.EVP_CIPHER_CTX_free(ctx)


def _align(n: int, a: int = 0x40) -> int:
    return (n + a - 1) // a * a


def build_wad(rom_path: Path, wad_path: Path, key_path: Path, out_path: Path) -> None:
    rom = read_rom(rom_path)
    wad = wad_path.read_bytes()
    header_size, _, cert_size, crl_size, tik_size, tmd_size = struct.unpack_from(">I4sIIII", wad, 0)
    offset = _align(header_size)
    cert = wad[offset:offset + cert_size]
    offset = _align(offset + cert_size) + _align(crl_size) if crl_size else _align(offset + cert_size)
    tik = wad[offset:offset + tik_size]
    offset = _align(offset + tik_size)
    tmd = bytearray(wad[offset:offset + tmd_size])
    offset = _align(offset + tmd_size)
    if tmd[0x18C:0x194] != bytes.fromhex("000100014e415245"):
        raise ValueError("Choose your own Majora's Mask (USA) Virtual Console WAD.")
    title_key = aes_cbc(load_common_key(key_path), tik[0x1DC:0x1E4] + bytes(8), tik[0x1BF:0x1CF], False)

    contents = []
    for i in range(struct.unpack_from(">H", tmd, 0x1DE)[0]):
        record = 0x1E4 + 36 * i
        index, _, size = struct.unpack_from(">HHQ", tmd, record + 4)
        iv = struct.pack(">H", index) + bytes(14)
        data = aes_cbc(title_key, iv, wad[offset:offset + _align(size, 16)], False)[:size]
        offset = _align(offset + _align(size, 16))
        contents.append([record, index, data])
    if hashlib.sha1(contents[0][2]).digest() != bytes(tmd[contents[0][0] + 16:contents[0][0] + 36]):
        raise ValueError("The key does not decrypt this WAD: use the Wii common key.")

    by_index = {c[1]: c for c in contents}
    c7 = bytearray(by_index[7][2])
    patch_content7(c7)
    by_index[7][2] = bytes(c7)
    c1 = lz10_decode(by_index[1][2])
    patch_content1(c1)
    by_index[1][2] = lz10_encode(c1)
    by_index[5][2] = u8_replace(by_index[5][2], "romc", struct.pack(">I", len(rom) << 2) + rom)

    body = bytearray()
    for record, index, data in contents:
        struct.pack_into(">Q20s", tmd, record + 8, len(data), hashlib.sha1(data).digest())
        padded = data + bytes(-len(data) % 16)
        body += aes_cbc(title_key, struct.pack(">H", index) + bytes(14), padded, True)
        body += bytes(-len(body) % 0x40)

    out = bytearray(struct.pack(">I4sIIIIII", 0x20, b"Is\0\0", len(cert), 0, len(tik), len(tmd), len(body), 0))
    for part in (cert, tik, bytes(tmd)):
        out += bytes(-len(out) % 0x40) + part
    out += bytes(-len(out) % 0x40) + body
    out_path.write_bytes(out)


def dolphin_user_dirs() -> list[Path]:
    """Dolphin's user folders on this computer. A portable Dolphin keeps its own, which cannot be found."""
    candidates = []
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Dolphin Emulator") as key:
                candidates.append(Path(winreg.QueryValueEx(key, "UserConfigPath")[0]))
        except OSError:
            pass
        for base in (os.environ.get("APPDATA"), Path.home() / "Documents"):
            if base:
                candidates.append(Path(base) / "Dolphin Emulator")
    else:
        candidates += [Path.home() / ".local/share/dolphin-emu", Path.home() / ".dolphin-emu",
                       Path.home() / "Library/Application Support/Dolphin"]
    return [path for path in dict.fromkeys(candidates) if path.is_dir()]


def has_title(user_dir: Path) -> bool:
    return user_dir.joinpath(*TITLE_PATH, "title.tmd").is_file()


def run_setup(*args: str) -> None:
    import Utils
    folder_prompt = "Choose Dolphin's user folder (File > Open User Folder in Dolphin)"
    try:
        rom = args[0] if args else Utils.open_filename("Choose your patched OoTMM ROM (Dolphin patch)",
                                                         [("N64 ROM", [".z64"])])
        if not rom:
            return
        key = args[2] if len(args) > 2 else Utils.open_filename(
            "Optional: your Wii common key (keys.bin or the 16-byte key). Cancel to use the Wii Menu instead.",
            [("Key", [".bin"])])
        if key:
            wad = args[3] if len(args) > 3 else Utils.open_filename(
                "Choose your own Majora's Mask (USA) Virtual Console WAD", [("WAD", [".wad"])])
            if not wad:
                return
            out = Path(rom).with_suffix(".wad")
            build_wad(Path(rom), Path(wad), Path(key), out)
            user_dirs = [Path(args[1])] if len(args) > 1 and args[1] else dolphin_user_dirs()
            if not user_dirs:
                chosen = Utils.open_directory(folder_prompt)
                user_dirs = [Path(chosen)] if chosen else []
            for user_dir in user_dirs:
                configure(user_dir)
            if not user_dirs:
                Utils.messagebox("OOTxMM Dolphin Setup", f"{out}\nis ready, but Dolphin was not set up: no user "
                                 "folder was chosen. The game does not start without 128 MiB of MEM2. Start Dolphin "
                                 "once, then run this setup again.", error=True)
                return
            Utils.messagebox("OOTxMM Dolphin Setup", f"Done. In Dolphin, select File > Open and open\n{out}\n"
                             "to play (not the Wii Menu), then open OOTxMM Dolphin Client.\n\n"
                             "If you use a portable Dolphin, set MEM2 to 128 MB in it yourself: Config > Advanced > "
                             "Memory Override.")
            return
        found = [path for path in dolphin_user_dirs() if has_title(path)]
        user_dir = args[1] if len(args) > 1 else (found[0] if found else Utils.open_directory(folder_prompt))
        if not user_dir:
            return
        install(Path(rom), Path(user_dir))
        Utils.messagebox("OOTxMM Dolphin Setup", "Done. Start \"The Legend of Zelda: Majora's Mask\" in Dolphin, "
                         "then open OOTxMM Dolphin Client.\n\nIf Dolphin was open during this setup, close it and run "
                         "the setup again: Dolphin overwrites its settings when it closes.")
    except Exception as exc:
        Utils.messagebox("OOTxMM Dolphin Setup", str(exc), error=True)
        raise


# --- BizHawk connector protocol over Dolphin memory ---------------------------------------------------------

class Bridge:
    def __init__(self) -> None:
        import dolphin_memory_engine
        self.dolphin = dolphin_memory_engine
        self.header: bytes | None = None
        self.rdram_base = RDRAM_BASE
        self.base_found = False
        self.next_locate = 0.0

    def locate_rdram(self) -> None:
        """Find where the emulated N64 RAM sits in MEM1: at the live mailbox, minus its RDRAM address.

        The Virtual Console allocates N64 RAM at runtime; RDRAM_BASE is where it was in testing, but the place can
        differ between setups. The ROM header lists both games' mailbox addresses, and the live mailbox's alive
        counter moves in gameplay, which rules out copies of the magic string.
        """
        if self.base_found or time.monotonic() < self.next_locate or self.header[0x18:0x20] != b"APIPC001":
            return
        self.next_locate = time.monotonic() + 2
        addresses = [int.from_bytes(self.header[o:o + 3], "big") for o in (0x34, 0x37)]
        mem_base, mem_size = MEM1
        data = self.dolphin.read_bytes(mem_base, mem_size)
        candidates = []
        index = data.find(b"OoTMM-IPC-RAM-1\0")
        while index != -1:
            for address in addresses:
                base = mem_base + index - address
                if base % 4 == 0 and base >= mem_base and base + RDRAM_SIZE <= mem_base + mem_size:
                    candidates.append((base, mem_base + index))
            index = data.find(b"OoTMM-IPC-RAM-1\0", index + 1)
        if not candidates:
            return

        # Either game's address fits a mailbox, so the live one can also yield a wrong base. Try first the bases with
        # the N64's memory size word, then the known base.
        def rank(candidate: tuple[int, int]) -> tuple[bool, bool]:
            word = candidate[0] - mem_base + OS_MEM_SIZE_OFFSET
            return data[word:word + 4] != RDRAM_SIZE.to_bytes(4, "big"), candidate[0] != RDRAM_BASE

        candidates.sort(key=rank)
        before = [self.dolphin.read_bytes(mailbox + 20, 4) for _, mailbox in candidates]
        time.sleep(0.2)
        for (base, mailbox), alive in zip(candidates, before):
            if self.dolphin.read_bytes(mailbox + 20, 4) != alive:
                logger.info(f"Dolphin: N64 memory found at {base:#x}")
                self.rdram_base = base
                self.base_found = True
                return

    def ready(self) -> bool:
        if not self.dolphin.is_hooked():
            self.header = None
            self.dolphin.hook()
            if not self.dolphin.is_hooked():
                return False
        if self.header is None:
            self.base_found = False
            try:
                self.header = self.find_header()
            except RuntimeError:  # hooked to Dolphin with no game running
                self.dolphin.un_hook()
                return False
        return self.header is not None

    def find_header(self) -> bytes | None:
        # The Virtual Console keeps copies of the ROM header in MEM1; the ROM itself is in MEM2, out of reach.
        base, size = MEM1
        for offset in range(0, size, 1 << 20):
            # Overlap the chunks by one header, so a header across a boundary is found too.
            chunk = self.dolphin.read_bytes(base + offset, min((1 << 20) + 0x40, size - offset))
            index = chunk.find(b"OOT+MM COMBO")
            while index != -1:
                start = index - 0x20
                if start >= 0 and start + 0x40 <= len(chunk) and chunk[start:start + 4] == b"\x80\x37\x12\x40":
                    return bytes(chunk[start:start + 0x40])
                index = chunk.find(b"OOT+MM COMBO", index + 1)
        return None

    def read(self, domain: str, address: int, size: int) -> bytes:
        if domain == "ROM" and 0 <= address and address + size <= 0x40:
            return self.header[address:address + size]
        if domain != "RDRAM" or address < 0 or address + size > RDRAM_SIZE:
            raise ValueError(f"Cannot read {domain} {address:#x}+{size:#x} on Dolphin")
        self.locate_rdram()
        return self.dolphin.read_bytes(self.rdram_base + address, size)

    def handle(self, req: dict) -> dict:
        kind = req["type"]
        if kind == "PING":
            return {"type": "PONG"}
        if kind == "SYSTEM":
            return {"type": "SYSTEM_RESPONSE", "value": "N64"}
        if kind == "PREFERRED_CORES":
            return {"type": "PREFERRED_CORES_RESPONSE", "value": {"N64": "Dolphin"}}
        if kind == "HASH":
            return {"type": "HASH_RESPONSE", "value": hashlib.sha1(self.header).hexdigest().upper()}
        if kind == "MEMORY_SIZE":
            return {"type": "MEMORY_SIZE_RESPONSE", "value": RDRAM_SIZE if req["domain"] == "RDRAM" else 0x40}
        if kind == "GUARD":
            expected = base64.b64decode(req["expected_data"])
            valid = self.read(req["domain"], req["address"], len(expected)) == expected
            return {"type": "GUARD_RESPONSE", "value": valid, "address": req["address"]}
        if kind == "LOCK":
            return {"type": "LOCKED"}
        if kind == "UNLOCK":
            return {"type": "UNLOCKED"}
        if kind == "READ":
            data = self.read(req["domain"], req["address"], req["size"])
            return {"type": "READ_RESPONSE", "value": base64.b64encode(data).decode("ascii")}
        if kind == "WRITE":
            data = base64.b64decode(req["value"])
            if req["domain"] != "RDRAM" or req["address"] < 0 or req["address"] + len(data) > RDRAM_SIZE:
                raise ValueError(f"Cannot write {req['domain']} {req['address']:#x} on Dolphin")
            self.locate_rdram()
            self.dolphin.write_bytes(self.rdram_base + req["address"], data)
            return {"type": "WRITE_RESPONSE"}
        if kind == "DISPLAY_MESSAGE":
            return {"type": "DISPLAY_MESSAGE_RESPONSE"}
        if kind == "SET_MESSAGE_INTERVAL":
            return {"type": "SET_MESSAGE_INTERVAL_RESPONSE"}
        return {"type": "ERROR", "err": f"Unknown command: {kind}"}

    def process(self, line: str) -> str:
        if line == "VERSION":
            return "1"
        responses = []
        failed_guard = None
        for req in json.loads(line):
            if failed_guard is not None:  # like the Lua connector, a failed guard skips the rest
                responses.append(failed_guard)
                continue
            res = self.handle(req)
            if res["type"] == "GUARD_RESPONSE" and not res["value"]:
                failed_guard = res
            responses.append(res)
        return json.dumps(responses)

    def serve(self, server: socket.socket) -> None:
        waiting_logged = False
        while True:
            conn, _ = server.accept()
            with conn:
                try:
                    # Refuse the client until the game is running; it retries on its own.
                    if not self.ready():
                        if not waiting_logged:
                            logger.info("Dolphin: waiting for the OOTxMM Virtual Console game to start")
                            waiting_logged = True
                        time.sleep(1)
                        continue
                    waiting_logged = False
                    logger.info("Dolphin: game found")
                    with conn.makefile("rb") as reader:
                        for raw in reader:
                            conn.sendall(self.process(raw.decode("utf-8").strip()).encode("utf-8") + b"\n")
                except (OSError, RuntimeError, ValueError) as exc:
                    # Dolphin closed or the game stopped: drop the client and look for the game again.
                    # Unhook too, or a stopped emulator keeps the hook and every retry fails the same way.
                    logger.info(f"Dolphin: connection lost ({exc})")
                    self.header = None
                    try:
                        self.dolphin.un_hook()
                    except Exception:
                        pass
                    time.sleep(1)


def start_bridge() -> None:
    for port in PORTS:
        try:
            server = socket.create_server(("127.0.0.1", port))
            break
        except OSError:
            continue
    else:
        raise OSError("No free connector port between 43055 and 43059")
    threading.Thread(target=Bridge().serve, args=(server,), daemon=True, name="DolphinBridge").start()


def run_client(*args: str) -> None:
    start_bridge()
    from worlds._bizhawk.context import BizHawkClientContext, launch
    make_gui = BizHawkClientContext.make_gui

    def make_dolphin_gui(self):
        ui = make_gui(self)
        ui.base_title = "OOTxMM Dolphin Client"  # the BizHawk title made players think they had the wrong client
        return ui

    BizHawkClientContext.make_gui = make_dolphin_gui
    launch(*args)


def launch_client(*args: str) -> None:
    launch_component(run_client, name="OOTxMMDolphinClient", args=args)


def launch_setup(*args: str) -> None:
    launch_component(run_setup, name="OOTxMMDolphinSetup", args=args)


components.append(Component("OOTxMM Dolphin Client", func=launch_client, component_type=Type.CLIENT,
                            game_name="OOTxMM",
                            description="Play OOTxMM in Dolphin: connects the game to Archipelago."))
components.append(Component("OOTxMM Dolphin Setup", func=launch_setup, component_type=Type.ADJUSTER,
                            game_name="OOTxMM",
                            description="Put your patched OOTxMM ROM into Majora's Mask Virtual Console in Dolphin."))
