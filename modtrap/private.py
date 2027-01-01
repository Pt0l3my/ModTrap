"""The owner's own private words (MT136, DESIGN§83): a name, a nickname, a place, whatever no rule can know to be private.

They stand in a file of their own in ModTrap's folder, never in the settings, which "Save this session" packs. Whatever
leaves has them taken out (agent.Clean), and no agent is ever told one: it reads <private> where one stood.

On Windows the full name of the account is put with them by itself: the name a person gives there is often their real one."""

from __future__ import annotations

import json
import re
import sys

from . import logbook, paths

log = logbook.get("chat")
FILE = "private-words.json"
MOST, LONGEST, SHORTEST = 200, 120, 3
_kept: tuple[object, list[str]] | None = None
_full: str | None = None


class Refused(Exception):
    """The list cannot be kept so; the text says why."""


def _stamp() -> object:
    """Which list stands there, if any. One that cannot be looked at raises: it is not thereby gone."""
    try:
        st = (paths.home() / FILE).stat()
        return str(paths.home()), st.st_size, st.st_mtime_ns
    except FileNotFoundError:
        return str(paths.home()), None


def words() -> list[str]:
    """The owner's list, as they wrote it. A list that is there and cannot be read raises: nothing may leave then."""
    global _kept
    now = _stamp()
    if _kept is None or _kept[0] != now:
        got: list = []
        if now[1:] != (None,):
            got = json.loads((paths.home() / FILE).read_text(encoding="utf-8"))
            if not isinstance(got, list):
                raise ValueError("the list of private words is no list")
        _kept = now, [w for w in got if isinstance(w, str) and len(w.strip()) >= SHORTEST]
    return list(_kept[1])


def keep(given: object) -> list[str]:
    """Keeps the list the owner wrote, one word or phrase to a line."""
    if not isinstance(given, list) or not all(isinstance(w, str) for w in given):
        raise Refused("give the words as a list")
    out: list[str] = []
    for w in given:
        w = re.sub(r"\s+", " ", w).strip()
        if not w or w.casefold() in [x.casefold() for x in out]:
            continue
        if len(w) < SHORTEST or not re.search(r"\w{2}", w):
            raise Refused("“%s” is too short: it would be found inside everything. Three letters are the least" % w)
        if len(w) > LONGEST:
            raise Refused("one entry is at most %d characters long" % LONGEST)
        out.append(w)
    if len(out) > MOST:
        raise Refused("the list holds at most %d entries" % MOST)
    try:
        if out:
            paths.write_atomic(paths.home() / FILE, (json.dumps(out, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
        else:
            (paths.home() / FILE).unlink(missing_ok=True)
    except OSError as e:
        raise Refused("the list could not be kept: %s" % logbook.why(e)) from None
    log.info("the list of private words was changed: %d", len(out))         # how many, never which
    return out


def full_name() -> str:
    """The account's full name as Windows has it; "" elsewhere, or where there is none. Asked for once."""
    global _full
    if _full is None:
        _full = ""
        if sys.platform == "win32":
            try:
                import ctypes
                size = ctypes.c_ulong(256)
                buf = ctypes.create_unicode_buffer(size.value)
                if ctypes.windll.secur32.GetUserNameExW(3, buf, ctypes.byref(size)):        # NameDisplay
                    _full = buf.value.strip()
            except Exception:
                pass
    return _full


__all__ = ["Refused", "full_name", "keep", "words"]
