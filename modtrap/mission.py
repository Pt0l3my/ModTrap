"""A long job that Claude carries out with the owner: a modlist turned into one for AI gameplay, or a demaster with Claude at
the wheel (MT129, MT131, MT133, DESIGN§77).

ModTrap holds what matters, Claude drives:

- **The plan is ModTrap's.** Claude proposes rows (a mod to take out, one to add, a tool to run, something for the owner to do); the
  owner ticks what they want and approves. Only a row that is ticked and approved may be carried out without a further
  Allow, and only by this job's own conversation (`covers`). Everything else asks, as everywhere (MT114).
- **The progress is ModTrap's**: stages, rows and a report, kept on disk after every change. So the job outlives Claude's
  answer, a closed page and a closed ModTrap, and goes on from where it stood.
- **It goes on by itself** while there is something to do. It stands still when the owner has to say something, when they
  pause it, and when Claude cannot go on (a limit of the account, no connection): then the page says why.
- **Questions** come as a box on whatever page is open, and wait for as long as the owner needs.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from pathlib import Path

from . import agentdefs, chat as chat_mod, history, logbook, lookup, paths, shelf
from .works import KEPT_WAIT
from .instance import fold
from .server import Bad

log = logbook.get("mission")
FILE = "mission.json"
STAGES = {
    "convert": (("survey", "Look through the modlist"), ("plan", "Make the plan"), ("approve", "You look through the plan"), ("remove", "Take out what scripts it"),
                ("add", "Install the AI mods"), ("tools", "Run the tools"), ("check", "Check the result"), ("report", "Report")),
    "demaster": (("dry", "Read what depends on the mods"), ("decide", "Settle what needs judging"), ("approve", "You confirm it"), ("change", "Demaster"),
                 ("tools", "Run the tools"), ("check", "Check the result"), ("report", "Report")),
}
TITLES = {"convert": "Turn this modlist into one for AI gameplay", "demaster": "Demaster with an agent"}
DO = ("remove", "add", "tool", "setting", "todo")       # a row: a mod out, a mod in, a tool run, a setting, something for the owner
STAGE_STATES = ("waiting", "going", "yours", "done", "skipped", "failed")
ROW_STATES = ("planned", "going", "done", "failed", "skipped", "yours")
REPORT_MOST, ROWS_MOST, TEXT_MOST = 600, 400, 600
TOLD = 150                              # rows of the plan told at once
IDLE_MOST = 2                           # answers in a row in which Claude did nothing, before the job stands still
TURNS_MOST = 400                        # answers in one job
DEPTHS = ("light", "balanced", "full")
OVER = ("done", "stopped")
SOURCE = re.compile(r"(?i)nexus:\d{1,9}|github:[\w.-]{1,80}/[\w.-]{1,120}|hub:[\w.-]{1,160}|")


class Talk(chat_mod.Chat):
    """The job's own conversation with the agent, kept with the job."""
    NAME = "mission"

    def __init__(self, api, agent, missions: "Missions") -> None:
        super().__init__(api, agent)
        self.missions = missions

    def instructions(self) -> str:
        return agentdefs.MISSION + agentdefs.MISSIONS[self.missions.now["kind"]]

    def _file(self) -> Path | None:
        return self.missions.folder / "talk.json" if self.missions.folder is not None else None

    def _follow(self) -> None:
        """The conversation is the job's, whichever page is open."""

    def ended(self, turn, why: str) -> None:
        self.missions.turned(len(turn.tools), why)

    def stop(self) -> None:
        """A pause leaves a question standing that waits for the owner and not for Claude: their answer goes on with the job."""
        with self._lock:                                    # a message that is just being sent is waited for, and ended
            going = self.going
        if going:
            super().stop()

    def answered(self, row: dict, queued: bool = False) -> None:
        if row["kind"] == "plan":                           # its answer is what was ticked, which the plan itself has
            row = dict(row, title="Is the plan right?", answer={"words": self.missions.verdict((row.get("answer") or {}).get("words", ""))})
        super().answered(row, queued)

    def send(self, *args, **more) -> None:
        with self._lock:
            if not self.missions.at_work():                 # paused or stopped in the moment before
                raise Bad("the job stands still")
            super().send(*args, **more)

    def take(self, fresh: bool) -> None:
        """Begins anew, with the agent that is chosen, or reads what was kept of the job's conversation."""
        data: object = {"who": self.who, "choice": self.choice, "sids": {}}
        if not fresh:
            try:
                data = json.loads(self._file().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        self._load(data)


class Missions:
    """The job in hand, the ones before it, and what the page and Claude may do with them."""

    def __init__(self, api, agent) -> None:
        self.api, self.agent = api, agent
        self._lock = threading.RLock()
        self.now: dict | None = None
        self.folder: Path | None = None
        self.rev = 0
        self.idle = 0
        self.inbox: list[tuple[str, dict | None]] = []      # what the owner said that no agent has been told yet, with its row of the conversation
        self._for: str | None = None        # the ModTrap session the job belongs to
        self.talk = Talk(api, agent, self)
        agent.asks.late = self.answered
        agent.getting.came = self.came
        agent.works.ended = self.worked
        self._telling = False               # the next message to Claude is on its way: nobody else sends one

    # --- kept on disk -----------------------------------------------------------------------------------------------

    def _home(self) -> Path | None:
        s = self.api.session
        return self.api.store.dir(s.id) / "missions" if s is not None else None

    def _keep(self) -> None:
        """Called with the lock held, after every change."""
        self.rev += 1
        if self.now is None or self.folder is None:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            paths.write_atomic(self.folder / FILE, json.dumps(self.now, ensure_ascii=False, indent=1).encode("utf-8"))
        except OSError as e:
            log.warn("the job could not be kept: %s", logbook.why(e))

    def follow(self) -> None:
        """The job is the session's: another session in use brings its own. Not while one is at work."""
        home = self._home()
        sid = self.api.session.id if home is not None else None
        with self._lock:
            if sid == self._for or self.talk.going:
                return
            self._for, self.now, self.folder, self.inbox, self.idle = sid, None, None, [], 0
            self.rev += 1
            for d in sorted((p for p in home.iterdir() if p.is_dir()), reverse=True) if home is not None and home.is_dir() else []:
                try:
                    got = json.loads((d / FILE).read_text(encoding="utf-8"))
                    if got.get("kind") not in STAGES or not isinstance(got.get("rows"), list):
                        continue
                except (OSError, ValueError, AttributeError):
                    continue
                self.now, self.folder = got, d
                if got["state"] not in (*OVER, "paused"):        # ModTrap was closed in the middle of it
                    got.update(state="paused", note="ModTrap was closed while this was going. Press “Go on”.")
                self.talk.take(False)
                break

    def past(self) -> list[dict]:
        home, out = self._home(), []
        for d in sorted((p for p in home.iterdir() if p.is_dir()), reverse=True)[:30] if home is not None and home.is_dir() else []:
            if self.folder is not None and d == self.folder:
                continue
            try:
                got = json.loads((d / FILE).read_text(encoding="utf-8"))
                out.append({k: got.get(k, "") for k in ("id", "kind", "title", "when", "state", "summary")})
            except (OSError, ValueError, AttributeError):
                continue
        return out

    # --- the owner's presses -----------------------------------------------------------------------------------------

    def going(self) -> bool:
        return self.now is not None and self.now["state"] not in OVER

    def astray(self) -> str:
        """Why the job must not go on with what is open now, or "": it belongs to one modlist's session and one profile, and the
        owner may have opened another meanwhile. What they approved is not done to that one."""
        n, s = self.now, self.api.session
        if n is None:
            return ""
        if s is None or s.id != self._for:
            return "This job belongs to another modlist than the one that is open. Open that one, then press “Go on”."
        if fold(self.api.profile or n["profile"]) != fold(n["profile"]):
            return "This job works in the profile “%s”, and “%s” is open. Choose “%s” at the top, then press “Go on”." % (n["profile"], self.api.profile, n["profile"])
        return ""

    def at_work(self) -> bool:
        """May Claude act for the job now?"""
        return self.now is not None and self.now["state"] in ("working", "yours")

    def start(self, body: dict) -> dict:
        kind = body.get("kind")
        if kind not in STAGES:
            raise Bad("that is not a job an agent can be given")
        if not self.talk.allowed(self.talk.kind):
            raise Bad("%s is not switched on here yet: the Chat page does that" % self.talk.kind.name)
        cmd, why = self.talk.found(True)
        if not cmd:
            raise Bad(why)
        if self.api.changes is None:
            raise Bad("this ModTrap was started without the leave to change a modlist, so an agent could not carry anything out")
        m = self.api._need()
        if self.api._locked():
            raise Bad(self.api._locked())
        self.follow()
        if self.going():
            raise Bad("a job is in hand already: let it end, or stop it, first")
        said = body.get("options") if isinstance(body.get("options"), dict) else {}
        opts = {"depth": said.get("depth") if said.get("depth") in DEPTHS else "balanced", "adult": said.get("adult") is True, "renew": said.get("renew") is not False,
                "wishes": str(said.get("wishes") or "").strip()[:4000]}
        mods = []
        if kind == "demaster":
            names = body.get("mods")
            if not isinstance(names, list) or not names or len(names) > 50 or not all(isinstance(n, str) for n in names):
                raise Bad("tick the mods to demaster first")
            for n in names:
                mod = m.instance.mod(n)
                if mod is None or mod.kind != "mod":
                    raise Bad("“%s” is not a mod of this modlist" % n[:80])
                mods.append(mod.name)
        self._nothing_left()
        was = m.instance.profile
        if kind == "convert" and said.get("copy") is not False:
            from . import profilecopy
            name = str(said.get("profile") or "").strip() or profilecopy.free_name(m.instance, was + " - AI")
            self.api.copy_profile(name)                 # and ModTrap goes over to it
        with self._lock:
            ident = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
            self._for = self.api.session.id
            self.folder = self._home() / ident
            self.now = {"id": ident, "kind": kind, "title": TITLES[kind], "when": time.strftime("%Y-%m-%dT%H:%M:%S"), "state": "working", "note": "", "options": opts, "mods": mods,
                        "profile": self.api.profile, "profile_was": was if self.api.profile != was else "", "summary": "", "turns": 0,
                        "stages": [{"key": k, "title": t, "state": "waiting", "note": ""} for k, t in STAGES[kind]], "rows": [], "report": []}
            self.idle, self.inbox = 0, []
            self.talk.take(True)
            self._say("you", "You gave %s this job: %s%s." % (self.talk.speaker(), TITLES[kind][0].lower() + TITLES[kind][1:] if kind == "convert" else "demaster " + ", ".join("“%s”" % n for n in mods),
                                                                 ", in a profile of its own, “%s”" % self.api.profile if self.now["profile_was"] else ""))
            if self.now["profile_was"]:             # MO2 can keep the game's own settings files outside the profiles: then both use them
                from .instance import _decode, _read_bytes, parse_ini
                try:
                    self.now["ini_shared"] = parse_ini(_decode(_read_bytes(m.instance.profiles_dir / self.api.profile / "settings.ini"))).get("General", {}).get("LocalSettings", "").lower() == "false"
                except OSError:
                    pass
            self._keep()
        self._record("mission begun", what=TITLES[kind], mods=mods)
        log.info("%s has a job: %s", self.talk.speaker(), TITLES[kind])
        self._tell(self._brief(), "ModTrap gave %s the job." % self.talk.speaker())
        return self.public()

    def _brief(self) -> str:
        n, o = self.now, self.now["options"]
        if n["kind"] == "demaster":
            return "The job: demaster these mods, all together: %s. The owner has ticked them, so taking them out is decided. Begin." % "; ".join("“%s”" % x for x in n["mods"])
        depth = {"light": "LIGHT: take out only what scripts how characters who are there already talk and behave.",
                 "balanced": "BALANCED: take out what scripts how characters talk, feel, follow and behave, and the systems an AI plugin does better.",
                 "full": "FULL: as balanced, and also quest mods whose story is told by scripted talk, where the owner agrees to each."}[o["depth"]]
        return "\n".join(x for x in (
            "The job: turn this modlist into one for AI gameplay. The owner's choices:", "- How far: " + depth,
            "- Adult plugins: %s." % ("may be proposed, each marked as such" if o["adult"] else "none; do not propose one"),
            "- Tools and big technical mods: %s." % ("look for what has become better since this modlist was made, and propose it where it is worth the change" if o["renew"] else "leave them as they are, but for what the new mods need"),
            "- Profile: %s." % ("a copy was made for this, “%s”; the owner's own, “%s”, stays as it is" % (n["profile"], n["profile_was"]) if n["profile_was"] else "the owner's own, “%s”" % n["profile"]),
            "- In the owner's own words: " + o["wishes"] if o["wishes"] else "", "Begin.") if x)

    def _record(self, kind: str, **what) -> None:
        try:
            history.History(self.api.store.dir(self._for)).add(kind, **what)
        except Exception as e:
            log.warn("the history could not be written: %s", logbook.why(e))

    def act(self, what: str, body: dict) -> dict:
        if what == "start":
            return self.start(body)
        if what == "answer":
            self.agent.asks.answer(body.get("id"), body.get("picked"), body.get("words"))
            return self.public()
        if what == "model":                             # for the job in hand, or for the one begun next
            self.talk.choose(body)
            return self.public()
        if self.now is None:
            raise Bad("there is no job in hand")
        if what == "pause":
            self.pause("You paused it.")
        elif what == "on":
            self.go_on()
        elif what == "stop":
            self.stop()
        elif what == "say":
            self.owner_says(body.get("text"))
        elif what == "approve":
            self.approve(body)
        elif what == "skip":
            self.agent.getting.drop(str(body.get("id") or ""))
        elif what == "back":
            return self.back()
        elif what == "clear":
            if self.going():
                raise Bad("it is not over yet: stop it first")
            with self._lock:                            # it stays among those before it
                self.now, self.folder = None, None
                self.rev += 1
        else:
            raise Bad("that is not something a job does")
        return self.public()

    def pause(self, why: str) -> None:
        with self._lock:
            if not self.going() or self.now["state"] == "paused":
                return
            self.now.update(state="paused", note=why)
            self._keep()
        self.talk.stop()

    def go_on(self) -> None:
        with self._lock:
            if not self.going():
                raise Bad("this job is over")
            if self.talk.going or self._telling:
                raise Bad("%s is at work already" % self.talk.speaker())
            if self.astray():
                raise Bad(self.astray())
            if self._asked():
                self.now.update(state="yours", note="")
                self._keep()
                raise Bad("%s waits for your answer first" % self.talk.speaker())
            self.idle = 0
            self._telling = True
            self.now.update(state="working", note="")
            self._keep()
        left = self.agent.getting.waiting("mission")
        self._tell("Go on with the job from where it stands: mission do=state shows it. What you had asked and got no answer to is no longer asked.%s" % (
            " Not here yet, and the owner lets you go on without waiting for them: %s." % "; ".join(r["name"] for r in left) if left else ""), "You let it go on.")

    def stop(self) -> None:
        with self._lock:
            if not self.going():
                return
            self.now.update(state="stopped", note="You stopped it. What was done until then stays, and each change can be undone on the History page.")
            self._say("you", "You stopped the job.")
            self._keep()
        self.agent.works.stop()
        self.talk.stop()
        self._nothing_left()
        self._record("mission stopped", what=self.now["title"])

    def _nothing_left(self) -> None:
        """A job that is over asks nothing more and waits for nothing: an answer to it would go to the next one."""
        self.agent.asks.take_back("mission")
        self.agent.getting.give_up("mission")

    def back(self) -> dict:
        """ModTrap goes back to the profile the job was begun from. The copy stays, for MO2 or ModTrap to open again."""
        n = self.now
        if not n.get("profile_was"):
            raise Bad("this job worked in your own profile: its changes are undone on the History and Installed mods pages")
        if self.going():
            raise Bad("let the job end, or stop it, first")
        self.api.open(self.api.folder, n["profile_was"], session=self.api.session)
        return self.public()

    def owner_says(self, text: object) -> None:
        if not isinstance(text, str) or not text.strip():
            raise Bad("write something first")
        text = text.strip()[:chat_mod.SAID_MOST]
        with self._lock:
            if not self.going():
                raise Bad("this job is over: the Chat page is for a talk about it")
            self._say("you", text[:TEXT_MOST])
            self._keep()
            idle = not self.talk.going and not self._telling
            if idle and self.astray():
                raise Bad(self.astray())
            if not idle:
                self.inbox.append((text, self.talk._add("you", text, queued=True)))
            else:
                self._telling = True
                if self.now["state"] in ("working", "paused"):
                    self.now.update(state="working", note="")
        if idle:
            self.idle = 0
            self._tell("The owner writes: " + text, None, text)

    # --- Claude's answers, one after another --------------------------------------------------------------------------

    def _tell(self, text: str, shown: str | None, you: str = "", row: dict | None = None) -> None:
        """Gives Claude the next message. `shown` stands in the conversation for it; for the owner's own words, `you` does, and for an
        answer of theirs the row that is there already."""
        with self._lock:
            self._telling = True
            self.now["turns"] += 1
            more, self.inbox = self.inbox, []
        if more:
            text += "\n\nThe owner said meanwhile:\n" + "\n".join(t for t, _r in more)
        carried = tuple(r for r in (row, *(r for _t, r in more)) if r is not None)
        try:
            self.talk.send(text, None, shown or "", you, carried)
        except Bad as e:
            self.talk.missed(carried)
            if you:
                self.talk._add("you", you, unheard=True)
            self.talk._keep()
            with self._lock:
                if self.at_work():
                    self.now.update(state="paused", note=str(e))
                self._keep()
        finally:
            self._telling = False

    def _asked(self) -> bool:
        return any(r["state"] == "waiting" and r.get("talk") == "mission" for r in self.agent.asks.public())

    def _pressing(self) -> int:
        return len(self.agent.getting.waiting("mission"))

    def _working(self) -> bool:
        w = self.agent.works.public()
        return w is not None and w["state"] in ("going", "stopping") and w["talk"] == "mission"

    def _next(self) -> bool:
        """With the lock held: may the next message go to Claude? Who gets a yes sends it, and nobody else does meanwhile."""
        if self._telling or self.talk.going or self.now is None or self.now["state"] in (*OVER, "paused"):
            return False
        self._telling = True
        return True

    def worked(self, talk: str) -> None:
        """A long piece of work has ended. Where Claude had ended its answer meanwhile, it is told, and goes on."""
        if talk != "mission":
            return
        with self._lock:
            if self._asked() or self._pressing() or not self._next():
                return
            self.now.update(state="working", note="")
            self.idle = 0
            self._keep()
        self._tell("What was going has ended: do=wait of its tool gives what came of it. Go on.", "")

    def turned(self, used: int, why: str) -> None:
        """An answer of Claude's has ended; `used` is how many tools it used in it."""
        end = time.monotonic() + 30
        while self._telling and time.monotonic() < end:         # whoever is giving it a message now has done so in a moment
            time.sleep(0.005)
        with self._lock:
            n = self.now
            if n is None or n["state"] in (*OVER, "paused") or self.talk.going:
                return
            if why:
                n.update(state="paused", note="You stopped %s." % self.talk.speaker() if why == "stopped" else why)
                self._keep()
                return
            wait = self._pressing()
            if self._asked() or wait:
                n.update(state="yours", note="" if self._asked() else self.PRESS % wait)
                self._keep()
                return
            if self._working():                     # its end goes on with the job (`worked`)
                n.update(state="working", note="")
                self._keep()
                return
            self.idle = 0 if used else self.idle + 1
            if self.idle >= IDLE_MOST or n["turns"] >= TURNS_MOST:
                n.update(state="paused", note="%s stopped without ending the job. Press “Go on”, or write to it what it should do." % self.talk.speaker() if self.idle >= IDLE_MOST else "This job has become very long. Press “Go on” if it should go on.")
                if n["turns"] >= TURNS_MOST:
                    n["turns"] = 0
                self._keep()
                return
            if not self._next():
                return
            n.update(state="working")
            self._keep()
        self._tell("Go on. If the job is done, end it with mission do=finish." if used else "You ended your answer without doing anything, and the job is not finished. Go on with it, ask the owner with ask_owner, or end it with mission do=finish.", "")

    def answered(self, row: dict) -> None:
        """The owner answered a question nobody waited for any more: Claude is told, and goes on."""
        if row.get("talk") != "mission" or self.now is None or self.now["state"] in OVER:
            return
        said = self.words_of(row)
        mine = next((r for r in reversed(self.talk.rows) if r["who"] == "asked" and r.get("ask") == row["id"]), None)
        with self._lock:
            if self.now["state"] == "paused":           # an answer is a word to go on
                self.now.update(state="working", note="")
            if self._asked() or not self._next():
                self.inbox.append((said, mine))
                self._keep()
                return
            self.now.update(state="working", note="")
            self.idle = 0
            self._keep()
        self._tell(said, "", row=mine)

    PRESS = "%d download(s) wait for your press: the button beside each opens its page."

    def came(self, row: dict) -> None:
        """A download the owner had to press for is here, or was left out. With none left to wait for, Claude goes on."""
        with self._lock:
            n, left = self.now, self._pressing()
            if n is None or n["state"] not in ("yours", "working") or self.talk.going or self._asked() or self._working():
                return
            if left:
                n.update(note=self.PRESS % left)
                self._keep()
                return
            if not self._next():
                return
            n.update(state="working", note="")
            self.idle = 0
            self._keep()
        self._tell("The downloads that waited for the owner are here, or were left out by them: get_mod do=list shows how each stands. Go on.", "The downloads are here.")

    def words_of(self, row: dict) -> str:
        a = row.get("answer") or {}
        if row["kind"] == "plan":
            return "The owner has looked through the plan. " + self.verdict(a.get("words", ""))
        return "You asked the owner: “%s”. They answered: %s" % (row["title"], "; ".join([*("“%s”" % x for x in a.get("picked", [])), *([a["words"]] if a.get("words") else [])]))

    def heard(self) -> str:
        """What the owner wrote while Claude was at work, to go with the answer of whatever tool it uses next."""
        with self._lock:
            more, self.inbox = self.inbox, []
        self.talk.reached([r for _t, r in more if r is not None])
        return "\n\n[The owner wrote meanwhile: %s]" % " / ".join(t for t, _r in more) if more else ""

    # --- what Claude does with the job (agenttools.mission) --------------------------------------------------------------

    def need(self) -> dict:
        if self.now is None or self.now["state"] in OVER:
            raise shelf.Refused("there is no job in hand")
        return self.now

    def _say(self, kind: str, text: str, row: str = "") -> None:
        self.now["report"].append({"t": time.strftime("%Y-%m-%d %H:%M"), "kind": kind, "text": text[:TEXT_MOST], **({"row": row} if row else {})})
        del self.now["report"][:-REPORT_MOST]

    def say(self, text: str, kind: str = "say") -> None:
        with self._lock:
            self.need()
            self._say(kind if kind in ("say", "done", "warn", "fail") else "say", text)
            self._keep()

    def stage(self, key: str, state: str, note: str = "") -> None:
        with self._lock:
            n = self.need()
            at = next((i for i, s in enumerate(n["stages"]) if s["key"] == key), None)
            if at is None or state not in STAGE_STATES:
                raise shelf.Refused("there is no such stage or state: %s; %s" % (", ".join(s["key"] for s in n["stages"]), ", ".join(STAGE_STATES)))
            if state in ("going", "yours"):         # what came before it and was going is done
                for s in n["stages"][:at]:
                    if s["state"] in ("going", "yours"):
                        s["state"] = "done"
            n["stages"][at].update(state=state, note=note[:300])
            self._keep()

    def reached(self, key: str) -> None:
        """What is being done says which stage it is, whether Claude told it or not."""
        with self._lock:
            n = self.now
            s = next((s for s in n["stages"] if s["key"] == key), None) if n is not None else None
            if s is not None and s["state"] == "waiting":
                self.stage(key, "going")

    def add_rows(self, rows: list[dict], facts) -> list[dict]:
        """Rows for the plan. `facts(do, name, source)` gives ModTrap's own (name, facts, the mods here that the row stands for)
        for a row, or refuses it."""
        out = []
        with self._lock:
            n = self.need()
            self._not_shown()
            for r in rows:
                if len(n["rows"]) >= ROWS_MOST:
                    raise shelf.Refused("the plan has %d rows already" % ROWS_MOST)
                do, name, source = r.get("do"), str(r.get("name") or "").strip()[:200], str(r.get("source") or "").strip()
                if do not in DO or not name or not SOURCE.fullmatch(source):
                    raise shelf.Refused("a row needs do (%s) and name; source is nexus:<number>, github:<owner>/<repository> or hub:<id>" % ", ".join(DO))
                name, said, had = facts(do, name, source)
                same = next((x for x in n["rows"] if x["do"] == do and fold(x["name"]) == fold(name) and x["approved"] is not False and x["source"].lower() == source.lower()), None)      # another source is another row
                if same is not None and same["approved"]:          # the owner approved it as it stands: it is not written over
                    out.append(same)
                    continue
                row = {"why": str(r.get("why") or "").strip()[:TEXT_MOST], "sure": r.get("sure") if r.get("sure") in ("high", "medium", "low") else "medium", "source": source, "page": lookup.page_of(source), "facts": said[:300],
                       "adult": r.get("adult") is True, "replaces": str(r.get("replaces") or "") if do == "add" else "", "had": had}
                if same is not None:
                    same.update(row)
                    out.append(same)
                    continue
                last = n.setdefault("last", {})                     # a number is never given twice: the owner's ticks go by it
                num = last[do] = last.get(do, 0) + 1
                row = {"id": {"remove": "r", "add": "a", "tool": "t", "setting": "s", "todo": "y"}[do] + str(num), "do": do, "name": name, "approved": None, "state": "planned", "note": "", **row}
                n["rows"].append(row)
                out.append(row)
            self._keep()
        return out

    def _plan_ask(self) -> dict | None:
        return next((r for r in self.agent.asks.public() if r["state"] == "waiting" and r["kind"] == "plan"), None)

    def _not_shown(self) -> None:
        """What lies before the owner does not change under their eyes: a tick stands for what they saw (WHY§204)."""
        if self._plan_ask() is not None:
            raise shelf.Refused("the plan lies before the owner now, and does not change until they have answered it: end your answer, you are told as soon as they have")

    def drop_rows(self, ids: list[str]) -> int:
        with self._lock:
            n = self.need()
            self._not_shown()
            gone = [r for r in n["rows"] if r["id"] in ids and r["approved"] is None]          # what the owner decided on stays, and is told of
            n["rows"] = [r for r in n["rows"] if r not in gone]
            self._keep()
        return len(gone)

    def row(self, ident: str) -> dict:
        got = next((r for r in self.need()["rows"] if r["id"] == ident), None)
        if got is None:
            raise shelf.Refused("there is no row %s in the plan" % ident[:20])
        return got

    def mark(self, ident: str, state: str, note: str = "") -> None:
        with self._lock:
            r = self.row(ident)
            if state not in ROW_STATES:
                raise shelf.Refused("a row's state is one of: %s" % ", ".join(ROW_STATES))
            r.update(state=state, note=note[:TEXT_MOST])
            if state in ("done", "failed"):
                self._say("done" if state == "done" else "fail", "%s%s" % (r["name"], ": " + note if note else ""), r["id"])
            self._keep()

    def find(self, do: str, name: str) -> dict | None:
        """The approved row for a mod or a tool that is here. A row to add stands for what it brought, and for a mod that the
        row itself said is here; what else is called so is another mod."""
        def means(r: dict) -> set[str]:
            return {fold(x) for x in ([r.get("mod") or "", *(r.get("had") or [])] if do == "add" else [r["name"]]) if x}
        return next((r for r in self.now["rows"] if r["do"] == do and r["approved"] and fold(name) in means(r)), None) if self.now is not None and name else None

    def sourced(self, source: str, do: tuple[str, ...] = ("add", "tool")) -> dict | None:
        """The approved row that names this very source. A name alone is not enough to get something from the web: the owner
        approved a page, and another page's file under the same name is another thing."""
        real = self.agent.look.real
        want = real(source) if source else ""
        return next((r for r in self.now["rows"] if r["do"] in do and r["approved"] and r["source"] and real(r["source"]) == want), None) if self.now is not None and want else None

    def covers(self, do: str, names: list[str], talk: str) -> bool:
        """Is this on the plan the owner approved, and asked for by the job's own conversation?"""
        return talk == "mission" and self.at_work() and bool(names) and all(
            self.find(do, n) is not None or do == "add" and self._made_by_tool(n) or do == "remove" and self.now.get("confirmed") is True and self.asked_for([n]) for n in names)

    def asked_for(self, names: list[str]) -> bool:
        """Are these the mods the owner gave Claude to demaster? Looking at them needs no more than that; taking them out does."""
        return self.now is not None and self.now["kind"] == "demaster" and {fold(n) for n in names} <= {fold(x) for x in self.now["mods"]}

    def confirm(self, shown: str) -> None:
        """The owner allowed this very plan of the demaster; another one is shown to them again."""
        with self._lock:
            self.now.update(confirmed=True, shown=shown)
            self._keep()

    def _made_by_tool(self, mod: str) -> bool:
        """Is this the mod where a tool on the approved plan puts its files? What it made is then part of the run."""
        m = self.api.model
        return m is not None and any(fold(out) == fold(mod) and self.find("tool", title) is not None for title, out in m.instance.output_mods.items())

    def propose(self, summary: str) -> dict:
        """The plan goes to the owner: the ask that waits on the job's own page."""
        with self._lock:
            n = self.need()
            new = [r for r in n["rows"] if r["approved"] is None]
            if not new:
                raise shelf.Refused("there is nothing new in the plan to approve")
            n["summary"] = summary.strip()[:4000]
            self._keep()
        count = lambda do: sum(r["do"] == do for r in new)
        said = [x for x in ("%d mod(s) to take out" % count("remove") if count("remove") else "", "%d to add" % count("add") if count("add") else "",
                            "%d tool(s) to run" % count("tool") if count("tool") else "", "%d setting(s)" % count("setting") if count("setting") else "", "%d for you to do" % count("todo") if count("todo") else "") if x]
        row = self.agent.asks.ask("The plan is ready for you to look through", said, [], "", "Look at the plan", False, getattr(self.agent.here, "gone", None), "plan", "mission", True, KEPT_WAIT)
        return row

    def approve(self, body: dict) -> None:
        ticks = body.get("ticks")
        if not isinstance(ticks, list) or not all(isinstance(t, str) for t in ticks):
            raise Bad("what is ticked did not arrive")
        words = body.get("words") if isinstance(body.get("words"), str) else ""
        again = body.get("again") is True                  # not yet: Claude is to change it first
        ask = self._plan_ask()
        if ask is None:
            raise Bad("no plan waits for you")
        if body.get("ask") != ask["id"]:                        # the page shows an older one: what is ticked there is not this plan
            raise Bad("the plan has changed since it was shown: look at it again")
        if again and not words.strip():
            raise Bad("write what should be changed")
        with self._lock:
            n = self.now
            new = [r for r in n["rows"] if r["approved"] is None]
            if not again:
                for r in new:
                    r["approved"] = r["id"] in ticks
                    if not r["approved"]:
                        r.update(state="skipped", note="You left it out.")
                self._say("you", "You approved %d of %d of the plan.%s" % (sum(r["approved"] for r in new), len(new), " " + words if words else ""))
            else:
                self._say("you", "You sent the plan back: " + words)
            n["again"] = again
            self._keep()
        if not again:
            self._record("mission plan approved", what=n["title"], rows=["%s: %s" % (r["do"], r["name"]) for r in new if r["approved"]])
        self.agent.asks.answer(ask["id"], [], words)

    def verdict(self, words: str) -> str:
        n = self.now
        if n.get("again"):
            return "They want it changed before they approve it: " + words
        yes, no = [r for r in n["rows"] if r["approved"]], [r for r in n["rows"] if r["approved"] is False]
        if len(yes) + len(no) > 80:                         # a message has its limit: then by number, and mission do=state has the names
            return "Approved: %d rows. Left out, and not to be done: %s. mission do=state has every row (offset for more).%s" % (len(yes), ", ".join(r["id"] for r in no) or "nothing", " They add: " + words if words else "")
        return "Approved: %s. Left out, and not to be done: %s.%s" % (", ".join("%s %s" % (r["id"], r["name"]) for r in yes) or "nothing", ", ".join("%s %s" % (r["id"], r["name"]) for r in no) or "nothing",
                                                                        " They add: " + words if words else "")

    def finish(self, summary: str) -> str:
        with self._lock:
            n = self.need()
            open_rows = [r for r in n["rows"] if r["approved"] and r["state"] in ("planned", "going")]
            if open_rows:
                raise shelf.Refused("not yet: these are approved and neither done nor told of: %s. Carry them out, or mark each with mission do=row and say why not" % ", ".join("%s %s" % (r["id"], r["name"]) for r in open_rows[:20]))
            self._nothing_left()                    # before it is called done: whoever sees that finds nothing asked any more
            for s in n["stages"]:
                if s["state"] in ("going", "yours", "waiting"):
                    s["state"] = "done" if s["state"] != "waiting" or s["key"] == "report" else "skipped"
            n.update(state="done", note="", summary=summary.strip()[:8000])
            self._say("done", "The job is done.")
            self._keep()
        name = ""
        try:
            name = self.agent.shelf.write("%s %s.md" % ("AI conversion" if n["kind"] == "convert" else "Demaster with an agent", time.strftime("%Y-%m-%d %H-%M")), self.report())["name"]
            n["file"] = name
        except (shelf.Refused, OSError) as e:
            log.warn("the report could not be written: %s", e)
        with self._lock:
            self._keep()
        self._record("mission done", what=n["title"], done=[r["name"] for r in n["rows"] if r["state"] == "done"])
        log.info("the agent's job is done: %s", n["title"])
        return "The job is done%s. End your answer with a line or two for the owner." % (", and its report is kept as “%s”" % name if name else "")

    def report(self) -> str:
        """The job as a text to keep: what was done, what was not, and what is left to the owner."""
        n, clean = self.now, self.agent.clean()
        titles = {"remove": "Taken out", "add": "Added", "tool": "Tools run", "setting": "Settings", "todo": "For you to do"}
        out = ["# " + n["title"], "", "%s, profile “%s”%s" % (n["when"].replace("T", " "), n["profile"], "; your own, “%s”, is as it was" % n["profile_was"] if n["profile_was"] else ""), "", n["summary"], ""]
        for do in DO:
            rows = [r for r in n["rows"] if r["do"] == do and r["approved"] is not None]
            if rows:
                out += ["## " + titles[do], ""]
                out += ["- %s **%s**%s%s" % ({"done": "✓", "failed": "✗", "skipped": "–"}.get(r["state"], "•"), r["name"], ": " + (r["note"] or r["why"]) if r["note"] or r["why"] else "",
                                            " (%s)" % r["source"] if r["source"] else "") for r in rows] + [""]
        out += ["## How it went", ""] + ["- %s %s" % (x["t"], x["text"]) for x in n["report"]]
        return clean.text("\n".join(out) + "\n")

    # --- as the page and Claude see it --------------------------------------------------------------------------------------

    def brief(self) -> dict:
        """For the page's round."""
        n = self.now
        now = n["state"] if n is not None else ""
        if now in ("working", "yours"):                 # as it is at this moment
            now = "yours" if self._asked() or self._pressing() and not self.talk.going else "working" if self.talk.going or self._working() else now
        return {"rev": self.rev, "speaker": self.talk.speaker(), "state": now, "kind": n["kind"] if n is not None else "", "title": n["title"] if n is not None else "",
                "stage": next((s["title"] for s in n["stages"] if s["state"] in ("going", "yours")), "") if n is not None else "", "press": sum(r["state"] == "press" for r in self.agent.getting.waiting())}

    def public(self, after: int = 0) -> dict:
        self.follow()
        on = self.talk.allowed(self.talk.kind)
        cmd, why = self.talk.found() if on else ([], "")
        with self._lock:
            n = self.now
            return {**self.brief(), "now": dict(n) if n is not None else None, "past": self.past(), "on": on, "ready": bool(cmd), "why": why, "changes": self.api.changes is not None,
                    "modlist": self.api.status == "ready", "profile": self.api.profile or "", "work": self.agent.works.public(), "asks": self.agent.asks.public(),
                    "fetches": self.agent.getting.public(), "talk": {"going": self.talk.going, "rev": self.talk.rev, "epoch": self.talk.epoch, **self.talk.chooser(),
                                                                      "rows": [r for r in self.talk.rows if r["rev"] > after]}}

    def told(self, offset: int = 0) -> dict:
        """The job as Claude reads it; the plan from a row on, `TOLD` of them."""
        n = self.need()
        by = {True: "approved", False: "left out", None: "not shown to the owner yet"}
        return {"job": n["title"], "state": n["state"], "options": {k: v for k, v in n["options"].items() if v != ""}, **({"mods": n["mods"]} if n["mods"] else {}), "profile": n["profile"],
                **({"game_settings": "the game's .ini files are shared with the owner's own profile: let no tool write them, and say so where one wants to"} if n.get("ini_shared") else {}),
                "stages": ["%s: %s%s" % (s["key"], s["state"], " (%s)" % s["note"] if s["note"] else "") for s in n["stages"]],
                "plan": ["%s %s %s | %s, %s%s%s" % (r["id"], r["do"], r["name"], by[r["approved"]], r["state"], " | " + r["source"] if r["source"] else "", " | " + r["note"] if r["note"] else "") for r in n["rows"][offset:offset + TOLD]], **({"rows_in_all": len(n["rows"]), "more": "offset=%d" % (offset + TOLD)} if len(n["rows"]) > offset + TOLD else {}),
                "last_told": ["%s %s" % (x["t"][-5:], x["text"]) for x in n["report"][-12:]]}

    def close(self) -> None:
        """ModTrap closes."""
        with self._lock:
            if self.going() and self.now["state"] != "paused":
                self.now.update(state="paused", note="ModTrap was closed while this was going. Press “Go on”.")
                self._keep()
        self.talk.close()


__all__ = ["Missions", "STAGES", "TITLES", "Talk"]
