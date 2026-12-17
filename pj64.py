"""Luna's Project64 support: connect the combined ROM to Archipelago on Windows.

"OOTxMM Project64 Client" reads and writes Project64's emulated N64 memory directly through Win32
process-memory APIs and serves Archipelago's BizHawk connector protocol, so the OOTxMM client runs
unchanged with no plugins, scripts, or debugger setup inside Project64.
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import logging
import socket
import sys
import threading
import time
from typing import Iterator

from worlds.LauncherComponents import Component, Type, components, launch as launch_component

logger = logging.getLogger("Client")

RDRAM_SIZE = 8 << 20
MIN_ROM_REGION = 32 << 20
ROM_MAGIC = b"\x80\x37\x12\x40"
ROM_TITLE_PREFIX = b"OOT+MM COMBO"
DIR_MAGIC = b"APIPC001"
MAILBOX_MAGIC = b"OoTMM-IPC-RAM-1\x00"
OS_MEM_SIZE_OFFSET = 0x318
OS_MEM_SIZE_8MB = b"\x00\x80\x00\x00"
PROCESS_NAMES = ("project64.exe",)
PORTS = range(43055, 43060)


def swap32(data: bytes) -> bytes:
    """Convert between Project64's 32-bit word-swapped memory and N64 big-endian bytes."""
    if len(data) & 3:
        raise ValueError("swap32 requires a 4-byte aligned length")
    out = bytearray(len(data))
    out[0::4] = data[3::4]
    out[1::4] = data[2::4]
    out[2::4] = data[1::4]
    out[3::4] = data[0::4]
    return bytes(out)


SWAPPED_MAILBOX_MAGIC = swap32(MAILBOX_MAGIC)


# --- Win32 process memory access ----------------------------------------------------------------------------

TH32CS_SNAPPROCESS = 0x00000002
PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_ACCESS = PROCESS_VM_OPERATION | PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_QUERY_INFORMATION
STILL_ACTIVE = 259
MEM_COMMIT = 0x1000
PAGE_NOACCESS = 0x01
PAGE_READONLY = 0x02
PAGE_READWRITE = 0x04
PAGE_EXECUTE_READ = 0x20
PAGE_EXECUTE_READWRITE = 0x40
PAGE_GUARD = 0x100
READABLE_PROTECT = PAGE_READONLY | PAGE_READWRITE | PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE


class Win32ProcessMemory:
    """Read and write memory of a running Project64 process on Windows."""

    def __init__(self, process_names: tuple[str, ...] = PROCESS_NAMES) -> None:
        self.process_names = tuple(name.lower() for name in process_names)
        self.pid: int | None = None
        self.handle: int | None = None
        self._kernel32 = None
        self._pe32_cls = None
        self._mbi_cls = None

    def _init_win32(self) -> None:
        if self._kernel32 is not None:
            return
        if sys.platform != "win32":
            raise RuntimeError("OOTxMM Project64 Client only supports Windows.")

        from ctypes import wintypes

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        class MEMORY_BASIC_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BaseAddress", ctypes.c_void_p),
                ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wintypes.DWORD),
                ("RegionSize", ctypes.c_size_t),
                ("State", wintypes.DWORD),
                ("Protect", wintypes.DWORD),
                ("Type", wintypes.DWORD),
            ]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        k32.Process32FirstW.restype = wintypes.BOOL
        k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        k32.Process32NextW.restype = wintypes.BOOL
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.GetExitCodeProcess.restype = wintypes.BOOL
        k32.VirtualQueryEx.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(MEMORY_BASIC_INFORMATION), ctypes.c_size_t,
        ]
        k32.VirtualQueryEx.restype = ctypes.c_size_t
        k32.ReadProcessMemory.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
        ]
        k32.ReadProcessMemory.restype = wintypes.BOOL
        k32.WriteProcessMemory.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
        ]
        k32.WriteProcessMemory.restype = wintypes.BOOL

        self._kernel32 = k32
        self._pe32_cls = PROCESSENTRY32W
        self._mbi_cls = MEMORY_BASIC_INFORMATION

    def _find_pids(self) -> list[int]:
        self._init_win32()
        k32 = self._kernel32
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == ctypes.c_void_p(-1).value:
            return []
        pids = []
        try:
            entry = self._pe32_cls()
            entry.dwSize = ctypes.sizeof(entry)
            if k32.Process32FirstW(snap, ctypes.byref(entry)):
                while True:
                    if entry.szExeFile.lower() in self.process_names:
                        pids.append(int(entry.th32ProcessID))
                    if not k32.Process32NextW(snap, ctypes.byref(entry)):
                        break
        finally:
            k32.CloseHandle(snap)
        return pids

    def is_attached(self) -> bool:
        if not self.handle:
            return False
        code = ctypes.c_ulong(0)
        if not self._kernel32.GetExitCodeProcess(self.handle, ctypes.byref(code)):
            self.close()
            return False
        if code.value != STILL_ACTIVE:
            self.close()
            return False
        return True

    def attach(self) -> bool:
        if self.is_attached():
            return True
        self._init_win32()
        for pid in self._find_pids():
            handle = self._kernel32.OpenProcess(PROCESS_ACCESS, False, pid)
            if handle:
                self.pid = pid
                self.handle = handle
                return True
        return False

    def close(self) -> None:
        if self.handle and self._kernel32 is not None:
            self._kernel32.CloseHandle(self.handle)
        self.handle = None
        self.pid = None

    def iter_regions(self) -> Iterator[tuple[int, int, int]]:
        if not self.handle:
            return
        k32 = self._kernel32
        mbi = self._mbi_cls()
        mbi_size = ctypes.sizeof(mbi)
        max_addr = 0x7FFFFFFFFFFF if ctypes.sizeof(ctypes.c_void_p) == 8 else 0x7FFFFFFF
        addr = 0
        while addr < max_addr:
            if not k32.VirtualQueryEx(self.handle, ctypes.c_void_p(addr), ctypes.byref(mbi), mbi_size):
                break
            size = int(mbi.RegionSize)
            if size <= 0:
                break
            protect = int(mbi.Protect)
            if (mbi.State == MEM_COMMIT
                    and (protect & READABLE_PROTECT)
                    and not (protect & (PAGE_GUARD | PAGE_NOACCESS))):
                yield int(mbi.BaseAddress or 0), size, protect
            addr = int(mbi.BaseAddress or 0) + size

    def read_raw(self, address: int, size: int) -> bytes:
        if not self.handle:
            raise OSError("Project64 process is not attached")
        buf = (ctypes.c_ubyte * size)()
        read = ctypes.c_size_t(0)
        ok = self._kernel32.ReadProcessMemory(
            self.handle, ctypes.c_void_p(address), buf, size, ctypes.byref(read),
        )
        if not ok or read.value != size:
            raise OSError(f"ReadProcessMemory failed at {address:#x} ({size} bytes)")
        return bytes(buf)

    def write_raw(self, address: int, data: bytes) -> None:
        if not self.handle:
            raise OSError("Project64 process is not attached")
        size = len(data)
        buf = (ctypes.c_ubyte * size).from_buffer_copy(data)
        written = ctypes.c_size_t(0)
        ok = self._kernel32.WriteProcessMemory(
            self.handle, ctypes.c_void_p(address), buf, size, ctypes.byref(written),
        )
        if not ok or written.value != size:
            raise OSError(f"WriteProcessMemory failed at {address:#x} ({size} bytes)")


# --- BizHawk connector protocol over Project64 memory -------------------------------------------------------

class Bridge:
    def __init__(self, memory: Win32ProcessMemory | None = None) -> None:
        self.memory = memory if memory is not None else Win32ProcessMemory()
        self.header: bytes | None = None
        self.rom_base: int | None = None
        self.rdram_base: int | None = None
        self.rdram_verified = False
        self.next_locate = 0.0

    def reset(self) -> None:
        self.header = None
        self.rom_base = None
        self.rdram_base = None
        self.rdram_verified = False
        self.next_locate = 0.0
        self.memory.close()

    def _directory_offsets(self) -> tuple[int, ...]:
        if not self.header or self.header[0x18:0x20] != DIR_MAGIC:
            return ()
        offsets = []
        for pos in (0x34, 0x37):
            addr = int.from_bytes(self.header[pos:pos + 3], "big")
            if addr % 4 == 0 and addr + len(MAILBOX_MAGIC) <= RDRAM_SIZE:
                offsets.append(addr)
        return tuple(offsets)

    def _find_rom(self) -> tuple[int, bytes] | None:
        for base, size, _ in self.memory.iter_regions():
            if size < MIN_ROM_REGION:
                continue
            try:
                header = swap32(self.memory.read_raw(base, 0x40))
            except OSError:
                continue
            if header[:4] == ROM_MAGIC and header[0x20:0x34].startswith(ROM_TITLE_PREFIX):
                return base, header
        return None

    def _find_rdram(self) -> tuple[int | None, bool]:
        candidates = [
            base for base, size, protect in self.memory.iter_regions()
            if size == RDRAM_SIZE and (protect & PAGE_READWRITE)
        ]
        if not candidates:
            return None, False

        offsets = self._directory_offsets()
        if offsets:
            for base in candidates:
                for addr in offsets:
                    try:
                        if self.memory.read_raw(base + addr, len(MAILBOX_MAGIC)) == SWAPPED_MAILBOX_MAGIC:
                            return base, True
                    except OSError:
                        break

        for base in candidates:
            try:
                if SWAPPED_MAILBOX_MAGIC in self.memory.read_raw(base, RDRAM_SIZE):
                    return base, True
            except OSError:
                continue

        # Before gameplay initializes the mailbox, identify RDRAM by the N64 OS 8 MiB memory size word.
        for base in candidates:
            try:
                if swap32(self.memory.read_raw(base + OS_MEM_SIZE_OFFSET, 4)) == OS_MEM_SIZE_8MB:
                    return base, False
            except OSError:
                continue

        if len(candidates) == 1:
            return candidates[0], False
        return None, False

    def _refresh_rdram(self) -> None:
        if self.rdram_verified or time.monotonic() < self.next_locate:
            return
        self.next_locate = time.monotonic() + 2.0
        base, verified = self._find_rdram()
        if base is not None:
            if base != self.rdram_base or verified:
                logger.info(f"Project64: N64 memory found at {base:#x}")
            self.rdram_base = base
            self.rdram_verified = verified

    def _check_rom_still_loaded(self) -> None:
        if self.rom_base is None or self.header is None:
            raise OSError("ROM is not loaded")
        current = swap32(self.memory.read_raw(self.rom_base, 0x40))
        if current != self.header:
            raise OSError("ROM changed or closed in Project64")

    def ready(self) -> bool:
        if not self.memory.is_attached():
            self.reset()
            if not self.memory.attach():
                return False
        if self.header is None:
            found_rom = self._find_rom()
            if found_rom is None:
                return False
            self.rom_base, self.header = found_rom
        if self.rdram_base is None:
            base, verified = self._find_rdram()
            if base is None:
                self.header = None
                self.rom_base = None
                return False
            self.rdram_base = base
            self.rdram_verified = verified
        return True

    def read(self, domain: str, address: int, size: int) -> bytes:
        if size < 0:
            raise ValueError(f"Invalid read size {size}")
        if domain == "ROM" and 0 <= address and address + size <= 0x40:
            self._check_rom_still_loaded()
            return self.header[address:address + size]
        if domain != "RDRAM" or address < 0 or address + size > RDRAM_SIZE:
            raise ValueError(f"Cannot read {domain} {address:#x}+{size:#x} on Project64")
        if size == 0:
            return b""
        self._refresh_rdram()
        aligned_start = address & ~3
        aligned_end = (address + size + 3) & ~3
        raw = self.memory.read_raw(self.rdram_base + aligned_start, aligned_end - aligned_start)
        data = swap32(raw)
        offset = address - aligned_start
        return data[offset:offset + size]

    def write(self, domain: str, address: int, data: bytes) -> None:
        if domain != "RDRAM" or address < 0 or address + len(data) > RDRAM_SIZE:
            raise ValueError(f"Cannot write {domain} {address:#x} on Project64")
        if not data:
            return
        self._refresh_rdram()
        aligned_start = address & ~3
        aligned_end = (address + len(data) + 3) & ~3
        if aligned_start == address and aligned_end == address + len(data):
            self.memory.write_raw(self.rdram_base + aligned_start, swap32(data))
            return
        existing = bytearray(swap32(self.memory.read_raw(
            self.rdram_base + aligned_start, aligned_end - aligned_start,
        )))
        offset = address - aligned_start
        existing[offset:offset + len(data)] = data
        self.memory.write_raw(self.rdram_base + aligned_start, swap32(bytes(existing)))

    def handle(self, req: dict) -> dict:
        kind = req["type"]
        if kind == "PING":
            return {"type": "PONG"}
        if kind == "SYSTEM":
            return {"type": "SYSTEM_RESPONSE", "value": "N64"}
        if kind == "PREFERRED_CORES":
            return {"type": "PREFERRED_CORES_RESPONSE", "value": {"N64": "Project64"}}
        if kind == "HASH":
            self._check_rom_still_loaded()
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
            self.write(req["domain"], req["address"], data)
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
                            logger.info("Project64: waiting for OOTxMM to start in Project64")
                            waiting_logged = True
                        time.sleep(1)
                        continue
                    waiting_logged = False
                    logger.info("Project64: game found")
                    with conn.makefile("rb") as reader:
                        for raw in reader:
                            conn.sendall(self.process(raw.decode("utf-8").strip()).encode("utf-8") + b"\n")
                except (OSError, RuntimeError, ValueError) as exc:
                    logger.info(f"Project64: connection lost ({exc})")
                    self.reset()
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
    threading.Thread(target=Bridge().serve, args=(server,), daemon=True, name="Project64Bridge").start()


def run_client(*args: str) -> None:
    if sys.platform != "win32":
        import Utils
        Utils.messagebox("OOTxMM Project64 Client",
                         "OOTxMM Project64 Client only supports Windows.", error=True)
        return
    start_bridge()
    from worlds._bizhawk.context import BizHawkClientContext, launch
    make_gui = BizHawkClientContext.make_gui

    def make_pj64_gui(self):
        ui = make_gui(self)
        ui.base_title = "OOTxMM Project64 Client"
        return ui

    BizHawkClientContext.make_gui = make_pj64_gui
    launch(*args)


def launch_client(*args: str) -> None:
    launch_component(run_client, name="OOTxMMProject64Client", args=args)


components.append(Component("OOTxMM Project64 Client", func=launch_client, component_type=Type.CLIENT,
                            game_name="OOTxMM",
                            description="Play OOTxMM in Luna's Project64 (Windows): connects the game to Archipelago."))
