"""The tools Claude carries out a longer piece of work with (MT129 to MT135, DESIGN§77 to DESIGN§82): the job's plan and progress,
questions to the owner, the census of what mods script, looking things up, getting and installing mods, the demaster, and the
modlist's tools. Like those of agenttools.py they go through the same endpoints as the page's own buttons.

Who decides stays as it was (MT114): what changes the modlist, starts a program or fetches a file is shown to the owner first. The
one thing beside that: a row of a job's plan that the owner ticked and approved needs no second Allow, for that job's own
conversation and for what the row names (`mission.Missions.covers`). Setting up a new program always asks.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from . import adding, agent as agent_mod, agenttools, aifit, history, logbook, lookup, program, sources, tools, works
from .instance import fold
from .works import KEPT_WAIT

log = logbook.get("agent")
ToolError = agent_mod.ToolError
Bad = agent_mod.Bad
DATA = Path(__file__).resolve().parent / "data" / "aiplay.json"
ROWS = 60
SETTLE = 300.0                          # seconds ModTrap's own reading and scanning is waited for
LOOK = 0.5
MISSION_WAIT = 25 * 60.0                # an Allow in a job waits this long; Claude Code gives a silent tool half an hour


# --- what the handlers share ---------------------------------------------------------------------------------------------------

def _mission(a) -> bool:
    return getattr(a.here, "talk", "") == "mission"


def _jobs(a):
    return a.api.missions


def still(a) -> None:
    """May this go on now? An ask can wait half an hour, and a dry run take one: meanwhile the owner can have opened another
    modlist or profile, and can have paused or stopped the job. Looked at after every wait, and right before every change: what was
    asked for one profile is never done to another (WHY§203)."""
    was, now = getattr(a.here, "place", None), a.place()
    if was is not None and (was[0] != now[0] or now[1] and was[1] != now[1]):
        if _mission(a) and _jobs(a).astray():
            _jobs(a).pause(_jobs(a).astray())
        raise ToolError("another modlist or profile was opened meanwhile, so nothing was done")
    if _mission(a) and not _jobs(a).at_work():
        raise ToolError("the owner has paused or stopped the job meanwhile, so nothing more was done")


def _settled(a, seconds: float = SETTLE, poll: float = 0.2) -> None:
    """Waits until ModTrap has done its own reading; what still stands in the way is the error."""
    api = a.api
    end = time.monotonic() + seconds
    while (api.status == "reading" or api.working()) and time.monotonic() < end:
        time.sleep(poll)
    if api.status != "ready" or api.working():
        raise ToolError("ModTrap is still at work (%s): try again in a while" % (api.unsettled() or api.status))
    still(a)


def _may(a, covered: bool, title: str, lines: list[str], args: dict, button: str = "Allow", warnings: list[dict] | None = None, lists: bool = False) -> dict | None:
    """The owner's leave: theirs already where the job's plan covers it, else asked for. The ask's row, for `_ended`."""
    if covered:
        return None
    why = a.clean().text(str(args.get("why") or "").strip())[:400]
    row = a.asks.ask(title, lines, warnings or [], why, button, lists, getattr(a.here, "gone", None), talk=getattr(a.here, "talk", ""), wait=MISSION_WAIT if _mission(a) else None)
    if row["state"] == "late" and _mission(a):
        _jobs(a).pause("%s asked for your Allow (%s), and nobody was there. Press “Go on” when you are back: it then asks again." % (a.who(), title))
    if row["state"] != "allowed":
        raise ToolError({"refused": "The owner refused. Nothing was done; do not ask for the same again.", "late": "Nobody answered, so nothing was done.",
                         "stopped": "It was stopped before an answer. Nothing was done.", "left": "The call was given up before an answer. Nothing was done."}[row["state"]])
    try:
        still(a)
    except ToolError as e:
        a.asks.done(row, "failed", str(e))
        raise
    return row


def _ended(a, row: dict | None, state: str, said: str) -> None:
    if row is not None:
        a.asks.done(row, state, said)


def _closed(a, args: dict, for_what: str) -> None:
    """MO2 closed, for what writes its lists or settings: one ModTrap started is seen out, one the owner opened is closed at
    their word (or at their setting)."""
    api = a.api
    api.wait_mo2_gone()
    st = api.mo2()
    if st["state"] == "closed":
        return
    if st["state"] == "unknown":
        raise ToolError("ModTrap cannot tell on this PC whether MO2 is closed, so it changes nothing")
    row = _may(a, bool(api.settings().get("close_mo2")), "Close MO2", ["MO2 is open. %s needs it closed, because MO2 writes its own lists while it runs." % for_what, "It is asked to close as a click on its X does. It is never ended by force."], args, "Close MO2")
    try:
        api.post("/api/mo2/close", {})
        end = time.monotonic() + 60
        while api.mo2()["state"] == "open" and time.monotonic() < end:
            time.sleep(LOOK)
    except Bad as e:
        _ended(a, row, "failed", str(e))
        raise
    if api.mo2()["state"] != "closed":
        _ended(a, row, "failed", "it stayed open")
        raise ToolError("MO2 did not close: perhaps it shows a message. Ask the owner to close it")
    _ended(a, row, "done", "MO2 is closed")
    still(a)


def _begin(a, name: str, do, stop=None, row: dict | None = None) -> str:
    """Starts a long work and waits for its end, or for as long as one call may take."""
    talk, place = getattr(a.here, "talk", ""), getattr(a.here, "place", None)

    def run(say):
        a.here.talk, a.here.gone, a.here.place = talk, None, place           # this thread works for the one who asked
        try:
            got = do(say)
        except Exception as e:
            _ended(a, row, "failed", str(e) if isinstance(e, (ToolError, Bad)) else logbook.why(e))
            raise
        _ended(a, row, "done", "done")
        return got
    try:
        a.works.begin(name, run, stop, talk)
    except works.Busy as e:
        _ended(a, row, "failed", str(e))
        raise ToolError(str(e)) from None
    return _wait(a)


def _wait(a) -> str:
    try:
        w = a.works.wait(getattr(a.here, "gone", None))
    except works.Busy as e:
        raise ToolError(str(e)) from None
    if w["state"] in ("going", "stopping"):
        return "“%s” is still going (%d minutes; %s). Call this tool again with do=wait." % (w["name"], (time.time() - w["since"]) // 60, w["text"] or "at work")
    if w["state"] == "done":
        return w["result"] if isinstance(w["result"], str) else json.dumps(w["result"], ensure_ascii=False, separators=(",", ":"), default=str)
    raise ToolError("“%s” %s: %s" % (w["name"], "was stopped" if w["state"] == "stopped" else "failed", w["result"] or "no reason was given"))


def _stage(a, convert: str, demaster_: str = "") -> None:
    if _mission(a):
        _jobs(a).reached(demaster_ if _jobs(a).now["kind"] == "demaster" and demaster_ else convert)


def _changes(api):
    if api.changes is None:
        raise ToolError("this ModTrap was started without the leave to change a modlist (--allow-changes), so it cannot do that")
    return api.changes


# --- asking the owner ------------------------------------------------------------------------------------------------------------

def ask_owner(a, args: dict) -> str:
    clean = a.clean()
    question = clean.text(args["question"].strip())
    opts = [{"label": clean.text(str(o.get("label") or "").strip())[:120], "note": clean.text(str(o.get("note") or "").strip())[:300]} for o in args.get("options", [])[:8]]
    labels = [o["label"] for o in opts]
    if not question or any(not x for x in labels) or len(set(labels)) != len(labels):
        raise ToolError("a question needs its text, and each option a label of its own")
    row = a.asks.ask(question[:1200], [], [], clean.text(str(args.get("why") or "").strip())[:800], "Answer", False, getattr(a.here, "gone", None), "question", getattr(a.here, "talk", ""), _mission(a),
                     wait=KEPT_WAIT if _mission(a) else None, options=opts, many=args.get("many") is True, words=True)
    if row["state"] == "answered":
        said = row["answer"]
        return "They answered: %s" % "; ".join([*("“%s”" % x for x in said["picked"]), *(["in their own words: " + said["words"]] if said["words"] else [])])
    if row["state"] == "later":
        return "They have not answered yet. The question stays on the page. Do something else that does not depend on it, or end your answer: you are told as soon as they answer."
    return {"late": "Nobody answered.", "stopped": "It was stopped before an answer.", "left": "The call was given up."}.get(row["state"], "No answer came.")


# --- the job -----------------------------------------------------------------------------------------------------------------------

def knowledge() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def _facts(a, m, do: str, name: str, source: str) -> tuple[str, str, bool, list[str]]:
    """ModTrap's own name for a row of the plan, and what it knows of it: (name, facts, is it an adult page, the mods here that
    it stands for)."""
    if do == "remove":
        mod = agenttools._mod(m, name)
        row = next((r for r in _census(a, m, 0)["mods"] if r["mod"] == mod.name), None)
        need = [r for r in m.dependants_of_mod(mod) if r.active]
        said = aifit.line(row).split(" | ", 1)[-1] if row is not None else "needed by %d plugins" % len(need) if need else "nothing needs it"
        return mod.name, said + ("; already disabled" if not mod.enabled else ""), False, [mod.name]
    if do == "add" and not source:
        mod = agenttools._mod(m, name)
        return mod.name, "it is here already, %s" % ("enabled" if mod.enabled else "disabled: it is put on"), False, [mod.name]
    if do in ("add", "todo") and source:
        kind, _, what = source.partition(":")
        if kind.lower() == "hub":
            p = a.look.plugin(what)
            return name, "%s, by %s, version %s%s" % ("a mod" if p["mod"] else "installed in the game, from SkyrimNet's own page (Content Library)", p["by"], p["version"] or "?", ", needs SkyrimNet %s" % p["needs_skyrimnet"] if p["needs_skyrimnet"] else ""), p["adult"], []
        if kind.lower() == "nexus":
            got = a.look.mod(int(what))
            have = [x.name for x in m.instance.mods if x.kind == "mod" and x.folder is not None and sources.mod_meta(x.folder).get("mod_id") == int(what)]
            return name, "Nexus %s: “%s” version %s, updated %s, %d endorsements%s" % (what, got["name"], got["version"], got["updated"], got["endorsements"], "; the modlist has it already as %s" % ", ".join("“%s”" % x for x in have) if have else ""), got["adult"], have
        got = a.look.repo(what)
        new = got["releases"][0] if got["releases"] else None
        return name, "GitHub: %s%s" % (got["repository"], ", newest release %s of %s" % (new["tag"], new["date"]) if new else ", no release"), False, []
    if do == "tool":
        exe = next((e for e in m.instance.executables if fold(e.title) == fold(name)), None)
        if exe is not None:
            if source:
                raise ToolError("MO2 has “%s” already: to run it, leave the source out. Another version of it is a new program, with a name of its own" % exe.title)
            return exe.title, "set up in MO2: it is started", False, []
        if not source:
            raise ToolError("MO2 has no tool “%s”; its tools: %s. A new one needs its source" % (name, ", ".join("“%s”" % e.title for e in m.instance.executables)))
        return name, _facts(a, m, "add", name, source)[1] + "; it is downloaded, and you are asked again before it is set up in MO2", False, []
    return name, "", False, []


def mission(a, args: dict) -> object:
    if not _mission(a):
        raise ToolError("there is no job here: that is for the work begun on ModTrap's AI conversion page or with “Demaster Selected” given to an agent")
    j, do, clean = _jobs(a), args["do"], a.clean()
    if do == "state":
        return j.told(max(0, int(args.get("offset", 0))))
    if do == "guide":
        return knowledge()
    if do == "stage":
        j.stage(args.get("stage", ""), args.get("state", "going"), clean.text(args.get("text", "")))
        return "Noted. " + "; ".join(j.told()["stages"])
    if do == "plan_add":
        m = a.api._need()
        rows, known = args.get("rows") or [], {}
        if not rows:
            raise ToolError("give rows")
        wrong, good = [], []
        for r in rows:
            try:
                r = dict(r, why=clean.text(str(r.get("why") or "")))
                name, said, adult, had = _facts(a, m, r.get("do"), str(r.get("name") or "").strip(), str(r.get("source") or "").strip())
                if r.get("replaces"):
                    r["replaces"] = agenttools._mod(m, r["replaces"]).name
                    said = "takes the place of “%s”, which is then disabled; %s" % (r["replaces"], said)
                if adult and j.need()["kind"] == "convert" and not j.need()["options"].get("adult"):
                    raise ToolError("it is an adult page, and the owner asked for none")
                known[(r.get("do"), str(r.get("name") or "").strip()[:200], str(r.get("source") or "").strip())] = (name, said, had)
                good.append(dict(r, adult=adult or r.get("adult") is True))
            except (ToolError, Bad, lookup.Refused, ValueError) as e:
                wrong.append("%s: %s" % (str(r.get("name"))[:80], e))
        out = j.add_rows(good, lambda d, n, s: known[(d, n, s)]) if good else []
        return {"on_the_plan": ["%s %s %s (%s)" % (r["id"], r["do"], r["name"], r["facts"]) for r in out], **({"not_taken": wrong} if wrong else {}), "next": "mission do=propose shows the owner the plan, once it is whole"}
    if do == "plan_drop":
        return "%d row(s) taken off the plan" % j.drop_rows(args.get("ids") or [])
    if do == "propose":
        text = clean.text(args.get("text", ""))
        if not text.strip():
            raise ToolError("give text: a short summary for the owner of what the plan does, and what they should look at")
        row = j.propose(text)
        if row["state"] == "answered":
            return "The owner has looked through the plan. " + j.verdict(row["answer"]["words"])
        if row["state"] == "later":
            return "The owner has not answered yet. End your answer now: you are told as soon as they have."
        raise ToolError("no answer came to the plan (%s)" % row["state"])
    if do == "row":
        j.mark((args.get("ids") or [""])[0], args.get("state", ""), clean.text(args.get("text", "")))
        return "Noted."
    if do == "say":
        if not args.get("text", "").strip():
            raise ToolError("give text")
        j.say(clean.text(args["text"]), args.get("state", "say"))
        return "Shown to the owner."
    text = clean.text(args.get("text", ""))
    if not text.strip():
        raise ToolError("give text: the summary for the owner")
    if a.works.going():
        raise ToolError("something is still going: wait for it first")
    return j.finish(text)


# --- what scripts what -----------------------------------------------------------------------------------------------------------------

def _census(a, m, seconds: float) -> dict:
    """The census of the modlist as it is now: kept while the modlist is the same and everything was looked at."""
    had = a.memo.get("census")
    if had is not None and had[0] is m and (not had[1]["left"] or not seconds):
        return had[1]
    if a.memo.get("census_kept") is None:
        from . import paths
        a.memo["census_kept"] = aifit.Census(paths.home() / "cache" / "census.json")
    got = aifit.look(m, a.memo["census_kept"], seconds or 0.0)
    a.memo["census"] = (m, got)
    return got


def ai_census(a, args: dict) -> object:
    m = a.api._need()
    show = args.get("show", "list")
    if show == "mod":
        mod = agenttools._mod(m, args.get("mod", ""))
        row = next((r for r in _census(a, m, 0)["mods"] if r["mod"] == mod.name), None)
        need = [r for r in m.dependants_of_mod(mod) if r.active]
        return {"mod": mod.name, "enabled": mod.enabled, "counts": aifit.line(row) if row is not None else "nothing that talks, acts or quests", **aifit.detail(m, mod),
                "needed_by": ["%s of “%s”" % (r.name, r.source) for r in need[:40]], "needed_by_in_all": len(need)}
    got = _census(a, m, aifit.SECONDS)
    left = "%d of %d mods are read; call again for the rest" % (got["looked"], got["of"]) if got["left"] else ""
    if show == "sections":
        by: dict[str, list[int]] = {}
        for r in got["mods"]:
            w = by.setdefault(r["section"] or "(none)", [0, 0])
            w[0] += 1
            w[1] += aifit.weight(r)
        return {"separators": ["%s: %d mods, weight %d" % (k, v[0], v[1]) for k, v in sorted(by.items(), key=lambda x: -x[1][1])], **({"left": left} if left else {})}
    if show == "bios":
        _web(a)
        made = a.look.made_for({fold(r.name) for r in m.plugins.values() if r.active})
        adult = args.get("adult") is True
        return {"for_this_modlist": ["%s: %s" % (m.plugins[f].name if f in m.plugins else f, "; ".join("%s (hub:%s%s)" % (p["title"], p["id"], ", adult" if p["adult"] else "") for p in ps if adult or not p["adult"])) for f, ps in sorted(made.items())
                                     if any(adult or not p["adult"] for p in ps)]}
    find = agenttools._finder(args)
    rows = [r for r in got["mods"] if find(" ".join((r["mod"], r["section"], r["category"], *r["plugins"])))]
    rows.sort(key=lambda r: (-aifit.weight(r), fold(r["mod"])))
    at, n = max(0, int(args.get("offset", 0))), agenttools._limit(args, ROWS, 250)
    return "\n".join(["%d mod(s) with talk, quests, scenes, packages or characters; %d to %d, the heaviest first" % (len(rows), at + 1 if rows else 0, min(len(rows), at + n))] + ([left] if left else []) + [aifit.line(r) for r in rows[at:at + n]])


# --- looking up -----------------------------------------------------------------------------------------------------------------------------

def _web(a) -> None:
    """A site is asked only at the owner's word (MT114). They gave it with a job, which says so where it is begun; elsewhere it is
    asked for once, and holds until ModTrap closes."""
    if _mission(a) or a.memo.get("web_allowed"):
        return
    row = _may(a, False, "Let %s look mods up on the web" % a.who(), ["ModTrap asks Nexus, GitHub and SkyrimNet's plugin hub for it: pages, files and searches. What goes there is the number of a mod or the words searched for, and nothing of your modlist.", "This holds until you close ModTrap."],
               {"why": "to answer from what the pages say today"}, "Allow: look things up")
    a.memo["web_allowed"] = True
    _ended(a, row, "done", "until ModTrap closes")


def look_up(a, args: dict) -> object:
    _web(a)
    look, what = a.look, args["what"]
    words, n, at = args.get("words", ""), agenttools._limit(args, 15, 40), max(0, int(args.get("offset", 0)))
    source = args.get("source", "")
    number = int(source.split(":")[-1]) if source.split(":")[-1].isdigit() else 0
    site = args.get("site") is True
    try:
        if what == "search":
            return look.search(words, text=args.get("text", ""), category=args.get("category", ""), since_days=max(0, int(args.get("days", 0))), sort=args.get("sort", "endorsements"), limit=n, offset=at, adult=args.get("adult") is True, tools=site)
        if what in ("mod", "files", "asked_for_by"):
            if not number:
                raise ToolError("give source=nexus:<the mod's number>")
            if what == "mod":
                return look.mod(number, site)
            if what == "files":
                return {"files": [{k: v for k, v in f.items() if not k.startswith("_") and v != ""} for f in look.files(number, site, args.get("old") is True)[:60]]}
            return look.asked_for_by(number, n)
        if what == "repo":
            got = look.repo(source.split(":", 1)[-1] or words)
            return dict(got, releases=[dict(r, files=[{k: v for k, v in f.items() if not k.startswith("_")} for f in r["files"]]) for r in got["releases"]])
        if what == "hub":
            got = look.plugins(words, mods=None if "mods" not in args else args["mods"], adult=args.get("adult") is True, limit=agenttools._limit(args, 30, 100), offset=at, sort=args.get("sort", "downloads"))
            return {"found": got["found"], "as_of": got["read"], "plugins": ["%s (hub:%s) | %s | %s, by %s, v%s of %s, %d downloads%s%s%s" % (
                p["title"], p["id"], p["about"], "mod, " + (p["source"] or p["link"]) if p["mod"] else "in-game plugin", p["by"], p["version"] or "?", p["updated"], p["downloads"], ", curated" if p["curated"] else "", ", adult" if p["adult"] else "",
                ", tags: " + ", ".join(p["tags"]) if p["tags"] else "") for p in got["plugins"]]}
        return look.plugin(source.split(":", 1)[-1] or words)
    except lookup.Refused as e:
        raise ToolError(str(e)) from None


# --- getting and installing mods ----------------------------------------------------------------------------------------------------------------

def _row_of(r: dict) -> dict:
    return {k: r[k] for k in ("id", "name", "source", "file", "state", "text") if r.get(k)}


def _questions(api, sid: str, picks: dict) -> dict:
    """An installer's questions, short: what is chosen now, and what each option goes with."""
    got = api.post("/api/add/installer", {"id": sid, "picks": picks})[1]
    out = []
    for st in got["steps"]:
        for g in st["groups"]:
            opts = []
            for o in g["options"]:
                marks = [x for x in ("chosen" if o["chosen"] else "", "fixed" if o.get("locked") else "", "recommended" if o["type"] == "Recommended" else "", "not usable" if o["type"] == "NotUsable" else "", "suggested for this game version" if o.get("suggested") else "",
                                     "not for this game version" if o.get("fits") is False else "", "as in the older version" if o.get("before") else "") if x]
                goes = o.get("goes_with")
                if goes:
                    marks.append("goes with %s, which is here" % ", ".join(goes["have"][:4]) if goes["there"] else "goes with %s, which is not active here" % ", ".join("%s (%s)" % (x["name"], x["state"]) for x in goes["lack"][:4]))
                opts.append("%d: %s%s%s" % (o["n"], o["name"], " [%s]" % ", ".join(marks) if marks else "", " - " + " ".join(o["description"].split())[:240] if o["description"].strip() else ""))
            out.append({"group": g["key"], "title": " / ".join(x for x in (st["name"], g["name"]) if x), "kind": g["type"], "options": opts})
    return {"id": sid, "mod": got["name"], "questions": out, **({"problems": got["problems"]} if got["problems"] else {}), "next": "get_mod do=answer with picks [\"group=numbers\"] for what you change, then do=install"}


def _staged(a, ids: list[str]) -> list[dict]:
    """The downloads named, each ready to be installed."""
    if not ids:
        raise ToolError("give ids: of the downloads to install (do=list shows them)")
    out = []
    for i in ids:
        r = a.getting.one(i)
        if r["state"] == "questions":
            raise ToolError("“%s” has questions to be answered first: get_mod do=questions" % r["name"])
        if r["state"] != "ready":
            raise ToolError("“%s” is not ready to be installed: %s%s" % (r["name"], r["state"], " (%s)" % r["text"] if r["text"] else ""))
        out.append(r)
    return out


def _report(api, got: dict) -> dict:
    """What ModTrap's look at mods to add found, short."""
    clean, out = api.agent.clean().text, {"summary": got.get("summary", "")}        # cleaned before it is cut: of a name cut in two, half would stay
    for st in got.get("steps", []):
        items = [clean(str(i.get("text") or ""))[:300] for i in st.get("items", [])[:14]]
        if st.get("state") not in ("done", "nothing") or items:
            out.setdefault("steps", []).append({"step": st.get("title"), "state": st.get("state"), **({"items": items} if items else {}), **({"note": st["note"]} if st.get("note") else {})})
    for x in got.get("mods", []):
        said = {"mod": x["name"], "plugins": ["%s%s" % (p["name"], ": " + clean(" ".join(p["notes"]))[:300] if p.get("notes") else "") for p in x.get("plugins", [])[:12]]}
        for key, title in (("wins", "its_files_win_over"), ("loses", "its_files_lose_to")):
            if x.get(key):
                said[title] = ["%s (%d files%s)" % (o["mod"], o["files"], ", " + ", ".join(o["notable"]) if o.get("notable") else "") for o in x[key][:12]]
        out.setdefault("mods", []).append(said)
    return out


def _look_at(api, body: dict) -> dict:
    """ModTrap's reading of mods to add, waited for."""
    end = time.monotonic() + SETTLE
    while True:
        got = api.add(body)
        if not got.get("looking") and not got.get("unpacking"):
            break
        if time.monotonic() > end:
            raise ToolError("ModTrap is still reading the mods: try again in a while")
        time.sleep(0.2)
    if got.get("failed"):
        raise ToolError(got["failed"])
    return got


def get_mod(a, args: dict) -> object:
    api, do, get = a.api, args["do"], a.getting
    if do == "list":
        return {"downloads": [_row_of(r) for r in get.public()] or "none yet"}
    if do == "fetch":
        _changes(api)
        source = args.get("source", "")
        if not source:
            raise ToolError("give source: nexus:<number>, github:<owner>/<repository> or hub:<id>")
        old = agenttools._mod(api._need(), args["replaces"]).name if args.get("replaces") else ""
        plan = _jobs(a).sourced(source) if _mission(a) else None
        if plan is not None and old and fold(plan.get("replaces") or "") != fold(old):
            plan = None                                     # the owner was not told that it takes that mod's place
        row = _may(a, plan is not None, "Get “%s”" % (args.get("name") or source), ["From %s%s." % (source, ", file %s" % args["file"] if args.get("file") else "")] + (["It is to take the place of “%s”, which is then disabled." % old] if old else []) + ["ModTrap uses a copy that is on this PC already, fetches it itself where the site allows that, or shows you its page to press the download on.",
                                                                                     "Nothing is installed by this."], args, "Allow: get it")
        try:
            got = get.begin(source, args.get("file", ""), args.get("name", ""), old, getattr(a.here, "talk", ""))
        except lookup.Refused as e:
            _ended(a, row, "failed", str(e))
            raise ToolError(str(e)) from None
        except Exception as e:
            _ended(a, row, "failed", str(e))
            raise
        _ended(a, row, "done", "it is on the list")
        if plan is not None:
            _stage(a, "add")
        if plan is not None:
            _jobs(a).mark(plan["id"], "going", "being fetched")
        end = time.monotonic() + 3.0
        while got["state"] in ("asking", "fetching", "unpacking") and time.monotonic() < end:
            time.sleep(0.1)
        return {**_row_of(got), "next": {"press": "the owner has to press the download button on its page: ModTrap shows them that. Go on with other downloads, then do=wait", "questions": "do=questions", "ready": "do=check, then do=install"}.get(got["state"], "do=wait")}
    if do == "wait":
        ids = args.get("ids") or [r["id"] for r in get.public()]
        rows, gone = [get.one(i) for i in ids], getattr(a.here, "gone", None)
        end = time.monotonic() + (a.works.wait_most if not _mission(a) or any(r["state"] in ("asking", "fetching", "unpacking") for r in rows) else 20.0)
        while any(r["state"] in ("asking", "fetching", "press", "coming", "unpacking") for r in rows) and time.monotonic() < end and not (gone is not None and gone()):
            if all(r["state"] in ("press", "coming") or r["state"] in ("ready", "questions", "installed", "failed") for r in rows) and _mission(a):
                end = min(end, time.monotonic() + 20.0)
            time.sleep(0.2)
        owner = [r for r in rows if r["state"] in ("press", "coming")]
        return {"downloads": [_row_of(r) for r in rows], **({"next": "%d wait(s) for the owner to press the download on its page. Do what does not need them; if nothing is left to do, end your answer: you are told when they are here." % len(owner)} if owner else {})}
    if do in ("questions", "answer"):
        r = get.one((args.get("ids") or [""])[0])
        if not r["staged"]:
            raise ToolError("“%s” is not unpacked yet: %s" % (r["name"], r["state"]))
        picks = {}
        for x in args.get("picks") or []:
            group, _, which = x.partition("=")
            if not all(n.strip().isdigit() for n in which.split(",") if n.strip()):
                raise ToolError("picks are written group=numbers, as 0.1=2 or 1.0=0,3; 0.2= for none of a group")
            picks[group.strip()] = [int(n) for n in which.split(",") if n.strip()]
        if do == "questions":
            return _questions(api, r["staged"], picks)
        got = _questions(api, r["staged"], picks)
        if got.get("problems"):
            return got
        with a.acting:
            api.post("/api/add/choose", {"id": r["staged"], "picks": picks})
        r.update(state="ready", text="")
        return "“%s” is built from the answers and ready: do=check, then do=install. Chosen: %s" % (r["name"], "; ".join("%s: %s" % (g["title"], ", ".join(o.split(": ", 1)[1].split(" [")[0] for o in g["options"] if "[chosen" in o) or "none") for g in got["questions"]))
    if do == "drop":
        r = get.one((args.get("ids") or [""])[0])
        get.drop(r["id"])
        return "“%s” is no longer waited for" % r["name"]
    ch = _changes(api)
    if do == "undo":
        job = args.get("job", "")
        hit = next((j for j in ch.jobs() if j["job"] == job and j["state"] == "added"), None)
        if hit is None:
            raise ToolError("there is no such install; the newest: %s" % "; ".join("%s (%s)" % (j["job"], ", ".join(j["mods"])) for j in ch.jobs()[:8] if j["state"] == "added"))
        row = _may(a, False, "Undo the install of %s" % agenttools._some(hit["mods"]), ["Its mods leave the modlist again, and the lists are as they were before it."], args, "Allow: undo it", lists=True)
        try:
            _settled(a)
            _closed(a, args, "Undoing an install")
            got = api.post("/api/add/revert", {"job": job})[1]
        except Exception as e:
            _ended(a, row, "failed", str(e))
            raise
        _ended(a, row, "done", "undone")
        return "Undone. " + agenttools._ready(api) + (" Left in place: %s." % ", ".join(got["left"]) if got["left"] else "")
    rows = _staged(a, args.get("ids") or [])
    _settled(a)
    body = {"mods": [], "staged": [r["staged"] for r in rows], "before": args.get("before") or ""}
    if args.get("before") == "END":
        body["before"] = adding.LAST
    for r in rows:                                  # the name the owner knows it by, where one was given
        want = args.get("name", "") if len(rows) == 1 else ""
        if want and api._staged[r["staged"]]["name"] != want:
            with a.acting:
                api.post("/api/add/name", {"id": r["staged"], "name": want})
    got = _look_at(api, body)
    if do == "check":
        return _report(api, got)
    try:
        plan = api.post("/api/add/plan", body)[1]
    except Bad as e:
        raise ToolError("%s. What ModTrap found: %s" % (e, a.clean().text(json.dumps(_report(api, got), ensure_ascii=False))[:3000])) from None
    planned = [_jobs(a).sourced(r["source"], ("add",)) for r in rows] if _mission(a) else []
    named = all(not x.get("updates") or any(p is not None and fold(p.get("replaces") or "") == fold(x["updates"]) for p in planned) for x in plan["mods"])
    lines = ["Install “%s”%s%s" % (x["name"], ", in place of “%s”" % x["updates"] if x.get("updates") else "", ", directly before “%s”" % x["before"] if x.get("before") else "") for x in plan["mods"]] + ["Plugin %s, before %s" % (p["name"], p["before"] or "the end") for p in plan["plugins"]]
    row = _may(a, bool(planned) and named and all(p is not None for p in planned), "Install %s" % agenttools._some([x["name"] for x in plan["mods"]]), lines, args, "Allow: install", lists=True)
    try:
        if ch.gate():
            _probe(a, lambda text: None)
        _closed(a, args, "Installing")
        _settled(a)
        with a.acting:
            _look_at(api, body)
            now = api.post("/api/add/plan", body)[1]
            if [now["mods"], now["plugins"]] != [plan["mods"], plan["plugins"]]:
                raise ToolError("what would be installed is no longer what was shown, so nothing was done: look again with do=check")
            still(a)
            done = api.post("/api/add/run", body)[1]
        said = agenttools._ready(api)
    except Exception as e:
        _ended(a, row, "failed", str(e))
        raise
    _ended(a, row, "done", said)
    names = [x["name"] for x in done["done"]["mods"]]
    for r, p in zip(rows, planned or [None] * len(rows)):
        r.update(state="installed", text="")
        if p is not None:
            mine = (api._staged.get(r["staged"]) or {}).get("name") or (names[0] if len(names) == 1 else r["name"])
            p["mod"] = mine
            _jobs(a).mark(p["id"], "done", "installed as “%s”" % mine)
    return {"installed": ["%s at priority %s" % (x["name"], x["priority"]) for x in done["done"]["mods"]], "plugins": ["%s at position %s" % (x["name"], x["position"]) for x in done["done"]["plugins"]], "job": done["job"], "now": said,
            "look_at": (_report(api, got).get("steps") or [])[:6]}


# --- the demaster ---------------------------------------------------------------------------------------------------------------------------------

def _probe(a, say) -> None:
    """ModTrap proves its scripts on invented plugins first, where it has to (DESIGN§9)."""
    api, ch = a.api, a.api.changes
    why = ch.gate()
    if not why:
        return
    say("the probe: ModTrap proves its scripts on invented test plugins")
    _settled(a)
    _closed(a, {"why": "the probe writes its test mods into MO2's lists, and takes them out again"}, "The probe")
    api.post("/api/probe/start", {})
    while ch.probe is not None and ch.probe.state == "working":
        time.sleep(LOOK)
    if ch.probe is None or ch.probe.state != "passed":
        raise ToolError("the probe did not pass, so ModTrap changes no real plugin: %s. The Tools tab says where it stopped" % ((ch.probe_public() or {}).get("message") or ch.gate() or "it was stopped"))
    time.sleep(LOOK)
    _settled(a)


def _dry_files(api, args: dict) -> dict:
    """What the dry run in hand found, short: every dependant with its verdict."""
    whole = api._job_whole()
    if whole is None or not whole.get("result"):
        raise ToolError("there is no finished dry run: demaster do=dry_run with mods")
    res = whole["result"]
    files, find, named = res.get("files", []), args.get("plugin", ""), agenttools._finder(args, "plugin")
    by: dict[str, int] = {}
    for f in files:
        by[f["reading"]] = by.get(f["reading"], 0) + 1
    hits = [f for f in files if (named(f["name"]) if find else f["reading"] == "needs you" or f.get("choices"))]
    at, n = max(0, int(args.get("offset", 0))), agenttools._limit(args, 40, 150)
    from . import dryrun
    rows = []
    for f in hits[at:at + n]:
        r = {"plugin": f["name"], "verdict": f["reading"], "entries_to_take_out": f.get("entries"), "own_records": f.get("own")}
        if f.get("needs_you"):
            r["needs_you"] = "%s: %s" % (f["needs_you"], dryrun.needs_words(f.get("needs_kinds") or []))
        if f.get("choices"):
            r["choices"] = [{k: c.get(k) for k in ("key", "words", "records", "taken") if c.get(k) is not None} for c in f["choices"][:12]]
        if find:
            r["records"] = [{"what": it.get("what") or it.get("record") or it.get("id"), "elements": [agent_mod.seen(str(e))[:200] for e in (it.get("elements") or [])[:6]]} for it in (f.get("items") or [])[:12]]
        rows.append(r)
    return {"stale": whole["stale"], "mods": (whole.get("plan") or {}).get("trapped_mods", []), "dependants": len(files), "verdicts": by, "shown": "those that need a judgement" if not find else "those with “%s”" % args.get("plugin"), "found": len(hits), "plugins": rows,
            "next": "settle the choices with do=decide (take=true takes the condition out), then do=plan, then do=run"}


def _plan_said(p: dict) -> dict:
    return {"mods": p["mods"], "demastered": "%d plugin(s): %s" % (len(p["demaster"]), ", ".join(x["plugin"] for x in p["demaster"][:30])), "patches_switched_off": p["switch_off"][:60], "mods_disabled": [*p["disable_mods"], *p["also_mods"]][:60],
            "left_to_the_owner": p["needs_you"], "can_be_decided": p.get("can_decide", []), "notes": p["notes"][:12], "blocked": p["blocked"], "into": p["mod_name"]}


def _steps(a, mods: list[str]) -> dict:
    api = a.api
    end = time.monotonic() + SETTLE
    while True:
        got = api.steps({"mods": mods})
        if not got["looking"] or time.monotonic() > end:
            break
        time.sleep(0.3)
    out, clean = [], a.clean().text
    for st in got["steps"]:
        row = {"step": st["title"], "state": st["state"], "who": st["who"]}
        if st["state"] not in ("done", "nothing"):
            row["why"] = clean(str(st["why"]))[:400]
            items = []
            for i in st["items"][:20]:
                items.append({k: (v if not isinstance(v, str) else clean(v)[:300]) for k, v in i.items() if k in ("text", "plugin", "mod", "tool", "file", "path", "what", "why", "verdict", "needs_words", "title", "how", "names", "lines") and v not in ("", None, [])} if isinstance(i, dict) else str(i)[:300])
            if items:
                row["items"] = items
            if len(st["items"]) > 20:
                row["items_in_all"] = len(st["items"])
        if st.get("note"):
            row["note"] = clean(str(st["note"]))[:400]
        out.append(row)
    return {"steps": out}


def demaster(a, args: dict) -> object:
    api, do = a.api, args["do"]
    if do == "wait":
        return _wait(a)
    if do == "found":
        return _dry_files(api, args)
    ch = _changes(api)
    m = api._need()
    mods = [agenttools._mod(m, n).name for n in args.get("mods", [])] or (list(_jobs(a).need()["mods"]) if _mission(a) else [])
    if do in ("dry_run", "run", "steps") and not mods and do != "run":
        raise ToolError("name the mods: mods=[...]")
    if do == "dry_run":
        covered = _mission(a) and (_jobs(a).asked_for(mods) or _jobs(a).covers("remove", mods, "mission"))
        _settled(a)
        api.dry_plan({"mods": mods})                    # what would refuse it, before anything is asked
        row = _may(a, covered, "Start a dry run for %s" % agenttools._some(mods), ["“%s”" % n for n in mods] + ["It opens MO2 and xEdit for a while and changes nothing in the modlist."] + (["First ModTrap proves its scripts on invented test plugins (the probe), because %s." % ch.gate()] if ch.gate() else []), args)

        for n in mods if covered else []:
            if _jobs(a).find("remove", n) is not None:
                _jobs(a).mark(_jobs(a).find("remove", n)["id"], "going")

        def dry(say) -> dict:
            _probe(a, say)
            _settled(a)
            _stage(a, "remove", "dry")
            say("xEdit reads what depends on the mods")
            api.post("/api/dryrun/start", {"mods": mods})
            while api.job is not None and api.job.state not in ("done", "failed", "stopped"):
                say("xEdit reads what depends on the mods: %s" % (getattr(api.job, "message", "") or api.job.state))
                time.sleep(LOOK)
            if api.job is None or api.job.state != "done":
                raise ToolError("the dry run %s: %s" % (api.job.state if api.job is not None else "is gone", (api.job.public() if api.job is not None else {}).get("message") or "the log says more (log show=job)"))
            return _dry_files(api, {})
        return _begin(a, "Dry run", dry, lambda: api.job is not None and api.job.stop(), row)
    if do == "decide":
        if not isinstance(args.get("take"), bool):
            raise ToolError("give plugin, key and take (true: the condition is taken out; false: it stays, and the plugin is left to the owner)")
        api.post("/api/dryrun/decide", {"plugin": args.get("plugin", ""), "key": args.get("key", ""), "take": args["take"]})
        if _mission(a):
            _jobs(a).say("Settled for %s: %s is %s.%s" % (args["plugin"], args["key"], "taken out" if args["take"] else "left as it is", " " + a.clean().text(args.get("why", "")) if args.get("why") else ""))
        return _plan_said(api.post("/api/demaster/plan", {})[1])
    if do == "plan":
        return _plan_said(api.post("/api/demaster/plan", {})[1])
    if do == "run":
        _settled(a)
        plan = api.post("/api/demaster/plan", {})[1]
        if plan["blocked"]:
            raise ToolError("the plan is blocked: %s" % plan["blocked"])
        lines = ["Demaster %d plugin(s) into “%s”" % (len(plan["demaster"]), plan["mod_name"])] + ["Switch off the patch %s" % x for x in plan["switch_off"]] + ["Disable “%s”" % x for x in [*plan["disable_mods"], *plan["also_mods"]]] + ["Left to you: %s" % x for x in plan["needs_you"]] + plan["notes"]
        # An approval covers what it named, and no mod beside: a patch's own mod that goes with it is named, or asked about.
        takes, shown = [*plan["mods"], *plan["disable_mods"], *plan["also_mods"]], json.dumps(plan, sort_keys=True, ensure_ascii=False)
        of_job = _mission(a) and _jobs(a).now["kind"] == "demaster"
        covered = of_job and _jobs(a).now.get("shown") == shown or _mission(a) and not of_job and _jobs(a).covers("remove", takes, "mission")
        if _mission(a) and not of_job and not covered:
            lines.append("Your plan does not name: %s" % ", ".join("“%s”" % n for n in takes if _jobs(a).find("remove", n) is None))
        row = _may(a, covered, "Demaster %s" % agenttools._some(plan["mods"]), ["Take “%s” out of everything that depends on it" % n for n in plan["mods"]] + lines + ["Copies are kept first, and Revert on the Library tab puts all of it back. MO2 is closed for the last step."] + (["Then the tools whose output holds the mod are run again, and what other mods' settings files hold only for it is taken out where ModTrap knows what it means."] if of_job else []), args, "Allow: demaster")
        if of_job:
            _jobs(a).confirm(shown)

        def run(say) -> dict:
            _probe(a, say)
            _settled(a)
            still(a)
            if json.dumps(api.post("/api/demaster/plan", {})[1], sort_keys=True, ensure_ascii=False) != shown:
                raise ToolError("the demaster's plan is another one now than was shown, so nothing was done: look at it again with do=plan")
            _stage(a, "remove", "change")
            say("xEdit makes the new plugins")
            api.post("/api/demaster/start", {})
            while ch.dm_state == "working":
                time.sleep(LOOK)
            if ch.dm_state != "verified":
                raise ToolError("the demaster stopped, and nothing in the modlist was changed: %s" % (ch.dm_message or ch.dm_state))
            say("the new plugins are put in place")
            end = time.monotonic() + SETTLE
            while True:
                try:
                    _settled(a)
                except ToolError:
                    try:
                        api.post("/api/demaster/drop", {})          # made, and not wanted any more: nothing of the modlist was changed
                    except Bad:
                        pass
                    raise
                try:
                    api.post("/api/demaster/install", {"close_mo2": True})
                    break
                except Bad as e:
                    if "still at work" not in str(e) and "being read" not in str(e) or time.monotonic() > end:
                        raise
                    time.sleep(1.0)
            time.sleep(0.2)
            said = agenttools._ready(api)
            check = ch.dm_check or {}
            if _mission(a):
                _jobs(a).say("Demastered %s: %d plugin(s) made anew in “%s”, %d patch(es) switched off, %d mod(s) disabled." % (agenttools._some(plan["mods"]), len(plan["demaster"]), plan["mod_name"], len(plan["switch_off"]), len(plan["disable_mods"]) + len(plan["also_mods"]) + sum(not x.enabled for n in plan["mods"] if (x := api._need().instance.mod(n)) is not None)), "done")
                for n in takes:
                    r = _jobs(a).find("remove", n)
                    mod = api._need().instance.mod(n)
                    if r is not None and mod is not None and not mod.enabled:
                        _jobs(a).mark(r["id"], "done", "demastered and disabled" if n in plan["mods"] else "disabled: it was only there for what went")
            return {"in_place": plan["mod_name"], "now": said, "left_to_the_owner": check.get("needs_you") or [], "new_problems": check.get("new_problems") or [], "next": "do=steps says what is left: tools to run again, settings files, places in the load order"}
        return _begin(a, "Demaster", run, None, row)
    if do == "steps":
        return _steps(a, mods)
    if do == "judged":
        api.post("/api/steps/judged", {"file": args.get("file", ""), "on": args.get("take", True)})
        return "Noted: nothing to do in that file, now and in later demasters."
    if do == "settings":
        why = args.get("why", "")
        row = _may(a, _mission(a) and _jobs(a).asked_for(mods) and _jobs(a).covers("remove", mods, "mission") and args.get("take") is not True, "Take what a settings file holds only for %s out of it" % agenttools._some(mods), [args.get("file", ""), "A copy of the file is kept, and the demaster's Revert puts it back."] + (["ModTrap does not know what these lines are for: look at the file first."] if args.get("take") is True else []), dict(args, why=why))
        try:
            _settled(a)
            got = api.post("/api/steps/settings/fix", {"mods": mods, "path": args.get("file", ""), "unsure": args.get("take") is True})[1]
        except Exception as e:
            _ended(a, row, "failed", str(e))
            raise
        _ended(a, row, "done", "done")
        return got
    jobs = [j for j in ch.demaster_jobs() if j["state"] == "installed"]
    hit = next((j for j in jobs if j["job"] == args.get("job", "")), jobs[0] if jobs and not args.get("job") else None)
    if hit is None:
        raise ToolError("there is no demaster in place to undo")
    row = _may(a, False, "Undo the demaster of %s" % agenttools._some(hit["mods"]), ["The modlist is put back as it was before it, its mods enabled again."], args, "Allow: undo it", lists=True)
    try:
        _settled(a)
        _closed(a, args, "Undoing a demaster")
        got = api.post("/api/demaster/revert", {"job": hit["job"]})[1]
    except Exception as e:
        _ended(a, row, "failed", str(e))
        raise
    _ended(a, row, "done", "undone")
    return {"undone": hit["mods"], "now": agenttools._ready(api), **{k: v for k, v in got.items() if k in ("left", "how", "unfinished")}}


# --- the modlist's tools --------------------------------------------------------------------------------------------------------------------------------

def _program_root(rec: dict) -> Path:
    """The folder a program is in: where ModTrap took the archive to begin, or all of it where that place holds no program (a
    folder inside that looks like the game's own can mislead)."""
    root, whole = Path(rec["root"]), Path(rec["dir"]) / "files"
    return root if program.found(root) or not program.found(whole) else whole


def _again(a, title: str) -> bool:
    """Is it a tool that the demaster the owner allowed in this job makes necessary to run again?"""
    if not _mission(a) or _jobs(a).now["kind"] != "demaster" or not _jobs(a).now.get("confirmed"):
        return False
    return any(i.get("tool") == title for st in a.api.steps({"mods": list(_jobs(a).now["mods"])})["steps"] if st["key"].startswith("tool:") for i in st["items"] if isinstance(i, dict))


def _tool_rows(a, m) -> list[dict]:
    known = {t["tool"]: t for t in tools.load()}
    out = []
    for e in m.instance.executables:
        name, kind = tools.of_executable(e.title, e.binary)
        t = known.get(name, {})
        out.append({"title": e.title, "is": name if name != e.title else "not one ModTrap knows", "kind": kind, **({"output_mod": m.instance.output_mods[e.title]} if m.instance.output_mods.get(e.title) else {}),
                    "works": "by itself" if t.get("self_run") else "the owner works it in its own window, then closes it", **({"does": t["does"]} if t.get("does") else {}), **({"arguments": e.arguments} if e.arguments else {})})
    return out


def run_tool(a, args: dict) -> object:
    api, do = a.api, args["do"]
    m = api._need()
    if do == "list":
        return {"tools": _tool_rows(a, m), "note": "ModTrap starts them through MO2, one at a time. What is better than these today is not said here: mission do=guide and look_up tell"}
    if do == "wait":
        return _wait(a)
    if do == "stop":
        if api.tooljob is None:
            raise ToolError("no tool was started from here")
        api.post("/api/tool/stop", {})
        return "ModTrap no longer waits for it. The tool's own window stays as it is."
    if do == "log":
        t = api.tooljob.public() if api.tooljob is not None else None
        if t is None:
            raise ToolError("no tool was started from here")
        exe = next((e for e in m.instance.executables if e.title == t["title"]), None)
        text, name = api._tool_log_text(exe) if exe is not None else ("", "")
        return {"tool": t["title"], "state": t["state"], "message": t["message"], "files_written": t["changed_count"], "hint": t["hint"], "before": t["before"], "log": text[-12000:] or "it keeps no log ModTrap knows of"}
    if do == "programs":
        r = a.getting.one((args.get("ids") or [""])[0])
        rec = api._staged.get(r["staged"])
        if rec is None or not rec.get("root"):
            raise ToolError("“%s” is not unpacked yet: %s" % (r["name"], r["state"]))
        return {"programs_in_it": program.found(_program_root(rec)) or "none: it is no program of its own. If it is a mod, install it with get_mod"}
    if do == "setup":
        r = a.getting.one((args.get("ids") or [""])[0])
        rec = api._staged.get(r["staged"])
        if rec is None or not rec.get("root"):
            raise ToolError("“%s” is not unpacked yet: %s" % (r["name"], r["state"]))
        _changes(api)
        name, exe, root = args.get("tool", "").strip(), args.get("program", ""), _program_root(rec)
        why = program.fault(m.instance, name, root, exe)
        if why:
            raise ToolError(why)
        want = r["_want"]
        row = _may(a, False, "Set up the program “%s” in MO2" % name, [
            "From %s: the file “%s”%s" % (want["page"].split("?")[0], rec["archive"], ", version %s" % want["version"] if want["version"] else ""), "Its program: %s%s" % (exe, " with the arguments %s" % args["arguments"] if args.get("arguments") else ""),
            "It goes into the folder “%s/%s” beside your modlist, and into MO2's list of programs. Nothing is started by this." % (program.FOLDER, name), "A program can do whatever you can on this PC. ModTrap does not check it: allow it only if you trust its page."],
            args, "Allow: set it up")
        try:
            _settled(a)
            _closed(a, args, "Setting up a program")
            keep = api.store.dir(api.session.id) / "settings-kept"
            got = program.place(m.instance, name, root, exe, args.get("arguments", ""), api.mo2_closed(), keep)
            history.History(api.store.dir(api.session.id)).add("program set up", tool=name, source=r["source"], file=rec["archive"], folder=got["folder"], files=got["files"], kept=got["kept"], why="allowed by you")
            api.post("/api/rescan", {})
            said = agenttools._ready(api)
        except program.Refused as e:
            _ended(a, row, "failed", str(e))
            raise ToolError(str(e)) from None
        except Exception as e:
            _ended(a, row, "failed", str(e))
            raise
        _ended(a, row, "done", "set up")
        r.update(state="installed", text="set up as a program")
        return "“%s” is set up in MO2. %s Start it with run_tool do=start." % (name, said)
    if do == "remove":
        name = args.get("tool", "")
        row = _may(a, False, "Take the program “%s” out of MO2's list" % name, ["Only one that ModTrap set up. Its folder is moved into ModTrap's own, not deleted."], args, "Allow: take it out")
        try:
            _closed(a, args, "Taking a program out")
            program.remove(m.instance, name, api.mo2_closed(), api.store.dir(api.session.id) / "settings-kept")
            history.History(api.store.dir(api.session.id)).add("program taken out", tool=name, why="allowed by you")
            api.post("/api/rescan", {})
        except program.Refused as e:
            _ended(a, row, "failed", str(e))
            raise ToolError(str(e)) from None
        except Exception as e:
            _ended(a, row, "failed", str(e))
            raise
        _ended(a, row, "done", "taken out")
        return "“%s” is no longer in MO2's list. %s" % (name, agenttools._ready(api))
    _changes(api)
    title = next((e.title for e in m.instance.executables if fold(e.title) == fold(args.get("tool", ""))), "")
    if not title:
        raise ToolError("MO2 has no tool “%s”; its tools: %s" % (args.get("tool", ""), ", ".join("“%s”" % e.title for e in m.instance.executables)))
    me = next(t for t in _tool_rows(a, m) if t["title"] == title)
    alone, hands = me["works"] == "by itself" and api.settings().get("tools_self") is not False, a.clean().text(args.get("text", "")).strip()
    if not alone and not hands:
        raise ToolError("“%s” is worked by the owner in its own window: give text, the exact presses and settings for them, step by step, in plain words" % title)
    plan = _jobs(a).find("tool", title) if _mission(a) else None
    _settled(a)
    row = _may(a, plan is not None or _again(a, title), "Start “%s”" % title, [me.get("does", ""), "ModTrap starts it through MO2 and waits until it has closed."] + ([] if alone else ["In its window, this is yours:"] + [x for x in hands.splitlines() if x.strip()][:20]), args, "Allow: start it")
    if plan is not None:
        _jobs(a).mark(plan["id"], "going" if alone else "yours", "" if alone else hands)

    def go(say) -> dict:
        _stage(a, "tools")
        if api.shared_with(m.instance.output_mods.get(title, "")) or not m.instance.output_mods.get(title):
            _closed(a, args, "Giving the tool an output of its own")
        _settled(a)
        api.post("/api/tool/start", {"title": title})
        t = api.tooljob
        while t.state in ("starting", "preparing", "running"):
            p = t.public()
            say(("yours: " + hands if not alone or p["drive"] == "left to the owner" else p["drive_note"] or p["message"] or "it works") + " (%d s)" % p["seconds"])
            time.sleep(LOOK)
        said = agenttools._ready(api)
        p = t.public()
        if p["state"] != "done" or not p["changed_count"]:
            text = "“%s” %s: %s" % (title, "closed without writing anything new" if p["state"] == "done" else "did not run through", p["retry"] or p["hint"] or p["message"] or "run_tool do=log has what its own log says")
            if plan is not None:
                _jobs(a).mark(plan["id"], "going", text)
            raise ToolError(text)
        if plan is not None:
            _jobs(a).mark(plan["id"], "done", "%d file(s) written" % p["changed_count"])
        off = [r.name for r in api._need().plugins.values() if r.source is not None and not r.active and any(Path(c).name.lower() == r.name.lower() for c in p["changed"])]
        return {"tool": title, "files_written": p["changed_count"], "examples": p["changed"][:12], "into": p["output_mod"] or "Overwrite", "seconds": p["seconds"], "done_before_the_start": p["before"], "now": said,
                **({"plugins_it_made_that_are_not_active": off} if off else {})}
    return _begin(a, title, go, lambda: api.tooljob is not None and api.tooljob.stop(), row)


HANDLERS = {"ask_owner": ask_owner, "mission": mission, "ai_census": ai_census, "look_up": look_up, "get_mod": get_mod, "demaster": demaster, "run_tool": run_tool}

__all__ = ["HANDLERS", "knowledge"]
