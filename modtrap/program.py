"""Setting up a program for MO2 (MT134, DESIGN§81), and giving a tool an output of its own.

`place` takes a program ModTrap has unpacked and puts it into a folder of ModTrap's own beside the modlist ("ModTrap tools"), never
into the game or a mod, and enters it in MO2's list of programs, as MO2's own "Add from file" does (MO01§21). It starts nothing. A copy
of MO2's settings file as it was is kept first, and `remove` takes the entry out again and moves the folder aside.

`own_output` writes which mod a program's new files go to, in the profile's settings (MO01§2). A profile made as a copy shares its
mods with the one it was made from, so a tool that is run for the copy must not write over what was built for the other."""

from __future__ import annotations

import os
import re
import shutil
import time
from pathlib import Path

from . import logbook, paths
from .instance import Instance, fold, ini_key, ini_lines, parse_ini
from .mo2fix import INI, INI_MAX

log = logbook.get("program")
FOLDER = "ModTrap tools"
SECTION = "customExecutables"
OUTPUTS = "custom_overwrites"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .()+_\-]{0,58}[A-Za-z0-9)+]")
NOT_IT = re.compile(r"(?i)unins|uninstall|setup|vc_?redist|dotnet|crash(?:pad|report)|updater?\.exe$|createdump|7z")
FILES_MOST = 60_000


class Refused(Exception):
    """Nothing was changed; the text says why."""


# --- Qt's settings files, written as Qt writes them --------------------------------------------------------------------------

def _value(text: str) -> str:
    """A value as Qt writes it: backslashes and quotes escaped, other letters by their number, and quotes around it where it
    holds a mark that would end it."""
    out, number = "", False
    for c in text:
        if c in '\\"':
            out, number = out + "\\" + c, False
        elif not 32 <= ord(c) < 127 or number and c in "0123456789abcdefABCDEF":
            if ord(c) < 32 or ord(c) > 0xFFFF:
                raise Refused("a name or path holds a character MO2's settings cannot be given by ModTrap")
            out, number = out + "\\x%x" % ord(c), True
        else:
            out, number = out + c, False
    return '"%s"' % out if text != text.strip() or any(c in text for c in ";,=\"") else out


def _key(text: str) -> str:
    """A key as Qt writes it: what is no plain letter, digit or one of _ - . by its number."""
    return "".join(c if c.isascii() and (c.isalnum() or c in "_-.") else "%%%02X" % ord(c) if ord(c) < 256 else "%%U%04X" % ord(c) for c in text)


def _read(f: Path) -> tuple[bytes, list[str], str]:
    raw = f.read_bytes()
    if len(raw) > INI_MAX:
        raise Refused("%s is larger than ModTrap reads" % f.name)
    return raw, ini_lines(raw), "\r\n" if b"\r\n" in raw or not raw else "\n"


def _section(lines: list[str], name: str) -> tuple[int, int]:
    """(the line after the section's header, the line after its last one that is not blank); (-1, -1) where it is not there."""
    start = end = -1
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if start >= 0:
                break
            if s[1:-1].strip().lower() == name.lower():
                start = end = i + 1
        elif start >= 0 and s:
            end = i + 1
    return start, end


def _put(lines: list[str], name: str, new: list[str], nl: str) -> None:
    """Adds lines to the end of a section, which is made where it is not there."""
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += nl
    start, end = _section(lines, name)
    if start < 0:
        lines += ([nl] if lines and lines[-1].strip() else []) + ["[%s]%s" % (name, nl)]
        end = len(lines)
    lines[end:end] = [x + nl for x in new]


def _write(f: Path, raw: bytes, lines: list[str], keep: Path) -> str:
    """Writes the file, after a copy of it as it was is kept; gives the copy's name."""
    keep.mkdir(parents=True, exist_ok=True)
    kept, n = keep / ("%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), f.name)), 1
    while kept.exists():
        n += 1
        kept = keep / ("%s-%d-%s" % (time.strftime("%Y%m%d-%H%M%S"), n, f.name))
    if f.is_file():
        shutil.copyfile(f, kept)
        if kept.read_bytes() != raw:
            raise Refused("%s changed while ModTrap read it" % f.name)
    paths.write_atomic(f, "".join(lines).encode("latin-1"))
    return kept.name


# --- a program ------------------------------------------------------------------------------------------------------------------

def found(root: Path) -> list[str]:
    """The programs in an unpacked folder that could be the one to start, the likeliest first."""
    out = []
    for here, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if len(Path(here).relative_to(root).parts) < 4]
        out += [(Path(here) / f).relative_to(root).as_posix() for f in files if f.lower().endswith(".exe") and not NOT_IT.search(f)]
    return sorted(out, key=lambda x: (x.count("/"), len(x)))[:40]


def fault(inst: Instance, name: str, root: Path, exe: str) -> str:
    """Why this cannot be set up, or ""."""
    if not NAME.fullmatch(name):
        return "a program's name has letters, digits, spaces and . ( ) + _ - only, up to 60 of them"
    if any(fold(e.title) == fold(name) for e in inst.executables):
        return "MO2 has a program “%s” already" % name
    if exe not in found(root):
        return "there is no such program in the archive; there is: %s" % (", ".join(found(root)[:12]) or "none")
    if (inst.root / FOLDER / name).exists():
        return "there is a folder “%s” for programs already" % name
    return ""


def place(inst: Instance, name: str, root: Path, exe: str, arguments: str, closed: bool | None, keep: Path) -> dict:
    """Copies the program's folder and enters it in MO2's list. {"title", "folder", "kept", "files"}."""
    why = fault(inst, name, root, exe)
    if why:
        raise Refused(why)
    if closed is not True:
        raise Refused("close MO2 first: it writes its own list of programs when it closes")
    f = inst.root / INI
    try:
        raw, lines, nl = _read(f)
        count = sum(len(files) for _h, _d, files in os.walk(root))
        if count > FILES_MOST:
            raise Refused("it has %d files, more than a program ModTrap sets up" % count)
        to = inst.root / FOLDER / name
        to.parent.mkdir(exist_ok=True)
        try:
            shutil.copytree(root, to)
            section = parse_ini("".join(lines)).get(SECTION, {})
            numbers = [int(m.group(1)) for k in section if (m := re.match(r"(\d+)\\", k))]
            n = max([int(section.get("size") or 0) if str(section.get("size") or "0").isdigit() else 0, *numbers], default=0) + 1
            entry = {"arguments": arguments, "binary": (to / exe).as_posix(), "hide": "false", "minimizeToSystemTray": "false", "ownicon": "true", "steamAppID": "", "title": name, "toolbar": "false",
                     "workingDirectory": (to / exe).parent.as_posix()}
            start, end = _section(lines, SECTION)
            lines[:] = [x for i, x in enumerate(lines) if not (start <= i < end and re.match(r"\s*size\s*=", x))]
            _put(lines, SECTION, ["%d\\%s=%s" % (n, k, _value(v)) for k, v in entry.items()] + ["size=%d" % n], nl)
            kept = _write(f, raw, lines, keep)
        except BaseException:
            shutil.rmtree(to, ignore_errors=True)           # ModTrap's own copy, made a moment ago
            raise
    except OSError as e:
        raise Refused("the program could not be set up: %s" % logbook.why(e)) from None
    log.info("“%s” is set up in MO2: %d file(s) in <modlist>/%s/%s", name, count, FOLDER, name)
    return {"title": name, "folder": "%s/%s" % (FOLDER, name), "kept": kept, "files": count}


def remove(inst: Instance, name: str, closed: bool | None, keep: Path) -> dict:
    """Takes a program ModTrap set up out of MO2's list again, and its folder aside into ModTrap's own."""
    home = inst.root / FOLDER / name
    if not NAME.fullmatch(name) or not home.is_dir():
        raise Refused("that is not a program ModTrap set up")
    if closed is not True:
        raise Refused("close MO2 first: it writes its own list of programs when it closes")
    f = inst.root / INI
    try:
        raw, lines, nl = _read(f)
        section = parse_ini("".join(lines)).get(SECTION, {})
        mine = next((int(k.split("\\")[0]) for k, v in section.items() if k.endswith("\\title") and v == name), 0)
        if mine:
            size = max((int(k.split("\\")[0]) for k in section if re.match(r"\d+\\", k)), default=0)
            start, end = _section(lines, SECTION)
            out = []
            for i, x in enumerate(lines):
                hit = re.match(r"(\s*)(\d+)(\\.*)", x, re.S) if start <= i < end else None
                if hit is not None and int(hit.group(2)) == mine:
                    continue
                if hit is not None and int(hit.group(2)) > mine:          # the list is numbered without gaps
                    x = "%s%d%s" % (hit.group(1), int(hit.group(2)) - 1, hit.group(3))
                elif start <= i < end and re.match(r"\s*size\s*=", x):
                    x = "size=%d%s" % (size - 1, nl)
                out.append(x)
        aside = keep / "programs" / ("%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), name))
        aside.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(home), str(aside))                  # first, as it can fail: a program that runs holds its folder
        try:
            if mine:
                _write(f, raw, out, keep)
        except BaseException:
            shutil.move(str(aside), str(home))
            raise
    except OSError as e:
        raise Refused("the program could not be taken out: %s" % logbook.why(e)) from None
    log.info("“%s” was taken out of MO2's list of programs; its folder is kept in ModTrap's own", name)
    return {"title": name}


# --- where a tool's new files go ---------------------------------------------------------------------------------------------------

def own_output(inst: Instance, title: str, mod: str, closed: bool | None, keep: Path) -> str:
    """Says in this profile's settings that `title`'s new files go to `mod`. The name of the copy that is kept."""
    if closed is not True:
        raise Refused("close MO2 first: it holds the profile's settings while it is open")
    f = inst.profiles_dir / inst.profile / "settings.ini"
    try:
        raw, lines, nl = _read(f) if f.is_file() else (b"", [], "\r\n")
        key = _key(title)
        line = "%s=%s" % (key, _value(mod))
        start, end = _section(lines, OUTPUTS)
        at = next((i for i in range(start, end) if fold(ini_key(lines[i].split("=", 1)[0].strip())) == fold(title)), -1) if start >= 0 else -1
        if at >= 0:
            lines[at] = line + nl
        else:
            _put(lines, OUTPUTS, [line], nl)
        return _write(f, raw, lines, keep)
    except OSError as e:
        raise Refused("the profile's settings could not be written: %s" % logbook.why(e)) from None


def others(inst: Instance, mod: str) -> list[str]:
    """The other profiles that have this mod enabled."""
    from . import instance
    out = []
    for p in inst.profiles:
        if p == inst.profile:
            continue
        try:
            rows = instance.parse_modlist(instance._decode(instance._read_bytes(inst.profiles_dir / p / "modlist.txt")))
        except OSError:
            continue
        if any(sign == "+" and fold(n) == fold(mod) for sign, n in rows):
            out.append(p)
    return out


__all__ = ["FOLDER", "Refused", "fault", "found", "others", "own_output", "place", "remove"]
