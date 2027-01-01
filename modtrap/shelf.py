"""The files that go over the counter in the Chat, each way on a shelf of its own (one folder of the session's, in
ModTrap's folder) until the owner deletes them.

`Shelf` has what Claude makes for the owner (MT125, DESIGN§73): texts, copies of logs, and .zip or .7z archives of them.

- A name is a bare file name with one of the endings below: never a path, never a kind of file that runs or that a
  browser would open as a page.
- What is written here was cleaned before (agenttools.py): what is on the shelf can be shown to others.
- Nothing here is ever sent anywhere: the page hands a file to the owner's browser at a press.

`Given` has what the owner gives Claude to read (MT127, DESIGN§75): any text, .zip or .7z archives, and pictures (MT128).

- It is kept as it came. What Claude reads of it is cleaned when it is read (agenttools.py), as with every other file.
- What a file is, its bytes say, not its name. Nothing of it is run, unpacked to the disk or put into the modlist.
- No rule can clean a picture. So one is taken only as the page makes it, drawn anew after the owner has seen it, and
  whatever is in the file but not to be seen in the picture is cut out.
"""

from __future__ import annotations

import filecmp
import json
import lzma
import os
import re
import secrets
import struct
import threading
import time
import zipfile
import zlib
from pathlib import Path
from typing import BinaryIO, Callable, Iterable

from . import gamelogs, logbook, paths, sevenz, sevenz_read

TEXTS = (".md", ".txt", ".log", ".csv", ".json", ".ini", ".toml", ".yaml", ".yml", ".xml", ".diff", ".patch")
PACKED = (".zip", ".7z")
TEXT_MOST = 32 * 1024 * 1024            # bytes of one text
FILES_MOST = 200
ROOM = 512 * 1024 * 1024                # bytes of all of them together
SHOWN = 300_000                         # characters of a text the page shows
NAME_MOST = 120
LISTED = 400                            # names an archive's contents are told by
BLOCK = 1024 * 1024
GIVEN_MOST = 200 * 1024 * 1024          # bytes of one file the owner gives
SNIFF = 64 * 1024                       # of a file, the first bytes that say whether it is a text
PICTURE_MOST = 4 * 1024 * 1024          # bytes of a picture, as the page makes it
PICTURE_SIDE = 8000                     # pixels, the most Anthropic takes
SHOWN_AS = {".png": "image/png", ".jpg": "image/jpeg"}      # the two kinds the page makes
PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".tga", ".dds", ".heic", ".avif")
_LEFT = re.compile(r"\.giving-[0-9a-f]+\.tmp")       # one that was still arriving when ModTrap ended
UNREADABLE = (zipfile.BadZipFile, sevenz_read.Bad, sevenz_read.Unsupported, sevenz_read.Locked, zlib.error, lzma.LZMAError, EOFError, RuntimeError)   # the last: a password, a packing not known
TRIES, TRY_AGAIN = 10, 0.15             # how often a file in use is tried again, and after how many seconds
_WINDOWS = re.compile(r"(?i)(?:con|prn|aux|nul|com\d|lpt\d|conin\$|conout\$)(?:\.|$)")       # names Windows keeps for itself


class Refused(Exception):
    """It cannot be done; the text says why."""


def bare(name: object) -> str:
    """What is wrong with a name as a bare file name of any kind, or nothing."""
    if not isinstance(name, str) or not name.strip():
        return "the file needs a name"
    if len(name) > NAME_MOST:
        return "a name is at most %d characters long" % NAME_MOST
    if re.search(r'[\\/:*?"<>|\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]', name) or name != name.strip() or name.startswith(".") or _WINDOWS.match(name):
        return "“%s” cannot be a file's name here: a bare name such as report.md, no folder" % name[:60]
    return ""


def fault(name: object, endings: tuple[str, ...] = TEXTS + PACKED) -> str:
    """What is wrong with the name of a file made here, or nothing."""
    why = bare(name)
    if why:
        return why
    if not name.lower().endswith(endings) or not Path(name).stem.strip(". "):
        return "“%s” is no kind of file made here. There is: %s" % (name[:60], " ".join(endings))
    return ""


def _once_free(name: str, do: Callable[[], object]) -> None:
    """Windows lets no file be replaced or deleted while something has it open: the browser saving it, a virus scanner
    looking at it. That passes in a moment, so it is tried again before it is told."""
    for left in range(TRIES, -1, -1):
        try:
            do()
            return
        except PermissionError:
            if not left:
                raise Refused("“%s” is in use just now: try again in a moment" % name) from None
            time.sleep(TRY_AGAIN)


class Shelf:
    def __init__(self, folder: Callable[[], Path | None]) -> None:
        self._folder = folder
        self._lock = threading.RLock()

    _named = staticmethod(fault)                        # which names are this shelf's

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
                    if not self._named(e.name) and e.is_file(follow_symlinks=False):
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
            try:
                paths.write_atomic(path, data)          # which tries again by itself
            except PermissionError:
                raise Refused("“%s” is in use just now: try again in a moment" % path.name) from None
        return {"name": path.name, "size": len(data)}

    def put(self, name: str, text: str) -> dict:
        """A text put beside what is there: never over another file. The same text under that name, or under it with a number,
        is that file already."""
        data = text.encode("utf-8", "replace")
        stem, _, end = name.rpartition(".")
        like = re.compile(re.escape(stem) + r"(?: \(\d+\))?\." + re.escape(end), re.IGNORECASE)
        with self._lock:
            rows = self.rows()
            for r in rows:
                if r["size"] == len(data) and like.fullmatch(r["name"]) and (self.folder() / r["name"]).read_bytes() == data:
                    return {"name": r["name"], "size": len(data)}
            return self.write(_free(name, {r["name"].casefold() for r in rows}), text)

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
                _once_free(path.name, lambda: os.replace(part, path))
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

    @staticmethod
    def _reads(entry: str) -> bool:
        """Whether a file in an archive is one to be read, by its name."""
        return entry.lower().endswith(TEXTS)

    def _inside(self, path: Path, entry: str) -> bytes:
        """One file of an archive, unpacked in memory: no more than a text here can be."""
        if path.name.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                got = next((i for i in z.infolist() if i.filename == entry), None)
                if got is not None and self._reads(entry):
                    with z.open(got) as f:
                        return f.read(TEXT_MOST)
        else:
            with sevenz_read.Archive(path) as a:
                for x, blocks in a.extract():
                    if x.name == entry and self._reads(entry) and x.size <= TEXT_MOST:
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
            except UNREADABLE as e:
                raise Refused("the archive could not be read: %s" % logbook.why(e)) from None
            return {**out, "holds": got[:LISTED], "in_all": len(got)}
        text = self.text(path.name)
        return {**out, "text": text[:SHOWN], "cut": len(text) > SHOWN}

    def forget(self, name: object) -> str:
        """The owner deletes a file made here. Nothing but this shelf's own files can be named."""
        with self._lock:
            path = self.path(name)
            _once_free(path.name, lambda: path.unlink(missing_ok=True))
        return path.name

    def forget_all(self) -> int:
        """All of them. One that is in use does not keep the others: it is told when they are gone."""
        gone, left = 0, []
        with self._lock:
            for r in self.rows():
                try:
                    self.forget(r["name"])
                    gone += 1
                except Refused as e:
                    left.append(str(e))
        if left:
            raise Refused(left[0] if len(left) == 1 else "%d of them are in use just now: try again in a moment" % len(left))
        return gone


def is_text(head: bytes) -> bool:
    """Whether a file's first bytes are those of a text, in whatever encoding a log or a settings file here has."""
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return True
    odd = sum(head.count(bytes([c])) for c in range(32) if c not in (9, 10, 12, 13, 27))
    return b"\0" not in head and odd * 50 <= len(head)


def picture(data: bytes) -> tuple[bytes, str, int, int]:
    """(the picture, its kind, width, height), with nothing left in it that is not to be seen: not where and when it was
    taken, by which program, no comment, nothing behind its end. Refused is what is no whole .png or .jpg."""
    try:
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            at, size, kept = 8, (0, 0), [data[:8]]
            while True:
                n, kind = struct.unpack(">I4s", data[at:at + 8])
                end = at + n + 12
                if end > len(data):
                    break
                if kind == b"IHDR":
                    size = struct.unpack(">II", data[at + 8:at + 16])
                if kind in (b"IHDR", b"IDAT", b"IEND", b"PLTE", b"tRNS", b"sRGB", b"gAMA", b"cHRM", b"iCCP", b"sBIT", b"pHYs", b"cICP"):
                    kept.append(data[at:end])
                if kind == b"IEND":
                    return b"".join(kept), "image/png", *size
                at = end
        elif data.startswith(b"\xff\xd8"):
            at, size, kept = 2, (0, 0), [data[:2]]
            while data[at] == 0xFF:
                kind = data[at + 1]
                if kind == 0xD9:
                    return b"".join(kept) + data[at:at + 2], "image/jpeg", *size
                end = at + 2 + struct.unpack(">H", data[at + 2:at + 4])[0]
                if kind in (0xC0, 0xC1, 0xC2):
                    size = struct.unpack(">HH", data[at + 5:at + 9])[::-1]
                if kind == 0xDA:                            # after it the picture itself, up to the next mark
                    while data[end] != 0xFF or data[end + 1] == 0 or 0xD0 <= data[end + 1] <= 0xD7:
                        end = data.index(b"\xff", end + (2 if data[end] == 0xFF else 1))
                if kind != 0xFE and (not 0xE0 <= kind <= 0xEF or kind in (0xE0, 0xE2, 0xEE)):       # no comment; of the rest only JFIF, the colours and Adobe's mark
                    kept.append(data[at:end])
                at = end
    except (struct.error, IndexError, ValueError):
        pass
    raise Refused("it is no whole .png or .jpg")


class Given(Shelf):
    """The files the owner gives Claude to read (MT127)."""
    _named = staticmethod(bare)

    @staticmethod
    def _reads(entry: str) -> bool:
        return True                                         # its bytes say it: `body`

    @staticmethod
    def name_for(name: object) -> str:
        """The name a file is kept under: its own, less what a name cannot have on Windows, and not too long."""
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]+', " ", name if isinstance(name, str) else "").strip(" .")
        if len(name) > NAME_MOST:
            stem, dot, end = name.rpartition(".")
            end = dot + end if stem and len(end) <= 12 else ""
            name = name[:NAME_MOST - len(end)].rstrip(" .") + end
        return ("file " + name).strip() if not name or bare(name) else name

    @staticmethod
    def packed(name: str) -> bool:
        return name.lower().endswith(PACKED)

    def _refuse(self, name: str, head: bytes) -> str:
        """Why a file with these first bytes is nothing Claude can read, or nothing."""
        low, said = name.lower(), "“%s” " % name[:80]
        if self.packed(name):
            return "" if head.startswith(b"PK" if low.endswith(".zip") else sevenz_read.SIGNATURE) else said + "is no such archive, whatever its name says"
        if is_text(head):
            return said + "is called a picture, and is none" if self.pictured(name) else ""
        if low.endswith(PICTURES):
            return said + "is a picture that was not shown to you first: drop it on the Chat page, as .png or .jpg"
        if low.endswith((".esp", ".esm", ".esl")):
            return said + "is a plugin. The agent reads the plugins of this modlist by itself: name it in your message"
        if low.endswith((".ess", ".skse")):
            return said + "is a save. The agent looks at the saves of this modlist by itself: ask about them"
        if low.endswith(".rar"):
            return said + "is a .rar, which ModTrap does not open by itself: give the files in it, or pack them as .zip or .7z"
        return said + "is no text, so the agent cannot read it. It reads texts of every kind (logs, settings files, lists), and .zip and .7z archives of them"

    @staticmethod
    def pictured(name: str) -> bool:
        return name.lower().endswith(tuple(SHOWN_AS))

    def picture(self, name: object) -> tuple[bytes, str, int, int]:
        """A picture given, and what it is: (its bytes, kind, width, height)."""
        path = self.path(name)
        data = path.read_bytes() if self.pictured(path.name) and path.stat().st_size <= PICTURE_MOST else b""
        try:
            return picture(data)
        except Refused:
            raise Refused("“%s” is no picture" % path.name) from None

    def _list_of(self) -> Path:
        """Beside the folder, so that it is no file of the owner's: for which agents each picture was shown to them."""
        folder = self.folder()
        return folder.with_name(folder.name + "-shown.json")

    def _shown(self) -> dict:
        try:
            got = json.loads(self._list_of().read_text(encoding="utf-8"))
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError, Refused):
            return {}

    def shown_for(self, name: str) -> list[str]:
        """The agents the owner gave a picture to, having seen where it goes (MT137). One given before there were two went to Claude."""
        got = self._shown().get(name.casefold())
        return got if isinstance(got, list) else ["claude"]

    def show_for(self, name: str, who: str, fresh: bool) -> None:
        with self._lock:
            there = {r["name"].casefold() for r in self.rows()}
            got = {k: v for k, v in self._shown().items() if k in there}
            got[name.casefold()] = sorted({who, *([] if fresh else got.get(name.casefold(), ["claude"]))})
            paths.write_atomic(self._list_of(), json.dumps(got, ensure_ascii=False).encode("utf-8"))

    def take(self, name: object, length: int, stream: BinaryIO, shown: bool = False) -> dict:
        """A file as its bytes arrive, looked at, and put beside what is there, never over it: {"name", "size", "fresh"}.
        One that is here already, byte for byte, is that file; `fresh` says that it was not. `shown`: a picture, as the page
        made it when the owner had seen it."""
        name, said = self.name_for(name), "“%s” " % str(name)[:80]
        if length <= 0:
            raise Refused(said + "is empty")
        if length > GIVEN_MOST:
            raise Refused(said + "is larger than %d MB, the most an agent can be given in one file" % (GIVEN_MOST // 1024 // 1024))
        if shown and length > PICTURE_MOST:
            raise Refused(said + "is larger than %d MB, the most a picture can be" % (PICTURE_MOST // 1024 // 1024))
        folder = self.folder()
        with self._lock:
            rows = self.rows()
            if len(rows) >= FILES_MOST:
                raise Refused("there are %d files here already: delete some, beside the chat" % len(rows))
            if sum(r["size"] for r in rows) + length > ROOM:
                raise Refused("the files you gave would be more than %d MB together: delete some, beside the chat" % (ROOM // 1024 // 1024))
        part = folder / (".giving-%s.tmp" % secrets.token_hex(6))      # a name no file here can have
        try:
            folder.mkdir(parents=True, exist_ok=True)
            self._sweep(folder)
            left, head = length, b""
            with open(part, "wb") as f:
                while left:
                    block = stream.read(min(left, BLOCK))
                    if not block:
                        raise Refused(said + "did not arrive whole: give it again")
                    if len(head) < SNIFF:
                        head += block[:SNIFF - len(head)]
                    f.write(block)
                    left -= len(block)
            if shown:
                try:
                    data, kind, *sides = picture(part.read_bytes())
                except Refused as e:
                    raise Refused(said + "was not taken: %s" % e) from None
                if SHOWN_AS.get(os.path.splitext(name)[1].lower()) != kind or not 0 < min(sides) <= max(sides) <= PICTURE_SIDE:
                    raise Refused(said + "was not taken: it is not as this page makes a picture")
                part.write_bytes(data)
                length = len(data)
            why = "" if shown else self._refuse(name, head)
            if why:
                raise Refused(why)
            if self.packed(name):
                try:
                    self._list(part, name)
                except UNREADABLE as e:
                    raise Refused(said + "could not be opened: %s" % logbook.why(e)) from None
            stem, dot, end = name.rpartition(".") if "." in name else (name, "", "")
            like = re.compile(re.escape(stem) + r"(?: \(\d+\))?" + re.escape(dot + end), re.IGNORECASE)
            with self._lock:
                rows = self.rows()
                for r in rows:
                    if r["size"] == length and like.fullmatch(r["name"]) and filecmp.cmp(folder / r["name"], part, shallow=False):
                        return {"name": r["name"], "size": length, "fresh": False}
                name = _free(name, {r["name"].casefold() for r in rows})
                _once_free(name, lambda: os.replace(part, folder / name))
            return {"name": name, "size": length, "fresh": True}
        except OSError as e:
            raise Refused(said + "could not be kept: %s" % logbook.why(e)) from None
        finally:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass

    @staticmethod
    def _sweep(folder: Path) -> None:
        """What an earlier ModTrap left half arrived."""
        for e in list(os.scandir(folder)):
            if _LEFT.fullmatch(e.name) and time.time() - e.stat().st_mtime > 3600:
                Path(e.path).unlink(missing_ok=True)

    def _list(self, path: Path, name: str) -> list[dict]:
        if name.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                return [{"name": i.filename, "size": i.file_size} for i in z.infolist() if not i.is_dir()]
        with sevenz_read.Archive(path) as a:
            return [{"name": e.name, "size": e.size} for e in a.entries if not e.is_dir and not e.link]

    def holds(self, name: str) -> list[dict]:
        path = self.path(name)
        return self._list(path, path.name)

    def body(self, name: object, inside: str = "") -> tuple[str, bool]:
        """The text of a given file, or of one `inside` an archive, as it stands; and whether its beginning was left out
        for its size."""
        path = self.path(name)
        if self.pictured(path.name):
            raise Refused("“%s” is a picture: look at it with do=see" % path.name)
        if not self.packed(path.name):
            if inside:
                raise Refused("“%s” is no archive: there is nothing inside it" % path.name)
            return gamelogs.text(path)
        if not inside:
            raise Refused("“%s” is an archive: say which file inside it" % path.name)
        try:
            held = self.holds(path.name)
            low = inside.replace("\\", "/").casefold()
            got = next((x for x in held if x["name"].replace("\\", "/").casefold() == low), None)
            if got is None:
                raise Refused("there is no “%s” in “%s”" % (inside[:80], path.name))
            if got["size"] > TEXT_MOST:
                raise Refused("“%s” is larger than %d MB: unpacked, it can be given by itself" % (inside[:80], TEXT_MOST // 1024 // 1024))
            raw = self._inside(path, got["name"])
        except UNREADABLE as e:
            raise Refused("“%s” could not be read: %s" % (path.name, logbook.why(e))) from None
        if not is_text(raw[:SNIFF]):
            raise Refused("“%s” is %s" % (inside[:80], "a picture in an archive, which the owner was not shown: they can give it by itself" if inside.lower().endswith(PICTURES) else "no text"))
        return gamelogs.decoded(raw), False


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


__all__ = ["GIVEN_MOST", "Given", "PACKED", "PICTURE_MOST", "Refused", "Shelf", "TEXTS", "UNREADABLE", "bare", "blocks_of", "fault", "is_text", "picture"]
