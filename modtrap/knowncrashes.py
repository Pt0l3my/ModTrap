"""The list of known crashes (MT119, DESIGN§67): what a crash was and what fixed it, once found, for every modlist on
this PC. It begins empty and grows by the crashes the owner and Claude solve; none of it comes from anyone's list.

An entry keeps the crash's signs: the exception, the place of the fault, the game's own number for the function there
and the first steps of the call stack. What a new crash has in common with them is said in three grades and never as
more than it is: a place in the game's program is where many different faults end.

An entry is Claude's finding until the owner confirms on the page that it was the fix. A confirmed one is changed by
the owner alone. The file is ModTrap's own, in its own folder, and is never part of a saved session.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time

from . import crashlogs, paths

FILE = "known-crashes.json"
FORMAT = "modtrap-known-crashes/1"
MOST, SIGNS, STEPS = 300, 12, 12
NEAR = 4                                                # steps before the fault that are weighed
LONG = {"title": 160, "cause": 2000, "fix": 2000}
SAME, ALIKE, MAYBE = "the same crash", "alike", "perhaps"
_lock = threading.RLock()
_held: tuple[object, list[dict], list] = (None, [], [])       # what the file held: its mark, the entries, what is no entry


class Refused(Exception):
    pass


def _stamp() -> object:
    try:
        st = (paths.home() / FILE).stat()
        return str(paths.home()), st.st_mtime_ns, st.st_size
    except OSError:
        return None


def _words(v: object, most: int) -> str:
    return v.strip()[:most] if isinstance(v, str) else ""


def _time(v: object) -> float:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e11 else 0.0


def _sign(s: object) -> dict | None:
    if not isinstance(s, dict) or not isinstance(s.get("crash"), str) or not isinstance(s.get("at"), str):
        return None
    calls = [x for x in s.get("calls", []) if isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) for y in x)] if isinstance(s.get("calls"), list) else []
    return {"crash": s["crash"], "at": s["at"], **{k: _words(s.get(k), 40) for k in ("exception", "function", "game")}, "calls": calls[:STEPS]}


def _entry(e: object) -> dict | None:
    """An entry as the rest of ModTrap may count on it, or None: the file can be changed by hand."""
    if not isinstance(e, dict) or not isinstance(e.get("id"), str) or not re.fullmatch(r"[0-9a-f]{8}", e["id"]) or not _words(e.get("title"), 1):
        return None
    mods = [{"name": _words(x.get("name"), 300), "nexus": x.get("nexus") if isinstance(x.get("nexus"), int) else 0, "game": _words(x.get("game"), 60), "version": _words(x.get("version"), 60)}
            for x in e.get("mods", []) if isinstance(x, dict) and _words(x.get("name"), 1)] if isinstance(e.get("mods"), list) else []
    signs = [s for s in map(_sign, e.get("signs", [])) if s is not None] if isinstance(e.get("signs"), list) else []
    return {"id": e["id"], **{k: _words(e.get(k), n) for k, n in LONG.items()}, "mods": mods, "signs": signs, "when": _time(e.get("when")), "confirmed": _time(e.get("confirmed"))}


def entries() -> list[dict]:
    """The list, the newest first. Refused where the file is there and cannot be read: it is then never written over.
    What is handed out is not to be changed by the one who asked."""
    global _held
    with _lock:
        now = _stamp()
        if now is None:
            return []
        if _held[0] == now:
            return _held[1]
        try:
            with open(paths.home() / FILE, "rb") as f:
                data = json.loads(f.read(32 * 1024 * 1024).decode("utf-8"))
        except (OSError, ValueError, RecursionError):
            data = None
        if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("crashes"), list):
            raise Refused("the list of known crashes (%s in ModTrap's own folder) cannot be read, so it is left as it is" % FILE)
        got = sorted((e for e in map(_entry, data["crashes"]) if e is not None), key=lambda e: -e["when"])
        _held = (now, got, [x for x in data["crashes"] if _entry(x) is None])
        return got


def _write(rows: list[dict]) -> None:
    """Called with the lock held, after entries(). What the file held that is no entry goes back as it was."""
    others = _held[2] if _held[0] == _stamp() else []
    paths.write_atomic(paths.home() / FILE, (json.dumps({"format": FORMAT, "crashes": rows + others}, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


def _find(rows: list[dict], ident: object) -> dict:
    e = next((x for x in rows if x["id"] == ident), None)
    if e is None:
        raise Refused("there is no known crash “%s” on the list" % str(ident)[:40])
    return e


def brief() -> dict:
    """For the page's round: how many there are, how many wait for the owner's word, and a mark that changes with them."""
    try:
        rows = entries()
    except Refused as e:
        return {"count": 0, "open": 0, "mark": "", "trouble": str(e)}
    return {"count": len(rows), "open": sum(not e["confirmed"] for e in rows), "mark": "|".join(map(str, (_stamp() or ("", 0, 0))[1:])), "trouble": ""}


# --- what a crash has in common with an entry ------------------------------------------------------------------------------

def sign_of(p: dict) -> dict:
    """What is kept of a crash that was read (crashlogs.parse), to know it again."""
    at, function = crashlogs.anchor(p)
    return {"crash": crashlogs.mark(p), "exception": p["code"], "at": at, "function": function, "game": p["game"],
            "calls": [list(x) for x in zip(p["calls"][:STEPS], p["functions"][:STEPS])]}


def _line(game: str) -> str:
    """The line of builds in which the game's functions keep their numbers: 1.5, 1.6 and VR's 1.4 number them apart."""
    return ".".join(game.split(".")[:2]) if game else ""


def _way(calls: list, at: str) -> list:
    """How the fault was reached: the steps nearest to it, without the fault itself, which is alike by its place already,
    and without Windows' own. Further out stands the game's main loop, the same in crashes that have nothing in common."""
    steps = [x for x in calls if x[0] and not crashlogs.SYSTEM.match(x[0].partition("+")[0])]
    while steps and steps[0][0].lower() == at.lower():
        steps.pop(0)
    return steps[:NEAR]


def _alike(kept: list, here: list, numbers: bool) -> tuple[int, bool]:
    """How many steps are alike, in their order, and whether the one directly before the fault is. By the function's number
    where both have one (a logger may write none), else by the place."""
    def one(a, b) -> bool:
        return a[1].partition("+")[0] == b[1].partition("+")[0] if numbers and a[1] and b[1] else a[0].lower() == b[0].lower()
    row = [0] * (len(here) + 1)
    for a in kept:
        last = row[:]
        for j, b in enumerate(here):
            row[j + 1] = last[j] + 1 if one(a, b) else max(last[j + 1], row[j])
    return row[-1], bool(kept and here) and one(kept[0], here[0])


def like(sign: dict, p: dict, place: tuple[str, str] | None = None) -> dict | None:
    """How a crash that was read is like an entry's sign: {"level", "alike", "of", "words"}, or None when it is not."""
    if sign["exception"] != p["code"]:
        return None
    at, function = place or crashlogs.anchor(p)
    if not at or not sign["at"]:                       # a log that names no place tells nothing to know it by
        return None
    numbers = bool(_line(sign["game"])) and _line(sign["game"]) == _line(p["game"])     # else a number says nothing
    file, was = at.partition("+")[0], sign["at"].partition("+")[0]
    windows, game = crashlogs.SYSTEM.match(file), crashlogs.GAME.match(file)
    if at.lower() == sign["at"].lower():
        what = "place"
    elif numbers and function and function.partition("+")[0] == sign["function"].partition("+")[0] and game and crashlogs.GAME.match(was):
        what = "function"
    elif not windows and not game and file.lower() == was.lower():
        what = "file"
    else:
        return None
    kept, here = _way(sign["calls"], sign["at"]), _way(list(zip(p["calls"], p["functions"])), at)
    (alike, direct), of = _alike(kept, here, numbers), max(len(kept), len(here))
    weighed = bool(kept and here)
    steps = " (%d of the %d steps before it are alike)" % (alike, of) if weighed else " (no steps before it to compare)"
    if what == "file":
        level, words = MAYBE, "the same file, %s, at another place in it%s: perhaps the same in another version of it" % (file, steps)
    elif windows:
        level, words = MAYBE, "the same place in Windows itself, with nothing of the game or of a mod before it: perhaps another cause"
    elif not game:                                     # inside a mod's own file, which others may call into
        level = SAME if not weighed or direct or alike * 2 >= of else MAYBE
        words = ("the same crash: the same place%s" if level == SAME else "the same place, but reached another way%s: perhaps another cause") % steps
    else:                                              # inside the game, where many different faults end
        sure = weighed and direct and alike * 4 >= of * 3
        level = (SAME if what == "place" else ALIKE) if sure else MAYBE
        words = ("the same crash: the same place" if level == SAME else "the same place" if what == "place" else "the same function of the game, in another build or at another place in it") + (
            steps if sure or not weighed else ", but reached another way%s" % steps) + ("" if sure else ": perhaps another cause")
    return {"level": level, "alike": alike, "of": of, "words": words}


_ORDER = {SAME: 0, ALIKE: 1, MAYBE: 2}


def rank(x: dict) -> tuple:
    return _ORDER[x["level"]], -x["alike"]


def _best(e: dict, p: dict, place: tuple[str, str] | None = None) -> dict | None:
    return min((x for x in (like(s, p, place) for s in e["signs"]) if x is not None), key=rank, default=None)


def matches(p: dict, rows: list[dict]) -> list[tuple[dict, dict]]:
    """The entries a crash is like, the likest first and a confirmed one before another: [(entry, how)]."""
    got = [(e, how) for e in rows if (how := _best(e, p)) is not None]
    return sorted(got, key=lambda x: (rank(x[1])[0], not x[0]["confirmed"], rank(x[1])[1]))


def seen(rows: list[dict], groups: list[dict]) -> dict[str, dict]:
    """Which entries this modlist's crash logs show: {id: {"times", "last", "since", "alike"}}; `since` is how often since
    the entry was confirmed, or else written. Every log is judged by itself, not by the newest of its mark. Only the same
    crash counts, for the count is read as "the fix did not hold"; `alike` is how many more are alike."""
    out: dict[str, dict] = {}
    logs = [(when, p, crashlogs.anchor(p)) for g in groups for when, p in g["each"]]
    for e in rows:
        same, alike = [], 0
        for when, p, place in logs:
            how = _best(e, p, place)
            if how is not None and how["level"] == SAME:
                same.append(when)
            alike += how is not None and how["level"] == ALIKE
        if same or alike:
            out[e["id"]] = {"times": len(same), "last": max(same, default=0.0), "since": sum(w > (e["confirmed"] or e["when"]) for w in same), "alike": alike}
    return out


# --- changes -------------------------------------------------------------------------------------------------------------------

def learn(p: dict | None, title: str = "", cause: str = "", fix: str = "", mods: list[dict] | None = None, ident: str = "") -> tuple[dict, bool]:
    """Puts a crash on the list, or, with an entry's id, changes that entry and adds this crash to its signs. "new" as the
    id: another cause of a crash that is on the list already. (the entry, whether it is a new one)"""
    with _lock:
        rows = [dict(e, signs=list(e["signs"])) for e in entries()]
        words = {k: v.strip() for k, v in (("title", re.sub(r"\s+", " ", title)), ("cause", cause), ("fix", fix)) if v.strip()}
        for k, v in words.items():
            if len(v) > LONG[k]:
                raise Refused("the %s is longer than %d characters: say it shorter" % (k, LONG[k]))
        sign = sign_of(p) if p is not None else None
        if ident and ident != "new":
            e, fresh = _find(rows, ident), False
            if e["confirmed"]:
                raise Refused("the owner confirmed “%s”: it is changed only after they take that back on the Crashes page" % e["title"])
        else:
            if sign is None:
                raise Refused("which crash it is about is needed: its mark, from the list")
            if not sign["at"]:
                raise Refused("the log of this crash names no place where it happened, so it could not be known again: keep it in the notes instead")
            if "title" not in words or "cause" not in words:
                raise Refused("a new entry needs a title and the cause")
            there = [x for x, how in matches(p, rows) if how["level"] == SAME]
            if there and ident != "new":
                raise Refused("this crash is on the list already, as “%s” (%s): give known=%s to change that entry, or known=new if this is another cause" % (there[0]["title"], there[0]["id"], there[0]["id"]))
            if len(rows) >= MOST:
                raise Refused("the list holds %d crashes, which is its most: the owner can forget some on the Crashes page" % MOST)
            e, fresh = {"id": secrets.token_hex(4), "title": "", "cause": "", "fix": "", "mods": [], "signs": [], "when": time.time(), "confirmed": 0.0}, True
            rows.insert(0, e)
        e.update(words)
        if mods is not None:
            e["mods"] = mods
        how = _best(e, p) if p is not None else None
        if sign is not None and sign["at"] and (how is None or how["level"] != SAME):
            if len(e["signs"]) >= SIGNS:
                raise Refused("“%s” has %d signs already, which is its most" % (e["title"], SIGNS))
            e["signs"].append(sign)
        _write(rows)
        return e, fresh


def confirm(ident: object, yes: bool) -> dict:
    """The owner's word that this was the fix, or that word taken back."""
    with _lock:
        rows = [dict(e) for e in entries()]
        e = _find(rows, ident)
        e["confirmed"] = time.time() if yes else 0.0
        _write(rows)
        return e


def reword(ident: object, **words: str) -> dict:
    """Puts other words in place of an entry's, one the owner confirmed too: a sweep took something private out (sweep.py)."""
    with _lock:
        rows = [dict(e) for e in entries()]
        e = _find(rows, ident)
        e.update({k: v[:LONG[k]] for k, v in words.items() if k in LONG})
        _write(rows)
        return e


def forget(ident: object) -> dict:
    with _lock:
        rows = entries()
        e = _find(rows, ident)
        _write([x for x in rows if x is not e])
        return e


__all__ = ["ALIKE", "FILE", "MAYBE", "Refused", "SAME", "brief", "confirm", "entries", "forget", "learn", "like", "matches", "rank", "reword", "seen", "sign_of"]
