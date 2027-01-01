"""What each mod of a modlist scripts that an AI would otherwise be free to do (MT130, DESIGN§78): the evidence for turning
a modlist into one for AI gameplay. ModTrap counts; what follows from the counts is Claude's to judge and the owner's to say.

Counted in a mod's plugins, with ModTrap's own reader: lines of dialogue and their topics, quests, scenes (staged talk), AI
packages (what a character does and where it goes) and characters; each as new, or as a change of one that another plugin
made. Beside that: compiled scripts, who depends on the mod, MO2's category, the separator it stands under, and whether it is
made for SkyrimNet. Nothing is changed. What was read of a plugin is kept for as long as its file is the same.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Callable

from . import logbook, model, paths, plugin, sources
from .instance import GAME, OVERWRITE, Mod, fold

log = logbook.get("aifit")
KINDS = ("INFO", "DIAL", "QUST", "SCEN", "PACK", "NPC_")
WORDS = {"INFO": "lines of dialogue", "DIAL": "topics", "QUST": "quests", "SCEN": "scenes", "PACK": "AI packages", "NPC_": "characters"}
WANTED = frozenset(KINDS)
CACHE = 2                               # the form of what is kept; another one is read anew
PLUGIN_SECONDS = 6.0
SECONDS = 240.0                         # one look at a whole modlist, at most; the rest is told as not looked at
NET = ("skyrimnet",)                    # a folder under SKSE/Plugins by which a mod made for SkyrimNet shows itself
NAMES = 12                              # quests and characters named for one mod


def _stamp(path: Path) -> list[int]:
    st = path.stat()
    return [st.st_size, st.st_mtime_ns]


def count(path: Path) -> dict:
    """{kind: [new, changed]} of one plugin, only the kinds it has; "cut" where it could not be read to its end."""
    out: dict = {}
    with plugin.Records(path, PLUGIN_SECONDS, WANTED) as r:
        for (owner, _id), (_pos, _len, _flags, kind) in r.index.items():
            if kind in WANTED:
                out.setdefault(kind, [0, 0])[0 if owner == r.own else 1] += 1
        if r.cut:
            out["cut"] = True
    return out


class Census:
    """The counts of every plugin, kept between looks and between starts."""

    def __init__(self, file: Path | None = None) -> None:
        self._file = file
        self._kept: dict[str, list] = {}
        if file is not None:
            try:
                got = json.loads(file.read_text(encoding="utf-8"))
                if got.get("form") == CACHE and isinstance(got.get("plugins"), dict):
                    self._kept = got["plugins"]
            except (OSError, ValueError, AttributeError):
                pass

    def of(self, path: Path) -> dict:
        try:
            stamp = _stamp(path)
            had = self._kept.get(str(path))
            if had is not None and had[0] == stamp:
                return had[1]
            got = count(path)
        except (plugin.Unreadable, OSError, ValueError):
            return {"cut": True}
        self._kept[str(path)] = [stamp, got]
        return got

    def known(self, path: Path) -> bool:
        try:
            return self._kept.get(str(path), [None])[0] == _stamp(path)
        except OSError:
            return True

    def save(self, among: set[str]) -> None:
        if self._file is None:
            return
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            paths.write_atomic(self._file, json.dumps({"form": CACHE, "plugins": {k: v for k, v in self._kept.items() if k in among}}, separators=(",", ":")).encode("utf-8"))
        except OSError as e:
            log.warn("the census of the plugins could not be kept: %s", logbook.why(e))


def categories(root: Path) -> dict[int, str]:
    """MO2's categories by their number, from its own file: "number|name|…", one to a line."""
    out = {}
    try:
        for line in (root / "categories.dat").read_text(encoding="utf-8", errors="replace").splitlines():
            part = line.split("|")
            if len(part) >= 2 and part[0].strip().isdigit():
                out[int(part[0])] = part[1].strip()
    except OSError:
        pass
    return out


def _category(mod: Mod, names: dict[int, str]) -> str:
    try:
        said = sources._ini(mod.folder / "meta.ini").get("general", {}).get("category", "")
    except Exception:
        return ""
    first = next((int(x) for x in said.strip('"').split(",") if x.strip().isdigit()), 0)
    return names.get(first, "")


def sections(inst) -> dict[str, str]:
    """Each mod's separator: the one it stands under in MO2's list."""
    out, now = {}, ""
    for x in sorted((x for x in inst.mods if x.kind in ("mod", "separator")), key=lambda x: x.priority):
        if x.kind == "separator":
            now = x.name[:-len("_separator")] if x.name.endswith("_separator") else x.name
        else:
            out[x.name] = now
    return out


def _below(folder: Path, *names: str) -> Path | None:
    """A folder under another, whatever its capitals."""
    for n in names:
        try:
            with os.scandir(folder) as it:
                folder = next((Path(e.path) for e in it if e.is_dir() and e.name.lower() == n), None)
        except OSError:
            return None
        if folder is None:
            return None
    return folder


def _scripts(folder: Path) -> int:
    at = _below(folder, "scripts")
    try:
        return sum(1 for n in os.listdir(at) if n.lower().endswith(".pex")) if at is not None else 0
    except OSError:
        return 0


def for_skyrimnet(mod: Mod, rows: list[model.PluginRow]) -> bool:
    at = _below(mod.folder, "skse", "plugins") if mod.folder is not None else None
    try:
        made = at is not None and any(n.lower().startswith(NET) for n in os.listdir(at))
    except OSError:
        made = False
    return made or any(fold(x).startswith(NET) for r in rows for x in (r.name, *r.masters))


def look(m: model.Model, kept: Census, seconds: float = SECONDS, progress: Callable[[int, int], None] | None = None) -> dict:
    """{"mods": [row], "looked", "of", "left": [names not looked at]}: every enabled mod that holds something of the six kinds,
    or is made for SkyrimNet. A row: {"mod", "priority", "section", "category", "counts": {kind: [new, changed]}, "scripts",
    "plugins", "needed_by": {"plugins", "mods"}, "skyrimnet", "cut"}."""
    inst, until = m.instance, time.monotonic() + seconds
    cats, under = categories(inst.root), sections(inst)
    mods = [x for x in inst.mods if x.kind == "mod" and x.enabled and x.folder is not None]
    out, left, among = [], [], set()
    for n, mod in enumerate(mods):
        rows = m.provided_by(mod)
        files = [r.path for r in rows if r.path is not None]
        among.update(map(str, files))
        if time.monotonic() > until and not all(kept.known(p) for p in files):
            left.append(mod.name)
            continue
        if progress is not None and n % 50 == 0:
            progress(n, len(mods))
        counts: dict[str, list[int]] = {}
        cut = False
        for p in files:
            got = kept.of(p)
            cut = cut or bool(got.get("cut"))
            for k, v in got.items():
                if k != "cut":
                    c = counts.setdefault(k, [0, 0])
                    c[0] += v[0]
                    c[1] += v[1]
        net = for_skyrimnet(mod, rows)
        if not counts and not net:
            continue
        need = [r for r in m.dependants_of_mod(mod) if r.active]
        out.append({"mod": mod.name, "priority": mod.priority, "section": under.get(mod.name, ""), "category": _category(mod, cats), "counts": counts, "scripts": _scripts(mod.folder),
                    "plugins": [r.name for r in rows], "needed_by": {"plugins": len(need), "mods": len({r.source for r in need if r.source not in (GAME, OVERWRITE)})}, "skyrimnet": net, "cut": cut})
    kept.save(among)
    return {"mods": out, "looked": len(mods) - len(left), "of": len(mods), "left": left}


def weight(row: dict) -> int:
    """How much of what an AI does a mod scripts, for the order of a list and nothing else: talk and staged scenes first,
    then what steers characters, then quests. A character of a mod's own counts nothing: it can be played by an AI."""
    c = row["counts"]
    n = lambda k: sum(c.get(k, (0, 0)))
    return n("INFO") + 12 * n("SCEN") + 4 * n("PACK") + 10 * n("QUST")


def line(row: dict) -> str:
    """One mod, short, for Claude to read many of."""
    said = ["%s %s" % (WORDS[k], "+".join(x for x in ("%d new" % c[0] if c[0] else "", "%d changed" % c[1] if c[1] else "") if x)) for k in KINDS for c in [row["counts"].get(k, [0, 0])] if any(c)]
    if row["scripts"]:
        said.append("%d scripts" % row["scripts"])
    need = row["needed_by"]
    said.append("needed by %d plugins of %d mods" % (need["plugins"], need["mods"]) if need["plugins"] else "nothing needs it")
    place = " / ".join(x for x in (row["section"], row["category"]) if x)
    return "%s%s | %s%s%s" % (row["mod"], " [%s]" % place if place else "", ", ".join(said), " | made for SkyrimNet" if row["skyrimnet"] else "", " | not read to its end" if row["cut"] else "")


def _text(data: bytes) -> str:
    return data.split(b"\0", 1)[0].decode("utf-8", "replace").strip()


def detail(m: model.Model, mod: Mod) -> dict:
    """More of one mod: its quests and characters by the names their records carry, and which characters of other plugins its
    quests take hold of (a quest's alias that is filled by one unique actor)."""
    quests, people, holds = [], [], {}
    for row in m.provided_by(mod):
        if row.path is None:
            continue
        try:
            with plugin.Records(row.path, PLUGIN_SECONDS, frozenset(("QUST", "NPC_"))) as r:
                for key, (_p, _l, _f, kind) in r.index.items():
                    if kind not in ("QUST", "NPC_") or (kind == "NPC_" and (key[0] != r.own or len(people) >= NAMES)):
                        continue
                    fields = r.fields(key) or []
                    name = next((_text(d) for t, d in fields if t == "EDID"), "")
                    if kind == "NPC_":
                        people.append(name or "%06X" % key[1])
                        continue
                    if key[0] == r.own and len(quests) < NAMES and name:
                        quests.append(name)
                    for t, d in fields:
                        if t == "ALUA" and len(d) == 4:
                            form = int.from_bytes(d, "little")
                            owner = r.owner_at(form >> 24)
                            if owner is not None and owner != r.own and form:
                                holds[(owner, form & 0xFFFFFF)] = holds.get((owner, form & 0xFFFFFF), 0) + 1
        except (plugin.Unreadable, OSError):
            continue
    names = []
    by: dict[str, list[int]] = {}
    for (owner, ident), _n in sorted(holds.items(), key=lambda x: -x[1])[:NAMES]:
        by.setdefault(owner, []).append(ident)
    for owner, idents in by.items():
        row = m.row(owner)
        found = {}
        if row is not None and row.path is not None:
            try:
                with plugin.Records(row.path, PLUGIN_SECONDS, frozenset(("NPC_",))) as r:
                    for ident in idents:
                        fields = r.fields((owner, ident)) or []
                        found[ident] = next((_text(d) for t, d in fields if t == "EDID"), "")
            except (plugin.Unreadable, OSError):
                pass
        names += ["%s (%s)" % (found.get(i) or "%06X" % i, row.name if row is not None else owner) for i in idents]
    return {"new_quests": quests, "new_characters": people, "characters_of_others_its_quests_take_hold_of": names}


__all__ = ["Census", "KINDS", "categories", "count", "detail", "for_skyrimnet", "line", "look", "sections", "weight"]
