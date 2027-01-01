"""The sweep (MT136, DESIGN§83): looks through what the agents have kept or made for anything private about the owner.

- **What is found for sure** is exactly what `agent.Clean` would take out: keys, addresses, accounts, the owner's name as
  Windows has it, the PC's name, folders, the owner's own private words. One set of rules, so nothing can be thought clean
  here that would be cut there. It can be taken out at once (`fix`).
- **What may be private** no rule can settle: a number like a telephone's, a long random text, a sentence about a person.
  That is shown, for the agent to judge, or the owner.
- **Could it send something out?** is asked of a change to ModTrap's own code.

Nothing is shown as it stands: a finding says where, what kind, and the line with the private part cut. What cannot be looked
into is a finding too, never passed over."""

from __future__ import annotations

import json
import math
import re
import zipfile
from pathlib import Path
from typing import Callable, Iterator

from . import knowncrashes, logbook, paths, sevenz_read, shelf

log = logbook.get("chat")
KINDS = {"<secret left out>": "a key or a password", "<address>": "an address: e-mail, network or a card's number", "<account>": "the number or name of an account",
         "<user>": "the name of the Windows account", "<computer>": "the PC's name", "<private>": "one of the owner's private words"}
FOLDER = "a folder of this PC"
_MARK = re.compile(r"<(?:secret left out|[a-z]+)>|<a text that could not be cleaned was left out>")
WIDE = 200                              # characters of a line that are shown
BLOCK = 1000                            # lines looked at together
SEAM = 64                               # lines on each side of where two blocks meet: a name goes over a few at most, a key over some fifty
LONG, OVER = 20_000, 400                # characters of a line looked at together, and how far the next piece goes back
MOST = 200                              # findings of each kind that are told
ARCHIVE_MOST = 96 * 1024 * 1024         # bytes, unpacked, of an archive that is packed anew here
CODE = "the change to ModTrap's own code, its new lines"
WHAT = ("all", "text", "files", "notes", "crashes", "job", "code")

# --- what may be private --------------------------------------------------------------------------------------------------

_PHONE = re.compile(r"(?<![\w.+])\+[1-9]\d{0,2}(?:[ .\-/]{1,2}\(?\d{2,5}\)?|\(\d{2,5}\)){2,5}(?![\w.]*\w)")
_CARD_NO = re.compile(r"(?<![\w.\-])(?:\d{4}[ \-]){3}\d{1,4}(?![\w\-])")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")
_FOUR = re.compile(r"(?<![\w.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\w.]*\w)")
_RANDOM = re.compile(r"(?<![\w+/=\-.])[A-Za-z0-9+/_\-]{28,200}={0,2}(?![\w+/\-])")
_HANDLE = re.compile(r"(?<![\w#])[A-Za-z][\w.]{1,31}#\d{4}(?!\w)")
_PERSON = re.compile(r"""(?ix) \b (?: (?: (?:owner|user)(?:'s|’s) | my | their(?=.*\b(?:owner|user)\b) ) \s+ (?:(?:real|full|first|last|own|home|whole)\s+){0,2}
        (?: name\s+(?:is|was)\b | (?:e-?mail|postal)?\s?address\b | phone | telephone | birthday | date\s+of\s+birth | age\b | wife | husband | boyfriend | girlfriend | partner\b | daughters?\b | sons?\b | child(?:ren)?\b
          | mother | father | family\b | doctor | illness | medication | employer | salary | bank\b | school\b | religion | city\b | country\b )
      | (?:owner|user|i) \s+ (?:(?:is|was|am)\s+)? (?: called\s+\w | lives?\s+(?:in|at|near|with)\b | born\b | \d{1,3}\s+years\s+old | works?\s+(?:as|at|for)\s+an?\b | married | divorced | pregnant | ill\b | disabled\b ) ) """)
_TELLS = re.compile(r"(?i)\b(?:owner|user|my|i)\b")


def _card(s: str) -> bool:
    n = [int(c) for c in s if c.isdigit()]
    return 13 <= len(n) <= 19 and sum(d if i % 2 == 0 else d * 2 - 9 * (d > 4) for i, d in enumerate(reversed(n))) % 10 == 0 and len(set(n)) > 1


def _bank(s: str) -> bool:
    s = s.replace(" ", "")
    return 15 <= len(s) <= 34 and int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1


def _random(s: str) -> bool:
    """A text nobody writes: letters large and small and numbers, mixed without order. A checksum (only 0 to f), a name in
    code and a path are none."""
    if not (re.search(r"[A-Z]", s) and re.search(r"[a-z]", s) and len(re.findall(r"\d", s)) >= 3) or re.fullmatch(r"(?i)[0-9a-f\-]+", s) or s.count("/") > 3:
        return False
    if sum(len(w) >= 5 for w in re.findall(r"[A-Z]?[a-z]+", s)) >= 3:
        return False
    return -sum(s.count(c) / len(s) * math.log2(s.count(c) / len(s)) for c in set(s)) > 4.0


_MAYBE: tuple[tuple[str, re.Pattern, Callable[[re.Match], bool]], ...] = (
    ("maybe a telephone number", _PHONE, lambda m: 9 <= sum(c.isdigit() for c in m.group(0)) <= 15),
    ("maybe a payment card's number", _CARD_NO, lambda m: _card(m.group(0))),
    ("maybe a bank account", _IBAN, lambda m: _bank(m.group(0))),
    ("maybe an address on the internet", _FOUR, lambda m: all(int(x) <= 255 for x in m.groups()) and 11 <= int(m.group(1)) <= 223 and int(m.group(1)) != 127 and sum(int(x) >= 20 for x in m.groups()) >= 2),
    ("maybe a key", _RANDOM, lambda m: _random(m.group(0))),
    ("maybe the name of an account", _HANDLE, lambda m: True),
    ("maybe something about a person", _PERSON, lambda m: True))


def _short(s: str, at: int) -> str:
    """The part of a line around a place in it."""
    s = s.strip("\r\n")
    a = max(0, at - 70)
    return ("…" if a else "") + s[a:a + WIDE].strip() + ("…" if len(s) > a + WIDE else "")


def maybe(text: str) -> list[dict]:
    """What may be private in a text that was cleaned: {"line", "kind", "shown"}."""
    out = []
    lines = ((n, whole[at:at + LONG]) for n, whole in enumerate(text.splitlines(), 1) for at in range(0, max(1, len(whole) - OVER), LONG - OVER))
    for n, line in lines:
        digits = any(c.isdigit() for c in line)
        for kind, rx, holds in _MAYBE:
            if rx is _PERSON:
                if not _TELLS.search(line):
                    continue
            elif not digits:
                continue
            m = next((m for m in rx.finditer(line) if holds(m)), None)
            if m is not None:
                cut = line if rx is _PERSON else line[:m.start()] + "<maybe private>" + line[m.end():]
                out.append({"line": n, "kind": kind, "shown": _short(cut, m.start())})
        if len(out) >= MOST:
            break
    return out


# --- what is private ----------------------------------------------------------------------------------------------------------

def _kind(before: str, after: str) -> tuple[str, int]:
    """(what was taken out, where it stood)"""
    there = _MARK.findall(before)
    for m in _MARK.finditer(after):
        if m.group(0) in there:
            there.remove(m.group(0))
        else:
            return KINDS.get(m.group(0), FOLDER), m.start()
    return "something private", 0


def find(text: str, clean) -> list[dict]:
    """What `clean` would take out of a text: {"line", "kind", "shown"}. It is gone through in blocks, and a block in which
    something is found is halved until the line is: so a long text with little in it takes hardly longer than one look."""
    lines, out = text.split("\n"), []

    def of(a: int, b: int) -> str:
        return clean.text("\n".join(lines[a:b]))

    def found(a: int, b: int) -> None:
        part, after = "\n".join(lines[a:b]), of(a, b)
        kind, at = _kind(part, after)
        out.append({"line": a + 1, "kind": kind, "shown": _short(after.replace("\n", " "), at)})

    def over(a: int, half: int, b: int) -> None:
        """What only shows with the lines before and after `half` together, such as a name that goes over two lines."""
        both = lambda x, y: of(x, y) != of(x, half) + "\n" + of(half, y)
        if not both(a, b):
            return
        low, high = a, half - 1                     # the last line it can begin in, and then the first it can end in
        while low < high:
            mid = (low + high + 1) // 2
            low, high = (mid, high) if both(mid, b) else (low, mid - 1)
        first, low, high = low, half + 1, b
        while low < high:
            mid = (low + high) // 2
            low, high = (low, mid) if both(first, mid) else (mid + 1, high)
        found(first, low)

    def hunt(a: int, b: int) -> None:
        if len(out) >= MOST or of(a, b) == "\n".join(lines[a:b]):
            return
        if b - a == 1:
            return found(a, b)
        half = (a + b) // 2
        hunt(a, half)
        hunt(half, b)
        over(a, half, b)
    for a in range(0, len(lines), BLOCK):
        hunt(a, min(a + BLOCK, len(lines)))
        if a and len(out) < MOST:
            over(a - SEAM, a, min(a + SEAM, len(lines)))
    return sorted(out, key=lambda r: r["line"])[:MOST]


# --- a change to ModTrap's own code ------------------------------------------------------------------------------------------

_SENDS = re.compile(r"""(?ix) \b(?:urllib|http\.client|httpx|aiohttp|requests|smtplib|ftplib|telnetlib|paramiko|websockets?|webbrowser)\b | \bsocket\.(?:socket|create_connection) | \b(?:urlopen|HTTPS?Connection|sendmail)\b
    | \bfetch\s*\( | \bXMLHttpRequest\b | \bWebSocket\b | \bEventSource\b | \bsendBeacon\b | \b(?:curl|wget|Invoke-WebRequest|Invoke-RestMethod|certutil|bitsadmin|scp|ftp)\b | https?:// """)


def sends(diff: str) -> list[dict]:
    """The lines a change adds that could send something out, or ask something from outside."""
    out, name, n = [], "", 0
    for x in diff.splitlines():
        if x.startswith("+++ "):
            name = x[4:].removeprefix("b/modtrap/")
        elif x.startswith("@@"):
            m = re.search(r"\+(\d+)", x)
            n = int(m.group(1)) - 1 if m else 0
        elif x.startswith("+") and not x.startswith("+++"):
            n += 1
            m = _SENDS.search(x)
            if m and len(out) < MOST:
                out.append({"where": name, "line": n, "kind": "could send something out of this PC, or fetch something", "shown": _short(x[1:], m.start())})
        elif not x.startswith("-"):
            n += 1
    return out


# --- where the agents keep things ------------------------------------------------------------------------------------------------

class Place:
    """One text an agent made or kept, and how it is written back cleaned (None: it cannot be from here)."""

    def __init__(self, where: str, text: str, put: Callable[[str], object] | None = None) -> None:
        self.where, self.text, self.put = where, text, put


class Unread:
    """Something that could not be looked into."""

    def __init__(self, where: str, why: str) -> None:
        self.where, self.why = where, why


def _members(path: Path) -> Iterator[tuple[str, bytes | None]]:
    """What is in an archive made here, member by member; None for one that is larger than is looked into."""
    if path.name.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            for i in z.infolist():
                if not i.is_dir():
                    with z.open(i) as f:
                        data = f.read(shelf.TEXT_MOST + 1)
                    yield i.filename, data if len(data) <= shelf.TEXT_MOST else None
    else:
        with sevenz_read.Archive(path) as a:
            for x, blocks in a.extract():
                data, size = [], 0
                for b in blocks:
                    size += len(b)
                    if size <= shelf.TEXT_MOST:
                        data.append(b)
                yield x.name, b"".join(data) if size <= shelf.TEXT_MOST else None


def _files(a, names: list[str] | None) -> Iterator[Place | Unread]:
    for r in a.shelf.rows():
        name = r["name"]
        if names is not None and name.casefold() not in names:
            continue
        try:
            yield Place("the name of “%s”" % name, name)
            if name.lower().endswith(shelf.TEXTS):
                yield Place("the file “%s”" % name, a.shelf.text(name), lambda t, name=name: a.shelf.write(name, t))
                continue
            for inside, data in _members(a.shelf.path(name)):
                where = "“%s”, inside “%s”" % (inside, name)
                yield Place("the name of " + where, inside)
                if data is None:
                    yield Unread(where, "it is too large to be looked into")
                elif not shelf.is_text(data[:shelf.SNIFF]):
                    yield Unread(where, "it is no text")
                else:
                    yield Place(where, data.decode("utf-8", "replace"))
        except (OSError, shelf.Refused, *shelf.UNREADABLE) as e:
            yield Unread("the file “%s”" % name, logbook.why(e))


def _notes(a) -> Iterator[Place | Unread]:
    from . import agenttools, crashlogs
    folder = paths.home() / "notes"
    try:
        here = agenttools.notes_file(a.api)
    except agenttools.ToolError:
        here = None
    for f in sorted(folder.glob("*.md")) + sorted(folder.glob("*/" + crashlogs.MARKS)):
        mine = here is not None and (f == here or f.parent.name == here.stem)
        where = ("the notes on this modlist" if mine else "the notes on another modlist") if f.suffix == ".md" else "the remarks on fixed crashes%s" % ("" if mine else " of another modlist")
        try:
            text = f.read_text(encoding="utf-8")
        except (OSError, ValueError) as e:
            yield Unread(where, logbook.why(e))
            continue
        if f.suffix == ".md":
            yield Place(where, text, lambda t, f=f: paths.write_atomic(f, t.encode("utf-8")))
        else:                                       # value by value, so that it stays what it is
            yield Place(where, text, lambda t, f=f, text=text: paths.write_atomic(f, json.dumps(_in_json(a, json.loads(text)), ensure_ascii=False).encode("utf-8")))


def _in_json(a, v: object) -> object:
    clean = a.clean()

    def one(x: object) -> object:
        return clean.text(x) if isinstance(x, str) else [one(y) for y in x] if isinstance(x, list) else {k: one(y) for k, y in x.items()} if isinstance(x, dict) else x
    return one(v)


def _crashes(a) -> Iterator[Place | Unread]:
    try:
        rows = knowncrashes.entries()
    except knowncrashes.Refused as e:
        yield Unread("the list of known crashes", str(e))
        return
    for e in rows:
        for k in ("title", "cause", "fix"):
            yield Place("the known crash “%s”, its %s" % (a.clean().text(e["title"])[:60], k), e[k], lambda t, e=e, k=k: knowncrashes.reword(e["id"], **{k: t}))


def _job(a) -> Iterator[Place | Unread]:
    """The plan and the report of the job in hand."""
    n = a.api.missions.now
    if n is None:
        return
    text = "\n".join([n.get("summary", ""), *("%s %s" % (r["why"], r["note"]) for r in n["rows"]), *(x["text"] for x in n["report"])])
    yield Place("the plan and the report of the job", text)


def look(a, what: str = "all", names: list[str] | None = None, text: str = "", fix: bool = False) -> dict:
    """Goes through `what` the agents keep. `names`: these files only. With `fix`, what is private for sure is taken out where it
    stands, and what is told is what was taken out."""
    clean = a.clean()
    want = {k.casefold() for k in names} if names else None
    found: list[dict] = []
    doubt: list[dict] = []
    looked = {"places": 0, "fixed": 0}
    left: list[str] = []
    repack: dict[str, None] = {}

    def places() -> Iterator[Place | Unread]:
        if what == "text":
            yield Place("the text", text)
        if what in ("all", "files"):
            yield from _files(a, want)
        if what in ("all", "notes"):
            yield from _notes(a)
        if what in ("all", "crashes"):
            yield from _crashes(a)
        if what in ("all", "job"):
            yield from _job(a)
        if what in ("all", "code"):
            diff = a.workshop.diff()
            if diff:
                added = "\n".join(x[1:] for x in diff.splitlines() if x.startswith("+") and not x.startswith("+++"))
                yield Place(CODE, added)
                doubt.extend(sends(diff))
    for p in places():
        looked["places"] += 1
        if isinstance(p, Unread):
            doubt.append({"where": clean.text(p.where), "line": 0, "kind": "could not be looked into", "shown": clean.text(p.why)})
            continue
        hits = find(p.text, clean)
        where = clean.text(p.where)
        if p.where == CODE:                         # in code “token = …” is as likely a name as a secret
            doubt += [dict(h, where=where, kind="maybe " + h["kind"]) for h in hits]
            hits = []
        if hits and fix and p.put is not None:
            try:
                p.put(clean.text(p.text))
                looked["fixed"] += len(hits)
                found += [dict(h, where=where, taken_out=True) for h in hits]
            except Exception as e:
                left.append("%s: %s" % (where, logbook.why(e)))
                found += [dict(h, where=where) for h in hits]
        else:
            found += [dict(h, where=where) for h in hits]
            if hits and fix and "inside “" in p.where:
                repack[p.where.rsplit("inside “", 1)[1].rstrip("”")] = None
        if not p.where.startswith("the name of "):
            doubt += [dict(h, where=where) for h in maybe(clean.text(p.text))]
    for name in repack:
        try:
            _anew(a, name, clean)
            for h in found:
                if h["where"].endswith("inside “%s”" % clean.text(name)):
                    h["taken_out"] = True
                    looked["fixed"] += 1
        except (OSError, shelf.Refused, *shelf.UNREADABLE) as e:
            left.append("“%s”: %s" % (clean.text(name), logbook.why(e)))
    still = [h for h in found if not h.get("taken_out")]
    log.info("a sweep for private things: %d place(s), %d found, %d taken out, %d in doubt", looked["places"], len(found), looked["fixed"], len(doubt))
    return {"looked_at": looked["places"], "private": found[:MOST], "private_in_all": len(found), "taken_out": looked["fixed"], "still_there": len(still), "maybe": doubt[:MOST], "maybe_in_all": len(doubt),
            **({"trouble": left[:20]} if left else {})}


def _anew(a, name: str, clean) -> None:
    """Packs an archive made here anew, with its texts cleaned."""
    items, size = [], 0
    when = next(r["when"] for r in a.shelf.rows() if r["name"] == name)
    for inside, data in _members(a.shelf.path(name)):
        size += len(data or b"")
        if data is None or size > ARCHIVE_MOST:
            raise shelf.Refused("it is too large to be packed anew here: sweep the files that went into it, then pack them again")
        data = clean.text(data.decode("utf-8", "replace")).encode("utf-8", "replace") if shelf.is_text(data[:shelf.SNIFF]) else data
        items.append((clean.text(inside).replace("<", "(").replace(">", ")"), when, lambda data=data: [data]))
    a.shelf.pack(name, items)


__all__ = ["WHAT", "find", "look", "maybe", "sends"]
