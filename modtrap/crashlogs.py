"""Crash logs, read all at once and told apart (MT113, DESIGN§64): two logs of the same fault are one crash.

What is read is what the crash loggers in use write in common: a line with the exception and the place it happened
(`SomeFile.dll+0123AB`), a call stack of such places, and, further down, the objects found on the stack with the
plugins they come from. The loggers differ in their headings, so the reading goes by the shape of a line, not by a
logger's name; a log it can make nothing of is listed as such, never guessed at.

A crash's mark is made of the exception and the place of the fault; where the fault is inside Windows' own files,
of the first place of the call stack that is not. The mark holds for one build of a file: another version of the
game or of a plugin moves its code, and the same fault is then another mark.

The machine's description in a crash log (its parts, its memory) is never given out.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path

from . import gamelogs, paths
from .instance import Instance

READ = 200                              # logs read at most, the newest
SYSTEM = re.compile(r"^(ntdll|kernel32|kernelbase|ucrtbase|vcruntime\w*|msvcp\w*|win32u|user32|gdi32\w*|combase|rpcrt4|"
                    r"d3d11|d3d12\w*|dxgi|nvwgf2um\w*|nvlddmkm|nvoglv64|amdxx64|atidxx64|xaudio2\w*|usvfs_x64|bcryptprimitives|sechost|msvcrt|clr|coreclr|mscorlib\w*)\.dll$", re.IGNORECASE)
GAME = re.compile(r"^(SkyrimSE|SkyrimVR|TESV)\.exe$", re.IGNORECASE)
PLACE = re.compile(r"([A-Za-z0-9_][A-Za-z0-9_ .'()\-]*?\.(?:exe|dll))\s*\+\s*(?:0x)?([0-9A-Fa-f]{2,16})\b", re.IGNORECASE)
FUNCTION = re.compile(r"->\s*(\d{1,7})\+(?:0x)?([0-9A-Fa-f]{1,8})\b")       # the game's function by its number in Address Library, and how far into it
CODE = re.compile(r"(EXCEPTION_[A-Z_]+|0xC[0-9A-Fa-f]{7})")
PLUGIN = re.compile(r"([^\"\\/:*?<>|\t\[\]]+?\.es[pml])\b", re.IGNORECASE)
FORM = re.compile(r"\b(?:0x)?([0-9A-Fa-f]{8})\b")
GAME_VERSION = re.compile(r"\bSkyrim\s*(?:SSE|SE|AE|VR)?\s*v?\s*(\d+\.\d+\.\d+(?:\.\d+)?)", re.IGNORECASE)
LOGGER = re.compile(r"\b(Crash\s?Logger\w*(?: SSE)?|Trainwreck|NetScriptFramework|\.NET Script Framework)\b[^\d\n]{0,12}(v?[\d.\-]+)?", re.IGNORECASE)
HEADING = re.compile(r"stack|registers|modules|plugins|system|objects", re.IGNORECASE)      # in every heading _section knows
MARKS = "crashes.json"                  # in the modlist's folder of ModTrap's own: which crashes the owner calls fixed
_marking = threading.Lock()


def _place(line: str) -> str:
    """The first `File.dll+0123AB` of a line, without the address some loggers write before it; "" when it has none."""
    m = PLACE.search(line)
    if m is None:
        return ""
    name = re.split(r"\bat\s+", m.group(1))[-1]
    name = re.sub(r"^(?:.*\s)?(?:0x)?[0-9A-Fa-f]{8,16}\s+", "", name).strip()
    return "%s+%s" % (name, m.group(2).upper().lstrip("0") or "0")


def _function(line: str) -> str:
    """The number of the game's function that some loggers write after a place in it, as `12345+1A`; "" without one."""
    m = FUNCTION.search(line)
    return "%s+%s" % (m.group(1), m.group(2).upper().lstrip("0") or "0") if m else ""


def _section(line: str) -> str:
    """Which part of a crash log a heading begins, or "" for a line that is no heading."""
    if HEADING.search(line) is None:                       # nearly every line of a long log: said at once
        return ""
    s = line.strip().rstrip(":").strip().lower()
    if not s or len(s) > 48:
        return ""
    for word, name in (("call stack", "calls"), ("callstack", "calls"), ("registers", "registers"), ("modules", "modules"), ("skse plugins", "extender"),
                       ("system specs", "machine"), ("system", "machine"), ("possible relevant objects", "objects"), ("relevant objects", "objects"),
                       ("plugins", "plugins"), ("game plugins", "plugins"), ("stack", "stack")):
        if s == word or (s.endswith(word) and not re.search(r"[+\[\]=\"]", s)) or s.startswith(word + " ("):
            return name
    return ""


def parse(text: str) -> dict | None:
    """One crash log: {"code", "at", "function", "calls": [places], "functions": [of each call, or ""], "plugins":
    [names, most named first], "forms", "game", "logger"}; None where no fault is found in it."""
    fault = None
    calls: list[str] = []
    functions: list[str] = []
    named: dict[str, list] = {}
    forms: list[str] = []
    where = ""
    game = GAME_VERSION.search(text[:4000])
    logger = LOGGER.search(text[:4000])
    for n, line in enumerate(text.splitlines()):
        if n > 200_000:
            break
        if fault is None and "xception" in line and (_place(line) or CODE.search(line)):
            code = CODE.search(line)
            fault = {"code": code.group(1) if code else "", "at": _place(line), "function": _function(line)}
            continue
        head = _section(line)
        if head:
            where = head
            continue
        if where == "calls" and len(calls) < 60:
            p = _place(line)
            if p:
                calls.append(p)
                functions.append(_function(line))
        elif where in ("registers", "stack", "objects"):
            low = line.lower()
            for name in PLUGIN.findall(line) if ".es" in low else ():
                name = name.strip(" '(),-")
                e = named.setdefault(name.lower(), [name, 0])
                e[1] += 1
            if len(forms) < 40 and ("form" in low or "File:" in line):
                for f in FORM.findall(line):
                    if f.upper() not in forms and f != "00000000":
                        forms.append(f.upper())
    if fault is None:
        return None
    if not fault["at"] and calls:
        fault["at"], fault["function"] = calls[0], functions[0]
    return {**fault, "calls": calls, "functions": functions, "plugins": [e[0] for e in sorted(named.values(), key=lambda e: -e[1])][:25], "forms": forms[:20],
            "game": game.group(1) if game else "", "logger": " ".join(x for x in (logger.group(1), logger.group(2)) if x).strip() if logger else ""}


def anchor(p: dict) -> tuple[str, str]:
    """The place a crash is known by, and the number of the game's function there where the log gives one."""
    at, function = p["at"], p["function"]
    if SYSTEM.match(at.partition("+")[0]):
        at, function = next(((c, f) for c, f in zip(p["calls"], p["functions"]) if not SYSTEM.match(c.partition("+")[0])), (at, function))
    return at, function or next((f for c, f in zip(p["calls"], p["functions"]) if f and c.lower() == at.lower()), "")


def mark(p: dict) -> str:
    """The crash's mark: eight letters and digits, the same for every log of the same fault."""
    at = anchor(p)[0]
    return hashlib.sha256((p["code"] + "|" + at.lower()).encode("utf-8")).hexdigest()[:8]


def suspects(p: dict) -> list[str]:
    """The script extender plugins in the call stack, nearest the fault first: neither the game nor Windows."""
    out: list[str] = []
    for place in [p["at"], *p["calls"]]:
        f = place.partition("+")[0]
        if f and not SYSTEM.match(f) and not GAME.match(f) and f.lower().endswith(".dll") and f not in out:
            out.append(f)
    return out


def marks(folder: Path | None) -> dict:
    if folder is None:
        return {}
    try:
        got = json.loads((folder / MARKS).read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def set_mark(folder: Path, crash: str, fixed: bool, note: str = "") -> None:
    """Keeps that a crash is called fixed, and since when: one that comes later is told as come back."""
    with _marking:                                          # the page and Claude may both write
        got = marks(folder)
        if fixed:
            got[crash] = {"when": time.time(), "note": note[:1000]}
        else:
            got.pop(crash, None)
        paths.write_atomic(folder / MARKS, (json.dumps(got, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


_PARTS = re.compile(r"^\s*(OS|CPU|GPU\s*#?\d*|GPU driver|PHYSICAL MEMORY|GPU MEMORY|SHARED MEMORY|RAM|Motherboard|BIOS|User(?:name)?|Computer(?: ?name)?)\s*:", re.IGNORECASE)


def without_machine(text: str) -> str:
    """A crash log's text without the part that describes the PC it was written on."""
    out, skip = [], False
    for line in text.splitlines():
        head = _section(line)
        if head:
            skip = head == "machine"
            if skip:
                out.append(line + " (left out)")
        elif skip and line.strip() and not line[:1].isspace():
            skip = False                                  # a new part whose heading is not one of those known
        if not skip and not _PARTS.match(line):
            out.append(line)
    return "\n".join(out)


def groups(inst: Instance, keep: Path | None = None, docs: Path | None = None, memo: dict | None = None, seconds: float = 0.0) -> dict:
    """Every crash log read, as different crashes, the latest first. `memo` keeps what was read, for the next time. With
    `seconds`, no log is opened after that time: `read` says how many of the newest it speaks of."""
    logs = gamelogs.listing(inst, "crash", docs)
    fixed = marks(keep)
    out: dict[str, dict] = {}
    unread: list[str] = []
    began, opened, read = time.monotonic(), 0, 0
    for row in logs[:READ]:
        known = ("crash", str(row["path"]), row["size"], row["when"])
        if memo is not None and known in memo:
            p = memo[known]
        elif seconds and opened and time.monotonic() - began > seconds:
            break
        else:
            opened += 1
            try:
                p = parse(gamelogs.text(row["path"])[0])
            except OSError:
                p = None
            if memo is not None:
                memo[known] = p
        read += 1
        if p is None:
            unread.append(row["id"])
            continue
        key = mark(p)
        g = out.get(key)
        if g is None:
            g = out[key] = {"crash": key, "parsed": p, "each": [], "exception": p["code"], "at": p["at"], "times": 0, "last": row["when"], "first": row["when"], "logs": [],
                            "extender_plugins": suspects(p), "plugins_named": p["plugins"], "game": p["game"], "logger": p["logger"], "calls": p["calls"][:12], "forms": p["forms"]}
        g["times"] += 1
        g["each"].append((row["when"], p))
        g["first"] = min(g["first"], row["when"])
        g["logs"].append(row["id"])
    for key, g in out.items():
        f = fixed.get(key)
        f = f if isinstance(f, dict) and isinstance(f.get("when"), (int, float)) else None      # the file can be changed by hand
        g["fixed"] = float(f["when"]) if f is not None else 0.0
        g["state"] = "" if f is None else "came back" if g["last"] > g["fixed"] else "marked fixed"
        if f and isinstance(f.get("note"), str) and f["note"]:
            g["note"] = f["note"]
    return {"crashes": sorted(out.values(), key=lambda g: -g["last"]), "logs": len(logs), "read": read, "not_understood": unread}


__all__ = ["anchor", "groups", "mark", "marks", "parse", "set_mark", "suspects", "without_machine"]
