"""The script extender's plugins (`SKSE/Plugins/*.dll`) in force in the modlist: which this game loads, and what the
script extender's own log said of each at the last start of the game (MT113, DESIGN§64). Only read.

Two sources, never mixed up in what is told:
- **the file**: a plugin for the game from 1.6 on carries a record of the versions it fits (`SKSEPlugin_Version`);
  an older one only asks and is asked (`SKSEPlugin_Query`). ModTrap reads the record as stored; nothing is run.
- **the log**: `skse64.log` names each plugin it met and whether it loaded. That is the proof; the file only
  says what is to be expected.
"""

from __future__ import annotations

import re
import struct
from pathlib import Path

from . import dupes, evaluate, gamelogs, gamever
from .instance import Instance

DLL_CAP = 128 * 1024 * 1024
# What the record says of versions, bit by bit (the script extender's own published plugin header).
ANY_ADDRESSES, ANY_SIGNATURES, NEW_STRUCTS = 1, 2, 4
NO_STRUCTS = 1


def _export(data: bytes, name: bytes) -> int | None:
    """Where in the file an exported name's data stands; None when the file exports no such name."""
    try:
        if data[:2] != b"MZ":
            return None
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        if data[pe:pe + 4] != b"PE\0\0" or struct.unpack_from("<H", data, pe + 24)[0] != 0x20B:
            return None
        n_sections, opt = struct.unpack_from("<H", data, pe + 6)[0], struct.unpack_from("<H", data, pe + 20)[0]
        table = struct.unpack_from("<I", data, pe + 24 + 112)[0]
        sections = [struct.unpack_from("<IIII", data, pe + 24 + opt + 40 * i + 8) for i in range(min(n_sections, 96))]

        def at(rva: int) -> int:
            for vsize, va, rsize, raw in sections:
                if va <= rva < va + max(vsize, rsize):
                    return rva - va + raw
            raise ValueError("outside every section")
        if not table:
            return None
        ex = at(table)
        count = struct.unpack_from("<I", data, ex + 24)[0]
        funcs, names, ordinals = (at(x) for x in struct.unpack_from("<III", data, ex + 28))
        for i in range(min(count, 65536)):
            p = at(struct.unpack_from("<I", data, names + 4 * i)[0])
            if data[p:p + len(name) + 1] == name + b"\0":
                return at(struct.unpack_from("<I", data, funcs + 4 * struct.unpack_from("<H", data, ordinals + 2 * i)[0])[0])
    except (struct.error, ValueError, IndexError):
        pass
    return None


def _text(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("utf-8", "replace").strip()


def _version(n: int) -> str:
    return "%d.%d.%d" % (n >> 24, n >> 16 & 0xFF, n >> 4 & 0xFFF)


def record(data: bytes) -> dict | None:
    """The versions record of a plugin for the game from 1.6 on; None where it has none."""
    at = _export(data, b"SKSEPlugin_Version")
    if at is None or at + 848 > len(data):
        return None
    if struct.unpack_from("<I", data, at)[0] != 1:
        return None
    ex, ind = struct.unpack_from("<II", data, at + 772)
    fits = [v for v in struct.unpack_from("<16I", data, at + 780) if v]
    return {"name": _text(data[at + 8:at + 264]), "author": _text(data[at + 264:at + 520]), "independent": ind, "independent_ex": ex, "versions": [_version(v) for v in fits]}


def expected(game: tuple[int, int, int] | None, data: bytes) -> tuple[str, str]:
    """What is to be expected of the plugin in this game, by its file: ("loads" | "does not load" | "cannot tell", why)."""
    if game is None:
        return "cannot tell", "the game's version could not be read"
    here = "%d.%d.%d" % game
    wrong = evaluate.extender_wrong(game, data)
    if wrong:
        return "does not load", "built for the game's %s versions only; this game is %s" % (wrong, here)
    if game < (1, 6, 0):
        return ("loads", "") if b"SKSEPlugin_Query\0" in data or b"SKSEPlugin_Load\0" in data else ("cannot tell", "it is no script extender plugin by its names")
    r = record(data)
    if r is None:
        return "cannot tell", "it carries no versions record that ModTrap can read"
    if here in r["versions"]:
        return "loads", "names this very version of the game"
    if r["independent"] & (ANY_ADDRESSES | ANY_SIGNATURES):
        if game >= (1, 6, 629) and not r["independent"] & NEW_STRUCTS and not r["independent_ex"] & NO_STRUCTS:
            return "does not load", "made for the game's versions before 1.6.629; this game is %s" % here
        return "loads", "made to fit any version" + (" (through Address Library)" if r["independent"] & ANY_ADDRESSES else "")
    return "does not load", "made for %s only; this game is %s" % (", ".join(r["versions"]) or "no version it names", here)


_NAMED = re.compile(r"([^\\/\"\t]+?\.dll)\b", re.IGNORECASE)
_BAD = re.compile(r"couldn't load|could not load|disabled|incompatible|not compatible|no version data|fatal|failed|error code|does not appear to be", re.IGNORECASE)


def said(log: str) -> dict[str, tuple[str, str]]:
    """What the script extender's log says of each plugin: file name, lower case -> ("loaded" | "failed", its line)."""
    out: dict[str, tuple[str, str]] = {}
    for line in log.splitlines():
        m = _NAMED.search(line)
        if not m:
            continue
        name = m.group(1).strip().lower()
        name = name[7:] if name.startswith("plugin ") else name
        name = re.sub(r"^couldn't load plugin ", "", name)
        if "loaded correctly" in line:
            out[name] = ("loaded", line.strip()[:300])
        elif _BAD.search(line) and out.get(name, ("", ""))[0] != "loaded":
            out[name] = ("failed", line.strip()[:300])
    return out


def check(inst: Instance, docs: Path | None = None, memo: dict | None = None) -> dict:
    """Every script extender plugin in force: its mod, what is to be expected by its file, what the log said."""
    game = evaluate.game_version(inst.game_dir)
    seen: dict[str, dict] = {}
    mods = [m for m in inst.mods if m.folder is not None and (m.enabled or m.kind == "overwrite") and m.kind in ("mod", "overwrite")]
    library = []
    for m in sorted(mods, key=lambda x: (x.kind != "overwrite", -x.priority)):
        folder = dupes._find(m.folder, "skse", "plugins")
        if folder is None:
            continue
        try:
            files = sorted(f for f in folder.iterdir() if f.is_file())
        except OSError:
            continue
        for f in files:
            low = f.name.lower()
            if re.fullmatch(r"version(lib)?-[\d-]+\.bin", low):
                library.append(low)
            if not low.endswith(".dll"):
                continue
            if low in seen:
                seen[low]["also_in"].append(m.name)
                continue
            row = seen[low] = {"file": f.name, "mod": m.name, "also_in": [], "expected": "cannot tell", "why": "", "log": "", "log_line": ""}
            try:
                st = f.stat()
                if st.st_size > DLL_CAP:
                    row["why"] = "the file is too large to read"
                    continue
                known = ("dll", str(f), st.st_size, st.st_mtime_ns, game)
                got = memo.get(known) if memo is not None else None
                if got is None:
                    got = expected(game, f.read_bytes())
                    if memo is not None:
                        memo[known] = got
                row["expected"], row["why"] = got
            except OSError as e:
                row["why"] = "the file could not be read (%s)" % type(e).__name__
    log = next((r for r in gamelogs.listing(inst, "skse", docs) if r["name"].lower() in ("skse64.log", "sksevr.log")), None)
    if log is not None:
        try:
            for name, (state, line) in said(gamelogs.text(log["path"])[0]).items():
                if name in seen:
                    seen[name].update(log=state, log_line=line)
        except OSError:
            log = None
    want = "%s-%d-%d-%d-0.bin" % (("versionlib" if game >= (1, 6, 0) else "version",) + game) if game else ""
    rows = sorted(seen.values(), key=lambda r: ({"failed": 0}.get(r["log"], 1), {"does not load": 0, "cannot tell": 1}.get(r["expected"], 2), r["file"].lower()))
    g = gamever.of(inst)
    return {"game": "%d.%d.%d" % game if game else "", "script_extender": g["extender_version"], "plugins": rows, "log_when": log["when"] if log else None,
            "address_library": {"wanted": want, "there": want in library} if want else None}


__all__ = ["check", "expected", "record", "said"]
