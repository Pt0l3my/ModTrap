"""What each tool for Claude Code does (MT111, MT113, DESIGN§63 and DESIGN§64). Each takes the arguments already checked
against its schema and gives back a text or plain data; agent.py cleans and cuts it. They read through the same calls
as the page, and what acts goes through the same endpoints, after the owner's Allow."""

from __future__ import annotations

import difflib
import fnmatch
import functools
import hashlib
import json
import os
import re
import time
from pathlib import Path

from . import adding, agent as agent_mod, crashlogs, dllcheck, dupes, gamelogs, knowncrashes, logbook, modfiles, paths, plugin, saves, shelf, sweep as sweep_mod
from .instance import fold

journal = logbook.get("agent")             # not `log`: that is a tool here
ToolError, seen = agent_mod.ToolError, agent_mod.seen
NOTES_CAP = 60_000
READY_WAIT = 180.0


def _limit(args: dict, default: int, most: int) -> int:
    return max(1, min(int(args.get("limit", default)), most))


def _when(t: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def _finder(args: dict, key: str = "find"):
    """Says whether any of some texts has what is looked for, in them as the agent gets to read them."""
    want = seen(args.get(key) or "").lower()
    return lambda *texts: not want or any(want in seen(t).lower() for t in texts)


def _whole(a, key: object, text) -> str:
    """A long text as the agent gets to read it. It is cleaned whole, before anything is cut from it: a private thing can go over
    several lines. The last ones are kept, since a log is read window by window. `text` gives it, where it is not kept."""
    kept = a.memo.setdefault("clean", {})
    key = (key, id(agent_mod.SEEN.clean))
    if key not in kept:
        while len(kept) >= 3:
            kept.pop(next(iter(kept)), None)
        kept[key] = (agent_mod.SEEN.clean, seen(text()))    # with what cleaned it, so that its number is no other's
    return kept[key][1]


def _stamp(path: Path, *more: object) -> tuple:
    st = path.stat()
    return (str(path), st.st_size, st.st_mtime_ns, *more)


def _near(name: str, names: list[str]) -> str:
    """Names like the one asked for, for a second try."""
    low, names = seen(name).lower(), [seen(n) for n in names]
    hits = [n for n in names if low in n.lower()][:8] or difflib.get_close_matches(name, names, 6, 0.55)
    return "; names like it: " + ", ".join("“%s”" % n for n in hits) if hits else ""


def _mod(m, name: str):
    mod = m.instance.mod(name)
    if mod is None or mod.kind == "separator":
        raise ToolError("there is no mod “%s” in this modlist%s" % (name, _near(name, [x.name for x in m.instance.mods if x.kind == "mod"])))
    return mod


def _finding(f: dict, most: int = 12) -> dict:
    out = {"level": f.get("level"), "title": f.get("title"), "text": f.get("text")}
    if f.get("items"):
        out["items"] = list(f["items"])[:most]
        if len(f["items"]) + int(f.get("more") or 0) > most:
            out["items_in_all"] = len(f["items"]) + int(f.get("more") or 0)
    return out


# --- ModTrap itself ------------------------------------------------------------------------------------------------

def status(a, args: dict) -> dict:
    api = a.api
    st = api.state()
    out: dict = {"modtrap": st["version"], "modlist": st["status"] + (": " + st["message"] if st.get("message") else ""), "may_change_the_modlist": st["changes"], "mo2": (st.get("mo2") or {}).get("state", "unknown")}
    if st.get("version_differs"):
        out["note"] = "ModTrap's files are not exactly those of its version"
    for k in ("game", "profile", "mods", "mods_enabled", "plugins", "plugins_active", "unreadable", "issue_count", "notes", "scan"):
        if k in st:
            out[k] = st[k]
    if st.get("game_version"):
        out["game_version"] = st["game_version"]
    out["doing"] = [w["text"] for w in st.get("working") or []]
    if a.api.in_hand() and a.api.in_hand() not in out["doing"]:
        out["doing"].append(a.api.in_hand())
    job = api.job_state().get("job")
    if job:
        out["last_dry_run"] = {k: job[k] for k in ("state", "message", "mods", "started", "ended", "stale", "past") if k in job}
    if st.get("tool"):
        out["last_tool"] = {k: v for k, v in st["tool"].items() if k in ("title", "state", "message", "code", "notes")}
    dm = st.get("demaster") or {}
    if dm.get("state"):
        out["demaster"] = {"state": dm["state"], "message": dm.get("message", "")}
    placed = [{"mod_of_modtrap": j["mod_name"], "when": j["when"], "taken_out": j["mods"], "demastered_copies": j["plugins"], **({"copies_moved_aside_since": j["retired"]} if j["retired"] else {}),
               **({"changed_under_a_copy_since": ["%s: %s" % (x["plugin"], "a tool made it anew in “%s”, and ModTrap's older copy hides it: the owner can retire the copy on the Library page" % x["original"] if x["ok"] else x["why"])
                                                  for x in j["remade"]]} if j["remade"] else {})} for j in dm.get("jobs") or [] if j["state"] == "installed"][:6]
    if placed:
        out["demasters_in_place"] = placed
        out["about_demasters"] = ("The copies are meant to win over the originals, which stay as they were. " + (
            "A tool started from ModTrap that makes such a plugin anew without the mod: ModTrap moves its copy aside by itself. " if st["settings"].get("retire_copies") is not False else
            "The owner has switched off that ModTrap moves its copy aside after a tool's run. ") + "A tool run from MO2: what it changed under a copy is told here.")
    going = [{"stage": s.get("title"), "tasks": [t.get("title") or t.get("text") for t in s.get("tasks", []) if t.get("state") in ("going", "running", "failed", "waiting")]}
             for s in st.get("process") or [] if s.get("state") in ("going", "running", "failed")]
    if going:
        out["process"] = going
    runs = {k: v.get("state") for k, v in list(api.updater.runs.items()) if v.get("state") == "going"}
    if runs:
        out["updating"] = sorted(runs)
    out["session"] = (st.get("session") or {}).get("name")
    out["waiting_for_the_owner"] = [r["title"] for r in a.asks.public() if r["state"] == "waiting"]
    return out


def log(a, args: dict) -> object:
    show, limit = args.get("show", "log"), _limit(args, 120, 600)
    find = _finder(args)
    if show == "log":
        lines, _newest = logbook.lines_after(0, 100_000)
        want = {"warn": ("warn", "error"), "error": ("error",)}.get(args.get("level", ""))
        rows = [ln for ln in lines if (want is None or ln["level"] in want) and find(ln["source"] + " " + ln["text"])]
        return "\n".join("%s %-5s %-8s %s" % (ln["t"], ln["level"], ln["source"], ln["text"]) for ln in rows[-limit:]) + "\n(%d of %d lines that fit)" % (min(limit, len(rows)), len(rows))
    if show == "history":
        h = a.api.history_events()
        rows = [e for e in h["events"] if find(json.dumps(e, ensure_ascii=False))]
        return {"events": rows[:min(limit, 60)], "in_all": h["total"], "changes_to_the_lists": [{k: v for k, v in j.items() if k != "profile"} for j in (h.get("list_jobs") or [])[:20]]}
    got = a.api.job_state().get("job")
    if not got:
        return "no dry run or demaster was made in this session yet"
    res = a.api.job_result().get("result") or {}
    return {"job": {k: v for k, v in got.items() if k not in ("plan",)}, "files": [{k: v for k, v in f.items() if not isinstance(v, (list, dict)) or len(str(v)) < 600} for f in res.get("files", [])][:80],
            "not_loaded": res.get("not_loaded", [])[:40]}


# --- the modlist ---------------------------------------------------------------------------------------------------

def modlist(a, args: dict) -> object:
    api, show = a.api, args.get("show", "overview")
    m = api._need()
    find, state = _finder(args), args.get("state")
    offset, limit = max(0, args.get("offset", 0)), _limit(args, 150, 600)
    if show == "overview":
        rows = [x for x in api.mods()["mods"]]
        seps, now = [], 0
        for x in rows[::-1]:                                       # lowest priority first; a separator stands above what it heads
            if x["kind"] == "separator":
                seps.append("%s: %d enabled" % (x["name"].replace("_separator", ""), now))
                now = 0
            elif x["kind"] == "mod" and x["enabled"]:
                now += 1
        full = sum(1 for r in m.plugins.values() if r.active and r.source and not adding.is_light(r.kind))
        light = sum(1 for r in m.plugins.values() if r.active and r.source and adding.is_light(r.kind))
        return {"status": status(a, {}), "slots": {"full": "%d of %d" % (full, adding.FULL_SLOTS), "light": "%d of %d" % (light, adding.LIGHT_SLOTS)},
                "separators_from_the_lowest_priority_up": seps[:120], "above_the_last_separator": now}
    if show == "mods":
        rows = [x for x in api.mods()["mods"] if (state is None or x["enabled"] == (state == "enabled")) and find(x["name"], *x["plugins"])]
        lines = ["%5d %s %s%s%s" % (x["priority"], "+" if x["enabled"] else "-", x["name"], " | " + ", ".join(x["plugins"][:6]) + (" and %d more" % (len(x["plugins"]) - 6) if len(x["plugins"]) > 6 else "") if x["plugins"] else "",
                                    " | needed by %d mod(s)" % len(x["needed_by"]) if x["needed_by"] else "") for x in rows[offset:offset + limit]]
        return "priority, + enabled or - disabled, name | plugins it provides | highest priority first\n" + "\n".join(lines) + "\n(%d to %d of %d)" % (min(offset + 1, len(rows)), min(offset + limit, len(rows)), len(rows))
    if show == "mod":
        mod = _mod(m, args.get("name", ""))
        out = api.mod(mod.name)
        out["groups"] = [dict(g, plugins=[p["name"] for p in g["plugins"]][:30]) for g in out["groups"][:60]]
        row = api._source_row(m, mod.name) or {}
        out["source"] = {k: row[k] for k in ("host", "mod_id", "repo", "version", "archive", "notes", "comments") if row.get(k)}
        return out
    if show == "plugins":
        rows = [m.plugins[f] for f in m.order]
        rows = [r for r in rows if (state is None or r.active == (state == "enabled")) and find(r.name, r.source or "")]
        lines = ["%s %s %s [%s] | %s%s%s" % ("%4d" % r.position if r.position is not None else "   -", "*" if r.active else " ", r.name, r.kind or "?", r.source or "no file",
                                          " | missing master: " + ", ".join(r.missing_masters) if r.missing_masters else "", " | inactive master: " + ", ".join(r.inactive_masters) if r.inactive_masters else "") for r in rows[offset:offset + limit]]
        return "place in the load order, * active, plugin [kind] | the mod it comes from\n" + "\n".join(lines) + "\n(%d to %d of %d)" % (min(offset + 1, len(rows)), min(offset + limit, len(rows)), len(rows))
    if show == "plugin":
        name = args.get("name", "")
        r = m.row(name)
        if r is None:
            raise ToolError("there is no plugin “%s” in this profile%s" % (name, _near(name, [x.name for x in m.plugins.values()])))
        out = api.plugin(name)
        out["dependants_in_all"], out["dependants"] = len(out["dependants"]), out["dependants"][:150]
        return out
    if show == "problems":
        sc = api.listscan()
        found = [f for f in (sc["quick"] or []) + (sc["deep"] or []) if f["level"] in ("bad", "warn")]
        return {"masters": ["%s needs %s, which is %s" % (i.plugin, i.master, "not active" if i.what == "inactive" else "missing") for i in m.issues[:120]], "masters_in_all": len(m.issues),
                "unreadable_plugins": ["%s: %s" % (r.name, r.unreadable) for r in m.plugins.values() if r.unreadable and r.source][:40],
                "limits_and_notes": api._over_limit(m) + list(m.instance.notes), "health_scan": "made" if sc["deep"] is not None else "going" if sc["state"] == "going" else "not made yet: ask_to_do scan_files",
                "findings": [_finding(f) for f in found[:40]], "findings_in_all": len(found)}
    made = api.tools_made()
    return {"programs": api._tools(m.instance), "made": [dict(p, kinds=(p.get("kinds") or [])[:12]) for p in made.get("plugins", [])[:120]]}


def mod_check(a, args: dict) -> dict:
    m = a.api._need()
    mod = _mod(m, args["mod"])
    ev = a.api.mod_evaluate({"mod": mod.name})
    out = {k: ev[k] for k in ("mod", "verdict", "summary", "counts", "files", "cut")}
    out["findings"] = [_finding(f) for f in ev["findings"]]
    if mod.kind == "mod":
        web = a.api.mod_web({"mod": mod.name, "deep": bool(args.get("deep"))})
        out["tied_to"] = [{k: (v[:8] if isinstance(v, list) else v) for k, v in x.items() if k not in ("weight",) and v not in ("", None, [])} for x in web["links"][:40]]
        out["tied_to_in_all"] = len(web["links"])
    return out


def files(a, args: dict) -> object:
    m = a.api._need()
    try:
        if args["do"] == "find":
            if not args.get("pattern"):
                raise ToolError("give a pattern, such as SKSE/Plugins/*.ini")
            only = _mod(m, args["mod"]).name if args.get("mod") else ""
            got = modfiles.find(m.instance, args["pattern"], _limit(args, 100, 400), only, seen=seen)
            return {"files": ["%s | %s" % (f["file"], " > ".join(f["mods"][:8]) + (" and %d more" % (len(f["mods"]) - 8) if len(f["mods"]) > 8 else "")) for f in got["files"]], "found": got["found"],
                    "reading": "each file | the mod whose copy is in force > the mods it overwrites", **({"cut_short": True} if got["cut_short"] else {})}
        text, mod = modfiles.read(m.instance, _mod(m, args["mod"]).name if args.get("mod") else "", args.get("file", ""), seen)
    except ValueError as e:
        raise ToolError(str(e)) from None
    return "from “%s”\n%s" % (mod, _window(seen(text), args))


def _window(text: str, args: dict, default: int = 300) -> str:
    """Some lines of a text that is as the agent gets to read it (`_whole`), each with its number."""
    rows = list(enumerate(text.splitlines(), 1))
    total, want = len(rows), seen(args.get("find", "")).lower()
    if want:
        rows = [r for r in rows if want in r[1].lower()]
    rows = [r for r in rows if r[0] >= max(1, args.get("start", 1))][:_limit(args, default, 1500)]
    return "\n".join("%d: %s" % (n, t[:1200]) for n, t in rows) + "\n(%d lines shown of %d)" % (len(rows), total)


# --- records -------------------------------------------------------------------------------------------------------

def _slots(m) -> tuple[list, list]:
    """The active plugins as the game numbers them: the full ones in order, and the light ones."""
    full, light = [], []
    for f in m.order:
        r = m.plugins[f]
        if r.active and r.source is not None and r.position is not None:
            (light if adding.is_light(r.kind) else full).append(r)
    return full, light


def _form(m, text: str) -> tuple[object, int]:
    """A record named as a crash log or a person names it -> (its plugin's row, its id in that plugin)."""
    text = text.strip()
    if ":" in text or "|" in text:
        name, _, rest = re.split(r"([:|])", text, maxsplit=1)
        if not name.lower().endswith((".esp", ".esm", ".esl")):
            name, rest = rest, name
        r = m.row(name.strip())
        ident = re.sub(r"^0x", "", rest.strip(), flags=re.IGNORECASE)
        if r is None or r.path is None:
            raise ToolError("there is no plugin “%s” with a file in this profile%s" % (name.strip(), _near(name.strip(), [x.name for x in m.plugins.values()])))
        if not re.fullmatch(r"[0-9A-Fa-f]{1,8}", ident):
            raise ToolError("the id is to be up to eight hexadecimal digits")
        return r, int(ident, 16) & (0xFFF if adding.is_light(r.kind) else 0xFFFFFF)
    ident = re.sub(r"^0x", "", text, flags=re.IGNORECASE)
    if not re.fullmatch(r"[0-9A-Fa-f]{8}", ident):
        raise ToolError("give a FormID of eight hexadecimal digits, or a plugin and its own id as Name.esp:00A123")
    n = int(ident, 16)
    full, light = _slots(m)
    if n >> 24 == 0xFF:
        raise ToolError("FF%06X was made during play: it is in no plugin, only in the save" % (n & 0xFFFFFF))
    rows, at, own = (light, n >> 12 & 0xFFF, n & 0xFFF) if n >> 24 == 0xFE else (full, n >> 24, n & 0xFFFFFF)
    if at >= len(rows):
        raise ToolError("no active plugin has that place in the load order as it is now (the load order may have changed since)")
    return rows[at], own


def _edid(fields: list | None) -> str:
    for kind, data in fields or []:
        if kind == "EDID":
            return data.split(b"\0", 1)[0].decode("utf-8", "replace")
    return ""


def _differs(a: list, ra, b: list, rb) -> list[str]:
    """The kinds of field in which two versions of a record differ."""
    def by(fields: list) -> dict[str, list[bytes]]:
        out: dict[str, list[bytes]] = {}
        for k, d in fields:
            out.setdefault(k, []).append(d)
        return out
    x, y = by(a), by(b)
    return [k for k in dict.fromkeys([*x, *y]) if len(x.get(k, [])) != len(y.get(k, []))
            or any(not plugin.same_field(plugin.canonical(k, p), ra, plugin.canonical(k, q), rb) for p, q in zip(x.get(k, []), y.get(k, [])))]


def records(a, args: dict) -> dict:
    m = a.api._need()
    if args.get("form"):
        owner, own = _form(m, args["form"])
        key = (fold(owner.name), own)
        until = time.monotonic() + 40
        out: dict = {"record": "%s:%06X" % (owner.name, own), "holders": []}
        try:
            with plugin.Records(owner.path, 15.0) as first:
                kind = first.kind_of(key)
                if not kind:
                    return dict(out, note="%s holds no such record%s" % (owner.name, " (the reading was cut short)" if first.cut else ""), plugin=owner.name, mod=owner.source)
                out.update(kind=kind, editor_id=_edid(first.fields(key)), plugin=owner.name, mod=owner.source)
                base = first.fields(key) or []
                skipped = 0
                holders = [owner] + [r for r in (m.row(d) for d in owner.dependants) if r is not None and r.active and r.path is not None and r.position is not None]
                holders[1:] = sorted(holders[1:], key=lambda r: r.position)
                for r in holders[1:]:
                    if time.monotonic() > until:
                        skipped += 1
                        continue
                    try:
                        with plugin.Records(r.path, 6.0, frozenset({kind})) as rec:
                            got = rec.fields(key)
                            if got is not None:
                                deleted = bool(rec.index[key][2] & 0x20)
                                out["holders"].append({"plugin": r.name, "mod": r.source, "position": r.position, "differs_from_the_original_in": _differs(base, first, got, rec)[:40], **({"deleted": True} if deleted else {})})
                    except plugin.Unreadable:
                        continue
                out["wins"] = out["holders"][-1]["plugin"] if out["holders"] else owner.name
                if skipped:
                    out["note"] = "%d of the plugins that depend on it were not looked into, for time" % skipped
        except plugin.Unreadable as e:
            raise ToolError("%s could not be read: %s" % (owner.name, e)) from None
        return out
    name = args.get("plugin", "")
    r = m.row(name)
    if r is None or r.path is None:
        raise ToolError("there is no plugin “%s” with a file in this profile%s" % (name, _near(name, [x.name for x in m.plugins.values()])))
    kinds: dict[str, int] = {}
    over: dict[str, dict[str, int]] = {}
    some: list[str] = []
    try:
        with plugin.Records(r.path, 20.0) as rec:
            for (whose, ident), (_p, _l, _f, kind) in rec.index.items():
                kinds[kind] = kinds.get(kind, 0) + 1
                if whose != rec.own:
                    o = over.setdefault(whose, {})
                    o[kind] = o.get(kind, 0) + 1
                if len(some) < _limit(args, 40, 400):
                    some.append("%s %s:%06X" % (kind, whose if whose != rec.own else r.name, ident))
            cut = rec.cut
    except plugin.Unreadable as e:
        raise ToolError("%s could not be read: %s" % (r.name, e)) from None
    return {"plugin": r.name, "mod": r.source, "active": r.active, "records": sum(kinds.values()), "kinds": dict(sorted(kinds.items(), key=lambda x: -x[1])), "overrides_of": over, "first_ones": some, **({"cut_short": True} if cut else {})}


# --- Skyrim's logs ---------------------------------------------------------------------------------------------------

def dll_mods(a, m) -> dict[str, str]:
    """script extender plugin, lower case -> the mod whose copy is in force; made once for each reading of the modlist."""
    hit = a.memo.get("dlls")
    if hit is not None and hit[0] is m:
        return hit[1]
    out: dict[str, str] = {}
    for mod in modfiles.order(m.instance):
        at = dupes._find(mod.folder, "skse", "plugins")
        if at is None:
            continue
        try:
            for e in os.scandir(at):
                if e.name.lower().endswith(".dll"):
                    out.setdefault(e.name.lower(), mod.name)
        except OSError:
            continue
    a.memo["dlls"] = (m, out)
    return out


def crash_keep(api) -> Path | None:
    """The folder with the marks of the modlist's crashes that are called fixed. They are the modlist's, not the session's, so
    a new session has them too (MT122); what 0.3.104 and before kept with the session is taken along once."""
    s = api.session
    if s is None:
        return None
    folder = paths.home() / "notes" / hashlib.sha256(s.key.encode("utf-8")).hexdigest()[:16]
    before = api.store.dir(s.id) / crashlogs.MARKS
    try:
        if not (folder / crashlogs.MARKS).exists() and before.exists():
            paths.write_atomic(folder / crashlogs.MARKS, before.read_bytes())
    except OSError as e:
        journal.warn("the crashes marked as fixed in this session could not be taken along: %s", logbook.why(e))
    return folder


def _known_mods(a, m, mods: list[dict]) -> list[dict]:
    """The mods an entry of the known crashes is about, as they stand in this modlist: found by name, else by their number
    at Nexus, since another modlist may call them otherwise."""
    out, rows = [], None
    for x in mods:
        mod = m.instance.mod(x["name"])
        if mod is None and x["nexus"]:
            if rows is None:
                rows = a.api.updating.rows(m, *a.api._updates_for())[0]
            hit = next((r for r in rows if r["host"] == "nexus" and r["mod_id"] == x["nexus"] and r.get("game") == x["game"]), None)
            mod = m.instance.mod(hit["mod"]) if hit else None
        here = "not in this modlist"
        if mod is not None:
            version = (a.api._source_row(m, mod.name) or {}).get("version", "")
            here = "%s%s%s" % ("enabled" if mod.enabled else "disabled", ", version " + version if version else "", ", here named “%s”" % mod.name if fold(mod.name) != fold(x["name"]) else "")
        out.append({"mod": x["name"], **({"version_then": x["version"]} if x["version"] else {}), "in_this_modlist": here})
    return out


def _known(a, m, e: dict, seen: dict | None, how: dict | None = None) -> dict:
    """An entry of the known crashes, whole."""
    after = "since the owner confirmed it" if e["confirmed"] else "since it was written"
    more = "; %d more only alike" % seen["alike"] if seen and seen["alike"] else ""
    return {"known": e["id"], "title": e["title"], **({"likeness": how["words"]} if how else {}), "cause": e["cause"], "fix": e["fix"] or "none known yet", "mods": _known_mods(a, m, e["mods"]),
            "standing": "the owner confirmed on %s that this was the fix" % _when(e["confirmed"]) if e["confirmed"] else "an agent's finding of %s; the owner has not confirmed it" % _when(e["when"]),
            "in_this_modlist": "%d time(s), the last on %s; %d %s" % (seen["times"], _when(seen["last"]), seen["since"], after) + more if seen and seen["times"] else "not in its crash logs" + more}


def _learn(a, m, args: dict, g: dict | None) -> str:
    mods = None
    if "mods" in args:
        if len(args["mods"]) > 12:
            raise ToolError("name at most 12 mods: the ones it is about, not all that were named")
        mods = []
        for name in args["mods"]:
            mod = _mod(m, name)
            row = a.api._source_row(m, mod.name) or {}
            nexus = row.get("host") == "nexus"
            mods.append({"name": mod.name, "nexus": row["mod_id"] if nexus else 0, "game": row.get("game", "") if nexus else "", "version": row.get("version", "")})
    clean = a.clean()
    words = [clean.text(args.get(k, "")) for k in ("title", "cause", "fix")]
    e, fresh = knowncrashes.learn(g["parsed"] if g else None, *words, mods, args.get("known", ""))
    journal.info("%s %s: “%s”", a.who(), "put a crash on the list of known crashes" if fresh else "changed an entry of the known crashes", e["title"])
    return ("on the list as %s, for every modlist on this PC" % e["id"] if fresh else "%s is changed" % e["id"]) + ". It stands there as your finding until the owner confirms on the Crashes or the Chat page that it was the fix." + _doubt("\n".join(words))


def _crash_mods(a, m, g: dict) -> dict:
    """The files a crash names, each with the mod of this modlist it belongs to."""
    mods, named = dll_mods(a, m), []
    for p in g["plugins_named"]:
        r = m.row(p)
        named.append({"plugin": p, "mod": r.source if r is not None and r.source else None, "active": bool(r is not None and r.active)})
    return {"extender_plugins": [{"file": d, "mod": mods.get(d.lower())} for d in g["extender_plugins"]], "plugins_named_most_often_first": named}


def crashes(a, args: dict) -> object:
    try:
        return _crashes(a, args)
    except knowncrashes.Refused as e:
        raise ToolError(str(e)) from None


def _crashes(a, args: dict) -> object:
    m = a.api._need()
    do = args["do"]
    if do == "read":
        row = gamelogs.find(m.instance, args.get("log", ""))
        if row is None or row["kind"] != "crash":
            raise ToolError("there is no crash log of that name: list them first")
        return "%s, written %s\n%s" % (row["name"], _when(row["when"]), _window(_whole(a, _stamp(row["path"]), lambda: crashlogs.without_machine(gamelogs.text(row["path"])[0])), args))
    got = crashlogs.groups(m.instance, crash_keep(a.api), memo=a.memo)
    by = {g["crash"]: g for g in got["crashes"]}
    if do == "known":
        known = knowncrashes.entries()
        seen = knowncrashes.seen(known, got["crashes"])
        if args.get("known"):
            e = next((x for x in known if x["id"] == args["known"]), None)
            if e is None:
                raise ToolError("there is no known crash of that id: list them first")
            return _known(a, m, e, seen.get(e["id"]))
        find = _finder(args)
        rows = [e for e in known if find(e["title"], e["cause"], e["fix"], *(y["name"] for y in e["mods"]))]
        return {"known_crashes": len(known), "found": len(rows), "rows": [{"known": e["id"], "title": e["title"], "confirmed": bool(e["confirmed"]), "mods": [x["name"] for x in e["mods"]],
                                                                            "times_in_this_modlist": seen.get(e["id"], {}).get("times", 0)} for e in rows[:_limit(args, 40, 300)]]}
    try:
        known, trouble = knowncrashes.entries(), ""
    except knowncrashes.Refused as e:                       # the logs are read all the same
        known, trouble = [], str(e)
    if do == "list":
        rows = got["crashes"][:_limit(args, 40, 200)]
        mods = dll_mods(a, m)
        like = {g["crash"]: knowncrashes.matches(g["parsed"], known)[:1] for g in rows}
        return {**({"trouble": trouble} if trouble else {}), "crash_logs": got["logs"], "read": got["read"], "different_crashes": len(by), "not_understood": got["not_understood"][:20],
                "crashes": [{"crash": g["crash"], **({"state": g["state"]} if g["state"] else {}), "times": g["times"], "last": _when(g["last"]), "first": _when(g["first"]), "exception": g["exception"], "at": g["at"],
                             **{"known": "%s “%s” (%s%s)" % (e["id"], e["title"], how["level"], ", confirmed" if e["confirmed"] else "") for e, how in like[g["crash"]]},
                             "extender_plugins_in_the_call_stack": ["%s (%s)" % (d, mods.get(d.lower(), "in no enabled mod")) for d in g["extender_plugins"][:4]], "plugins_named": g["plugins_named"][:5]} for g in rows],
                **({} if got["logs"] else {"note": "no crash log was found: Skyrim writes none by itself, a crash logger (an SKSE plugin) does"})}
    g = by.get(args.get("crash", ""))
    if do == "learn" and (g is not None or "crash" not in args):
        return _learn(a, m, args, g)
    if g is None:
        raise ToolError("there is no crash of that mark: list them first")
    if do == "show":
        like = knowncrashes.matches(g["parsed"], known)[:3]
        seen = knowncrashes.seen([e for e, _how in like], got["crashes"])
        return {**{k: g[k] for k in ("crash", "state", "exception", "at", "times", "game", "logger", "calls", "forms") if g.get(k)}, **({"trouble": trouble} if trouble else {}),
                **({"known": [_known(a, m, e, seen.get(e["id"]), how) for e, how in like]} if like else {}), "note": g.get("note", ""), "last": _when(g["last"]), "first": _when(g["first"]),
                **_crash_mods(a, m, g), "logs": g["logs"][:12],
                "reading": "The mark holds for this build of the game and of the plugins. What stands on the stack was in use; it is not thereby the cause."
                + (" What is known is an earlier finding: see that it fits here before you lean on it." if like else "")}
    keep = crash_keep(a.api)
    if keep is None:
        raise ToolError("there is no session to keep that in")
    note = a.clean().text(args.get("note", ""))
    crashlogs.set_mark(keep, g["crash"], do == "mark_fixed", note)
    return "crash %s is %s" % (g["crash"], "marked fixed; one that comes later is told as come back" if do == "mark_fixed" else "open again") + _doubt(note)


def _script_mods(a, m) -> dict[str, str]:
    """script name, lower case -> the mod whose loose copy is in force; made once for each reading of the modlist."""
    hit = a.memo.get("scripts")
    if hit is not None and hit[0] is m:
        return hit[1]
    out: dict[str, str] = {}
    for mod in modfiles.order(m.instance):
        at = dupes._find(mod.folder, "scripts")
        if at is None:
            continue
        try:
            for e in os.scandir(at):
                if e.name.lower().endswith(".pex"):
                    out.setdefault(e.name.lower()[:-4], mod.name)
        except OSError:
            continue
    a.memo["scripts"] = (m, out)
    return out


def _script_owners(a, m, got: dict) -> dict:
    mods = _script_mods(a, m)
    for g in got["groups"]:
        g["mod"] = mods.get(g["script"].lower().rpartition(":")[2], "") or "no loose script of that name in an enabled mod" if g["script"] else ""
    return got


def _log(a, path: Path) -> tuple[str, bool]:
    """A log as the agent gets to read it, and whether its beginning was left out."""
    return _whole(a, _stamp(path), lambda: gamelogs.text(path)[0]), path.stat().st_size > gamelogs.READ_CAP


def game_logs(a, args: dict) -> object:
    m = a.api._need()
    inst, do = m.instance, args["do"]
    if do == "list":
        rows = [r for r in gamelogs.listing(inst, args.get("kind", "")) if r["kind"] != "crash"]
        return {"logs": ["%s | %s | %d KB" % (r["id"], _when(r["when"]), (r["size"] + 1023) // 1024) for r in rows[:_limit(args, 120, 400)]], "found": len(rows),
                **({} if rows else {"note": "none found: the game's folder under Documents\\My Games was not there, or the game was not started through SKSE yet"})}
    if do == "papyrus":
        rows = gamelogs.listing(inst, "papyrus")
        row = next((r for r in rows if r["id"].lower() == args["log"].lower()), None) if args.get("log") else (rows[0] if rows else None)
        if row is None:
            raise ToolError("there is no Papyrus log. The game writes one only with bEnableLogging=1 under [Papyrus] in Skyrim.ini")
        return {"log": row["id"], "when": _when(row["when"]), **_script_owners(a, m, gamelogs.papyrus_of(*_log(a, row["path"]), _limit(args, 40, 150)))}
    row = gamelogs.find(inst, args.get("log", ""))
    if row is None or row["kind"] == "crash":
        raise ToolError("there is no such log: list them first" + ("; a crash log is read with the tool crashes" if row else ""))
    got = gamelogs.lines_of(*_log(a, row["path"]), seen(args.get("find", "")), args.get("start"), _limit(args, 200, 1500))
    return "%s, written %s, %d lines%s\n%s" % (row["id"], _when(row["when"]), got["total"], ", %d that fit" % got["matching"] if got["matching"] is not None else "", "\n".join(got["lines"]))


def skse_plugins(a, args: dict) -> dict:
    m = a.api._need()
    got = dllcheck.check(m.instance, memo=a.memo)
    trouble = [r for r in got["plugins"] if r["log"] == "failed" or r["expected"] != "loads"]
    rows = got["plugins"] if args.get("all") else trouble
    lib = got["address_library"]
    return {"game": got["game"], "script_extender": got["script_extender"], "last_start_logged": _when(got["log_when"]) if got["log_when"] else "no script extender log was found",
            "address_library": "" if lib is None else "%s is %s" % (lib["wanted"], "there" if lib["there"] else "missing: plugins that need it for this game version will not load"),
            "plugins": len(got["plugins"]), "with_trouble_or_doubt": len(trouble),
            "rows": [{k: v for k, v in r.items() if v not in ("", [])} for r in rows[:200]], "reading": "expected: by the file's own record; log: what the script extender said at the last start, which is the proof"}


def saves_tool(a, args: dict) -> dict:
    return saves.check(a.api._need(), _limit(args, 8, 30))


def updates(a, args: dict) -> dict:
    api = a.api
    m = api._need()
    acc = api.updating.account(m, *api._updates_for())
    find = _finder(args)
    rows = [r for r in acc["rows"] if (args.get("show") == "all" or r["state"] in ("update", "maybe")) and find(r["mod"])]
    return {"last_check": acc["last"], "checking_now": acc["scan"].get("state") == "going", "counts": acc["counts"],
            "rows": [{k: r[k] for k in ("mod", "state", "version", "newest", "when", "page", "text") if r.get(k)} for r in rows[:_limit(args, 80, 300)]], "found": len(rows)}


# --- Claude's memory of the modlist ------------------------------------------------------------------------------------

def notes_file(api) -> Path:
    s = api.session
    if s is None:
        raise ToolError("no modlist is open")
    return paths.home() / "notes" / (hashlib.sha256(s.key.encode("utf-8")).hexdigest()[:16] + ".md")


def notes_text(api) -> str:
    try:
        return notes_file(api).read_text(encoding="utf-8")
    except (OSError, ToolError):
        return ""


def notes(a, args: dict) -> str:
    path, now = notes_file(a.api), notes_text(a.api)
    if args["do"] == "read":
        return now or "(no notes on this modlist yet)"
    text = args.get("text", "").strip()
    if not text and args["do"] == "add":
        raise ToolError("there is nothing to add")
    text = a.clean().text(text)
    new = (now.rstrip() + "\n\n" if now.strip() else "") + "## %s\n%s\n" % (time.strftime("%Y-%m-%d"), text) if args["do"] == "add" else (text + "\n" if text else "")
    if len(new.encode("utf-8")) > NOTES_CAP:
        raise ToolError("the notes would be longer than %d KB: shorten them with replace first" % (NOTES_CAP // 1000))
    paths.write_atomic(path, new.encode("utf-8"))
    return "kept" + (", with private parts of it taken out" if text != args.get("text", "").strip() else "") + _doubt(text)


# --- the sweep (MT136) --------------------------------------------------------------------------------------------------------

def _doubt(text: str) -> str:
    """What to look at again in something just kept: nothing certain was found in it, but this may be private."""
    rows = sweep_mod.maybe(text)[:6]
    return "" if not rows else ". Look at it again and take out what is private about the owner: " + "; ".join("line %d, %s (%s)" % (r["line"], r["kind"], r["shown"][:120]) for r in rows)


def sweep(a, args: dict) -> object:
    what, names = args.get("what", "all"), args.get("files") or None
    if what == "text" and not args.get("text", "").strip():
        raise ToolError("give the text to be swept")
    if names:
        there = {r["name"].casefold() for r in a.shelf.rows()}
        lost = [n for n in names if n.casefold() not in there]
        if lost:
            raise ToolError("there is no file “%s” among those you made" % lost[0][:80])
        what = "files"
    got = sweep_mod.look(a, what, names, args.get("text", ""), args.get("fix") is True)
    clear = not got["still_there"] and not got["maybe"]
    return {"result": "nothing private was found" if clear and not got["taken_out"] else "what was private is taken out" if clear else "look at what follows", **{k: v for k, v in got.items() if v or k == "looked_at"},
            "then": ("Take it out: fix=true does so, where it can be done from here. " if got["still_there"] else "") + ("Judge each “maybe” yourself: take it out if it is the owner's, leave it if it is a mod's. " if got["maybe"] else "") +
            "No sweep knows a person's name in a sentence, or a habit that a log gives away: read for that yourself."}


# --- files for the owner -----------------------------------------------------------------------------------------------

LISTS = ("modlist.txt", "plugins.txt", "loadorder.txt")
PICKED = 400                                # logs one call takes


# --- the files the owner gives (MT127) ------------------------------------------------------------------------------

def given_text(a, name: object, inside: str = "") -> tuple[str, bool, dict | None]:
    """A given file's text, whether its beginning was left out for its size, and, where it is a crash log, what is read in
    it. Of a crash log the part that describes the PC is left out. The last one is kept: it is read window by window."""
    path = a.given.path(name)
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns, inside)
    hit = a.memo.get("given")
    if hit is None or hit[0] != key:
        text, cut = a.given.body(path.name, inside)
        crash = crashlogs.parse(text)
        if crash is not None or gamelogs.CRASH_NAME.match((inside or path.name).replace("\\", "/").rpartition("/")[2]):
            text = crashlogs.without_machine(text)
        hit = a.memo["given"] = (key, (text, cut, crash))
    return hit[1]


def given_files(a, args: dict) -> object:
    do, name, inside = args["do"], args.get("file", ""), args.get("inside", "")
    if do == "list" and not name:
        rows = a.given.rows()
        return {"files": ["%s | %s | %s" % (r["name"], _when(r["when"]), _size(r["size"])) for r in rows], "reading": "name | when it was given | size; newest first",
                **({} if rows else {"note": "the owner has given no file here"})}
    if not name:
        raise ToolError("“file” is needed: which one")
    if name.casefold().startswith("given/"):                # as make_files calls it
        name = name[6:]
    if do == "list":
        find = _finder(args)
        held = a.given.look(name).get("holds")
        if held is None:
            raise ToolError("“%s” is no archive: read it" % name[:80])
        held = [x for x in a.given.holds(name) if find(x["name"])]
        most = _limit(args, 200, 1000)
        return {"archive": name, "holds": ["%s | %s" % (x["name"], _size(x["size"])) for x in held[:most]], "found": len(held)}
    if do == "see":
        who = a.agent_here()
        if who.id not in a.given.shown_for(a.given.path(name).name):
            raise ToolError("the owner gave this picture to another agent, and was not told that it goes to %s. If you need it, ask them to give it again" % who.maker)
        data, kind, wide, high = a.given.picture(name)
        return agent_mod.Picture("“%s”, a picture the owner gave you, %d × %d" % (name, wide, high), data, kind)
    raw, cut, crash = given_text(a, name, inside)
    text = _whole(a, _stamp(a.given.path(name), inside), lambda: raw)
    what = "“%s” in “%s”" % (inside, name) if inside else "“%s”" % name
    left = " (its beginning was left out for its size)" if cut else ""
    if do == "read":
        more = "\nThis is a crash log: do=crash takes it apart." if crash is not None and not args.get("find") and args.get("start", 1) <= 1 else ""
        return "%s, given by the owner%s\n%s%s" % (what, left, _window(text, args), more)
    m = a.api._need()
    if do == "papyrus":
        got = gamelogs.papyrus_of(text, cut, _limit(args, 40, 150))
        if not got["groups"]:
            raise ToolError("no error or warning of Papyrus was found in %s: read it" % what)
        return {"log": what, **_script_owners(a, m, got)}
    if crash is None:
        raise ToolError("no crash was found in %s: read it" % what)
    g = {"crash": crashlogs.mark(crash), "exception": crash["code"], "at": crash["at"], "game": crash["game"], "logger": crash["logger"], "calls": crash["calls"][:12], "forms": crash["forms"],
         "extender_plugins": crashlogs.suspects(crash), "plugins_named": crash["plugins"]}
    own = crashlogs.groups(m.instance, crash_keep(a.api), memo=a.memo)["crashes"]
    try:
        like, trouble = knowncrashes.matches(crash, knowncrashes.entries())[:3], ""
        seen = knowncrashes.seen([e for e, _how in like], own)
    except knowncrashes.Refused as e:
        like, trouble, seen = [], str(e), {}
    same = next((x for x in own if x["crash"] == g["crash"]), None)
    return {"log": what, **{k: v for k, v in g.items() if v and k not in ("extender_plugins", "plugins_named")}, **({"trouble": trouble} if trouble else {}),
            **({"known": [_known(a, m, e, seen.get(e["id"]), how) for e, how in like]} if like else {}), **_crash_mods(a, m, g),
            "in_this_modlists_own_crash_logs": {"times": same["times"], "last": _when(same["last"]), **({"state": same["state"]} if same["state"] else {})} if same else "not among them",
            "reading": "The mods are those of this modlist as it is now: a log from another PC or an earlier time can mean others, and a file with no mod here says that it may. "
                       "What stands on the stack was in use; it is not thereby the cause."}


def _file_name(a, name: object) -> str:
    """A name for a file or for a place in an archive, without the owner's name in it."""
    return re.sub(r"<([\w ]+)>", r"\1", a.clean().text(name)) if isinstance(name, str) else ""


def _sources(a) -> list[dict]:
    """The logs and lists a file can be made of, newest first within a kind: {"id", "when", "read"}. `read` gives the text
    as it stands on the PC: it is cleaned by who asks for it."""
    inst = a.api._need().instance

    def text(path: Path, crash: bool = False) -> str:
        got, cut = gamelogs.text(path)
        return ("(The beginning of this log was left out for its size.)\n" if cut else "") + (crashlogs.without_machine(got) if crash else got)

    out = [{"id": r["id"], "when": r["when"], "read": functools.partial(text, r["path"], r["kind"] == "crash")} for r in gamelogs.listing(inst)]
    out.append({"id": "modtrap/log.txt", "when": time.time(),
                "read": lambda: "\n".join("%s %-5s %-8s %s" % (ln.get("t", ""), ln.get("level", ""), ln.get("source", ""), ln.get("text", "")) for ln in logbook.dump()) + "\n"})
    for name in LISTS:
        path = inst.profiles_dir / inst.profile / name
        if path.is_file():
            out.append({"id": "modlist/" + name, "when": path.stat().st_mtime, "read": functools.partial(text, path)})
    out += [{"id": "given/" + r["name"], "when": r["when"], "read": lambda n=r["name"]: given_text(a, n)[0]} for r in a.given.rows() if not a.given.packed(r["name"]) and not a.given.pictured(r["name"])]
    return out


def _picked(a, wanted: list[str], among: list[dict]) -> list[dict]:
    """Those of these ids, * standing for anything; one that is no log's is told."""
    out: list[dict] = []
    for w in a.clean().back(wanted, lambda: [r["id"] for r in among]):
        low = w.replace("\\", "/").lower()
        got = [r for r in among if r["id"].lower() == low] or [r for r in among if "*" in low and fnmatch.fnmatchcase(r["id"].lower(), low.replace("[", "[[]"))]
        if not got:
            raise ToolError("there is no file or log “%s” here. Logs go by their ids from crashes and game_logs, such as crash/*%s" % (w[:80], _near(w, [r["id"] for r in among])))
        out += [r for r in got if r not in out]
    if len(out) > PICKED:
        raise ToolError("that is %d logs, and one call takes %d" % (len(out), PICKED))
    return out


def _stopped(a) -> None:
    gone = getattr(a.here, "gone", None)
    if gone is not None and gone():
        raise ToolError("It was given up before it was done. Nothing was kept of it.")


def _pack(a, name: str, wanted: list[str]) -> str:
    made = {r["name"].casefold(): r for r in a.shelf.rows()}
    if name.casefold() in [w.casefold() for w in wanted]:
        raise ToolError("an archive cannot be packed into itself")
    logs = [w for w in wanted if w.casefold() not in made]
    rows, clean, left = _picked(a, logs, _sources(a)) if logs else [], a.clean(), []

    def items():
        for r in [made[w.casefold()] for w in dict.fromkeys(wanted) if w.casefold() in made]:
            yield r["name"], r["when"], functools.partial(shelf.blocks_of, a.shelf.path(r["name"]))
        for r in rows:
            _stopped(a)
            try:
                data = clean.text(r["read"]()).encode("utf-8", "replace")
            except OSError as e:
                left.append("%s (%s)" % (r["id"], logbook.why(e)))
                continue
            yield _file_name(a, r["id"]), r["when"], lambda data=data: [data]
    got = a.shelf.pack(name, items())
    journal.info("%s packed %d file(s) into “%s” (%s)", a.who(), got["files"], got["name"], _size(got["size"]))
    return "“%s” holds %d file(s), %s packed to %s.%s It is not in the chat until you share it." % (
        got["name"], got["files"], _size(got["unpacked"]), _size(got["size"]), " Could not be read, and left out: %s." % "; ".join(left[:8]) if left else "")


def _size(n: int) -> str:
    return "%.1f MB" % (n / 1048576) if n >= 1048576 else "%d KB" % ((n + 1023) // 1024)


def make_files(a, args: dict) -> object:
    do, name, wanted = args["do"], _file_name(a, args.get("name", "")), args.get("files", [])
    if do == "list":
        return {"files": ["%s | %s | %s" % (r["name"], _when(r["when"]), _size(r["size"])) for r in a.shelf.rows()], "reading": "name | when | size. The owner sees them beside the chat, and deletes them there."}
    if do == "read":
        got = a.shelf.look(name)
        return {"holds": ["%s | %s" % (x["name"], _size(x["size"])) for x in got["holds"]], "in_all": got["in_all"]} if "holds" in got else "%s\n%s" % (got["name"], _window(seen(a.shelf.text(name)), args))
    if do in ("write", "append", "edit"):
        given = args.get("new" if do == "edit" else "text", "")
        if do != "edit" and not given.strip():
            raise ToolError("there is no text to put into it")
        text = a.clean().text(given)
        got = a.shelf.edit(name, args.get("old", ""), text) if do == "edit" else a.shelf.append(name, text) if do == "append" else a.shelf.write(name, text)
        journal.info("%s wrote the file “%s” (%s)", a.who(), got["name"], _size(got["size"]))
        return "“%s” is kept, %s.%s It is not in the chat until you share it." % (got["name"], _size(got["size"]), " Private parts of what you wrote were taken out." if text != given else "")
    if not wanted:
        raise ToolError("“files” is needed: which ones")
    if do == "pack":
        return _pack(a, name, wanted)
    if do == "copy":
        clean, out = a.clean(), []
        for r in _picked(a, wanted, _sources(a)):
            _stopped(a)
            try:
                text = clean.text(r["read"]())
            except OSError as e:
                raise ToolError("%s could not be read: %s" % (r["id"], logbook.why(e))) from None
            name = _file_name(a, r["id"].rpartition("/")[2])
            got = a.shelf.put(name, text)
            out.append("%s%s (%s)" % (r["id"] + " as " if got["name"].casefold() != name.casefold() else "", got["name"], _size(got["size"])))
        journal.info("%s copied %d log(s) beside the files it made", a.who(), len(out))
        return "Kept: %s.%s Not in the chat until you share them." % (", ".join(out), " Where another file had the name already, a number was put to it." if any(" as " in x for x in out) else "")
    made = {r["name"].casefold(): r for r in a.shelf.rows()}
    rows = [made.get(w.casefold()) for w in dict.fromkeys(wanted)]
    if None in rows:
        raise ToolError("there is no file “%s” here yet: write, copy or pack it first" % wanted[rows.index(None)][:80])
    note = a.clean().text(args.get("note", "").strip())[:400]
    # Whatever is handed to the owner may be sent on by them: it is swept first, whether the agent did so or not (MT136).
    got = sweep_mod.look(a, "files", [r["name"] for r in rows], fix=True)
    if got["still_there"]:
        raise ToolError("not shared: something private is still in it. %s" % "; ".join("%s: line %d, %s (%s)" % (h["where"], h["line"], h["kind"], h["shown"][:120]) for h in got["private"] if not h.get("taken_out"))[:1500])
    made = {r["name"]: r for r in a.shelf.rows()}
    rows = [made.get(r["name"], r) for r in rows]
    doubt = ["%s%s: %s" % (h["where"], ", line %d" % h["line"] if h["line"] else "", h["kind"]) for h in got["maybe"]]
    journal.info("%s shared %s", a.who(), ", ".join("“%s”" % r["name"] for r in rows))
    talk = a.api.missions.talk if getattr(a.here, "talk", "") == "mission" else a.api.chat
    said = "Swept: %s." % ("what was private is taken out now" if got["taken_out"] else "nothing private was found") + (
        " It may hold something private all the same, and the owner is told so: %s. If it is the owner's, take it out and share it again." % "; ".join(doubt[:8]) if doubt else "")
    if talk.share(rows, note, {"taken": got["taken_out"], "maybe": doubt[:12]}):
        return "Shown in the chat, with a button to save each. " + said
    return "Listed for the owner in ModTrap, on the Chat tab, with a button to save each. " + said


# --- what acts ----------------------------------------------------------------------------------------------------------

def _ready(api) -> str:
    """Waits for the modlist to be read again after a change; what to say of it."""
    end = time.monotonic() + READY_WAIT
    while api.status == "reading" and time.monotonic() < end:
        time.sleep(0.2)
    m = api.model
    if api.status != "ready" or m is None:
        return "The modlist is still being read again."
    return "The modlist was read again: %d problem(s) with masters%s." % (len(m.issues), " (%s)" % "; ".join("%s needs %s" % (i.plugin, i.master) for i in m.issues[:5]) if m.issues else "")


def _asked(a, title: str, lines: list[str], warnings: list[dict], args: dict, button: str, do, lists: bool = True, covered: bool = False) -> str:
    """Shows the ask, waits, and does it when allowed. Exactly what was shown is done, or nothing. `covered`: the owner approved
    it with the plan of a job (MT129), so it is not asked again; what would break something is not done on that word."""
    from . import agentwork
    if covered:
        bad = [w["text"] for w in warnings if w["level"] == "bad"]
        if bad:
            raise ToolError("not done: %s. What others depend on is taken out with the demaster tool first" % " ".join(bad)[:1500])
        if lists:
            agentwork._closed(a, args, "Changing the lists")
        with a.acting:
            agentwork.still(a)
            return "Done, as the owner approved it. " + do()
    row = agentwork._may(a, False, title, lines, args, button, warnings, lists)
    with a.acting:
        try:
            agentwork.still(a)
            said = do()
        except Exception as e:
            a.asks.done(row, "failed", str(e) if isinstance(e, (ToolError, agent_mod.Bad)) else logbook.why(e))
            raise
        a.asks.done(row, "done", said)
        return "Allowed and done. " + said


def _covered(a, do: str, names: list[str]) -> bool:
    return getattr(a.here, "talk", "") == "mission" and a.api.missions.covers(do, names, "mission")


def _list_change(a, path: str, body: dict, args: dict, button: str, show, covered: bool = False) -> str:
    """A change of MO2's lists through the page's own endpoint. It is looked at first, so what cannot be done is refused
    before the owner is asked; `show(plan)` gives the ask's title and lines, or None where there is nothing to do;
    and what is done at the Allow is that very plan, or nothing (changes.Changes._as_shown)."""
    api = a.api
    plan = api.post(path, dict(body, look=True))[1]["plan"]
    shown = show(plan)
    if shown is None:
        return "Nothing to do: it is so already."

    def go() -> str:
        got = api.post(path, dict(body, expect=plan, sure=True))[1]
        if not got.get("done"):
            raise ToolError("nothing was changed")
        said = ["Only this change's own lines were turned back: the lists were changed since."] if got.get("how") == "by line" else []
        if path == "/api/list/undo" and got.get("notes"):
            said.append("Not turned back: %s." % "; ".join(got["notes"]))
        return " ".join(said + [_ready(api)])
    return _asked(a, shown[0], shown[1], plan.get("warnings", []), args, button, go, True, covered)


def _some(names: list[str], n: int = 4) -> str:
    return ", ".join("“%s”" % x for x in names[:n]) + (" and %d more" % (len(names) - n) if len(names) > n else "")


def ask_to_do(a, args: dict) -> str:
    api, do = a.api, args["do"]
    if do == "rescan":
        api.post("/api/rescan", {})
        return _ready(api)
    if do == "scan_files":
        api.post("/api/listscan/start", {})
        return "The health scan of every mod's files is going; modlist show=problems has its findings when it is done."
    m = api._need()
    if do == "check_updates":
        if api.updating.work.get("state") == "going":
            return "An update check is going already: updates shows what it finds."
        def go() -> str:
            api.post("/api/updates/scan", {})
            return "The update check is going: updates shows what it finds."
        return _asked(a, "Ask Nexus and GitHub for newer versions of the mods", ["ModTrap's own update check: it sends the mods' numbers at those sites, nothing else."], [], args, "Allow", go, False)
    if do == "dry_run":
        names = [_mod(m, n).name for n in args.get("mods", [])]
        if not names:
            raise ToolError("name the mods to demaster")
        def can() -> None:
            """What would refuse the dry run, said before the owner is asked."""
            why = "something else is going; wait for it to end" if api._busy() else api.unsettled()
            if why:
                raise ToolError(why)
            api.dry_plan({"mods": names})
        can()
        def dry() -> str:
            api.post("/api/dryrun/start", {"mods": names})
            return "The dry run is going, through MO2 and xEdit; it changes no plugin. log show=job tells how it goes."
        return _asked(a, "Start a dry run for %s" % _some(names), ["“%s”" % n for n in names] + ["It opens MO2 and xEdit for a while and changes nothing in the modlist."], [], args, "Allow", dry, False)
    if api.changes is None:
        raise ToolError("this ModTrap was started without the leave to change a modlist (--allow-changes), so it cannot do that")
    if do == "undo":
        return _list_change(a, "/api/list/undo", {}, args, "Allow: undo it", lambda p: (
            "Undo the last change to the lists", ["%s (%s)" % (p["text"], p["when"].replace("T", " "))]
            + (["The lists were changed since by something else, so only this change's own lines are turned back."] if p["by_line"] else [])))
    if do in ("enable_mods", "disable_mods"):
        names, on = [_mod(m, n).name for n in args.get("mods", [])], do == "enable_mods"
        if not names:
            raise ToolError("name the mods")
        word = "Enable" if on else "Disable"
        return _list_change(a, "/api/list/set", {"mods": names, "on": on}, args, "Allow: %s" % word.lower(), lambda p: (
            "%s %s" % (word, _some([x["name"] for x in p["mods"]])),
            ["%s “%s” (priority %d)" % (word, x["name"], x["priority"]) for x in p["mods"]] + ["%s: %s, %s" % (x["name"], x["how"], x["why"]) for x in p["plugins"]] + p["notes"]) if p["mods"] else None, _covered(a, "add" if on else "remove", names))
    if do == "move_mods":
        inst, before = m.instance, args.get("before")
        if before is None:
            raise ToolError("say where to: before = the entry it is to stand directly before, or \"\" for the highest priority")
        names = args.get("mods", [])
        wrong = next((n for n in names + ([before] if before else []) if inst.mod(n) is None), None)
        if not names or wrong is not None:
            raise ToolError("name mods of the list" + ("; there is no “%s”%s" % (wrong, _near(wrong, [x.name for x in inst.mods])) if wrong is not None else ""))
        to = inst.mod(before) if before else None

        def bare(n: str) -> str:
            return n.replace("_separator", "")
        place = "directly before “%s” (priority %d now)" % (bare(to.name), to.priority) if to else "to the end, the highest priority"
        return _list_change(a, "/api/list/move", {"mods": names, "before": to.name if to else ""}, args, "Allow: move", lambda p: (
            "Move %s %s" % (_some([bare(x["name"]) for x in p["mods"]]), place),
            ["“%s”: from priority %d to %d" % (bare(x["name"]), x["priority"], x["to"]) for x in p["mods"]]
            + (["Among themselves they keep the order they have now."] if len(p["mods"]) > 1 else []) + ["Which mod's files win can change with this."]), _covered(a, "add", names))
    names, on = args.get("plugins", []), do == "activate_plugins"
    wrong = next((n for n in names if m.row(n) is None), None)
    if not names or wrong is not None:
        raise ToolError("name plugins of this profile" + ("; there is no “%s”%s" % (wrong, _near(wrong, [x.name for x in m.plugins.values()])) if wrong is not None else ""))
    word = "Activate" if on else "Deactivate"
    return _list_change(a, "/api/list/plugins/set", {"plugins": names, "on": on}, args, "Allow: %s" % word.lower(), lambda p: (
        "%s %s" % (word, _some([x["name"] for x in p["plugins"]])), ["%s %s, of “%s”" % (word, x["name"], x["mod"] or "no mod") for x in p["plugins"]]) if p["plugins"] else None, _covered(a, "add" if on else "remove", [m.row(n).source or "" for n in names]))


# --- ModTrap's own code ------------------------------------------------------------------------------------------------

def modtrap_code(a, args: dict) -> object:
    w, do, file = a.workshop, args["do"], args.get("file", "")
    if do == "list":
        return "\n".join(w.files(args.get("text", "") or file)) or "no file of that name"
    if do == "find":
        return "\n".join(w.search(args.get("text", ""), _limit(args, 80, 300))) or "nowhere"
    if do == "read":
        name, text = w.text(file)
        return "%s\n%s" % (name, _window(text, args, 250))
    if do == "edit":
        return "%s is changed in the workshop. Run check when you are done." % w.edit(file, args.get("old", ""), args.get("new", ""))
    if do == "new":
        return "%s is written in the workshop" % w.new(file, args.get("text", "") or args.get("new", ""))
    if do == "discard":
        return "%s: discarded" % w.discard(file)
    if do == "check":
        got = w.check()
        return dict(got, reading="Python and JSON are read for their form only; nothing is run. The owner sees the change on the Chat page and decides.")
    return w.diff() or "there is no change in the workshop"


HANDLERS = {"status": status, "log": log, "modlist": modlist, "mod_check": mod_check, "files": files, "records": records, "crashes": crashes, "game_logs": game_logs, "skse_plugins": skse_plugins,
            "saves": saves_tool, "updates": updates, "notes": notes, "given_files": given_files, "make_files": make_files, "ask_to_do": ask_to_do, "modtrap_code": modtrap_code, "sweep": sweep}

__all__ = ["HANDLERS", "given_text", "notes_file", "notes_text"]
