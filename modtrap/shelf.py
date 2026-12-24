"""The files Claude makes for the owner in the Chat (MT125, DESIGN§73): texts, copies of logs, and .zip or .7z archives of
them. They stand in one folder of the session's own, in ModTrap's folder, until the owner deletes them.

- A name is a bare file name with one of the endings below: never a path, never a kind of file that runs or that a
  browser would open as a page.
- What is written here was cleaned before (agenttools.py): what is on the shelf can be shown to others.
- Nothing here is ever sent anywhere: the page hands a file to the owner's browser at a press.
"""

from __future__ import annotations

import os
import re
import threading
import time
import zipfile
from pathlib import Path
from typing import Callable, Iterable

from . import logbook, paths, sevenz, sevenz_read

TEXTS = (".md", ".txt", ".log", ".csv", ".json", ".ini", ".toml", ".yaml", ".yml", ".xml", ".diff", ".patch")
PACKED = (".zip", ".7z")
TEXT_MOST = 32 * 1024 * 1024            # bytes of one text
FILES_MOST = 200
ROOM = 512 * 1024 * 1024                # bytes of all of them together
SHOWN = 300_000                         # characters of a text the page shows
NAME_MOST = 120
LISTED = 400                            # names an archive's contents are told by
BLOCK = 1024 * 1024
_WINDOWS = re.compile(r"(?i)(?:con|prn|aux|nul|com\d|lpt\d|conin\$|conout\$)(?:\.|$)")       # names Windows keeps for itself


class Refused(Exception):
    """It cannot be done; the text says why."""


def fault(name: object, endings: tuple[str, ...] = TEXTS + PACKED) -> str:
    """What is wrong with a file's name, or nothing."""
    if not isinstance(name, str) or not name.strip():
        return "the file needs a name"
    if len(name) > NAME_MOST:
        return "a name is at most %d characters long" % NAME_MOST
    if re.search(r'[\\/:*?"<>|\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]', name) or name != name.strip() or name.startswith(".") or _WINDOWS.match(name):
        return "“%s” cannot be a file's name here: a bare name such as report.md, no folder" % name[:60]
    if not name.lower().endswith(endings) or not Path(name).stem.strip(". "):
        return "“%s” is no kind of file made here. There is: %s" % (name[:60], " ".join(endings))
    return ""


class Shelf:
    def __init__(self, folder: Callable[[], Path | None]) -> None:
        self._folder = folder
        self._lock = threading.RLock()

    def folder(self) -> Path:
        d = self._folder()
        if d is None:
            raise Refused("no modlist is open, and the files are kept with one")
        return d

    def rows(self) -> list[dict]:
        """What is on the shelf, newest first: {"name", "size", "when"}."""
        out = []
        try:
            with os.scandir(self.folder()) as entries:
                for e in entries:
                    if not fault(e.name) and e.is_file(follow_symlinks=False):
                        st = e.stat(follow_symlinks=False)
                        out.append({"name": e.name, "size": st.st_size, "when": round(st.st_mtime, 3)})
        except (OSError, Refused):
            return []
        return sorted(out, key=lambda r: (-r["when"], r["name"].lower()))

    def path(self, name: object) -> Path:
        """The file of that name, among those that are there."""
        got = next((r["name"] for r in self.rows() if isinstance(name, str) and r["name"].casefold() == name.casefold()), None)
        if got is None:
            raise Refused("there is no file “%s” here" % str(name)[:60])
        return self.folder() / got

    def _place(self, name: str, endings: tuple[str, ...], more: int) -> Path:
        """Where a file of that name goes; Refused where there is no room for it."""
        why = fault(name, endings)
        if why:
            raise Refused(why)
        rows = self.rows()
        there = next((r for r in rows if r["name"].casefold() == name.casefold()), None)
        if there is None and len(rows) >= FILES_MOST:
            raise Refused("there are %d files here already: the owner can delete some, beside the chat" % len(rows))
        self._room(sum(r["size"] for r in rows if r is not there) + more)
        return self.folder() / (there["name"] if there else name)

    @staticmethod
    def _room(size: int) -> None:
        if size > ROOM:
            raise Refused("the files here would be more than %d MB together: the owner can delete some, beside the chat" % (ROOM // 1024 // 1024))

    def write(self, name: str, text: str) -> dict:
        data = text.encode("utf-8", "replace")
        if len(data) > TEXT_MOST:
            raise Refused("a text is at most %d MB" % (TEXT_MOST // 1024 // 1024))
        with self._lock:
            path = self._place(name, TEXTS, len(data))
            paths.write_atomic(path, data)
        return {"name": path.name, "size": len(data)}

    def text(self, name: str) -> str:
        path = self.path(name)
        if not path.name.lower().endswith(TEXTS):
            raise Refused("“%s” is an archive, not a text" % path.name)
        return path.read_text(encoding="utf-8", errors="replace")

    def append(self, name: str, text: str) -> dict:
        with self._lock:
            now = self.text(name)
            return self.write(name, now + ("" if not now or now.endswith("\n") or text.startswith("\n") else "\n") + text)

    def edit(self, name: str, old: str, new: str) -> dict:
        with self._lock:
            now = self.text(name)
            n = now.count(old) if old else 0
            if n != 1:
                raise Refused("what is to be replaced is not in “%s”: read it again" % name if n == 0 else "what is to be replaced is in “%s” %d times: give more of the text around it" % (name, n))
            return self.write(name, now.replace(old, new))

    def pack(self, name: str, items: Iterable[tuple[str, float, Callable[[], Iterable[bytes]]]]) -> dict:
        """One archive of (name in it, time, what gives its bytes), written beside its place and then put there: a pack that
        fails or is given up leaves what was there as it was."""
        with self._lock:
            path = self._place(name, PACKED, 0)
            others = sum(r["size"] for r in self.rows() if r["name"] != path.name)
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_name(".packing.tmp")               # a name no file here can have; one that a crash left is written over
            to = _Zip(part) if path.name.lower().endswith(".zip") else sevenz.Writer(part)
            taken: set[str] = set()
            size, n = 0, 0
            try:
                for inside, when, blocks in items:
                    size += to.add(_free(inside, taken), when, blocks())
                    self._room(others + size)                       # by what goes in: what comes out is smaller
                    n += 1
                if not n:
                    raise Refused("there is nothing to pack")
                to.close()
                os.replace(part, path)
            except BaseException:
                to.abort()
                try:
                    part.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
        return {"name": path.name, "size": path.stat().st_size, "files": n, "unpacked": size}

    def holds(self, name: str) -> list[dict]:
        """What is in an archive made here: {"name", "size"}."""
        path = self.path(name)
        if path.name.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                return [{"name": i.filename, "size": i.file_size} for i in z.infolist()]
        with sevenz_read.Archive(path) as a:
            return [{"name": e.name, "size": e.size} for e in a.entries]

    def _inside(self, path: Path, entry: str) -> bytes:
        """One file of an archive made here, unpacked in memory: no more than a text here can be."""
        if path.name.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                got = next((i for i in z.infolist() if i.filename == entry), None)
                if got is not None and entry.lower().endswith(TEXTS):
                    with z.open(got) as f:
                        return f.read(TEXT_MOST)
        else:
            with sevenz_read.Archive(path) as a:
                for x, blocks in a.extract():
                    if x.name == entry and entry.lower().endswith(TEXTS) and x.size <= TEXT_MOST:
                        return b"".join(blocks)
                    for _ in blocks:                        # what comes before it is read past
                        pass
        raise Refused("there is no text “%s” in that archive" % entry[:80])

    def look(self, name: object, inside: object = None) -> dict:
        """A file as the page shows it: a text's beginning, an archive's contents, or the text `inside` an archive."""
        path = self.path(name)
        st = path.stat()
        out = {"name": path.name, "size": st.st_size, "when": round(st.st_mtime, 3)}
        if path.name.lower().endswith(PACKED):
            try:
                if isinstance(inside, str):
                    text = self._inside(path, inside).decode("utf-8", "replace")
                    return {**out, "text": text[:SHOWN], "cut": len(text) > SHOWN}
                got = self.holds(path.name)
            except (zipfile.BadZipFile, sevenz_read.Bad, sevenz_read.Unsupported, sevenz_read.Locked) as e:
                raise Refused("the archive could not be read: %s" % logbook.why(e)) from None
            return {**out, "holds": got[:LISTED], "in_all": len(got)}
        text = self.text(path.name)
        return {**out, "text": text[:SHOWN], "cut": len(text) > SHOWN}

    def forget(self, name: object) -> str:
        """The owner deletes a file made here. Nothing but this shelf's own files can be named."""
        with self._lock:
            path = self.path(name)
            path.unlink(missing_ok=True)
        return path.name

    def forget_all(self) -> int:
        with self._lock:
            return len([self.forget(r["name"]) for r in self.rows()])


def _free(name: str, taken: set[str]) -> str:
    """A name in an archive that is not given twice: Windows tells no capitals apart."""
    base, n = name, 1
    while name.casefold() in taken:
        n += 1
        stem, dot, end = base.rpartition(".")
        name = "%s (%d)%s%s" % (stem, n, dot, end) if stem else "%s (%d)" % (base, n)
    taken.add(name.casefold())
    return name


def blocks_of(path: Path) -> Iterable[bytes]:
    with open(path, "rb") as f:
        while block := f.read(BLOCK):
            yield block


class _Zip:
    """A .zip written the way sevenz.Writer writes a .7z."""

    def __init__(self, path: Path) -> None:
        self._z = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED)

    def add(self, name: str, when: float, blocks: Iterable[bytes]) -> int:
        info = zipfile.ZipInfo(name, max((1980, 1, 1, 0, 0, 0), time.localtime(when)[:6]))
        info.compress_type = zipfile.ZIP_DEFLATED
        size = 0
        with self._z.open(info, "w") as f:
            for block in blocks:
                f.write(block)
                size += len(block)
        return size

    def close(self) -> None:
        self._z.close()

    def abort(self) -> None:
        try:
            self._z.close()
        except Exception:                       # it failed already, and the file goes: what is wrong with it does not matter
            pass


__all__ = ["PACKED", "Refused", "Shelf", "TEXTS", "blocks_of", "fault"]
