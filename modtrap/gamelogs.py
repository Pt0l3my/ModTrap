"""The logs Skyrim, its script extender and MO2 leave on this PC, found and read (MT113, DESIGN§64). Only read.

Where they are: the game writes under the account's Documents folder, in `My Games/<the game's own folder>`; the
script extender and its plugins under `SKSE` in there, crash loggers beside them, Papyrus under `Logs/Script`. A
file a program writes through MO2 into the game's Data folder lands in MO2's overwrite folder. MO2's own logs are in
the modlist's `logs` folder.

A log is named `kind/file name` and is found again only among the files listed: no path is ever taken from who asks.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from .instance import Instance

READ_CAP = 24 * 1024 * 1024         # of a larger log, the last part of this size is read
LINE_CAP = 1200                     # characters of one line that are given
LISTED = 400
GAME_FOLDERS = ("Skyrim Special Edition", "Skyrim Special Edition GOG", "Skyrim Special Edition EPIC", "Skyrim VR", "SkyrimVR")
CRASH_NAME = re.compile(r"^(crash|trainwreck)[-_ ].*\.(log|txt)$", re.IGNORECASE)
PAPYRUS_TIME = re.compile(r"^\[[^\]]{8,40}\]\s*")


def documents() -> Path | None:
    """This account's Documents folder, wherever Windows has it (it is often moved to another drive)."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class Guid(ctypes.Structure):
        _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

    # FOLDERID_Documents
    want = Guid(0xFDD39AD0, 0x238F, 0x46AF, (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
    out = ctypes.c_wchar_p()
    shell32, ole32 = ctypes.windll.shell32, ctypes.windll.ole32
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    shell32.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(Guid), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
    if shell32.SHGetKnownFolderPath(ctypes.byref(want), 0, None, ctypes.byref(out)) != 0:
        return None
    try:
        return Path(out.value) if out.value else None
    finally:
        ole32.CoTaskMemFree(ctypes.cast(out, ctypes.c_void_p))


def game_folder(inst: Instance, docs: Path | None = None) -> Path | None:
    """The game's own folder under Documents. With several there (two editions installed), the one whose script
    extender log is newest; a VR modlist takes the VR one."""
    docs = docs or documents()
    if docs is None:
        return None
    vr = "vr" in (inst.game_name or "").lower()
    found = [docs / "My Games" / n for n in GAME_FOLDERS if ("VR" in n) == vr]
    found = [p for p in found if p.is_dir()]

    def last(p: Path) -> float:
        times = [0.0]
        for f in (p / "SKSE" / "skse64.log", p / "SKSE" / "sksevr.log", p / "SKSE"):
            try:
                times.append(f.stat().st_mtime)
            except OSError:
                pass
        return max(times)
    return max(found, key=last) if found else None


def places(inst: Instance, docs: Path | None = None) -> dict[str, list[Path]]:
    """Where each kind of log is looked for."""
    g = game_folder(inst, docs)
    over = inst.overwrite_dir
    return {
        "crash": ([g / "SKSE", g / "SKSE" / "Crashlogs"] if g else []) + [over / "SKSE", over / "SKSE" / "Crashlogs", over / "NetScriptFramework" / "Crash"],
        "skse": ([g / "SKSE"] if g else []) + [over / "SKSE" / "Plugins", over / "SKSE"],
        "papyrus": [g / "Logs" / "Script"] if g else [],
        "mo2": [inst.root / "logs"],
    }


def listing(inst: Instance, kind: str = "", docs: Path | None = None) -> list[dict]:
    """The logs there are, newest first: {"id", "kind", "name", "size", "when", "path"}. `path` is ModTrap's own."""
    out, seen = [], set()
    for k, folders in places(inst, docs).items():
        if kind and k != kind:
            continue
        for folder in folders:
            try:
                entries = list(os.scandir(folder))
            except OSError:
                continue
            for e in entries:
                low = e.name.lower()
                if not low.endswith((".log", ".txt")) or (k == "crash") != bool(CRASH_NAME.match(e.name) or folder.name in ("Crashlogs", "Crash")):
                    continue
                if low.endswith(".txt") and k not in ("crash",):
                    continue
                key = k + "/" + e.name
                try:
                    if key in seen or not e.is_file(follow_symlinks=False):
                        continue
                    st = e.stat()
                except OSError:
                    continue
                seen.add(key)
                out.append({"id": key, "kind": k, "name": e.name, "size": st.st_size, "when": st.st_mtime, "path": Path(e.path)})
    out.sort(key=lambda r: -r["when"])
    return out


def find(inst: Instance, log_id: str, docs: Path | None = None) -> dict | None:
    """The log of that id, among those listed; None when there is none."""
    kind = log_id.partition("/")[0].lower()
    return next((r for r in listing(inst, kind, docs) if r["id"].lower() == log_id.lower()), None)


def text(path: Path, cap: int = READ_CAP) -> tuple[str, bool]:
    """A log's text, and whether its beginning was left out for its size."""
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        cut = size > cap
        if cut:
            f.seek(size - cap)
        raw = f.read(cap)
    if cut:
        raw = raw[raw.find(b"\n") + 1:]
    return decoded(raw), cut


def decoded(raw: bytes) -> str:
    """A text's bytes, in whichever of the usual encodings they are."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def lines(path: Path, find_text: str = "", start: int | None = None, limit: int = 200) -> dict:
    """A window of a log: the last `limit` lines, or `limit` from line `start` on (1 is the first); with
    `find_text`, only the lines that hold it, any case."""
    return lines_of(*text(path), find_text, start, limit)


def lines_of(body: str, cut: bool, find_text: str = "", start: int | None = None, limit: int = 200) -> dict:
    """`lines` for a log already read."""
    rows = list(enumerate(body.splitlines(), 1))
    total = len(rows)
    if find_text:
        low = find_text.lower()
        rows = [r for r in rows if low in r[1].lower()]
    hits = len(rows)
    rows = [r for r in rows if r[0] >= start][:limit] if start is not None else rows[-limit:]
    return {"lines": ["%d: %s" % (n, t[:LINE_CAP]) for n, t in rows], "total": total, "matching": hits if find_text else None,
            "beginning_left_out": cut}


_PLACE = re.compile(r"\[([^\]\[]*)\]\.([A-Za-z0-9_]+)\.([A-Za-z0-9_:]+)\(\)")
_FORM = re.compile(r"\b[0-9A-Fa-f]{8}\b")


def papyrus(path: Path, limit: int = 40) -> dict:
    """The errors and warnings of a Papyrus log, grouped: the same message from the same script is one entry, with
    how often it came. The script named is the topmost one of the stack that follows the message."""
    return papyrus_of(*text(path), limit)


def papyrus_of(body: str, cut: bool, limit: int = 40) -> dict:
    """`papyrus` for a log already read."""
    groups: dict[tuple[str, str], dict] = {}
    now, total = None, 0
    for raw in body.splitlines():
        line = PAPYRUS_TIME.sub("", raw)
        low = line[:9].lower()
        if low.startswith(("error:", "warning:")):
            total += 1
            now = {"level": "error" if low.startswith("error") else "warning", "text": line.partition(":")[2].strip()[:400], "script": "", "function": ""}
            place = _PLACE.search(line)                      # some messages name the script themselves
            if place:
                now.update(script=place.group(2), function=place.group(3))
                _count(groups, now)
                now = None
            continue
        if now is not None:
            place = _PLACE.search(line)
            if place:
                now.update(script=place.group(2), function=place.group(3))
            if place or not raw.startswith(("\t", " ", "stack")) or not line.strip():
                if not place and line.strip().lower().startswith("stack"):
                    continue
                _count(groups, now)
                now = None
    if now is not None:
        _count(groups, now)
    rows = sorted(groups.values(), key=lambda g: -g["times"])
    return {"groups": rows[:limit], "different": len(rows), "lines_with_errors": total, "beginning_left_out": cut}


def _count(groups: dict, e: dict) -> None:
    key = (_FORM.sub("#", re.sub(r"\d+", "#", e["text"])), e["script"].lower())
    if key in groups:
        groups[key]["times"] += 1
    else:
        groups[key] = dict(e, times=1)


__all__ = ["decoded", "papyrus_of", "documents", "find", "game_folder", "lines", "lines_of", "listing", "papyrus", "places", "text"]
