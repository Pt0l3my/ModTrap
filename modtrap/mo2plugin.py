"""The MO2 plugin that raises "Failed to run" after every run ModTrap starts, and switching it off for those runs
(MT92, MO01§17, MO01§18, MO01§19).

MO2's message after such a run names only the program that was run. MO2's own log names the failing plugin's file,
with the line and the function that failed (MO01§18). That file is read, never run: its source is taken apart with
Python's own parser, and the plugin is the class around that line. Its name, as MO2 knows it, is what its `name`
method returns; a plugin with a `master` follows its master's switch (MO01§19), so the master is what is switched.

MO2 keeps each plugin's switch in its settings file, in the section `PluginPersistance`, under the plugin's name
and `enabled` (MO01§17), the name written as Qt writes a key (MO01§19). One line of the file is changed, MO2 closed,
with a copy of the file kept first; put back as it was once ModTrap's run is over.
"""

from __future__ import annotations

import ast
import re
import shutil
import time
from pathlib import Path

from . import paths
from .instance import ini_lines

INI = "ModOrganizer.ini"
SECTION = "PluginPersistance"
FILE_MAX = 4 * 1024 * 1024
# A line of MO2's log after its message: the path of a Python file of its plugins, the line, the function.
FAILED_AT = re.compile(r"[\\/]plugins([\\/][^()\r\n]+?\.py)\((\d{1,6})\): ?([A-Za-z_][A-Za-z0-9_]*)")


def qt_key(name: str, key: str = "enabled") -> str:
    """A key as Qt writes it to an INI file (MO01§19): "/" as "\\", letters, digits, "_", "-" and "." as they are,
    every other character as %XX, or %UXXXX beyond the first 256."""
    out = []
    for ch in name + "/" + key:
        c = ord(ch)
        if ch == "/":
            out.append("\\")
        elif (ch.isascii() and ch.isalnum()) or ch in "_-.":
            out.append(ch)
        elif c <= 0xFF:
            out.append("%%%02X" % c)
        else:
            out.append("%%U%04X" % c)
    return "".join(out)


def failing(log_text: str) -> dict | None:
    """The plugin file, line and function MO2's log names for the last "Failed to run" in it, or None."""
    at = log_text.rfind("Failed to run")
    if at < 0:
        return None
    m = FAILED_AT.search(log_text, at)
    if m is None:
        return None
    return {"rel": "plugins" + m.group(1).replace("\\", "/"), "line": int(m.group(2)), "function": m.group(3)}


def _text_of(node: ast.AST, consts: dict[str, str]) -> str | None:
    """A name a method gives back: a string, a name of the module bound to a string, or a string handed to a
    function that translates it (tr, __tr, QCoreApplication.translate: its last string)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in consts:
        return consts[node.id]
    if isinstance(node, ast.Call):
        fn = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else ""
        if fn.lstrip("_") in ("tr", "translate", "QT_TR_NOOP"):
            strs = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            return strs[-1] if strs else None
    return None


def _method_text(cls: ast.ClassDef, method: str, consts: dict[str, str]) -> str | None:
    for item in cls.body:
        if isinstance(item, ast.FunctionDef) and item.name == method:
            rets = [n for n in ast.walk(item) if isinstance(n, ast.Return) and n.value is not None]
            got = {t for t in (_text_of(r.value, consts) for r in rets) if t}
            return got.pop() if len(got) == 1 else None
    return None


def plugin_of(path: Path, line: int) -> dict | None:
    """The plugin whose code is at `line` of a plugin's Python file: {"class", "name", "master"}, or None where it
    cannot be told (the file is not there or not Python, no class is around the line, or its name is not a string
    ModTrap can read without running anything)."""
    try:
        if path.stat().st_size > FILE_MAX:
            return None
        tree = ast.parse(path.read_bytes().decode("utf-8", "replace"))
    except (OSError, SyntaxError, ValueError):
        return None
    consts = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
              and isinstance(n.value.value, str) for t in n.targets if isinstance(t, ast.Name)}
    around = [c for c in ast.walk(tree) if isinstance(c, ast.ClassDef) and c.lineno <= line <= (c.end_lineno or c.lineno)]
    if not around:
        return None
    cls = max(around, key=lambda c: c.lineno)               # the innermost class
    name = _method_text(cls, "name", consts)
    if not name:
        return None
    return {"class": cls.name, "name": name, "master": _method_text(cls, "master", consts) or ""}


def _lines(raw: bytes) -> list[str]:
    return ini_lines(raw)                                # one byte, one character: nothing is re-coded


def _find(lines: list[str], key: str) -> tuple[int | None, int | None, int | None]:
    head = at = end = None
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if head is not None and end is None:
                end = i
            if s[1:-1].strip() == SECTION and head is None:
                head = i
            continue
        if head is not None and end is None and at is None and line.split("=", 1)[0].strip().lower() == key.lower():
            at = i
    if head is not None and end is None:
        end = len(lines)
    return head, at, end


def enabled(root: Path, name: str) -> str | None:
    """The plugin's switch as MO2's settings file has it ("true", "false"), or None where it names none (MO2 then
    takes the plugin's own default, which is on for every plugin ModTrap switches)."""
    try:
        raw = (root / INI).read_bytes()
    except OSError:
        return None
    lines = _lines(raw)
    _h, at, _e = _find(lines, qt_key(name))
    return lines[at].split("=", 1)[1].strip().lower() if at is not None else None


def set_enabled(root: Path, name: str, value: str | None, keep_in: Path | None) -> str:
    """Sets the plugin's switch in MO2's settings file to `value` ("true" or "false"), or takes the line out where
    `value` is None (as the file was before ModTrap wrote one). A copy of the file is kept first in `keep_in` where
    given; its name is returned. Every other byte of the file stays as it is. Raises OSError or ValueError, nothing
    changed, when the file cannot be read or written. The caller has made sure MO2 is closed."""
    f = root / INI
    raw = f.read_bytes()
    if len(raw) > 32 * 1024 * 1024:
        raise ValueError("MO2's settings file is larger than ModTrap reads")
    lines = _lines(raw)
    key = qt_key(name)
    head, at, end = _find(lines, key)
    newline = "\r\n" if raw.count(b"\r\n") else "\n"
    if value is None:
        if at is None:
            return ""
        del lines[at]
    elif at is not None:
        ending = lines[at][len(lines[at].rstrip("\r\n")):]
        lines[at] = "%s=%s%s" % (key, value, ending or newline)
    elif head is None:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += newline
        lines += ["[%s]%s" % (SECTION, newline), "%s=%s%s" % (key, value, newline)]
    else:
        pos = end
        while pos > head + 1 and not lines[pos - 1].strip():
            pos -= 1
        if pos > 0 and not lines[pos - 1].endswith(("\n", "\r")):
            lines[pos - 1] += newline
        lines.insert(pos, "%s=%s%s" % (key, value, newline))
    kept = ""
    if keep_in is not None:
        keep_in.mkdir(parents=True, exist_ok=True)
        dest = keep_in / ("%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), INI))
        n = 2
        while dest.exists():
            dest, n = keep_in / ("%s-%d-%s" % (time.strftime("%Y%m%d-%H%M%S"), n, INI)), n + 1
        shutil.copyfile(f, dest)
        if dest.read_bytes() != raw:
            raise OSError("MO2's settings file changed while ModTrap read it")
        kept = dest.name
    paths.write_atomic(f, "".join(lines).encode("latin-1"))
    return kept


__all__ = ["enabled", "failing", "plugin_of", "qt_key", "set_enabled"]
