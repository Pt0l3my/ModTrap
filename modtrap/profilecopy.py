"""A copy of an MO2 profile to work in (MT129, DESIGN§80), so that a large change of a modlist leaves the owner's own profile as it
is. A profile is a folder of MO2's with the lists and the game's settings in it (MO01§2). The copy has them all but the saves,
which belong to the game that was played with the other list. Nothing of the old profile is changed, and MO2 is closed
meanwhile: it holds its lists while it is open."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from . import logbook
from .instance import Instance, fold

log = logbook.get("profile")
LEFT = ("saves", "__pycache__")          # folders that are not copied
MOST = 64 * 1024 * 1024                  # bytes of one file; lists and settings are far smaller
NEEDED = ("modlist.txt", "plugins.txt")


class Refused(Exception):
    """No copy is made; the text says why."""


def fault(name: str) -> str:
    if not name or name != name.strip() or len(name) > 80:
        return "the new profile needs a name of up to 80 characters"
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith(".") or name.startswith("."):
        return "a profile's name cannot hold  < > : \" / \\ | ? *  nor begin or end with a dot"
    return ""


def free_name(inst: Instance, wanted: str) -> str:
    taken, name, n = {fold(p) for p in inst.profiles}, wanted, 1
    while fold(name) in taken or (inst.profiles_dir / name).exists():
        n += 1
        name = "%s %d" % (wanted, n)
    return name


def copy(inst: Instance, name: str, closed: bool | None) -> dict:
    """Makes the copy, looks whether it is whole, and gives {"profile", "from", "files"}. A copy that fails is taken away."""
    why = fault(name)
    if why:
        raise Refused(why)
    if closed is not True:
        raise Refused("close MO2 first: a profile is copied only while MO2 is closed" if closed is False else "ModTrap cannot tell whether MO2 is closed, so it copies no profile")
    src, dst = inst.profiles_dir / inst.profile, inst.profiles_dir / name
    if dst.exists() or fold(name) in {fold(p) for p in inst.profiles}:
        raise Refused("there is a profile “%s” already" % name)
    made = []
    try:
        dst.mkdir()
        for here, dirs, files in os.walk(src):
            dirs[:] = [d for d in dirs if d.lower() not in LEFT]
            to = dst / Path(here).relative_to(src)
            to.mkdir(exist_ok=True)
            for f in files:
                p = Path(here) / f
                if p.is_symlink() or p.stat().st_size > MOST:
                    log.warn("“%s” of the profile is not copied: it is %s", f, "a link" if p.is_symlink() else "too large for a list or a setting")
                    continue
                shutil.copy2(p, to / f)
                if (to / f).stat().st_size != p.stat().st_size:
                    raise OSError("“%s” was not copied whole" % f)
                made.append((to / f).relative_to(dst).as_posix())
        lack = [n for n in NEEDED if (src / n).is_file() and not (dst / n).is_file()]
        if lack or not (dst / NEEDED[0]).is_file():
            raise OSError("the copy lacks %s" % ", ".join(lack or [NEEDED[0]]))
    except OSError as e:
        if dst.is_dir():                                  # ModTrap's own half copy, made a moment ago
            shutil.rmtree(dst, ignore_errors=True)
        raise Refused("the profile could not be copied: %s" % logbook.why(e)) from None
    log.info("the profile “%s” was copied as “%s”: %d file(s), without its saves", inst.profile, name, len(made))
    return {"profile": name, "from": inst.profile, "files": made}


__all__ = ["Refused", "copy", "fault", "free_name"]
