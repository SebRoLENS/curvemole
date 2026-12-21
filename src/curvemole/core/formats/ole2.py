"""Minimal reader of OLE2 / Compound File Binary containers ([MS-CFB], documented).

Only what spectrometer files need: list and read streams (FAT, DIFAT,
mini-FAT and the directory tree). Read-only, bounded and defensive.
"""

from __future__ import annotations

import struct

from curvemole.core.formats.base import FormatError
from curvemole.i18n import _

SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
END_OF_CHAIN = 0xFFFFFFFE
FREE = 0xFFFFFFFF
MAX_CHAIN = 1 << 22


class CompoundFile:
    def __init__(self, data: bytes) -> None:
        if len(data) < 512 or not data.startswith(SIGNATURE):
            raise FormatError(_("Not an OLE2 compound file."))
        self.data = data
        (major, byte_order, sector_shift, mini_shift) = struct.unpack_from("<HHHH", data, 26)
        if byte_order != 0xFFFE or sector_shift not in (9, 12) or mini_shift != 6:
            raise FormatError(_("Unsupported OLE2 compound file header."))
        self.sector_size = 1 << sector_shift
        self.mini_size = 1 << mini_shift
        (_dir_sectors, fat_sectors, first_dir, _transaction, self.cutoff, first_mini_fat, mini_fat_sectors,
         first_difat, difat_sectors) = struct.unpack_from("<9I", data, 40)
        difat = list(struct.unpack_from("<109I", data, 76))
        sector = first_difat
        per = self.sector_size // 4 - 1
        file_sectors = max(0, len(data) // self.sector_size - 1)
        visited: set[int] = set()
        # Header counts are untrusted: a DIFAT sector can never repeat and no
        # chain can be longer than the file.
        for _unused in range(min(difat_sectors, file_sectors)):
            if sector in (END_OF_CHAIN, FREE):
                break
            if sector in visited:
                raise FormatError(_("The OLE2 sector chain is corrupted."))
            visited.add(sector)
            values = struct.unpack_from(f"<{per + 1}I", self._sector(sector))
            difat.extend(values[:per])
            sector = values[per]
        fat_ids = [value for value in difat if value not in (FREE, END_OF_CHAIN)][:fat_sectors]
        if len(set(fat_ids)) != len(fat_ids):
            raise FormatError(_("The OLE2 sector chain is corrupted."))
        fat = bytearray()
        for value in fat_ids:
            fat += self._sector(value)
        self.fat = struct.unpack(f"<{len(fat) // 4}I", bytes(fat))
        directory = self._chain_bytes(first_dir, self.fat, self._sector)
        self.entries = []
        for offset in range(0, len(directory) - 127, 128):
            raw = directory[offset:offset + 128]
            length = struct.unpack_from("<H", raw, 64)[0]
            name = raw[:max(0, min(length, 64) - 2)].decode("utf-16-le", errors="replace")
            kind = raw[66]
            start = struct.unpack_from("<I", raw, 116)[0]
            size = struct.unpack_from("<Q", raw, 120)[0]
            if major == 3:
                size &= 0xFFFFFFFF
            self.entries.append((name, kind, start, size))
        if not self.entries or self.entries[0][1] != 5:
            raise FormatError(_("The OLE2 directory has no root entry."))
        mini_fat = self._chain_bytes(first_mini_fat, self.fat, self._sector) if mini_fat_sectors else b""
        self.mini_fat = struct.unpack(f"<{len(mini_fat) // 4}I", mini_fat) if mini_fat else ()
        root = self.entries[0]
        self.mini_stream = self._chain_bytes(root[2], self.fat, self._sector)[:root[3]] if root[3] else b""

    def _sector(self, number: int) -> bytes:
        start = (number + 1) * self.sector_size
        if number >= 0xFFFFFFFA or start + self.sector_size > len(self.data) + self.sector_size:
            raise FormatError(_("An OLE2 sector lies past the end of the file (truncated file)."))
        return self.data[start:start + self.sector_size].ljust(self.sector_size, b"\0")

    def _mini_sector(self, number: int) -> bytes:
        start = number * self.mini_size
        if start + self.mini_size > len(self.mini_stream):
            raise FormatError(_("An OLE2 mini sector lies past the end of the mini stream."))
        return self.mini_stream[start:start + self.mini_size]

    @staticmethod
    def _chain_bytes(start: int, table, reader) -> bytes:
        output = bytearray()
        sector, seen = start, 0
        visited = bytearray(len(table))
        while sector not in (END_OF_CHAIN, FREE):
            # A sector can appear only once in a chain: a repeat is a cycle.
            if sector >= len(table) or visited[sector] or seen > MAX_CHAIN:
                raise FormatError(_("The OLE2 sector chain is corrupted."))
            visited[sector] = 1
            output += reader(sector)
            sector = table[sector]
            seen += 1
        return bytes(output)

    def streams(self) -> list[str]:
        return [name for name, kind, _, _ in self.entries if kind == 2]

    def read(self, name: str) -> bytes:
        for entry_name, kind, start, size in self.entries:
            if kind == 2 and entry_name == name:
                if size < self.cutoff:
                    return self._chain_bytes(start, self.mini_fat, self._mini_sector)[:size]
                return self._chain_bytes(start, self.fat, self._sector)[:size]
        raise FormatError(_("The compound file has no stream named '{name}'.").format(name=name))
