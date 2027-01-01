"""Files of the modlist by their name in the game's Data folder: which mods hold one, and whose is in force
(MT113, DESIGN§64). Loose files only: what is packed in an archive (.bsa) is not looked into. Only read."""

from __future__ import annotations

import fnmatch
import os
import re
import time
from pathlib import Path
from typing import Callable

from . import dupes
from .instance import Instance, Mod, fold

SECONDS = 25.0
TEXTS = (".ini", ".json", ".toml", ".yaml", ".yml", ".txt", ".md", ".xml", ".csv", ".prompt", ".psc", ".log", ".cfg", ".jslot")
READ_CAP = 4 * 1024 * 1024


def clean(rel: str) -> str:
    """A file's place under Data as asked for, made plain; ValueError where it could lead outside the mod."""
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if parts and parts[0].lower() == "data":
        parts = parts[1:]
    if not parts or any(p == ".." or ":" in p or "\0" in p for p in parts):
        raise ValueError("not a file's place under Data")
    return "/".join(parts)


def order(inst: Instance) -> list[Mod]:
    """What holds files, the winner first: overwrite, the enabled mods from the highest priority down, the game."""
    mods = [m for m in inst.mods if m.folder is not None and (m.enabled or m.kind in ("overwrite", "game")) and m.kind in ("mod", "overwrite", "game")]
    return sorted(mods, key=lambda m: ({"overwrite": 0, "mod": 1, "game": 2}[m.kind], -m.priority))


def find(inst: Instance, pattern: str, limit: int = 100, only: str = "", seconds: float = SECONDS, seen: Callable[[str], str] | None = None) -> dict:
    """The files that fit a pattern (`SKSE/Plugins/*.ini`; `*` also crosses folders), each with every mod that holds it, the
    one in force first. The folders named before the first `*` are gone to directly, so a pattern that begins
    with a folder is quick. `seen` gives a name as whoever asks gets to read it: a file whose name reads otherwise for them is
    found by that reading alone."""
    parts = clean(pattern).split("/")
    lead = []
    while len(parts) > 1 and not any(c in parts[0] for c in "*?["):
        lead.append(parts.pop(0))
    rest, base = "/".join(parts).lower(), "/".join(lead)
    whole = (base + "/" if base else "").lower() + rest
    if not re.sub(r"[*?/]|\.[a-z0-9]{2,4}$", "", rest):     # nothing but an ending is asked for: no name can be tried out so
        seen = None
    marked = seen is not None and "<" in rest               # it is asked for by what stands in a name's place
    until = time.monotonic() + seconds
    hits: dict[str, dict] = {}
    cut = False
    for m in order(inst):
        if only and fold(m.name) != fold(only):
            continue
        at = dupes._find(m.folder, *(p.lower() for p in lead)) if lead else m.folder
        if at is None:
            continue
        for folder, dirs, files in os.walk(at):
            if time.monotonic() > until:
                cut = True
                break
            under = Path(folder).relative_to(at).as_posix()
            for n in files:
                rel = n if under == "." else under + "/" + n
                fits = fnmatch.fnmatchcase(rel.lower(), rest)
                if fits or marked:
                    full = (base + "/" if base else "") + rel
                    if seen is not None and seen(full) != full:
                        fits = fnmatch.fnmatchcase(seen(full).lower(), whole)
                    if not fits:
                        continue
                    e = hits.setdefault(full.lower(), {"file": full, "mods": []})
                    e["mods"].append(m.name)
            if "*" not in rest and "/" not in rest:
                dirs[:] = []                              # a plain name: that one folder only
        if cut:
            break
    rows = [hits[k] for k in sorted(hits)]
    return {"files": rows[:limit], "found": len(rows), "cut_short": cut}


def _meant(folder: Path, rel: str, seen: Callable[[str], str]) -> Path | None:
    """The file of a mod whose path reads so once it is cleaned: an agent knows it by no other."""
    found, ending = [], os.path.splitext(rel)[1].lower()
    for top, _dirs, files in os.walk(folder):
        for f in files:
            if f.lower().endswith(ending) and seen((Path(top) / f).relative_to(folder).as_posix()).lower() == rel.lower():
                found.append(Path(top) / f)
    if len(found) > 1:
        raise ValueError("%d files of that mod read “%s” once what is private is taken out of their names: ask the owner which is meant" % (len(found), rel))
    return found[0] if found else None


def read(inst: Instance, mod_name: str, rel: str, seen: Callable[[str], str] | None = None) -> tuple[str, str]:
    """A text file of the modlist: from the mod named, or, with none named, the one in force. (its text, its mod)"""
    rel = clean(rel)
    if not rel.lower().endswith(TEXTS):
        raise ValueError("only text files are read (%s)" % ", ".join(TEXTS))
    for m in (inst.mods if mod_name else order(inst)):
        if m.folder is None or (mod_name and fold(m.name) != fold(mod_name)):
            continue
        path = dupes._file(m.folder, rel)
        if path is None and mod_name and seen is not None and "<" in rel:
            path = _meant(m.folder, rel, seen)
        if path is None:
            continue
        if not path.resolve().is_relative_to(m.folder.resolve()):
            raise ValueError("that file is a link to somewhere else")
        with open(path, "rb") as f:
            raw = f.read(READ_CAP)
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return raw.decode("utf-16", "replace"), m.name
        try:
            return raw.decode("utf-8-sig"), m.name
        except UnicodeDecodeError:
            return raw.decode("cp1252", "replace"), m.name
    raise ValueError("no such file in %s" % ("that mod" if mod_name else "an enabled mod (loose files only)"))


__all__ = ["clean", "find", "order", "read"]
