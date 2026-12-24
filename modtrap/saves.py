"""The game's saves against the load order (MT113, DESIGN§64): which plugins a save was made with that the modlist
no longer has active. Only the head of a save is read, up to its list of plugins; nothing is written.

The character's name is read past and never given out, and a save is told by its number and date, since its file name
holds that name too.
"""

from __future__ import annotations

import os
import struct
import time
import zlib
from pathlib import Path

from . import gamelogs, model
from .instance import fold

MAGIC = b"TESV_SAVEGAME"
UNPACKED = 1024 * 1024                  # of the packed part, what is unpacked at most: the plugins stand at its start


class Unreadable(Exception):
    """Not a save this can read; the text says why."""


def lz4(data: bytes, most: int) -> bytes:
    """The first `most` bytes (or a few more) of an LZ4 block: our own few lines, since Python has none."""
    out, i, n = bytearray(), 0, len(data)
    while i < n and len(out) < most:
        token = data[i]
        i += 1
        run = token >> 4
        if run == 15:
            while i < n:
                run += data[i]
                i += 1
                if data[i - 1] != 255:
                    break
        out += data[i:i + run]
        i += run
        if i + 2 > n:
            break
        back = data[i] | data[i + 1] << 8
        i += 2
        if back == 0 or back > len(out):
            raise Unreadable("its packed part is damaged")
        size = token & 15
        if size == 15:
            while i < n:
                size += data[i]
                i += 1
                if data[i - 1] != 255:
                    break
        size += 4
        start = len(out) - back
        if size <= back:
            out += out[start:start + size]
        else:                                             # the copy runs into what it writes: repeated
            piece = bytes(out[start:])
            out += (piece * (size // back + 1))[:size]
    return bytes(out)


def read(path: Path) -> dict:
    """{"number", "level", "game_date", "plugins"} of a save; Unreadable where it is none, or of a form not known."""
    with open(path, "rb") as f:
        head = f.read(64 * 1024)
        if head[:13] != MAGIC:
            raise Unreadable("it is not a Skyrim save")
        try:
            size, version, number = struct.unpack_from("<III", head, 13)
            pos = 25

            def words() -> str:
                nonlocal pos
                n = struct.unpack_from("<H", head, pos)[0]
                raw = head[pos + 2:pos + 2 + n]
                pos += 2 + n
                return raw.decode("utf-8", "replace")
            words()                                       # the character's name: read past
            level = struct.unpack_from("<I", head, pos)[0]
            pos += 4
            words()                                       # where they stand
            game_date = words()
            words()                                       # their race
            pos += 2 + 4 + 4 + 8                          # sex, experience twice, the time of saving
            wide, high = struct.unpack_from("<II", head, pos)
            pos += 8
            packed = struct.unpack_from("<H", head, pos)[0] if version >= 12 else 0
            if wide > 8192 or high > 8192:
                raise Unreadable("its picture's size makes no sense")
            f.seek(17 + size + wide * high * (4 if version >= 12 else 3))
            if packed:
                _whole, n = struct.unpack("<II", f.read(8))
                data = f.read(min(n, 4 * UNPACKED))
                body = lz4(data, UNPACKED) if packed == 2 else zlib.decompressobj().decompress(data, UNPACKED)
            else:
                body = f.read(UNPACKED)
            form, at = body[0], 5
            plugins = []

            def names(count: int) -> None:
                nonlocal at
                for _ in range(count):
                    n = struct.unpack_from("<H", body, at)[0]
                    plugins.append(body[at + 2:at + 2 + n].decode("utf-8", "replace"))
                    at += 2 + n
            count = body[at]
            at += 1
            names(count)
            if version >= 12 and form >= 78:
                count = struct.unpack_from("<H", body, at)[0]
                at += 2
                names(count)
        except (struct.error, IndexError, zlib.error):
            raise Unreadable("its head could not be read through") from None
    return {"number": number, "level": level, "game_date": game_date, "plugins": plugins}


def folder(m: model.Model, docs: Path | None = None) -> tuple[Path | None, str]:
    """Where this profile's saves are: the profile's own folder where MO2 keeps them there, else the game's."""
    own = m.instance.profiles_dir / m.instance.profile / "saves"
    try:
        if any(e.name.lower().endswith(".ess") for e in os.scandir(own)):
            return own, "the profile's own saves"
    except OSError:
        pass
    g = gamelogs.game_folder(m.instance, docs)
    return (g / "Saves", "the game's saves folder") if g is not None else (None, "")


def check(m: model.Model, limit: int = 10, docs: Path | None = None) -> dict:
    """The newest saves, each with the plugins it was made with that are not active now."""
    where, told = folder(m, docs)
    try:
        files = sorted(((e.stat().st_mtime, Path(e.path)) for e in os.scandir(where) if e.name.lower().endswith(".ess")), reverse=True) if where else []
    except OSError:
        files = []
    active = {f for f, r in m.plugins.items() if r.active and r.source is not None}
    rows = []
    for when, path in files[:limit]:
        row: dict = {"when": time.strftime("%Y-%m-%d %H:%M", time.localtime(when))}
        try:
            s = read(path)
        except (Unreadable, OSError) as e:
            rows.append(dict(row, unreadable=str(e) if isinstance(e, Unreadable) else type(e).__name__))
            continue
        gone = [p for p in s["plugins"] if fold(p) not in active]
        had = {fold(p) for p in s["plugins"]}
        rows.append(dict(row, save=s["number"], level=s["level"], game_date=s["game_date"], plugins=len(s["plugins"]), no_longer_active=gone[:60], no_longer_active_count=len(gone),
                         new_since=sum(1 for f in active if f not in had)))
    return {"where": told, "saves": len(files), "rows": rows}


__all__ = ["Unreadable", "check", "folder", "lz4", "read"]
