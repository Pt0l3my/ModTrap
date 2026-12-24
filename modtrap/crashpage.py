"""The Crashes page (MT122, DESIGN§70): this modlist's crash logs told apart, how often each crash came, whether it came
again after it was called fixed, and what is known of it. Only read, but for the owner's own word that a crash is fixed.

Everything it tells stands elsewhere already: the logs (gamelogs, crashlogs), the list of known crashes (knowncrashes).
Here it is put together for the page, on this PC only, so names and paths are the real ones. What is copied to be shown
to others is cleaned as what Claude reads is.
"""

from __future__ import annotations

import hashlib
import json
import re
import time

from . import agenttools, crashlogs, gamelogs, knowncrashes, logbook
from .server import Bad

log = logbook.get("app")
DAY = 86400
LATELY = 30 * DAY                       # what came more than once, but not in this time, is not told as coming still
SHOWN = 1_500_000                       # characters of a crash log that are shown
LOGGER = re.compile(r"crash.?logger|trainwreck", re.IGNORECASE)


def known_rows(rows: list[dict]) -> list[dict]:
    """The entries of the known crashes as the page shows them, here and beside the chat."""
    return [{**{k: e[k] for k in ("id", "title", "cause", "fix")}, "mods": [x["name"] + (" " + x["version"] if x["version"] else "") for x in e["mods"]],
             "places": [s["at"] for s in e["signs"]], "when": e["when"], "confirmed": e["confirmed"]} for e in rows]


def mark(api) -> dict:
    """A mark that changes when the page would be told something else: which logs there are, the owner's marks, the known
    crashes, the reading of the modlist, and the day, by which "lately" is reckoned. No log is opened for it, so the page's
    waiting question can look at it."""
    m = api._need()
    keep = agenttools.crash_keep(api)
    logs = gamelogs.listing(m.instance, "crash")
    try:
        st = (keep / crashlogs.MARKS).stat() if keep is not None else None
        marks = [st.st_mtime_ns, st.st_size] if st is not None else []
    except OSError:
        marks = []
    parts = [str(m.instance.root), api.session.id if api.session is not None else "", api._read_at, [(r["id"], r["size"], r["when"]) for r in logs], marks, knowncrashes.brief(), time.strftime("%Y-%m-%d")]
    return {"mark": hashlib.blake2b(json.dumps(parts).encode("utf-8", "surrogatepass"), digest_size=10).hexdigest()}


def _state(g: dict, like: list) -> tuple[str, float, str]:
    """How a crash stands: (the state, since when it is called fixed, by which word). The later of the owner's two words
    counts: this crash marked fixed, or the fix of a known crash that it is confirmed."""
    confirmed = max((e["confirmed"] for e, how in like if how["level"] == knowncrashes.SAME), default=0.0)
    fixed, by = max((g["fixed"], "mark"), (confirmed, "known"))
    if fixed:
        return ("back" if any(when > fixed for when, _p in g["each"]) else "fixed"), fixed, by
    if any(how["level"] != knowncrashes.MAYBE and e["fix"] for e, how in like):
        return "found", 0.0, ""
    return ("once" if g["times"] < 2 else "again" if time.time() - g["last"] < LATELY else "quiet"), 0.0, ""


def _where(at: str) -> str:
    file = at.partition("+")[0]
    return "" if not file else "windows" if crashlogs.SYSTEM.match(file) else "game" if crashlogs.GAME.match(file) else "file"


def look(api, have: str = "") -> dict:
    """What the page shows. With the mark the page has already and nothing new since, only that."""
    now = mark(api)["mark"]
    if have == now:
        return {"mark": now, "same": True}
    held = api._crash_page
    if held is not None and held[0] == now:
        return held[1]
    m, agent = api._need(), api.agent
    inst = m.instance
    got = crashlogs.groups(inst, agenttools.crash_keep(api), memo=agent.memo)
    try:
        known, trouble = knowncrashes.entries(), ""
    except knowncrashes.Refused as e:                       # the logs are told all the same
        known, trouble = [], str(e)
    mods = agenttools.dll_mods(agent, m)
    week = time.time() - 7 * DAY
    rows = []
    for g in got["crashes"]:
        p, like = g["parsed"], knowncrashes.matches(g["parsed"], known)[:3]
        state, fixed, by = _state(g, like)
        at, function = crashlogs.anchor(p)
        named = []
        for name in g["plugins_named"]:
            r = m.row(name)
            named.append({"plugin": name, "mod": r.source if r is not None and r.source else "", "active": bool(r is not None and r.active)})
        file = at.partition("+")[0]
        rows.append({
            "crash": g["crash"], "state": state, "fixed": fixed, "by": by, "marked": bool(g["fixed"]), "note": g.get("note", ""), "since": sum(when > fixed for when, _p in g["each"]) if fixed else 0,
            "times": g["times"], "week": sum(when > week for when, _p in g["each"]), "first": g["first"], "last": g["last"], "exception": g["exception"],
            "at": at, "fault": p["at"] if p["at"].lower() != at.lower() else "", "function": function, "where": _where(at), "file": file, "mod": mods.get(file.lower(), ""),
            "way": [{"file": f, "mod": mods.get(f.lower(), "")} for f in g["extender_plugins"][:12]], "plugins": named, "calls": [list(x) for x in zip(p["calls"], p["functions"])][:24],
            "game": g["game"], "logger": g["logger"], "logs": [{"id": i, "when": when} for i, (when, _p) in zip(g["logs"], g["each"])],
            "known": [{"id": e["id"], "level": how["level"], "words": how["words"]} for e, how in like]})
    out = {"mark": now, "crashes": rows, "logs": got["logs"], "read": got["read"], "unread": got["not_understood"], "known": known_rows(known), "seen": knowncrashes.seen(known, got["crashes"]), "trouble": trouble,
           "logger": next((mod for f, mod in sorted(mods.items()) if LOGGER.search(f)), ""), "looked": sorted({str(f) for f in gamelogs.places(inst)["crash"] if f.is_dir()}) if not got["logs"] else []}
    api._crash_page = (now, out)
    return out


def text(api, ident: str, clean: bool) -> dict:
    """A crash log to be read on the page as it stands, or cleaned to be shown to others."""
    row = gamelogs.find(api._need().instance, ident)
    if row is None or row["kind"] != "crash":
        raise Bad("that crash log is no longer there")
    try:
        body = gamelogs.text(row["path"])[0]
    except OSError as e:
        raise Bad("the crash log could not be read: %s" % logbook.why(e)) from None
    if clean:
        body = api.agent.clean().text(crashlogs.without_machine(body))
    return {"name": row["name"], "when": row["when"], "text": body[:SHOWN], "cut": len(body) > SHOWN}


def set_fixed(api, body: dict) -> dict:
    """The owner's word that a crash is fixed, or that word taken back."""
    crash, fixed, note = body.get("crash"), body.get("fixed"), body.get("note", "")
    if not isinstance(fixed, bool) or not isinstance(note, str):
        raise Bad("fixed or not was not said")
    g = next((r for r in look(api)["crashes"] if r["crash"] == crash), None)
    keep = agenttools.crash_keep(api)
    if g is None or keep is None:
        raise Bad("that crash is not in this modlist's crash logs")
    crashlogs.set_mark(keep, g["crash"], fixed, note.strip())
    log.info("a crash was %s: %s", "marked as fixed" if fixed else "opened again", g["at"] or "its log names no place")
    return look(api)


__all__ = ["known_rows", "look", "mark", "set_fixed", "text"]
