"""The version of the game the modlist runs, and of its script extender (MT106, MO02§8).

MO2 tells an installer the game's version from the game's own program file in the game folder its settings name
(`gamePath`), and the script extender's from its loader in the same folder. ModTrap reads the same two files the
same way: the version a program file carries in its resources, as Windows shows it in the file's properties. Only
read, and kept while the file looks the same from outside.

A program file is read for the four numbers of its fixed version record: the record's mark (0xFEEF04BD) after the
name "VS_VERSION_INFO" written in two bytes to a letter. Nothing of the program is run.
"""

from __future__ import annotations

import re
import struct
from pathlib import Path

from .instance import Instance

GAMES = (("SkyrimVR.exe", "sksevr_loader.exe", True), ("SkyrimSE.exe", "skse64_loader.exe", False))
NAME = "VS_VERSION_INFO".encode("utf-16-le")
MARK = struct.pack("<I", 0xFEEF04BD)
READ_MAX = 256 * 1024 * 1024            # a program file larger than this is not read
_memo: dict[tuple, str | None] = {}


def file_version(path: Path) -> str | None:
    """The file version a Windows program file carries ("1.6.1170.0"), or None where it has none or cannot be read."""
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key in _memo:
        return _memo[key]
    got = None
    try:
        if st.st_size <= READ_MAX:
            with open(path, "rb") as f:
                data = f.read()
            at = data.rfind(NAME)
            while at >= 0 and got is None:
                m = data.find(MARK, at + len(NAME), at + len(NAME) + 64)
                if m >= 0 and m + 20 <= len(data):
                    ms, ls = struct.unpack_from("<II", data, m + 8)
                    got = "%d.%d.%d.%d" % (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)
                at = data.rfind(NAME, 0, at)
    except OSError:
        got = None
    _memo[key] = got
    return got


def parts(version: str) -> tuple[int, int, int, int] | None:
    """A version as MO2's installer reads one: four numbers divided by points, missing ones 0. None where it does
    not begin with a number."""
    m = re.match(r"\s*(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:\.(\d+))?", version or "")
    if not m:
        return None
    return tuple(int(x or 0) for x in m.groups())          # type: ignore[return-value]


def of(inst: Instance) -> dict:
    """The game of the modlist as MO2 sees it: {"game": its program file's name, "version", "vr", "extender",
    "extender_version", "folder"}; the versions are "" where the file is not there or carries none."""
    folder = inst.game_dir
    out = {"game": "", "version": "", "vr": "vr" in (inst.game_name or "").lower(), "extender": "", "extender_version": "",
           "folder": str(folder) if folder is not None else ""}
    if folder is None:
        return out
    for exe, loader, vr in GAMES:
        p = folder / exe
        if p.is_file():
            out.update(game=exe, version=file_version(p) or "", vr=vr or out["vr"], extender=loader)
            ld = folder / loader
            out["extender_version"] = (file_version(ld) or "") if ld.is_file() else ""
            break
    return out


def short(version: str) -> str:
    """A version as it is said: without a last part that is 0 ("1.6.1170")."""
    p = parts(version)
    if p is None:
        return version
    return ".".join(str(x) for x in (p[:3] if p[3] == 0 else p))


__all__ = ["file_version", "of", "parts", "short"]
