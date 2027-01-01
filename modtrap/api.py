"""ModTrap's endpoints (DESIGN§4). Version 0.1 reads only: the instance, its mods, its plugins and what depends on
what. Nothing here writes to an instance; the one thing saved is the chosen folder, in ModTrap's own settings."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path
from typing import Callable

import tempfile
import urllib.parse

from . import (NAME, VERSION, adding, browse, dryrun, fomod, instance, locate, logbook, model, paths, plugin, records,
               savelog, sessions, steps, toolrun, tools, unpack)
from . import console, downloads, dupes, evaluate, loadcheck, modcols, modweb, plugingroups, process, toolcheck, selfupdate, startlink, tabback, updater, updating, version
from . import updates as updates_mod
from . import agent as agent_mod, crashlogs, crashpage, gamelogs, gamever, judged, mo2plugin, places, seen
from .server import Bad


def probejob_steps() -> tuple:
    from . import probejob                     # imported late: nothing of the probe is loaded for looking only
    return probejob.STEPS

log = logbook.get("app")


class HeaderCache:
    """Plugin headers by path, size and time: a rescan re-reads only the plugins that changed."""

    def __init__(self) -> None:
        self._seen: dict[str, tuple[int, int, object]] = {}
        self.read_count = 0
        self.touched: set[str] = set()

    def load(self, path: Path) -> None:
        """Headers kept from an earlier run of ModTrap: a start then re-reads only the plugins that changed."""
        try:
            with open(path, "rb") as f:
                data = json.loads(f.read(64 * 1024 * 1024).decode("utf-8"))
            for key, (size, mtime, ok, flags, author, description, masters) in data.items():
                got: object = (plugin.Header(flags, author, description, tuple(masters)) if ok
                               else plugin.Unreadable(str(description)))
                self._seen.setdefault(key, (int(size), int(mtime), got))
        except (OSError, ValueError, TypeError):
            return

    def save(self, path: Path) -> None:
        out = {}
        for key in self.touched:
            size, mtime, got = self._seen[key]
            if isinstance(got, plugin.Header):
                out[key] = [size, mtime, True, got.flags, got.author, got.description, list(got.masters)]
            else:
                out[key] = [size, mtime, False, 0, "", str(got), []]
        paths.write_atomic(path, json.dumps(out, ensure_ascii=False).encode("utf-8"))

    def read(self, path: Path) -> plugin.Header:
        try:
            st = path.stat()
        except OSError as e:
            raise plugin.Unreadable("the file could not be opened (%s)" % type(e).__name__) from None
        key = str(path)
        self.touched.add(key)
        hit = self._seen.get(key)
        if hit and hit[0] == st.st_size and hit[1] == st.st_mtime_ns:
            got = hit[2]
        else:
            self.read_count += 1
            try:
                got = plugin.read(path)
            except plugin.Unreadable as e:
                got = e
            self._seen[key] = (st.st_size, st.st_mtime_ns, got)
        if isinstance(got, plugin.Unreadable):
            raise got
        return got  # type: ignore[return-value]


# What starts something through MO2's command line. MO2 hands such a command to a MO2 that is already open,
# whichever modlist that one is for (MO01§9): with another modlist's MO2 open it would go to the wrong one (WHY§77).
LAUNCHES_MO2 = frozenset(("/api/dryrun/start", "/api/records/start", "/api/toolcheck/start", "/api/tool/start", "/api/demaster/start",
                          "/api/probe/start", "/api/mo2/open"))
# The page's one waiting question (MT101): how long it is held at most, how often ModTrap looks meanwhile, and what
# else of the page's own regular questions it may cover (each only reads).
MO2_LOG_KEPT = 96 * 1024               # the last part of MO2's own log kept after a message of its was closed (MT92)
WAIT_LONGEST = 25.0
WAIT_LOOK = 2.0
WAIT_ALSO_GET = frozenset(("/api/history", "/api/updater", "/api/home", "/api/crashes/mark"))
WAIT_ALSO_POST = frozenset(("/api/steps", "/api/add/status"))
STALE_MO2_WAIT = 60.0                 # seconds a MO2 of ModTrap's own last run is given to go before a new run is refused
STALE_MO2 = ("The MO2 that ModTrap started for its last run is still open, and MO2 would hand a new command to it. If it "
             "shows a message, press OK there; if xEdit or a tool it started is still open, close that. Then press again: "
             "nothing was started and nothing was changed.")
OTHER_MO2 = ("Another Mod Organizer is open, for another modlist. MO2 hands every command to the MO2 that is already "
             "open, so ModTrap's would go to the wrong modlist. Close that MO2: ModTrap then goes on.")

# The owner's settings (DESIGN§19): name -> default. Kept in ModTrap's own folder, for every session.
INSTALLED_SHOWN = 200                # installs listed on the Installed tab, the newest (MT81)
STAGED_KEPT = 50                     # ModTrap's unpacked copies of installed mods that are kept, the newest (MT81)
SETTINGS = {
    "auto_go": False,          # after the dry run, go ahead without asking when the plan leaves nothing to the owner
    "close_mo2": False,        # close this modlist's MO2 without asking when a step needs it closed
    "open_mo2_after": False,   # start MO2 again once a demaster is in place
    "follow": True,            # show the Process tab when a demaster starts
    "script_props": True,      # take script properties that point at the mod out (MT4); off: they are left to the owner
    "conditions_out": True,    # take a condition that tests a thing of the mod out of a plugin that stays (MT99); off: asked, by a button (MT96)
    "retire_copies": True,     # after a tool's run, take ModTrap's own copy of a plugin the tool made anew out of the way
    "auto_tools": False,       # after the demaster, start the tools that are to run again, one after another
    "tools_self": True,        # a tool with switches of its own to work and close by itself is started with them (WHY§84)
    "tool_versions": True,     # before the patcher framework starts: library versions its last log shows as not fitting are set right (MT27)
    "tool_prebuild": True,     # and patchers its last log shows as not built are built outside MO2 first (MT28)
    "mo2_plugin_off": True,    # the MO2 plugin MO2's log names after "Failed to run" is switched off for ModTrap's own runs (MT92)
    "mo2_leave_alone": True,   # a compiler a tool's log shows crashing inside MO2 is added to MO2's list of programs it leaves alone (MT32)
    "tidy_lists": True,        # before a tool is started, plugins without a file are taken off MO2's plugin lists (MT90)
    "settings_tidy": False,    # after a demaster, what other mods' settings files hold only for the mod is taken out where ModTrap knows what that means (MT91)
    "updates_at_launch": True, # when ModTrap starts, ask Nexus and GitHub whether mods have newer files (MT37); nothing without a key or a GitHub mod
    "updates_go": False,       # a newer file that is here is added without asking, when its plan leaves nothing to the owner (MT43)
    "update_removes_old": False,   # after an update, the older version is uninstalled too: moved aside whole, put back by a Revert (MT82)
    "site_window": False,      # a site's page for a download opens in a small window of its own, not a tab (MT46, MT47)
    "site_window_closes": True,    # that tab or window stays tied to ModTrap's tab, so that ModTrap can close it (MT48, WHY§111)
    "downloads_move": True,    # a mod's download in the browser's folder is moved into ModTrap's own downloads folder, not copied (MT50)
    "stay_on_tab": True,       # when a site's page is opened in a new tab, the browser is taken back to ModTrap's tab (MT52)
    "manual_placement": False, # a new mod is always placed by hand: "Install mod" asks for its place on the Mods tab (MT53)
    "install_on_drop": True,   # a dropped mod is installed as soon as it is unpacked and read, with no further press (MT54; off: MT55; on again: MT81)
    "ask_name": True,          # a mod's name is asked at every install and update, with ModTrap's own as what is offered (MT67)
    "quit_with_page": True,    # ModTrap closes when its page is closed, with nothing in hand (MT64)
    "start_from_page": True,   # a link of ModTrap's own kind starts ModTrap.exe, so that a page brought back can start it (MT64)
    "console_window": False,   # ModTrap's own console window is shown, minimised; off: it is hidden, its lines being on the page (MT63)
    "agent_on": False,         # an agent may use ModTrap's tools: the Chat tab, and the owner's own Claude Code window (MT111)
    "agent_claude": True,      # with those switched on: Claude Code may read what they give, so that it goes to Anthropic (MT111, MT137)
    "agent_google": False,     # and so may Antigravity, so that it goes to Google: asked for on its own (MT137)
    "agent_web": False,        # and may search the web while it answers on the Chat tab, or carries out a job (MT111)
    "agent_demaster": False,   # "Demaster Selected" gives the demaster to the agent, as a job of its own (MT133)
    "mod_pictures": True,      # a mod's pop-up shows the picture its page opens with, fetched from its site (MT62)
}

NEEDS_SAME_VERSION = frozenset(("/api/dryrun/start", "/api/records/start", "/api/toolcheck/start", "/api/tool/start", "/api/demaster/start",
                                "/api/demaster/install", "/api/add/run", "/api/probe/start", "/api/updater/start", "/api/updater/queue"))


def _tally(findings: list[dict]) -> dict[str, int]:
    """How many findings of each level, for a line in the log."""
    words = {"bad": "likely fault(s)", "warn": "worth a look", "info": "note(s)", "good": "fine"}
    out: dict[str, int] = {}
    for f in findings:
        out[words[f["level"]]] = out.get(words[f["level"]], 0) + 1
    return out


def _open_folder(path: Path) -> None:
    """Shows a folder in Windows' file manager, as a double click on it does."""
    start = getattr(os, "startfile", None)
    if start is None:
        raise OSError("a folder can be shown this way on Windows only")
    start(str(path))


COPIES = "copies.json"                # the profiles ModTrap made as copies, by modlist (MT129)


class Api:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache = HeaderCache()
        self.status = "none"            # none, reading, ready, error
        self.message = ""
        self.folder = ""
        self.profile = ""
        self.model: model.Model | None = None
        self._run = 0
        self._lists: dict[str, tuple[object, dict]] = {}
        self._deep: dict[tuple, dict | None] = {}     # steps.look_deeper by (reading, mods); None while going
        self._check_memo: dict[str, dict] = {}        # finished tool checks as read from their folders, by folder name
        self._adding: dict[tuple, dict | None] = {}   # adding.analyse by (reading, mods); None while going
        self._making_tools = 0                        # readings of what the tools made that are going (WHY§92)
        self._scanning = 0                            # looks through the modlist's settings files that are going (WHY§98)
        self.updating = updating.Updating(VERSION)    # the update check (MT37): reads and asks, changes nothing
        self.updater = updater.Updater(self)          # the Updater (MT50): one press takes a mod to its newer version
        self._installed: tuple[object, dict] | None = None    # adding.installed_from of the current reading
        self._staged: dict[str, dict] = {}            # archives taken in, unpacked in the session's folder, by id
        self._other: dict | None = None               # another modlist, read to transfer mods from it (MT89)
        self._other_run = 0
        self.seven_zip: Path | None = None            # replaced in tests; else the owner's own 7-Zip is looked for
        self.argv: list[str] = []                     # what this ModTrap was started with, for starting itself again (MT58)
        self.port = 0                                 # the port its page is on
        self.own_console = False                      # the console it writes to is its own, and may be hidden (MT63)
        self._modcols: dict = {"for": None, "info": None, "conflicts": None, "state": "idle", "progress": (0, 0), "error": ""}     # MO2's own columns (MT70)
        self._mod_files: dict = {}                    # each mod's list of files, kept while its folder looks the same from above
        self._wanted_names: dict[str, str] = {}       # the mod being updated, folded -> the name the owner gave its newer version (MT67)
        self._listscan: dict = {"for": None, "quick": None, "deep": None, "state": "idle", "progress": (0, 0), "error": ""}      # MT65
        self.job: dryrun.Job | None = None
        self.launcher = dryrun.launch          # replaced in tests
        self.running = dryrun.image_running
        self.program_paths = dryrun.winauto.running_paths     # which MO2 is running (WHY§58); replaced in tests
        self.ask_close = dryrun.winauto.ask_to_close          # asks this modlist's MO2 to close; replaced in tests
        self._mo2_seen: tuple[float, dict] = (0.0, {})
        self._mo2_ours = False                  # the MO2 that is running was started by ModTrap for a run (WHY§67)
        self._code_seen: tuple[float, dict | None] = (0.0, None)
        self._no_wait = threading.Event()       # set when ModTrap closes: a page's waiting question is answered at once
        self._waits: dict[str, object] = {}     # a page's mark -> its waiting question that stands (MT101)
        self.poll = 1.0
        self.store = sessions.Store()
        self.agent = agent_mod.Agent(self)      # ModTrap's tools for the agents (MT111)
        self._read_at = 0.0                     # when the open modlist was last read, for the Home page (MT121)
        self._home_newer: tuple | None = None   # (the model, the scan and the added mods it was counted for, the count)
        self._crash_page: tuple | None = None   # (its mark, what the Crashes page was told last) (MT122)
        self._chat = None                       # the Chat tab, made when it is first asked for
        self._missions = None                   # the long jobs Claude is given (MT129), made when first asked for
        self.session: sessions.Session | None = None
        self.log_epoch = 0                     # goes up when the log is replaced: the page then reads it afresh
        self.on_quit: Callable[[], None] | None = None
        self.changes = None                    # the endpoints that change a modlist; None: switched off (WHY§44)
        self.tooljob: toolrun.ToolJob | None = None
        self.recjob: records.Job | None = None
        self.checkjob: toolcheck.Job | None = None      # the tool check through xEdit (MT23)
        self.saver = savelog.SaveJob()         # "Save this session" (WHY§48)
        self.closer = dryrun.close_program     # asks xEdit to close after a script (XE01§11); replaced in tests
        self.opener = _open_folder              # shows a folder in Windows' file manager (MT88); replaced in tests
        self.dismiss = dryrun.winauto.close_message   # closes a message MO2 stops at after a run (MO01§9); replaced in tests
        self._mo2_said_at = float("-inf")       # when MO2's own log was last kept for a message closed (MT92); not 0, which is when the PC started
        dryrun.winauto.on_message_closed[:] = [self.mo2_message_closed]
        self.direct_launcher = dryrun.launch   # starts a program by itself, outside MO2 (WHY§90); replaced in tests
        self.button_presser = toolrun.press_button      # presses a tool's own run button (WHY§93); replaced in tests
        self.press_times = (toolrun.PRESS_AFTER, toolrun.PRESS_EVERY, toolrun.PRESS_LIMIT, toolrun.PRESS_AGAIN, toolrun.CLOSE_AFTER)
        self.prebuild_times: dict = {}         # shorter waits, in tests
        self.presser = dryrun.winauto.press_module_selection_ok   # presses OK in xEdit's module selection (XE01§13)

    # --- sessions (MT20, WHY§33) -----------------------------------------------------------------------------------

    def _log_file(self, s: sessions.Session) -> Path:
        return self.store.dir(s.id) / "log.json"

    def save_log(self) -> None:
        """The session's log, written to its folder (the lines are already masked)."""
        s = self.session
        if s is None:
            return
        try:
            paths.write_atomic(self._log_file(s), json.dumps(logbook.dump(), ensure_ascii=False).encode("utf-8"))
        except OSError as e:
            log.warn("the session's log could not be saved: %s", logbook.why(e))

    def _enter(self, s: sessions.Session) -> None:
        """Makes `s` the session in use: the last one's log is saved, this one's log and last job come back."""
        prev = self.session
        if prev is not None and prev.id == s.id:
            self.session = s
            return
        self.save_log()
        lines: list = []
        try:
            with open(self._log_file(s), "rb") as f:
                lines = json.loads(f.read(64 * 1024 * 1024).decode("utf-8"))
        except (OSError, ValueError):
            pass
        logbook.load(lines if isinstance(lines, list) else [])
        self.log_epoch += 1
        self.session = s
        self._load_staged()
        self.job = None
        if s.last_job:
            d = self.store.dir(s.id) / "jobs" / s.last_job
            if d.is_dir():
                self.job = dryrun.PastJob(d)
        settings = paths.load_settings()
        settings["session"] = s.id
        try:
            paths.save_settings(settings)
        except OSError:
            pass

    def restore(self) -> bool:
        """At start: the session ModTrap was closed in, with its modlist read again. False when there is none."""
        sid = paths.load_settings().get("session")
        if not isinstance(sid, str) or not sid:
            return False
        try:
            s = self.store.get(sid)
        except sessions.Refused:
            return False
        self.open(s.folder, s.profile or None, session=s)
        return True

    def _session_or_bad(self, sid: object) -> sessions.Session:
        if sid is None and self.session is not None:
            return self.session
        if not isinstance(sid, str):
            raise Bad("no session was named")
        try:
            return self.store.get(sid)
        except sessions.Refused as e:
            raise Bad(str(e)) from None

    def session_switch(self, body: dict) -> dict:
        s = self._session_or_bad(body.get("id"))
        if self._busy():
            raise Bad("a dry run is going; switch sessions when it has ended")
        cur = self.session
        if cur is not None and cur.key == s.key and self.status == "ready" and (s.profile or self.profile) == self.profile:
            self._enter(s)                      # the same modlist is already read
            log.info("switched to session '%s'", s.name)
        else:
            self.open(s.folder, s.profile or None, session=s)
        return {"status": self.status}

    def session_new(self) -> dict:
        """Another session on the modlist that is open. It waits until the session holding the modlist is finished."""
        cur = self.session
        if cur is None:
            raise Bad("open a modlist first")
        if self._busy():
            raise Bad("a dry run is going; start a new session when it has ended")
        try:
            s = self.store.create(cur.folder, self.profile)
        except sessions.Refused as e:
            raise Bad(str(e)) from None
        self._enter(s)
        log.info("new session '%s' on <modlist>%s", s.name,
                 ": it waits until the session holding this modlist is finished" if s.status == sessions.WAITING else "")
        return {"id": s.id, "status": s.status}

    def session_rename(self, body: dict) -> dict:
        s = self._session_or_bad(body.get("id"))
        name = body.get("name")
        if not isinstance(name, str):
            raise Bad("a session needs a name", "name")
        try:
            s = self.store.rename(s.id, name)
        except sessions.Refused as e:
            raise Bad(str(e), "name") from None
        if self.session is not None and self.session.id == s.id:
            self.session = s
        return {"id": s.id, "name": s.name}

    def session_finish(self, body: dict) -> dict:
        """Finishing a session frees its modlist for the session that waits for it. First the check that it is
        safe: nothing of this session may still be going. (When ModTrap can demaster, every step of the session's
        jobs must also be done and the modlist's health check clean: DESIGN§14.)"""
        s = self._session_or_bad(body.get("id"))
        mine = self.session is not None and self.session.id == s.id
        if mine and self._busy():
            raise Bad("this session's dry run is still going: let it end, or stop it, before finishing the session")
        try:
            done, nxt = self.store.finish(s.id)
        except sessions.Refused as e:
            raise Bad(str(e)) from None
        log.info("session '%s' is finished: nothing of it was still going", done.name)
        if nxt is not None:
            log.info("session '%s' now holds the modlist and is unlocked", nxt.name)
        if mine:
            self.session = done
            if nxt is not None:
                self._enter(nxt)
        elif self.session is not None and nxt is not None and self.session.id == nxt.id:
            self.session = nxt
        self.save_log()
        return {"finished": done.id, "unlocked": nxt.id if nxt else None}

    def session_ui(self, body: dict) -> dict:
        """What a session remembers of the page. The page says whose it is: another modlist may have been opened since (WHY§195)."""
        ui = body.get("ui")
        if self.session is None or not isinstance(ui, dict):
            raise Bad("there is no session to remember that for")
        sid = body.get("session") or self.session.id
        if not isinstance(sid, str):
            raise Bad("that is not a session")
        try:
            self.store.set_ui(sid, ui)
        except sessions.Refused as e:
            raise Bad(str(e)) from None
        if sid != self.session.id:
            return {"saved": True}
        self.session.ui = ui
        self.save_log()                 # kept up to date as the owner works, in case the window is simply closed
        return {"saved": True}

    def quit(self, body: dict) -> tuple[dict, Callable[[], None] | None]:
        if self._busy() and body.get("force") is not True:
            raise Bad("a dry run is going. Quitting now leaves xEdit open for you to close (it changes nothing), and "
                      "the dry run's outcome is not kept.")
        if self._busy() and self.job is not None:
            self.job.stop()
        log.info("ModTrap is closing; the session is saved")
        if self._chat is not None:
            self._chat.close()
        if self._missions is not None:
            self._missions.close()
        self.agent.asks.stop()
        self.save_log()
        self._no_wait.set()
        return {"quit": True}, self.on_quit

    def in_hand(self) -> str:
        """What ModTrap is in the middle of that must not be left, or "" when it could close now."""
        if self._busy():
            return "a dry run"
        if self.changes is not None and self.changes.busy():
            return "a change to the modlist"
        if self.tooljob is not None and self.tooljob.state in ("starting", "preparing", "running"):
            return "a tool's run"
        if self._listscan["state"] == "going":
            return "a scan of the modlist"
        if self._chat is not None and self._chat.going:
            return "an answer of the agent's"
        if self._missions is not None and (self._missions.talk.going or self.agent.works.going()):
            return "a job of the agent's"
        try:
            work = self.working()
        except Exception:
            work = []
        return work[0]["text"] if work else ""

    def left_alone(self, why: str) -> Callable[[], None] | None:
        """ModTrap's page is gone (MT64): with nothing in hand and the setting on, this ModTrap saves and closes.
        Returns what to do after, or None while it stays."""
        if not self.settings().get("quit_with_page", True) or self.in_hand():
            return None
        log.info("%s: ModTrap saves its session and closes. Started again, it is back where it was", why[:1].upper() + why[1:])
        return self.quit({})[1]

    # --- the agents: the Chat tab and the tools (MT111, DESIGN§63) ------------------------------------------------------

    @property
    def chat(self):
        with self._lock:
            if self._chat is None:
                from . import chat
                self._chat = chat.Chat(self, self.agent)
            return self._chat

    @property
    def missions(self):
        with self._lock:
            if self._missions is None:
                from . import mission
                self._missions = mission.Missions(self, self.agent)
            return self._missions

    def asks_do(self, what: str, body: dict) -> dict:
        """The owner's answer to what Claude asks, from whatever page is open (MT131)."""
        if what == "answer":
            self.agent.asks.answer(body.get("id"), body.get("picked"), body.get("words"))
        elif what == "allow":
            self.agent.asks.decide(body.get("id"), body.get("allow"))
        else:
            raise Bad("that is not something an ask takes")
        return {"asks": self.agent.asks.public()}

    # --- a profile made as a copy of the owner's (MT129, DESIGN§80) -------------------------------------------------------------

    def _copies(self) -> dict[str, str]:
        """{a profile ModTrap made, folded: the one it was made from}, of the open modlist. Kept for the modlist and not for the
        session: another session on it must know too which profile shares its mods with the owner's own."""
        try:
            got = json.loads((paths.home() / COPIES).read_text(encoding="utf-8")).get(sessions.modlist_key(self.folder)) if self.folder else None
            return {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else {}
        except (OSError, ValueError, AttributeError):
            return {}

    def in_copy(self) -> bool:
        m = self.model
        return m is not None and instance.fold(m.instance.profile) in self._copies()

    def copy_profile(self, name: str) -> None:
        """Copies the open profile under a new name and goes over to the copy, in the same session. MO2 is closed for it."""
        from . import history, profilecopy
        m = self._need()
        if self._busy():
            raise Bad("something else is going; wait for it to end")
        if self._locked():
            raise Bad(self._locked())
        self.wait_mo2_gone()
        was, folder, session = m.instance.profile, self.folder, self.session
        try:
            got = profilecopy.copy(m.instance, name, self.mo2_closed())
        except profilecopy.Refused as e:
            raise Bad(str(e)) from None
        try:
            every = json.loads((paths.home() / COPIES).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            every = {}
        every = every if isinstance(every, dict) else {}
        every[sessions.modlist_key(folder)] = {**self._copies(), instance.fold(name): was}
        paths.write_atomic(paths.home() / COPIES, (json.dumps(every, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
        home = self.store.dir(session.id)
        history.History(home).add("profile copied", profile=name, was=was, files=len(got["files"]), why="for a large change that leaves the other profile as it is")
        self.open(folder, name, wait=True, session=session)
        if self.status != "ready" or self.profile != name:
            raise Bad("the copy “%s” was made, but it could not be read: %s" % (name, self.message or "choose it at the top of the page"))

    def shared_with(self, mod: str) -> list[str]:
        """The other profiles that use a mod of a profile ModTrap made as a copy. Such a mod's files are not changed for the copy."""
        from . import program
        return program.others(self.model.instance, mod) if self.in_copy() else []

    def _holds_output(self, m, tool: str) -> tuple[list, list[str]]:
        """Where what this tool made lies now: (the enabled mods, the plugins of its in Overwrite). By the plugins that bear its
        marks, and by a mod's name that says both the tool and that it is an output."""
        memo: dict = {}
        words = [w for t in tools.load() if t["tool"] == tool for w in t.get("executables", []) if "." not in w]
        mine = [r for r in m.plugins.values() if r.source and any(e.tool == tool for e in adding.generated(m, r, memo))]
        names = {instance.fold(r.source) for r in mine}
        return ([x for x in sorted(m.instance.mods, key=lambda x: -x.priority) if x.kind == "mod" and x.enabled and x.folder is not None
                 and (instance.fold(x.name) in names or "output" in x.name.lower() and any(w in x.name.lower() for w in words))],
                [r.name for r in mine if r.source == instance.OVERWRITE])

    def own_output(self, title: str) -> str:
        """A tool that is to run for a copied profile gets a mod of its own for its new files, where what it made so far is another
        profile's too: a tool writes into the file that is there, wherever that lies, so it would write over what was built for
        that profile (MT135, WHY§199). The new mod stands right above the shared one, which is off in this profile, and begins
        with a copy of its plugins, so that they keep their places and stay active. What was done, in words; "" where nothing
        had to be."""
        from . import program
        m = self._need()
        inst = m.instance
        exe = next((e for e in inst.executables if e.title == title), None)
        if exe is None or not self.in_copy():
            return ""
        tool, kind = tools.of_executable(exe.title, exe.binary)
        # One that MO2 keeps an output for, and the patchers and generators ModTrap knows. Not an editor, nor the game.
        if kind == "editor" or kind == "tool" and not inst.output_mods.get(title):
            return ""
        mapped = inst.mod(inst.output_mods.get(title, "")) if inst.output_mods.get(title) else None
        held, loose = self._holds_output(m, tool)
        shared = [x for x in dict.fromkeys(([mapped] if mapped is not None and mapped.enabled else []) + held) if program.others(inst, x.name)]
        was = self._copies()[instance.fold(inst.profile)]
        if loose:
            raise Bad("%s, which “%s” made, lies in MO2's Overwrite, which all your profiles share: it would be written over. In MO2, right-click Overwrite and choose “Create Mod…” first" % (", ".join(loose[:3]), title))
        if mapped is not None and mapped.enabled and not shared:
            return ""                                           # it has its own
        if self.changes is None:
            raise Bad("“%s” would write over what your other profile uses, and this ModTrap may not change the modlist" % title)
        self.wait_mo2_gone()
        if self.mo2_closed() is not True:
            raise Bad("close MO2 first: “%s” needs an output of its own in this profile, so that it does not write over what your profile “%s” uses" % (title, was))
        had = shared[0] if shared else None
        rec = self._new_staged("%s.zip" % title, "output", updates=had.name if had is not None else "")
        root = Path(rec["dir"]) / "files"
        root.mkdir()
        plugins: dict[str, Path] = {}
        for x in shared:                                        # the highest first: its file is the one in force
            for n in x.plugins:
                if (x.folder / n).is_file():
                    plugins.setdefault(instance.fold(n), x.folder / n)
        for p in plugins.values():
            shutil.copy2(p, root / p.name)
        if not plugins:
            (root / "ModTrap.txt").write_text("The new files of “%s” for the profile “%s” go here. Made by ModTrap.\n" % (title, inst.profile), encoding="utf-8")
        name = self._free_name("%s - %s" % (had.name if had is not None else title + " output", inst.profile), self._names_taken(rec))
        rec.update(state="ready", root=str(root), name=name, named=True, meta={}, version="", files=max(1, len(plugins)), kind="folder", already=[])
        self._save_staged(rec)
        settings_file = inst.profiles_dir / inst.profile / "settings.ini"
        before = settings_file.read_bytes() if settings_file.is_file() else None
        try:
            program.own_output(inst, title, name, self.mo2_closed(), self.store.dir(self.session.id) / "settings-kept")
            body = {"mods": [], "staged": [rec["id"]], "before": "" if had is not None else adding.LAST}
            end = time.monotonic() + 120
            while self.add(body).get("looking") and time.monotonic() < end:
                time.sleep(0.1)
            self.changes.run(body)
            self._read_through()
            if len(shared) > 1:
                self.changes.list_set({"mods": [x.name for x in shared[1:]], "on": False, "sure": True})
                self._read_through()
            left = [x.name for x in self._holds_output(self._need(), tool)[0] if program.others(self._need().instance, x.name)]
            if left:
                raise Bad("%s is still on here" % ", ".join("“%s”" % n for n in left))
        except Exception as e:
            if inst.mod(name) is None and not (inst.mods_dir / name).exists():          # the mod was not made: nothing may point to it
                if before is not None:
                    paths.write_atomic(settings_file, before)
                elif settings_file.is_file():
                    settings_file.unlink()
            raise Bad("“%s” could not be given an output of its own, so it was not started: %s" % (title, e if isinstance(e, (Bad, program.Refused)) else logbook.why(e))) from None
        said = "“%s” writes to “%s” in this profile%s" % (title, name, ": %s %s your other profile's too, and stays as it is" % (", ".join("“%s”" % x.name for x in shared), "is" if len(shared) == 1 else "are") if shared else "")
        log.info("%s", said)
        return said

    def _read_through(self, seconds: float = 300.0) -> None:
        """Waits until the modlist is read again, and what ModTrap looks at beside that has ended."""
        end = time.monotonic() + seconds
        while (self.status == "reading" or self.working()) and time.monotonic() < end:
            time.sleep(0.1)
        if self.status != "ready":
            raise Bad("the modlist could not be read again")

    def agent_call(self, body: dict, gone: Callable[[], bool] | None = None) -> dict:
        return self.agent.call(body, gone)

    def handover(self) -> tuple[dict, Callable[[], None] | None]:
        """Another start of ModTrap on this PC takes over (WHY§68): this one saves and closes, unless it is in the
        middle of something."""
        if self._busy() or (self.changes is not None and self.changes.busy()) or \
                (self.tooljob is not None and self.tooljob.state in ("starting", "preparing", "running")):
            raise Bad("in the middle of a job")
        log.info("ModTrap was started again on this PC: this one (%s) saves its session and closes", VERSION)
        answer, after = self.quit({})
        return dict(answer, version=VERSION), after

    def start_link(self, on: bool) -> None:
        """The link that starts ModTrap (MT64): entered for this Windows account, or taken out again."""
        root = selfupdate.package_root()
        exe = root / "ModTrap.exe" if root is not None else None
        if exe is None or not exe.is_file():
            return                                  # run from its source folder: there is no program to point a link at
        try:
            if on and startlink.enter(exe):
                log.info("links of the kind “%s:” now start this ModTrap, for this Windows account (Settings: “Let ModTrap's page start ModTrap”)", startlink.SCHEME)
            elif not on and startlink.remove(exe):
                log.info("links of the kind “%s:” no longer start ModTrap: the entry for this Windows account was taken out", startlink.SCHEME)
        except OSError as e:
            log.warn("the link that starts ModTrap could not be %s: %s", "entered" if on else "taken out", logbook.why(e))

    def _locked(self) -> str:
        """Why the session in use may not start a job, or "" when it may."""
        s = self.session
        if s is None:
            return ""
        if s.status == sessions.FINISHED:
            return "this session is finished: it can be looked at, but work goes on in a new session"
        if s.status == sessions.WAITING:
            holder = self.store.holder(s.folder)
            return ("this session is waiting: session “%s” still holds this modlist. Finish that one first; two "
                    "sessions working on one modlist would trip over each other" % (holder.name if holder else "another"))
        return ""

    # --- reading an instance, off the request thread ---------------------------------------------------------------

    def open(self, folder: str, profile: str | None = None, wait: bool = False,
             session: sessions.Session | None = None) -> None:
        """Reads the modlist in `folder`. With `session`, into that session; otherwise into the session that holds
        this modlist, or a new one (MT20)."""
        folder = folder.strip().strip('"')
        if not folder:
            raise Bad("give the modlist's folder", "folder")
        if self._busy():
            raise Bad("a dry run is going; open another modlist when it has ended")
        with self._lock:
            self._run += 1
            run = self._run
            self.status, self.message, self.folder, self.profile = "reading", "", folder, profile or ""
        t = threading.Thread(target=self._read, args=(run, folder, profile, session), name="read-instance", daemon=True)
        t.start()
        if wait:
            t.join()

    def _cache_file(self, folder: str) -> Path:
        key = hashlib.sha256(sessions.modlist_key(folder).encode("utf-8")).hexdigest()[:20]
        return paths.home() / "cache" / ("headers-%s.json" % key)

    def _read(self, run: int, folder: str, profile: str | None, session: sessions.Session | None = None) -> None:
        logbook.set_masks({"<modlist>": folder, "<modtrap>": str(paths.home())})
        log.info("reading the modlist in <modlist>")
        try:
            inst = instance.load(Path(folder), profile)
            logbook.set_masks({"<modlist>": folder, "<game>": str(inst.game_dir) if inst.game_dir else None,
                               "<mods>": str(inst.mods_dir), "<modtrap>": str(paths.home())})
            self._cache.touched = set()
            self._cache.load(self._cache_file(folder))
            before = self._cache.read_count
            m = model.build(inst, read=self._cache.read)
        except instance.Unusable as e:
            log.warn("the folder cannot be read: %s", str(e))
            with self._lock:
                if run == self._run:
                    self.status, self.message, self.model = "error", logbook.mask(str(e)), None
            return
        except Exception as e:      # never leave the page waiting on "reading"
            log.error("reading the modlist failed: %s", logbook.why(e))
            with self._lock:
                if run == self._run:
                    self.status, self.message, self.model = "error", "reading failed: " + logbook.why(e), None
            return
        with self._lock:
            if run != self._run:
                return
        try:
            s = session or self.store.open_for(folder, inst.profile)
            new = self.session is None or self.session.id != s.id
            self._enter(s)
            if s.folder != folder or s.profile != inst.profile:
                s.folder, s.profile = folder, inst.profile
                self.store.save(s)
            if new:
                log.info("session '%s' (%s)", s.name, {"active": "it holds this modlist", "waiting": "waiting, locked",
                                                       "finished": "finished"}[s.status])
        except (sessions.Refused, OSError) as e:
            log.error("the session could not be opened: %s", str(e) if isinstance(e, sessions.Refused) else logbook.why(e))
            with self._lock:
                if run == self._run:
                    self.status, self.message, self.model = "error", "the session could not be opened", None
            return
        try:
            self._cache.save(self._cache_file(folder))
        except OSError:
            pass
        real = [x for x in inst.mods if x.kind == "mod"]
        log.info("profile '%s': %d mods (%d enabled), %d plugins, %d header(s) read, %d problem(s)",
                 inst.profile, len(real), sum(x.enabled for x in real), len(m.order),
                 self._cache.read_count - before, len(m.issues))
        for note in inst.notes:
            log.warn("%s", note)
        settings = paths.load_settings()
        recent = [r for r in settings.get("recent", []) if isinstance(r, str) and r != folder]
        settings.update({"folder": folder, "profile": inst.profile, "recent": [folder, *recent][:8]})
        try:
            paths.save_settings(settings)
        except OSError as e:
            log.warn("the chosen folder could not be remembered: %s", logbook.why(e))
        with self._lock:
            if run != self._run:
                return
            self.status, self.message, self.model, self.profile = "ready", "", m, inst.profile
            self._read_at = time.time()
        try:
            seen.note(self.store.dir(s.id), [n for n, _a in inst.load_order])       # where each plugin stands now (MT107)
        except Exception as e:
            log.warn("where each plugin stands could not be noted: %s", logbook.why(e))
        self._scan_quick(m)
        self._columns(m)
        try:
            self.updating.at_launch(m, *self._updates_for(), bool(self.settings().get("updates_at_launch")))
        except Exception as e:                                  # the update check is beside the point of reading a modlist
            log.warn("the update check at launch was passed over: %s", logbook.why(e))

    def _updates_for(self) -> tuple[str, set[str]]:
        """The modlist's key for what the update check remembers, and the mods ModTrap itself added to it."""
        added: set[str] = set()
        if self.changes is not None:
            try:
                for j in self.changes.jobs():
                    if j.get("state") == "added":
                        added |= set(j.get("mods") or [])
            except Exception:
                pass
        return sessions.modlist_key(self.folder or "."), added

    def steps_judged(self, body: dict) -> dict:
        """The owner has looked at a settings file ModTrap does not read line by line and found nothing to do, or takes
        that back (MT100). Kept by the file's path inside its mod, in ModTrap's own home: it holds for every later
        demaster. No file of the modlist is touched."""
        rel, on = body.get("file"), body.get("on")
        if not isinstance(rel, str) or not isinstance(on, bool) or not 0 < len(rel) <= 600 or ".." in rel.replace("\\", "/").split("/"):
            raise Bad("which file was not said")
        files = judged.put(rel, on)
        log.info("settings files: “%s” is %s", rel, "judged by the owner: nothing to do, now and in later demasters" if on else "to be looked at again: the owner took their word back")
        return {"judged": len(files)}

    def dryrun_decide(self, body: dict) -> dict:
        """The owner's word on a kind of condition the dry run left to them in one dependant (MT96): taken out with
        the rest, or left as it is again. Only ModTrap's own reading of the report changes; no plugin does."""
        plugin_name, key, take = body.get("plugin"), body.get("key"), body.get("take")
        if not isinstance(plugin_name, str) or not isinstance(key, str) or not isinstance(take, bool) or not 0 < len(plugin_name) <= 300 or not 0 < len(key) <= 300:
            raise Bad("what to decide did not arrive")
        job = self.job
        if job is None or getattr(job, "state", "") != "done":
            raise Bad("there is no finished dry run to decide for")
        if self.changes is not None and self.changes.dm_state in ("working", "verified"):
            raise Bad("a demaster is in hand; decide before “Demaster Selected”, or after it has ended")
        try:
            got = job.decide(plugin_name, key, take)
        except dryrun.Refused as e:
            raise Bad(str(e)) from None
        with self._lock:
            self._lists.pop("job", None)
        return got

    def page_slow(self, body: dict) -> dict:
        """What the page tells of its own stalls (WHY§159): written to the log, in numbers and ModTrap's own names
        only, at most twice a minute. It changes nothing."""
        def num(k: str, most: int) -> int:
            v = body.get(k)
            return max(0, min(most, int(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0

        def pairs(k: str, name: str) -> list[tuple[str, int]]:
            out = []
            for x in (body.get(k) if isinstance(body.get(k), list) else [])[:4]:
                if isinstance(x, list) and len(x) == 2 and isinstance(x[0], str) and re.fullmatch(name, x[0]) and isinstance(x[1], (int, float)):
                    out.append((x[0], max(0, min(10 ** 9, int(x[1])))))
            return out
        # Which browser, by family and main version, and how it tells a stall: by its own count of long frames, or
        # by the page's heartbeat where the browser has no such count (WHY§164).
        shown = body.get("browser") if isinstance(body.get("browser"), str) and re.fullmatch(r"[A-Za-z]{1,12} [0-9]{1,4}|another browser", body.get("browser")) else ""
        how = {"frames": "the browser's own count of long frames", "beats": "the page's own heartbeat"}.get(body.get("how"), "")
        if body.get("hello") is True:
            if shown and not getattr(self, "_slow_hello", False):
                self._slow_hello = True
                log.info("page: shown in %s; it has told of no stall so far%s", shown, " (told by %s)" % how if how else "")
            return {"noted": False}
        now = time.monotonic()
        frames, tab = num("frames", 100000), body.get("tab") if isinstance(body.get("tab"), str) and re.fullmatch(r"[a-z]{0,20}", body.get("tab")) else ""
        # The short stalls (WHY§170), 60 ms to 400 ms each: too short for the count below, long enough to be seen
        # as a stutter. Said at most once in five minutes: how many, how long, how far apart, and when they came:
        # with nothing done on the page (the browser's own work), while it was scrolled, after a press, in a round.
        sm = body.get("small") if isinstance(body.get("small"), dict) else {}
        noted = False

        def of(k: str, most: int) -> int:
            v = sm.get(k)
            return max(0, min(most, int(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0
        if of("n", 600) >= 4 and now - getattr(self, "_small_said", -600.0) >= 300.0:
            self._small_said = now
            n = of("n", 600)
            when = [(of(k, 600), text) for k, text in (("idle", "with nothing done on the page (the browser's own work)"), ("scroll", "while it was scrolled"),
                                                       ("press", "just after a press or a key"), ("round", "in the page's round"))]
            log.info("page: %d short stall(s) in the last minute, %d ms each on average, the longest %d ms%s; %s; the page made %d round(s) in that minute; "
                     "tab “%s”, %s element(s) on the page%s",
                     n, of("total", 10 ** 7) // n, of("worst", 1000), ", about %.1f s apart" % (of("every", 10 ** 6) / 1000) if of("every", 10 ** 6) else "",
                     ", ".join("%d %s" % x for x in when if x[0]) or "when they came was not told",
                     of("rounds", 1000), tab, format(num("nodes", 10 ** 9), ","), "; %s" % shown if shown else "")
            noted = True
        if now - getattr(self, "_slow_said", -60.0) < 30.0 or not frames:
            return {"noted": noted}
        self._slow_said = now
        by = pairs("by", r"[A-Za-z0-9_ .:$<>-]{1,48}")
        big = pairs("big", r"/api/[a-z/]{1,40}")
        log.warn("page: its drawing stood still %d time(s) in the last minute, %.1f s in all, the longest %.1f s; tab “%s”, %s element(s) on the page%s%s%s",
                 frames, num("total", 10 ** 8) / 1000, num("worst", 10 ** 8) / 1000, tab, format(num("nodes", 10 ** 9), ","),
                 "; %s%s" % (shown, ", told by %s" % how if how else "") if shown else "",
                 "; most of it in: " + ", ".join("%s (%d ms)" % x for x in by) if by else "",
                 "; answers of more than half a megabyte: " + ", ".join("%s (%s KB)" % (k, format(v, ",")) for k, v in big) if big else "")
        return {"noted": True}

    def round_mark(self, also: list) -> str:
        """A short mark of everything the page's round would be told now (MT101): the state, the job, the newest
        line of the log, and the answers to `also`, the tab's own regular questions. Two equal marks say that a
        round made now would show the page nothing it has not got."""
        st = self.state()
        # Where the page is scrolled to is the page's own word, and so is the time it was last kept (WHY§170): a
        # page that keeps its own layout is told nothing new by that.
        def own(x: object) -> object:
            return {k: v for k, v in x.items() if k not in ("ui", "updated")} if isinstance(x, dict) else x
        st["session"] = own(st.get("session"))
        st["sessions"] = [own(x) for x in st.get("sessions") or []]
        parts: list = [st, self.job_state(), logbook.lines_after(10 ** 15, limit=0)[1]]
        for path, body in also:
            try:
                parts.append(self.get(path, {})[1] if body is None else self.post(path, body)[1])
            except Exception as e:                 # what the page would be told too, and as steady as an answer
                parts.append("refused: " + type(e).__name__ + " " + str(e)[:200])
        text = json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=10).hexdigest()

    def wait(self, body: dict, longest: float = WAIT_LONGEST, look: float = WAIT_LOOK) -> dict:
        """The page's one waiting question (MT101): held until what a round would be told differs from the mark the
        page has, or `longest` seconds have passed. While nothing is going on, the page asks nothing else by the
        clock. It only reads, as the round's own questions do."""
        mark = body.get("mark")
        mark = mark if isinstance(mark, str) and len(mark) <= 64 else ""
        also = []
        got = body.get("also")
        for x in (got if isinstance(got, list) else [])[:4]:
            if not (isinstance(x, list) and len(x) == 2 and isinstance(x[0], str)):
                raise Bad("that is not one of the page's regular questions")
            if x[1] is None and x[0] in WAIT_ALSO_GET:
                also.append((x[0], None))
            elif isinstance(x[1], dict) and x[0] in WAIT_ALSO_POST:
                also.append((x[0], x[1]))
            else:
                raise Bad("that is not one of the page's regular questions")
        # A page has one waiting question at a time: a newer one of the same page ends the one before it, whose
        # answer nobody reads any more.
        page = body.get("page") if isinstance(body.get("page"), str) and re.fullmatch(r"[A-Za-z0-9_-]{6,40}", body.get("page")) else ""
        mine = object()
        if page:
            if len(self._waits) > 64:
                self._waits.clear()
            self._waits[page] = mine
        end = time.monotonic() + max(0.0, longest)
        while True:
            now = self.round_mark(also)
            left = end - time.monotonic()
            if now != mark or left <= 0 or self._no_wait.is_set() or (page and self._waits.get(page) is not mine):
                return {"mark": now, "changed": now != mark}
            self._no_wait.wait(min(look, left))

    def mod_folder(self, body: dict) -> dict:
        """Shows a mod's own folder in Windows' file manager (MT88). The page names the mod, never a path: the
        folder is the one ModTrap itself read for that mod of the open modlist. Nothing in it is changed."""
        m = self._need()
        name = body.get("mod")
        if not isinstance(name, str) or not name or len(name) > 300:
            raise Bad("which mod was not said")
        mod = m.instance.mod(name)
        if mod is None or mod.kind not in ("mod", "separator", "overwrite"):
            raise Bad("that is not a mod of this modlist with a folder of its own")
        folder = mod.folder if mod.folder is not None else (m.instance.overwrite_dir if mod.kind == "overwrite" else None)
        if folder is None or not Path(folder).is_dir():
            raise Bad("the folder of “%s” is not there" % mod.name)
        try:
            self.opener(Path(folder))
        except OSError as e:
            raise Bad("the folder could not be opened: %s" % logbook.why(e)) from None
        return {"opened": mod.name}

    # --- mods transferred from another modlist (MT89, DESIGN§47) ------------------------------------------------------
    # The other modlist is only ever read. A mod of it is taken in where it lies, as a download is (MT42): the add
    # copies it into the open modlist's mods folder, and the record here is dropped. Nothing of ModTrap removes a
    # folder a record was read from: only a record's own folder in the session's work folder is ever removed.

    def transfer_open(self, body: dict) -> dict:
        """Reads another modlist's list of mods, off the request. Nothing of it is changed, now or later."""
        self._need()
        folder, prof = body.get("folder"), body.get("profile") or ""
        if not isinstance(folder, str) or not folder.strip() or len(folder) > 1000 or not isinstance(prof, str) or len(prof) > 200:
            raise Bad("which modlist to transfer from was not said")
        folder = folder.strip().strip('"')
        if sessions.modlist_key(folder) == sessions.modlist_key(self.folder or "."):
            raise Bad("that is the modlist that is open. Mods are transferred into it, from another modlist")
        with self._lock:
            self._other_run += 1
            run = self._other_run
            self._other = {"state": "reading", "folder": folder, "profile": prof, "inst": None, "error": "", "gen": run}

        def work() -> None:
            try:
                inst = instance.load(Path(folder), prof or None)
                got = {"state": "ready", "inst": inst, "profile": inst.profile, "error": ""}
                log.info("transfer: another modlist is read, to transfer mods from: %d mod(s) and separator(s)",
                         sum(1 for x in inst.mods if x.kind in ("mod", "separator")))
            except instance.Unusable as e:
                got = {"state": "error", "error": logbook.mask(str(e))}
            except Exception as e:                      # never leave the page waiting on "reading"
                got = {"state": "error", "error": "reading failed: " + logbook.why(e)}
            with self._lock:
                if self._other is not None and self._other.get("gen") == run:
                    self._other.update(got)
        threading.Thread(target=work, name="read-other", daemon=True).start()
        return self.transfer_state({"rows": False})

    def transfer_state(self, body: dict) -> dict:
        """The modlists ModTrap remembers besides the open one, and the one read to transfer from: with its rows
        (mods and separators, lowest priority first, as MO2 lists them) unless `rows` is false."""
        m = self._need()
        fold = instance.fold
        seen = {sessions.modlist_key(self.folder or ".")}
        known = []
        for s in sorted(self.store.all(), key=lambda x: x.updated or x.created, reverse=True):
            if s.folder and s.key not in seen:
                seen.add(s.key)
                known.append({"name": s.name, "folder": s.folder, "profile": s.profile})
        out: dict = {"state": "none", "folder": "", "name": "", "profile": "", "profiles": [], "error": "", "gen": 0, "known": known,
                     "into": Path(self.folder).name if self.folder else "", "rows": None}
        o = self._other
        if o is None:
            return out
        if sessions.modlist_key(o["folder"]) in {sessions.modlist_key(self.folder or ".")}:
            self._other = None                          # the open modlist was changed to that one: nothing to transfer from
            return out
        out.update(state=o["state"], folder=o["folder"], name=Path(o["folder"]).name, profile=o["profile"], error=o["error"], gen=o["gen"])
        inst = o.get("inst")
        if inst is not None:
            out["profiles"] = list(inst.profiles)
            if body.get("rows") is not False:
                from . import sources
                # "Already there" is what the open modlist's mods folder holds at this moment (MT93), never what
                # was transferred once or what ModTrap read a while ago: a mod taken out since is free again.
                read = {fold(x.name) for x in m.instance.mods if x.folder is not None}
                have = self._folders_now(m)
                if have is None:
                    have = read
                links = sources.given_load()["links"].get(sessions.modlist_key(o["folder"]), {})
                out["rows"] = [{"name": x.name, "kind": x.kind, "priority": x.priority, "enabled": x.enabled, "there": fold(x.name) in have,
                                "link": fold(x.name) in links} for x in inst.mods if x.kind in ("mod", "separator") and x.listed]
                # The open modlist was changed outside ModTrap since it was read: the page reads it again by itself.
                out["stale"] = self.status == "ready" and any((fold(r["name"]) in read) != r["there"] for r in out["rows"])
        return out

    @staticmethod
    def _folders_now(m) -> set[str] | None:
        """The folders in the open modlist's mods folder right now, folded; None when it cannot be listed."""
        try:
            with os.scandir(m.instance.mods_dir) as it:
                return {instance.fold(e.name) for e in it if e.is_dir()}
        except OSError:
            return None

    def _other_inst(self):
        o = self._other
        if o is None or o.get("inst") is None:
            raise Bad("read the modlist to transfer from first")
        return o["inst"], sessions.modlist_key(o["folder"])

    def transfer_take(self, body: dict) -> dict:
        """Takes enabled mods of the other modlist in, where they lie: each then goes through the add like any mod
        that is installed (what it needs, where its plugins go, the Revert). Nothing is copied here."""
        self._need()
        inst, key = self._other_inst()
        names = body.get("mods")
        if not isinstance(names, list) or not names or len(names) > 20 or not all(isinstance(x, str) and 0 < len(x) <= 300 for x in names):
            raise Bad("the mods to transfer did not arrive")
        base = self._incoming()
        taken = self._names_taken()
        out = []
        for name in names:
            mod = inst.mod(name)
            if mod is None or mod.kind != "mod" or mod.folder is None or not mod.folder.is_dir():
                out.append({"mod": name, "why": "it is not a mod of that modlist with a folder of its own"})
                continue
            if instance.fold(mod.name) in taken:
                out.append({"mod": mod.name, "why": "the open modlist already has a mod of that name"})
                continue
            sid = secrets.token_hex(5)
            (base / sid).mkdir(parents=True, exist_ok=False)
            self._staged[sid] = {"id": sid, "dir": str(base / sid), "archive": "", "name": mod.name, "state": "ready", "note": "",
                                 "root": str(mod.folder), "files": 0, "kind": "mod", "source": "transfer", "installer": "", "options": {},
                                 "raw": "", "picks": {}, "updates": "", "meta": {}, "from": {"modlist": key, "mod": mod.name}}
            taken.add(instance.fold(mod.name))
            out.append({"mod": mod.name, "id": sid})
        return {"items": out}

    def transfer_notes(self, src_key: str, name: str) -> None:
        """What ModTrap itself keeps of a mod by its name goes with the mod (MT89): the source link the owner gave,
        what its meta file said, the answers its installer was given, and its mark as a favourite. Never raises:
        the mod is transferred whatever comes of this. What the open modlist already notes of that name stays."""
        try:
            from . import sources
            dst_key, f = sessions.modlist_key(self.folder or "."), instance.fold(name)
            given = sources.given_load()
            changed = False
            for k in ("links", "mods", "choices"):
                v = given[k].get(src_key, {}).get(f)
                if v is not None and f not in given[k].get(dst_key, {}):
                    given[k].setdefault(dst_key, {})[f] = v
                    changed = True
            if f in given["favourites"].get(src_key, []) and f not in given["favourites"].get(dst_key, []):
                given["favourites"][dst_key] = sorted(set(given["favourites"].get(dst_key, [])) | {f})
                changed = True
            if changed:
                sources.given_save(given)
        except Exception as e:
            log.warn("ModTrap's own notes of “%s” could not be taken along: %s", name, logbook.why(e))

    def transfer_done(self, rec: dict) -> None:
        """A transferred mod is in the open modlist: its notes go with it, and its record here is dropped."""
        self.transfer_notes((rec.get("from") or {}).get("modlist", ""), rec["name"])
        self._transfer_drop(rec)

    def _transfer_drop(self, rec: dict) -> None:
        d = Path(rec["dir"])
        try:
            if d.parent == self._incoming() and re.fullmatch(r"[0-9a-f]{10}", d.name):
                shutil.rmtree(d, ignore_errors=True)       # the record's own, empty folder; never the folder it was read from
        except (Bad, sessions.Refused):
            pass
        self._staged.pop(rec["id"], None)

    def stage_where_it_lies(self, path: Path, name: str, updates: str, version: str, meta: dict | None = None) -> dict:
        """An archive the owner downloaded, found in a watched folder (MT42): read where it lies, not copied, not
        moved, and marked as a newer version of the mod it was downloaded for."""
        self._need()
        name = self._archive_name(name)
        rec = self._new_staged(name, "downloads", updates=updates, version=version)
        rec["meta"] = {**rec.get("meta", {}), **{k: v for k, v in (meta or {}).items() if v}}
        rec["state"] = "unpacking"
        self._save_staged(rec)
        threading.Thread(target=self._unpack, args=(rec, Path(path)), name="unpack", daemon=True).start()
        return self._staged_public(rec)

    # --- one mod and the mods it has to do with (MT62) ---------------------------------------------------------------

    def _source_row(self, m: model.Model, name: str) -> dict | None:
        try:
            rows, _wj = self.updating.rows(m, *self._updates_for())
        except Exception as e:                  # the pop-up shows the mod without its source rather than not at all
            log.warn("the mod's source could not be read: %s", logbook.why(e))
            return None
        return next((r for r in rows if r["mod"] == name), None)

    def mod_web(self, body: dict) -> dict:
        """The mod's web for its pop-up: with `deep`, the files and the records are looked through too."""
        m = self._need()
        name = body.get("mod")
        if not isinstance(name, str) or len(name) > 300:
            raise Bad("which mod was not said")
        mod = m.instance.mod(name)
        if mod is None or mod.kind == "separator":
            raise Bad("that is not a mod of this modlist")
        if mod.kind == "game":
            raise Bad("The game's own files are what every mod is built on: there is no web to draw around them.")
        started = time.monotonic()
        out = modweb.web(m, mod, body.get("deep") is True)
        row = self._source_row(m, mod.name) if mod.kind == "mod" else None
        out["source"] = None
        if row is not None and row.get("host"):
            page = updates_mod.home_of(row)
            host = row["host"] if row["host"] != "url" else (urllib.parse.urlsplit(page).hostname or "a web address")
            out["source"] = {"host": host, "page": page, "id": str(row.get("mod_id") or row.get("repo") or ""), "version": row.get("version", ""),
                             "picture": bool(self.settings().get("mod_pictures", True)) and row["host"] in ("nexus", "github")}
        if out["deep"]:
            log.info("the web of “%s”: %d link(s) (%s), %.1f s%s", mod.name, len(out["links"]),
                     ", ".join("%d %s" % (n, k) for k, n in out["counts"].items()), time.monotonic() - started, ", cut short" if out["cut"] else "")
        return out

    def mod_picture(self, body: dict) -> dict:
        """The one picture a mod's page opens with (MT62), from the mod's site or from ModTrap's own keep of it:
        {"type", "data" (base64)}, or {"none": why}. Fetched only when the pop-up asks, and kept for a month."""
        m = self._need()
        name = body.get("mod")
        if not isinstance(name, str) or len(name) > 300 or m.instance.mod(name) is None:
            raise Bad("which mod was not said")
        if not self.settings().get("mod_pictures", True):
            return {"none": "pictures are switched off in the settings"}
        row = self._source_row(m, name)
        if row is None or row.get("host") not in ("nexus", "github"):
            return {"none": "no site is known for this mod that gives a picture"}
        key = "nexus/%s/%s" % (row.get("game"), row.get("mod_id")) if row["host"] == "nexus" else "github/%s" % row.get("repo")
        keep = paths.home() / "cache" / "pictures" / hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        note = keep.with_suffix(".json")
        try:
            said = json.loads(note.read_text(encoding="utf-8"))
            if time.time() - float(said.get("when", 0)) < 30 * 86400:
                if said.get("none"):
                    return {"none": said["none"]}
                return {"type": said["type"], "data": base64.b64encode(keep.read_bytes()).decode("ascii")}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            url = updates_mod.picture_address(row, self.updating.net)
            if not url:
                raise updates_mod.Refused("the mod's site names no picture for it")
            data, kind = self.updating.net.picture(url)
        except updates_mod.Refused as e:
            why = str(e)
            log.info("no picture for “%s”: %s", name, why)
            try:                                                # a site that has none is not asked again for a day
                paths.write_atomic(note, json.dumps({"none": why, "when": time.time() - 29 * 86400}).encode("utf-8"))
            except OSError:
                pass
            return {"none": why}
        try:
            paths.write_atomic(keep, data)
            paths.write_atomic(note, json.dumps({"type": kind, "when": time.time()}).encode("utf-8"))
        except OSError:
            pass
        log.info("the picture of “%s” was fetched from its site (%s, %s bytes)", name, kind, format(len(data), ","))
        return {"type": kind, "data": base64.b64encode(data).decode("ascii")}

    # --- the same mod twice, mods that do nothing, and one mod weighed at its place (MT65) ----------------------------

    def _rows(self, m: model.Model) -> list[dict]:
        try:
            return self.updating.rows(m, *self._updates_for())[0]
        except Exception as e:
            log.warn("the mods' sources could not be read: %s", logbook.why(e))
            return []

    def _scan_quick(self, m: model.Model) -> None:
        """When a modlist is opened: the look for obsolete and redundant mods, in a thread of its own, once for a
        modlist as it was read. Never in the way of the opening, nor of a request."""
        with self._lock:
            if self._listscan["for"] is m:
                return
            sc = self._listscan = {"for": m, "quick": None, "deep": None, "state": "looking", "progress": (0, 0), "error": ""}

        def run() -> None:
            try:
                started = time.monotonic()
                found = dupes.quick(m, self._rows(m))
                sc.update(quick=found)
                log.info("the modlist was looked through for obsolete and redundant mods: %s (%.1f s)%s",
                         ", ".join("%d %s" % (n, k) for k, n in _tally(found).items()) or "none", time.monotonic() - started, ". They are on the Health tab." if found else "")
            except Exception as e:
                sc.update(quick=[], error=logbook.why(e))
                log.warn("the look for obsolete and redundant mods was passed over: %s", logbook.why(e))
            finally:
                if sc["state"] == "looking":
                    sc["state"] = "idle"
        threading.Thread(target=run, name="quickscan", daemon=True).start()

    def _columns(self, m: model.Model) -> None:
        """MO2's own columns for the mods' list (MT70): Installation and Notes first, then Conflicts, which lists
        every enabled mod's files. In a thread of its own, once for a modlist as read."""
        with self._lock:
            if self._modcols["for"] is m:
                return
            mc = self._modcols = {"for": m, "info": None, "conflicts": None, "state": "looking", "progress": (0, 0), "error": ""}

        def run() -> None:
            try:
                started = time.monotonic()
                mc["info"] = modcols.info(m.instance)
                took = time.monotonic() - started
                got = modcols.conflicts(m, self._mod_files, lambda i, n: mc.update(progress=(i, n)))
                mc["conflicts"] = got
                tally: dict[str, int] = {}
                for v in got["mods"].values():
                    tally[v] = tally.get(v, 0) + 1
                log.info("MO2's columns for the mods' list: installation and notes of %d entr%s (%.1f s); conflicts of %d enabled mod(s), %s file(s), %d folder(s) listed anew, %.1f s%s: %s",
                         len(mc["info"]), "y" if len(mc["info"]) == 1 else "ies", took, got["enabled"], format(got["files"], ","), got["listed"], got["seconds"],
                         ", cut short" if got["cut"] else "", ", ".join("%d %s" % (n, k) for k, n in sorted(tally.items())) or "none in conflict")
            except Exception as e:
                mc["error"] = logbook.why(e)
                log.warn("MO2's columns for the mods' list could not be worked out: %s", logbook.why(e))
            finally:
                mc["state"] = "done"
        threading.Thread(target=run, name="modcols", daemon=True).start()

    def modcols_state(self) -> dict:
        m = self._need()
        self._columns(m)
        mc = self._modcols
        got = mc["conflicts"] or {}
        return {"state": mc["state"], "progress": list(mc["progress"]), "error": mc["error"], "info": mc["info"], "conflicts": got.get("mods"),
                "cut": bool(got.get("cut")), "seconds": got.get("seconds")}

    def listscan_brief(self, m: model.Model) -> dict:
        sc = self._listscan
        if sc["for"] is not m:
            return {"found": 0, "bad": 0, "notes": 0, "going": False, "deep": False}
        both = (sc["quick"] or []) + ((sc["deep"] or {}).get("findings") or [])
        return {"found": sum(f["level"] in ("bad", "warn") for f in both), "bad": sum(f["level"] == "bad" for f in both), "notes": sum(f["level"] == "info" for f in both),
                "going": sc["state"] == "going", "deep": sc["deep"] is not None}

    def listscan(self) -> dict:
        m = self._need()
        self._scan_quick(m)
        sc = self._listscan
        deep = sc["deep"] or {}
        return {"state": sc["state"], "progress": list(sc["progress"]), "error": sc["error"], "quick": sc["quick"] or [], "deep": deep.get("findings"),
                "looked": {k: deep[k] for k in ("mods", "files", "cut", "seconds") if k in deep}}

    def listscan_start(self) -> dict:
        """The scan the owner asks for: every enabled mod's files, listed once. Off the request; the page asks how far it is."""
        m = self._need()
        self._scan_quick(m)
        sc = self._listscan
        if sc["state"] == "going":
            return self.listscan()
        sc.update(state="going", progress=(0, 0), error="")

        def run() -> None:
            try:
                quick = dupes.quick(m, self._rows(m))
                got = dupes.deep(m, lambda i, n: sc.update(progress=(i, n)))
                sc.update(quick=quick, deep=got, state="idle")
                log.info("scan of the modlist: %d enabled mod(s), %s file(s), %.1f s%s; found: %s", got["mods"], format(got["files"], ","), got["seconds"],
                         ", cut short" if got["cut"] else "", ", ".join("%d %s" % (n, k) for k, n in _tally(quick + got["findings"]).items()) or "nothing of note")
            except Exception as e:
                sc.update(state="idle", error=logbook.why(e))
                log.error("the scan of the modlist stopped: %s", logbook.why(e))
        threading.Thread(target=run, name="listscan", daemon=True).start()
        return self.listscan()

    def mod_evaluate(self, body: dict) -> dict:
        """One mod weighed at the place it has: what its overwrites come to, and its own files (DESIGN§25)."""
        m = self._need()
        name = body.get("mod")
        mod = m.instance.mod(name) if isinstance(name, str) and len(name) <= 300 else None
        if mod is None or mod.kind not in ("mod", "overwrite"):
            raise Bad("that mod is not in the modlist as ModTrap has read it; if it was only just installed, the list is still being read")
        rows = self._rows(m)
        mine = next((r for r in rows if r["mod"] == mod.name), None)
        twins = [e for e in dupes.same_as(m, [r for r in rows if r["mod"] != mod.name], mine.get("archive") or "", mod.name)] if mine is not None and mine.get("archive") else []
        for e in twins:
            e["mine"] = (mine or {}).get("version") or ""
        started = time.monotonic()
        out = evaluate.mod(m, mod, duplicates=twins, remade=self.changes.remade_in(mod.name) if self.changes is not None else [])
        log.info("“%s” weighed at priority %d: %s (%s), %.1f s%s", mod.name, mod.priority, out["verdict"],
                 ", ".join("%d %s" % (n, k) for k, n in _tally(out["findings"]).items()) or "nothing found", time.monotonic() - started, ", cut short" if out["cut"] else "")
        return out

    # --- ModTrap updates itself from a release file (MT58) -----------------------------------------------------------

    def _self_root(self) -> Path | None:
        return selfupdate.package_root()

    def _self_busy(self) -> str:
        if self._busy() or (self.changes is not None and self.changes.busy()):
            return "ModTrap is in the middle of a job; let it end first"
        if any(r.get("state") == "going" for r in self.updater.runs.values()):
            return "a mod's update is going; let it end first"
        return ""

    def self_state(self) -> dict:
        root = self._self_root()
        return {"version": VERSION, "can": root is not None, "name": selfupdate.NAME,
                "why": "" if root is not None else "This ModTrap runs from its source folder, not from a release package: it is updated there, not here."}

    def self_upload(self, name: str, length: int, stream) -> dict:
        """A release file, as its bytes: kept in ModTrap's own folder and read. Nothing is changed yet."""
        if self._self_root() is None:
            raise Bad(self.self_state()["why"])
        if length <= 0:
            raise Bad("the file is empty")
        base = paths.home() / "updates" / "incoming"
        shutil.rmtree(base, ignore_errors=True)                 # one at a time: an earlier file is not kept
        base.mkdir(parents=True, exist_ok=True)
        sid = secrets.token_hex(6)
        target = base / (sid + ".zip")
        left = length
        try:
            with open(target, "wb") as f:
                while left > 0:
                    block = stream.read(min(1024 * 1024, left))
                    if not block:
                        break
                    f.write(block)
                    left -= len(block)
        except OSError as e:
            raise Bad("the file could not be kept: %s" % logbook.why(e)) from None
        if left:
            target.unlink(missing_ok=True)
            raise Bad("the file did not arrive whole")
        try:
            info = selfupdate.read(target)
        except selfupdate.Refused as e:
            target.unlink(missing_ok=True)
            raise Bad(str(e)) from None
        log.info("a release file was handed over: ModTrap %s (%d files); this is %s", info["version"], info["files"], VERSION)
        return dict(info, id=sid, current=VERSION, order=selfupdate.newer(info["version"], VERSION))

    def self_apply(self, body: dict) -> tuple[dict, Callable[[], None] | None]:
        """Updates ModTrap's own files from the release file handed over, and starts ModTrap again."""
        root = self._self_root()
        if root is None:
            raise Bad(self.self_state()["why"])
        sid = body.get("id")
        if not isinstance(sid, str) or not re.fullmatch(r"[0-9a-f]{12}", sid):
            raise Bad("which file was not said")
        path = paths.home() / "updates" / "incoming" / (sid + ".zip")
        if not path.is_file():
            raise Bad("that file is no longer here: hand it over again")
        if self._self_busy():
            raise Bad(self._self_busy())
        try:
            done = selfupdate.apply(path, root)
        except selfupdate.Refused as e:
            log.error("%s", e)
            raise Bad(str(e)) from None
        path.unlink(missing_ok=True)
        self.save_log()

        def again() -> None:
            try:
                argv, skip = [], False
                for a in self.argv:                         # the same port, so that the open page finds the new start
                    if skip or a.startswith("--port="):
                        skip = False
                        continue
                    if a == "--port":
                        skip = True
                        continue
                    argv.append(a)
                if self.port:
                    argv += ["--port", str(self.port)]
                selfupdate.restart(root, argv)
                log.info("ModTrap %s is starting; this one (%s) closes when it asks", done["version"], VERSION)
            except OSError as e:
                log.error("ModTrap could not start itself again: %s. Quit it and start it again by hand.", logbook.why(e))
        return dict(done, restart=True), again

    def list_state(self) -> dict:
        """The changes made on the Modlist page in this session (MT56), newest first, and the one "Undo" would turn
        back: the newest that still stands."""
        m = self._need()
        jobs = self.changes.list_jobs() if self.changes is not None else []
        undo = next((j for j in jobs if not j["undone"] and j["profile"] in ("", m.instance.profile)), None)
        return {"jobs": jobs[:30], "undo": undo, "can_change": self.changes is not None}

    def list_scan(self, body: dict) -> dict:
        """The scanner of the Modlist page (MT56): for one mod, whether its plugins stand safely in the load order
        and what they overwrite there, and which files it shares with the mods below and above it. Reading only."""
        m = self._need()
        one = body.get("plugin")
        if isinstance(one, str) and 0 < len(one) <= 300:
            # One plugin, for the Plugins tab: its place, its masters, the records it overwrites and loses.
            r = m.row(one)
            if r is None:
                raise Bad("that is not a plugin of this modlist")
            started = time.monotonic()
            out = loadcheck.overrides(m, m.instance.mods[0], only=[r])
            out["mod"] = r.source or ""
            log.info("scanned what %s overwrites: %d other plugin(s) looked through, %.1f s%s", r.name, out["looked"],
                     time.monotonic() - started, ", cut short" if out["cut"] else "")
            return out
        name = body.get("mod")
        if not isinstance(name, str) or len(name) > 300:
            raise Bad("which mod was not said")
        mod = m.instance.mod(name)
        if mod is None or mod.kind not in ("mod", "overwrite"):
            raise Bad("that is not a mod of this modlist")
        started = time.monotonic()
        out = loadcheck.overrides(m, mod) if mod.enabled else {"mod": mod.name, "plugins": [], "cut": False, "looked": 0, "safe": True}
        out["enabled"] = mod.enabled
        out["priority"] = mod.priority
        if not mod.enabled:
            # A disabled mod: what enabling it would do, by the same plan the tick itself uses.
            try:
                out["plan"] = loadcheck.plan_set(m, [mod.name], True, read=self._cache.read)
            except loadcheck.Refused as e:
                out["plan"] = {"plugins": [], "notes": [], "warnings": [{"level": "warn", "text": str(e)}], "ask": False}
        out["files"] = loadcheck.files(m, mod)
        log.info("scanned what “%s” overwrites: %d plugin(s), %d other plugin(s) looked through, %d file(s) shared, %.1f s%s",
                 mod.name, len(out["plugins"]), out["looked"], sum(e["files"] for e in out["files"]["wins"] + out["files"]["loses"]),
                 time.monotonic() - started, ", cut short" if out["cut"] or out["files"]["cut"] else "")
        return out

    def installed(self) -> dict:
        """The mods installed through ModTrap that still stand (MT53), newest first: each with the install it came
        by, so that the page can show it as the modlist does and take it out again."""
        m = self._need()
        rows = []
        if self.changes is not None:
            for j in self.changes.jobs():
                if j["state"] != "added":
                    continue
                for name in j["mods"]:
                    mod = m.instance.mod(name)
                    rows.append({"mod": name, "job": j["job"], "when": j["when"], "archive": (j.get("archives") or {}).get(name, ""),
                                 "updates": (j.get("updates") or {}).get(name, ""), "with": [x for x in j["mods"] if x != name],
                                 "there": mod is not None, "enabled": bool(mod is not None and mod.enabled),
                                 "priority": mod.priority if mod is not None else None, "plugins": list(mod.plugins) if mod is not None else []})
        # The newest two hundred (MT81): a list of every install ever made grows without end, and each row is looked
        # up among the Updater's rows on the page. The installs themselves stay, each with its Revert, in the History.
        return {"rows": rows[:INSTALLED_SHOWN], "total": len(rows), "changes": self.changes is not None}

    def updater_do(self, what: str, body: dict) -> dict:
        """The Updater's presses (MT50), and the naming of ModTrap's downloads folder."""
        text = lambda k, n=300: body.get(k) if isinstance(body.get(k), str) and len(body.get(k)) <= n else ""
        try:
            if what == "updater/start":
                if not text("mod"):
                    raise Bad("which mod?")
                log.info("%s %s is asked for: update of a mod", NAME, VERSION)
                return self.updater.start(text("mod"), text("staged", 40))
            if what == "updater/queue":
                mods = body.get("mods")
                if not isinstance(mods, list) or not mods or len(mods) > 2000 or not all(isinstance(x, str) and 0 < len(x) <= 300 for x in mods):
                    raise Bad("which mods to update did not arrive")
                log.info("%s %s is asked for: updates of %d mod(s), one after another", NAME, VERSION, len(mods))
                return self.updater.queue(mods)
            if what == "updater/queue/clear":
                return self.updater.queue_clear()
            if what == "updater/stop":
                return self.updater.stop(text("run", 40))
            if what == "updater/reopen":
                return self.updater.reopen(text("run", 40))
            if what == "updater/revert":
                return self.updater.revert(text("run", 40))
            if what == "updater/back":
                # A site's page was opened in a new tab, which the browser put in front: back to ModTrap's tab (MT52).
                def go() -> None:
                    got = tabback.back()
                    log.info("a site's page was opened in a new tab; back on ModTrap's tab: %s", "yes" if got["back"] else "no (%s)" % got["why"])
                threading.Thread(target=go, name="tab-back", daemon=True).start()
                return {"going": True}
            if what == "updater/clear":
                return self.updater.clear()
            if what == "downloads/folder":
                return {"folder": str(downloads.set_folder(text("path", 1000)))}
        except (updater.Bad, downloads.Bad, updating.Bad) as e:
            raise Bad(str(e)) from None
        raise Bad("that is not something the Updater does")

    def updates_state(self) -> dict:
        # A download the watch finds goes to the update that waits for it; with none waiting, to Install mods.
        return self.updating.account(self._need(), *self._updates_for(),
                                     stage=self.updater.arrived if self.changes is not None and self.session is not None else None)

    def updates_upload(self, query: dict, length: int, stream) -> dict:
        """The list of a dropped Wabbajack file, as its bytes (WHY§103)."""
        self._need()
        key, _added = self._updates_for()

        def number(name: str) -> int:
            try:
                return max(0, int(query.get(name, ["0"])[0]))
            except ValueError:
                return 0

        try:
            return self.updating.take_list(key, query.get("name", [""])[0], number("size"), number("date"), number("method"), length, stream)
        except updating.Bad as e:
            raise Bad(str(e)) from None

    def updates_do(self, what: str, body: dict) -> dict:
        m = self._need()
        key, added = self._updates_for()
        try:
            if what == "scan":
                only = body.get("mods")
                if only is not None and (not isinstance(only, list) or not only or len(only) > 50 or not all(isinstance(x, str) for x in only)):
                    raise Bad("name the mods to ask about")
                return self.updating.start(m, key, added, only=set(only) if only else None)
            if what == "stop":
                return self.updating.stop()
            if what == "key":
                text = body.get("key")
                if text is not None and not isinstance(text, str):
                    raise Bad("the key did not arrive")
                got = self.updating.set_key(text)
                if got.get("key"):
                    # Nexus is asked at once what kind of account the key is of: only a Premium one lets ModTrap
                    # fetch a file itself, and the owner is told which it is (MT52).
                    self.updating._account()
                    got["premium"] = self.updating.premium
                return got
            if what == "list":
                path = body.get("path", "")
                if not isinstance(path, str) or len(path) > 1000:
                    raise Bad("give the Wabbajack file's path")
                return self.updating.set_list(key, path)
            if what == "get":
                mod = body.get("mod")
                if not isinstance(mod, str):
                    raise Bad("name the mod")
                if self.changes is None:
                    only_open = True                    # without the switch nothing is added, so nothing is fetched to add
                else:
                    only_open = False
                return self.updating.get(m, key, added, mod, self._incoming() / "fetching", self.stage_fetched, only_open=only_open,
                                         in_place=self.updater.arrived if self.session is not None else None)
            if what == "folder":
                path = body.get("path", "")
                if not isinstance(path, str) or len(path) > 1000:
                    raise Bad("give the folder's path")
                return self.updating.set_downloads_folder(path)
            if what == "wait":
                if isinstance(body.get("mod"), str):
                    self.updating.stop_waiting(body["mod"])
                return {}
            if what == "seen":
                if isinstance(body.get("mod"), str):
                    self.updating.seen(body["mod"])
                return {}
            if what == "favourite":
                mod, on = body.get("mod"), body.get("on")
                if not isinstance(mod, str) or not isinstance(on, bool) or not any(x.name == mod for x in m.instance.mods if x.kind == "mod"):
                    raise Bad("that is not a mod of this modlist")
                return self.updating.set_favourite(key, mod, on)
            if what == "link":
                mod, url = body.get("mod"), body.get("url", "")
                if not isinstance(mod, str) or not isinstance(url, str) or not any(x.name == mod for x in m.instance.mods if x.kind == "mod"):
                    raise Bad("that is not a mod of this modlist")
                got = self.updating.set_link(key, mod, url)
                if got["kept"] and got["kind"] in ("nexus", "github"):
                    got["asking"] = self.updating.ask_soon(m, key, added, mod)       # asked at once, not at the next start (WHY§147)
                return got
            if what == "metas":
                files = body.get("files")
                if not isinstance(files, list):
                    raise Bad("the files did not arrive")
                return self.updating.take_metas(key, files)
        except updating.Bad as e:
            raise Bad(str(e)) from None
        raise Bad("that is not something the update check does")

    def locate(self, body: dict) -> dict:
        """A folder dropped on the page (WHY§30): its name and its ModOrganizer.ini. Finds it on disk and opens it."""
        name, data = body.get("name"), body.get("ini")
        if name is not None and (not isinstance(name, str) or not name or len(name) > 255 or "/" in name
                                 or "\\" in name):
            raise Bad("the dropped folder's name is not usable")
        if not isinstance(data, str):
            raise Bad("the dropped folder's ModOrganizer.ini did not arrive")
        try:
            ini = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            raise Bad("the dropped folder's ModOrganizer.ini did not arrive whole") from None
        if not ini or len(ini) > locate.INI_CAP:
            raise Bad("that ModOrganizer.ini is empty or larger than ModTrap reads")
        settings = paths.load_settings()
        recents = [r for r in [settings.get("folder"), *settings.get("recent", [])] if isinstance(r, str) and r]
        folder, how = locate.find(name, ini, recents)
        if folder is None:
            log.warn("a dropped modlist folder was not found on this PC's drives")
            raise Bad("ModTrap could not find that folder on this PC by itself (a browser never tells a page where "
                      "a dropped folder is). Paste the folder's path into the box instead: in Explorer, click the "
                      "address bar and copy it.")
        log.info("the dropped folder was found through %s", how)
        self.open(str(folder))
        return {"status": "reading", "how": how}

    # --- the dry run (DESIGN§6.1, DESIGN§6.2) ------------------------------------------------------------------------

    def _mods(self, body: dict) -> list[str]:
        mods = body.get("mods")
        if not isinstance(mods, list) or not mods or len(mods) > 50 or not all(isinstance(x, str) and x for x in mods):
            raise Bad("tick at least one mod")
        return mods

    def working(self) -> list[dict]:
        """ModTrap's own reading and scanning that is still going (WHY§92): [{"key", "text"}]. While any of it goes,
        nothing that changes the modlist or starts a program is begun: the page greys those buttons, and the
        starts themselves are refused (`unsettled`)."""
        out = []
        if self.status == "reading":
            out.append({"key": "modlist", "text": "reading the modlist"})
        m = self.model
        if m is not None:
            if any(v is None for k, v in list(self._deep.items()) if k[0] == id(m)):
                out.append({"key": "steps", "text": "looking into the ticked mods' folders and the tools' plugins, for the steps"})
            if any(v is None for k, v in list(self._adding.items()) if k[0] == id(m)):
                out.append({"key": "adding", "text": "reading the mods to add"})
        if self._making_tools:
            out.append({"key": "tools", "text": "reading what the modlist's tools made"})
        if self._scanning:
            out.append({"key": "scanner", "text": "looking through the modlist's settings files"})
        if self._listscan["state"] == "going":
            out.append({"key": "listscan", "text": "scanning every mod's files"})
        try:
            if any(r.get("state") in ("copying", "unpacking") for r in list(self._staged.values())):
                out.append({"key": "unpack", "text": "unpacking a dropped archive"})
        except Exception:
            pass
        return out

    def unsettled(self) -> str:
        """Why nothing can be started just now, in words, or "" when ModTrap has finished its own reading and
        scanning. The modlist being read keeps the words the page already waits on."""
        if self.status != "ready":
            return "the modlist is being read"
        rest = [w["text"] for w in self.working()]
        return "ModTrap is still at work (%s)" % "; ".join(rest) if rest else ""

    def _busy(self) -> bool:
        if self.tooljob is not None and self.tooljob.state in ("starting", "preparing", "running"):
            return True
        if self.recjob is not None and self.recjob.state not in ("done", "failed", "stopped"):
            return True
        if self.checkjob is not None and self.checkjob.state not in ("done", "failed", "stopped"):
            return True
        if self.changes is not None and self.changes.busy():
            return True
        return self.job is not None and self.job.state not in ("done", "failed", "stopped")

    # --- starting one of the modlist's tools through MO2 (DESIGN§16.8 step 5) ----------------------------------------

    def tool_start(self, body: dict) -> dict:
        m = self._need()
        title = body.get("title")
        if not isinstance(title, str) or not title or len(title) > 300:
            raise Bad("which tool to start did not arrive")
        if self.in_copy():                          # what a tool writes here must not be the other profile's (MT135)
            if self._busy():
                raise Bad("something else is going; wait for it to end")
            if self.unsettled():
                raise Bad(self.unsettled() + "; try again in a moment")
            if self._locked():
                raise Bad(self._locked())
            if self.own_output(title):
                self._read_through()
                m = self._need()
        with self._lock:
            if self._busy():
                raise Bad("something else is going; wait for it to end")
            if self.unsettled():
                raise Bad(self.unsettled() + "; try again in a moment")
            if self._locked():
                raise Bad(self._locked())
            inst = m.instance
            exe = next((e for e in inst.executables if e.title == title), None)
            if exe is None:
                raise Bad("“%s” is not in this MO2's list of tools" % title)
            name, _kind = tools.of_executable(exe.title, exe.binary)
            memo: dict = {}
            made = [r.path for r in m.plugins.values() if r.path is not None
                    and any(e.tool == name for e in adding.generated(m, r, memo))]
            try:
                job = toolrun.ToolJob(inst, title, made, launcher=self._launch, running=self.running, poll=self.poll,
                                      self_run=self.settings().get("tools_self") is not False, dismiss=self.dismiss,
                                      keep_logs=self.store.dir(self.session.id) / "tool-logs" if self.session else None,
                                      presser=self.button_presser, closer=self.ask_close, press_times=self.press_times)
            except toolrun.Refused as e:
                raise Bad(str(e)) from None

            def ended() -> None:
                self.save_log()
                if job.state == "done" and self.session is not None:
                    try:
                        from . import history
                        history.History(self.store.dir(self.session.id)).add(
                            "tool ran", tool=title, files=len(job.changed), seconds=int((job.ended or time.time()) - job.started),
                            why="started by ModTrap through MO2" + (", to run and close by itself" if job.switches else ""))
                    except Exception:
                        pass
                    if self.changes is not None:
                        self.changes.tool_ran(title, len(job.changed))     # what makes its step done (WHY§91)
                    if not job.changed:
                        job.retry = self._worth_again(exe, job)            # said to the page: the row may start it once more
                if (job.state == "done" or getattr(job, "tidied", False)) and self.folder and self.status == "ready":
                    self.open(self.folder, self.profile or None, session=self.session, wait=True)   # its output, and the lists, read again
                    if self.changes is not None:
                        self.changes.retire_remade()         # a copy of ModTrap's that the run made needless (WHY§80)
            job.on_end = ended
            self._tidied = False
            job.before = self._tidy_lists(exe, job.image) + self._fit_tool(exe, job.image) + self._leave_alone(exe, job.image)
            job.tidied = self._tidied           # the lists were changed before the start: the modlist is read again when the tool has gone
            gap = self._unbuilt_tool(exe)
            if gap is not None:
                job.prepare = lambda wait: self._prebuild_tool(exe, gap, wait)
            self.tooljob = job
            if self.changes is not None:
                # With a demaster in place, what the tool is about to write over is kept for Revert (WHY§81).
                target = inst.mod(inst.output_mods.get(title, "")) if inst.output_mods.get(title) else None
                self.changes.before_tool(title, made, target.folder if target is not None else None)
        job.start()
        return job.public()

    def _tidy_lists(self, exe, image: str) -> list[str]:
        """Before a tool is started (MT90, WHY§160): the plugins MO2's lists still name although no file is there
        for them (their mod was disabled) are taken off both lists, as MO2 itself does at its next write. A tool
        that reads the list (the patcher framework does) refuses to run over a plugin that is not there, and a MO2
        started for one run does not always get to write its lists. Only with the switch for changes, with MO2
        closed, and unless the owner's setting says no. Returns what was done or found, in words. Never raises."""
        try:
            ch = self.changes
            if ch is None or self.model is None:
                return []
            rows = ch.stale_plugins()
            if not rows:
                return []
            names = ", ".join(r["name"] for r in rows[:6]) + (" and %d more" % (len(rows) - 6) if len(rows) > 6 else "")
            what = "MO2's plugin lists name %d plugin(s) no file is there for (their mod is disabled or gone): %s" % (len(rows), names)
            if self.settings().get("tidy_lists") is False:
                log.warn("“%s”: %s. Left as they are: the setting to tidy the lists is off", exe.title, what)
                return [what + ". Left as they are: the setting to tidy the lists is off. A tool that reads the plugin list may refuse to run"]
            self.wait_mo2_gone(seconds=20.0)
            if self.mo2()["state"] != "closed":
                why = ("MO2 is open and holds its own list, which it writes when it starts a program: nothing was changed"
                       if self.mo2()["state"] == "open" else "ModTrap cannot tell on this PC whether MO2 is closed, so it leaves the lists alone")
                log.info("“%s”: %s. %s", exe.title, what, why)
                return [what + ". " + why[0].upper() + why[1:]]
            try:
                done = ch.tidy_lists()
            except Bad as e:
                log.warn("“%s”: %s. They were not taken off: %s", exe.title, what, e)
                return [what + ". They were not taken off: %s" % e]
            if not done["job"]:
                return []
            self._tidied = True
            text = what + ". ModTrap took them off both lists before the start, as MO2 does at its next write; it is in the History, with its undo"
            log.info("“%s”: %s", exe.title, text)
            return [text]
        except Exception as e:
            log.warn("MO2's plugin lists could not be looked at or tidied: %s", logbook.why(e))
            return []

    def _fit_tool(self, exe, image: str) -> list[str]:
        """Before the patcher framework is started (MT27, WHY§89): if its newest log shows that the library versions
        its profile is still set to do not fit the program, they are set to the program's own pair, unless the
        owner's setting says no. Returns what was done or found, in words. Never raises: the start goes on."""
        from . import history, toolfit
        try:
            if not toolfit.is_tool(exe.title, exe.binary) or self.running(image):
                return []
            folder = Path(exe.binary.replace("\\", "/")).parent
            found = toolfit.check(folder)
            if not found:
                return []
            if self.settings().get("tool_versions") is False or self.session is None:
                said = ["%s. Left as it is: the setting to set them right is off" % toolfit.words(f).split(". ModTrap set")[0] for f in found]
                for x in said:
                    log.warn("%s", x)
                return said
            done = toolfit.apply(folder, found, self.store.dir(self.session.id) / "tool-settings")
            said = []
            for f in done:
                history.History(self.store.dir(self.session.id)).add(
                    "tool settings changed", tool=exe.title, file=toolfit.SETTINGS, profile=f["profile"],
                    was="Mutagen %s, Synthesis %s" % (f["was"]["mutagen"], f["was"]["synthesis"]),
                    now="Mutagen %s, Synthesis %s" % (f["now"]["mutagen"], f["now"]["synthesis"]),
                    why="its last log (%s) shows the versions set as not fitting this program" % f["log"], kept=f["kept"])
                text = toolfit.words(f) + ". A copy of its settings file as it was is kept with this session (%s)" % f["kept"]
                log.info("%s", text)
                said.append(text)
            return said
        except Exception as e:
            log.warn("the library versions of “%s” could not be checked or set: %s", exe.title, logbook.why(e))
            return []

    def _tool_log_text(self, exe) -> tuple[str, str]:
        """The tool's own newest log, whenever written: (its text, its name), ("", "") when there is none."""
        from . import toollog
        spec = toollog.spec_for(exe.title, exe.binary)
        if spec is None:
            return "", ""
        folder = Path(exe.binary.replace("\\", "/")).parent / str(spec["folder"])
        path = toollog.newest(folder, str(spec.get("pattern", "*.log")), 0.0)
        try:
            return (toollog.read(path), path.name) if path is not None else ("", "")
        except OSError:
            return "", ""

    def _leave_alone_spec(self, exe, shown: bool = True) -> tuple[list[str], str] | None:
        """For a tool whose data names it (TL01§22): the programs MO2 should leave alone, and the name of the tool's
        newest log if that log shows the crash that calls for it. With `shown`, only when the log shows it; without,
        for any such tool, the log's name then being "" where it shows no crash."""
        name, _kind = tools.of_executable(exe.title, exe.binary)
        spec = next((t for t in tools.load() if t["tool"] == name), {}).get("mo2_leave_alone")
        if not isinstance(spec, dict):
            return None
        text, log_name = self._tool_log_text(exe)
        try:
            if not text or not re.search(str(spec["when"]), text):
                log_name = ""
        except (re.error, KeyError):
            return None
        if shown and not log_name:
            return None
        return [str(x) for x in spec.get("programs", [])], log_name

    def _leave_alone(self, exe, image: str) -> list[str]:
        """Before a tool is started (MT32, WHY§94): the compiler such a tool builds with, which crashes when started
        inside MO2, is added to MO2's list of programs its virtual file system leaves alone, in MO2's settings file,
        with a copy of the file kept first. Before the tool's first start too (MT32's note of 2026-12-07, WHY§163):
        a modlist new to this PC does not have them on its list, and waiting for the tool's own log to show the
        crash cost one failed run in every such modlist. Only with MO2 closed, and unless the owner's setting says
        no. Returns what was done or found, in words. Never raises."""
        from . import history, mo2fix
        try:
            m = self.model
            got = self._leave_alone_spec(exe, shown=False)
            if m is None or got is None or self.running(image):
                return []
            programs, log_name = got
            need = mo2fix.missing(m.instance.root, programs)
            if not need:
                return []
            seen = ("its last log (%s) shows the compiler crashing when started inside MO2" % log_name if log_name
                    else "it builds its patchers with a compiler that crashes when started inside MO2")
            what = "%s; MO2's list of programs it leaves alone does not name %s" % (seen, " or ".join(need))
            if self.settings().get("mo2_leave_alone") is False and not log_name:
                return []                               # switched off, and nothing shows the crash: nothing to say
            if self.settings().get("mo2_leave_alone") is False or self.session is None:
                log.warn("“%s”: %s. Left as it is: the setting to add them is off", exe.title, what)
                return ["%s%s. Left as it is: the setting to add them is off" % (what[0].upper(), what[1:])]
            self.wait_mo2_gone(seconds=10.0)
            if self.mo2()["state"] != "closed":
                why = ("MO2 is open, and writes its settings when it closes: close MO2, then start the tool from here again"
                       if self.mo2()["state"] == "open" else "ModTrap cannot tell on this PC whether MO2 is closed, so it leaves MO2's settings alone")
                log.warn("“%s”: %s. %s", exe.title, what, why)
                return ["%s%s. %s" % (what[0].upper(), what[1:], why)]
            done = mo2fix.add(m.instance.root, need, self.store.dir(self.session.id) / "tool-settings")
            if not done["added"]:
                return []
            history.History(self.store.dir(self.session.id)).add(
                "mo2 settings changed", file=mo2fix.INI, was="not on the list of programs MO2 leaves alone",
                now="added: " + ", ".join(done["added"]), kept=done["kept"],
                why=("“%s”'s last log (%s) shows the compiler crashing inside MO2" % (exe.title, log_name) if log_name
                     else "“%s” builds its patchers with a compiler that crashes inside MO2: added before its first start" % exe.title))
            text = ("%s%s. ModTrap added %s to that list, in MO2's settings file (Settings, Workarounds, Executables "
                    "Blacklist in MO2); a copy of the file as it was is kept with this session (%s)" % (
                        what[0].upper(), what[1:], " and ".join(done["added"]), done["kept"]))
            log.info("“%s”: %s", exe.title, text)
            return [text]
        except Exception as e:
            log.warn("MO2's list of programs it leaves alone could not be checked or changed: %s", logbook.why(e))
            return []

    def _worth_again(self, exe, job) -> str:
        """After a tool closed without output: is there a reason to start it once more that is not a guess? Either
        something ModTrap sets right before a start is still to be set right (a remedy its last run called for),
        or its log shows a refusal by Windows of the kind that passes. "" when neither. Never raises."""
        from . import toolfit
        try:
            if toolfit.is_tool(exe.title, exe.binary):
                folder = Path(exe.binary.replace("\\", "/")).parent
                if self.settings().get("tool_versions") is not False and toolfit.check(folder):
                    return "its library versions are to be set right first"
                if self.settings().get("tool_prebuild") is not False and toolfit.unbuilt(folder):
                    return "its patchers are to be built outside MO2 first"
            got = self._leave_alone_spec(exe)
            if got is not None and self.settings().get("mo2_leave_alone") is not False and self.model is not None:
                from . import mo2fix
                if mo2fix.missing(self.model.instance.root, got[0]):
                    return "the compiler is to be added to the programs MO2 leaves alone first"
            if self.changes is not None and self.settings().get("tidy_lists") is not False and self.changes.stale_plugins():
                return "MO2's plugin lists still name plugins no file is there for: they are taken off first"
            name, _kind = tools.of_executable(exe.title, exe.binary)
            passing = next((t for t in tools.load() if t["tool"] == name), {}).get("passing")
            if isinstance(passing, str) and passing:
                text, _n = self._tool_log_text(exe)
                if re.search(passing, text):
                    return "its log shows Windows refusing it a start, of the kind that passes"
        except Exception:
            pass
        return ""

    def _unbuilt_tool(self, exe) -> dict | None:
        """For the patcher framework: what its newest log names as not built, if the owner's setting lets ModTrap
        build it outside MO2. None for any other tool. Never raises."""
        from . import toolfit
        try:
            if not toolfit.is_tool(exe.title, exe.binary) or self.settings().get("tool_prebuild") is False:
                return None
            return toolfit.unbuilt(Path(exe.binary.replace("\\", "/")).parent)
        except Exception:
            return None

    def _prebuild_tool(self, exe, gap: dict, wait: Callable[[float], bool]) -> list[str]:
        """Before the patcher framework is started through MO2 (MT28, WHY§90): its newest log names patchers whose
        build is not there, so the program is opened by itself, outside MO2, until they are built, and closed
        again. Runs in the tool job's own time. Returns what was done, in words; raises toolrun.Refused when the
        patchers could not be built, since a start through MO2 would then only fail the same way."""
        from . import toolfit
        log.info("“%s”: its last log (%s) names %d patcher(s), %d of them not built. ModTrap opens it by itself, outside "
                 "MO2, so that it builds them; nothing in it is pressed, and it is closed again once they are built",
                 exe.title, gap["log"], gap["named"], gap["missing"])
        try:
            got = toolfit.prebuild(exe.binary, launcher=self.direct_launcher, closer=self.ask_close, stopped=wait,
                                   poll=self.poll, **self.prebuild_times)
        except OSError as e:
            raise toolrun.Refused("“%s” could not be opened by itself to build its patchers: %s" % (exe.title, logbook.why(e))) from None
        if got["settings_put_back"]:
            log.warn("“%s” had changed its settings file while it was open outside MO2: ModTrap put the file back as it was", exe.title)
        if got["why"] == "stopped":
            return []
        if not got["closed"]:
            raise toolrun.Refused("“%s” was opened outside MO2 to build its patchers and did not close when asked. Close "
                                  "it, then start it from here again." % exe.title)
        if not got["ok"]:
            raise toolrun.Refused("“%s” could not build its patchers outside MO2 either (%s; %d of %d built%s). Its own "
                                  "log (%s) has the errors; a start through MO2 would fail the same way, so ModTrap did "
                                  "not make one." % (exe.title, got["why"], got["built"], got["named"],
                                                     "; " + "; ".join(got["errors"]) if got["errors"] else "", got["log"] or "none written"))
        text = ("its last log (%s) showed %d of its %d patcher(s) as not built, so ModTrap opened it by itself, outside "
                "MO2, where it built them (%d of %d, in %d s), and closed it again without running anything" % (
                    gap["log"], gap["missing"], gap["named"], got["built"], got["named"], got["seconds"]))
        log.info("“%s”: %s", exe.title, text)
        return [text[0].upper() + text[1:]]

    # --- the record check (DESIGN§16.5): xEdit, read-only ----------------------------------------------------------

    def records_start(self, body: dict) -> dict:
        m = self._need()
        mods = body.get("mods")
        if not isinstance(mods, list) or not mods or len(mods) > 20 or not all(isinstance(x, str) and x for x in mods):
            raise Bad("which mods to check did not arrive")
        with self._lock:
            if self._busy():
                raise Bad("something else is going; wait for it to end")
            if self.unsettled():
                raise Bad(self.unsettled() + "; try again in a moment")
            if self._locked():
                raise Bad(self._locked())
            s = self.session
            try:
                p = records.plan(m, mods)
                base = (self.store.dir(s.id) if s is not None else paths.home()) / "jobs"
                job = records.Job(m, p, records.new_job_dir(base), launcher=self._launch, running=self.running,
                                  poll=self.poll, closer=self.closer, presser=self.presser)
            except (records.Refused, dryrun.Refused) as e:
                raise Bad(str(e)) from None
            job.on_end = self.save_log
            self.recjob = job
        logbook.set_masks({"<modlist>": self.folder, "<game>": str(m.instance.game_dir) if m.instance.game_dir else None,
                           "<mods>": str(m.instance.mods_dir), "<job>": str(job.dir), "<modtrap>": str(paths.home())})
        job.start()
        return job.public()

    def records_stop(self) -> dict:
        if self.recjob is None:
            raise Bad("no record check is going")
        self.recjob.stop()
        return self.recjob.public()

    # --- the tool check (MT23, DESIGN§34): xEdit, read-only, when the owner asks for it ----------------------------

    def toolcheck_start(self, body: dict) -> dict:
        m = self._need()
        mods = body.get("mods")
        if not isinstance(mods, list) or not mods or len(mods) > 50 or not all(isinstance(x, str) and x for x in mods):
            raise Bad("which mods the tools are to be checked for did not arrive")
        touched, _told_by = self._touched_for(mods)
        with self._lock:
            if self._busy():
                raise Bad("something else is going; wait for it to end")
            if self.unsettled():
                raise Bad(self.unsettled() + "; try again in a moment")
            if self._locked():
                raise Bad(self._locked())
            s = self.session
            try:
                p = toolcheck.plan(m, mods, touched)
                base = (self.store.dir(s.id) if s is not None else paths.home()) / "jobs"
                job = toolcheck.Job(m, p, records.new_job_dir(base, "toolcheck"), launcher=self._launch, running=self.running,
                                    poll=self.poll, closer=self.closer, presser=self.presser)
            except (records.Refused, dryrun.Refused) as e:
                raise Bad(str(e)) from None
            job.on_end = self.save_log
            self.checkjob = job
        logbook.set_masks({"<modlist>": self.folder, "<game>": str(m.instance.game_dir) if m.instance.game_dir else None,
                           "<mods>": str(m.instance.mods_dir), "<job>": str(job.dir), "<modtrap>": str(paths.home())})
        job.start()
        return self._check_public()

    def toolcheck_stop(self) -> dict:
        if self.checkjob is None:
            raise Bad("no tool check is going")
        self.checkjob.stop()
        return self._check_public()

    def _check_public(self) -> dict | None:
        """The tool check's state for the page, without its findings (the steps carry those)."""
        if self.checkjob is None:
            return None
        pub = self.checkjob.public()
        return {k: pub[k] for k in ("id", "state", "message", "seconds")} | {"mods": pub["plan"].get("mods", []), "plugins": len(pub["plan"].get("new", []))}

    def _checked_for(self, mods: list[str]) -> dict | None:
        """The newest finished tool check of this session for these mods (`toolcheck.read_result`), or None."""
        s = self.session
        if s is None:
            return None
        want = sorted(mods)
        try:
            folders = sorted((p for p in (self.store.dir(s.id) / "jobs").iterdir() if p.is_dir() and p.name.startswith("toolcheck-")), reverse=True)[:12]
        except OSError:
            return None
        for d in folders:
            if self.checkjob is not None and self.checkjob.dir == d and self.checkjob.state != "done":
                continue                                # still going, or it failed: its files say nothing yet
            hit = self._check_memo.get(d.name)
            if hit is None:
                hit = self._check_memo[d.name] = toolcheck.read_result(d) or {}
            if hit and hit["mods"] == want:
                return hit
        return None

    # The owner's word on a tool's step (MT24): leave what the tool holds of the mod until the tool's next run.

    def _left_path(self) -> Path | None:
        s = self.session
        return self.store.dir(s.id) / "tools-left.json" if s is not None else None

    def _tools_left(self, mods: list[str]) -> dict[str, str]:
        path = self._left_path()
        try:
            with open(path, "rb") as f:
                data = json.loads(f.read(1024 * 1024).decode("utf-8"))
            got = data.get("\x1f".join(sorted(mods)), {})
            return {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else {}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def tool_leave(self, body: dict) -> dict:
        self._need()
        mods, tool, leave = body.get("mods"), body.get("tool"), body.get("leave")
        if (not isinstance(mods, list) or not mods or len(mods) > 50 or not all(isinstance(x, str) and x for x in mods)
                or not isinstance(tool, str) or not 0 < len(tool) <= 200 or not isinstance(leave, bool)):
            raise Bad("which tool, and for which mods, did not arrive")
        path = self._left_path()
        if path is None:
            raise Bad("there is no session to keep that in")
        with self._lock:
            try:
                with open(path, "rb") as f:
                    data = json.loads(f.read(1024 * 1024).decode("utf-8"))
                if not isinstance(data, dict):
                    data = {}
            except (OSError, ValueError):
                data = {}
            key = "\x1f".join(sorted(mods))
            mine = data.get(key) if isinstance(data.get(key), dict) else {}
            if leave:
                mine[tool] = time.strftime("%Y-%m-%dT%H:%M:%S")
            else:
                mine.pop(tool, None)
            data[key] = mine
            paths.write_atomic(path, (json.dumps(data, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
        log.info("%s: %s", tool, "left by the owner as it is until the tool's next run (for %s)" % ", ".join(sorted(mods)) if leave
                 else "the owner took back leaving it: it is to run again")
        return {"tool": tool, "left": leave}

    # --- "Save this session" (WHY§48): the session's logs, cleaned, in one .7z to download -------------------------

    def save_start(self) -> dict:
        s = self.session
        if s is None:
            raise Bad("open a modlist first: there is no session to save yet")
        self.save_log()
        m = self.model
        session_dir = self.store.dir(s.id)

        def gather() -> tuple[list, agent_mod.Clean, str]:
            folders: dict[str, str | None] = {"<modlist>": self.folder or None, "<modtrap>": str(paths.home()),
                                              "<temp>": tempfile.gettempdir()}
            about = savelog.describe()
            about["session"] = {"name": s.name, "status": s.status, "created": s.created, "profile": s.profile}
            about["changes_allowed"] = self.changes is not None
            about["copied_profiles"] = self._copies()
            profile_dir = None
            if m is not None:
                inst = m.instance
                folders.update({"<game>": str(inst.game_dir) if inst.game_dir else None, "<mods>": str(inst.mods_dir),
                                "<overwrite>": str(inst.overwrite_dir), "<profiles>": str(inst.profiles_dir),
                                "<downloads>": str(inst.downloads_dir) if inst.downloads_dir else None})
                profile_dir = inst.profiles_dir / inst.profile
                real = [x for x in inst.mods if x.kind == "mod"]
                try:
                    xe = dryrun.find_xedit_exe(inst)
                except dryrun.Refused:
                    xe = None
                about["modlist"] = {
                    "game": inst.game_name, "profile": inst.profile, "mods": len(real),
                    "mods_enabled": sum(x.enabled for x in real),
                    "plugins_active": sum(1 for r in m.plugins.values() if r.active),
                    "problems": len(m.issues), "notes": list(inst.notes),
                    "game_folder": (inst.game_dir.name if inst.game_dir else ""),
                    "game_folder_inside_modlist": bool(inst.game_dir and str(inst.game_dir).lower().startswith(
                        str(inst.root).lower())),
                    "xedit": {"title": xe.title, "own_arguments": xe.arguments} if xe else None,
                    "tools": [{"title": e.title, "program": Path(e.binary.replace("\\", "/")).name,
                               "output_mod": inst.output_mods.get(e.title, "")} for e in inst.executables]}
            if self.changes is not None:
                try:
                    pr = self.changes.probe_public()
                    about["probe"] = {"state": pr.get("state", ""), "reason": pr.get("reason", ""),
                                      "steps": [[x.get("key"), x.get("result", ""), x.get("detail", "")] for x in pr.get("steps", [])]}
                except Exception:
                    about["probe"] = {"state": "unknown"}
            items = savelog.collect(session_dir, profile_dir, paths.home(), about)
            cleaner = agent_mod.Clean(folders)          # the same rules as for what Claude reads (MT120)
            return items, cleaner, savelog.archive_name(cleaner.text(s.name))

        if self.saver.start(gather):
            log.info("packing this session's logs for download")
        return self.saver.public()

    def save_take(self) -> tuple[Path, str] | None:
        """The packed archive, once, for the server to send and remove."""
        return self.saver.take()

    def history_events(self) -> dict:
        """Everything ModTrap changed in this session's modlist (MT15, DESIGN§12), newest first. Read only: the
        file is written by the jobs that change things."""
        s = self.session
        events: list = []
        if s is not None:
            try:
                with open(self.store.dir(s.id) / "history.jsonl", "rb") as f:
                    for ln in f.read(64 * 1024 * 1024).decode("utf-8", "replace").splitlines():
                        try:
                            e = json.loads(ln)
                        except ValueError:
                            continue
                        if isinstance(e, dict):
                            events.append(e)
            except OSError:
                pass
        out = {"events": events[::-1][:2000], "total": len(events), "jobs": [], "can_change": self.changes is not None}
        if self.changes is not None:                    # the jobs themselves, standing or not (WHY§67)
            out["jobs"] = ([dict(j, what="demaster") for j in self.changes.demaster_jobs()] +
                           [dict(j, what="add") for j in self.changes.jobs() if not self.changes.elsewhere(self.changes._jobs_dir() / j["job"])])
            out["jobs"].sort(key=lambda j: j.get("when", ""), reverse=True)
            out["list_jobs"] = [j for j in self.changes.list_jobs() if not self.changes.elsewhere(self.changes._jobs_dir() / j["job"])]      # every change made on the Modlist page, each with its Revert (MT66)
        return out

    def home(self) -> dict:
        """What the Home page tells beside the round's own state (MT121): the crash logs, how many mods have a newer
        version, the last change, and when the modlist was read. It only reads, and little: of the crash logs only the
        newest, of the history only its end; the newer versions are counted once for each reading and each scan."""
        m = self._need()
        crashes: dict = {"logs": 0, "when": 0.0, "at": ""}
        try:
            logs = gamelogs.listing(m.instance, "crash")
            if logs:
                new = logs[0]
                known = ("crash", str(new["path"]), new["size"], new["when"])        # as crashlogs.groups keeps it
                memo = self.agent.memo
                if known not in memo:
                    memo[known] = crashlogs.parse(gamelogs.text(new["path"])[0])
                crashes = {"logs": len(logs), "when": new["when"], "at": crashlogs.anchor(memo[known])[0] if memo[known] else ""}
        except Exception as e:                                  # a log that cannot be read is no reason to have no Home page
            log.warn("the crash logs could not be looked at: %s", logbook.why(e))
        key, added = self._updates_for()
        u = self.updating
        going = u.work.get("state") == "going"
        last = u.store.get("last") or {}
        have = self._home_newer
        if not going and (have is None or have[0] is not m or have[1] != (last, added)):
            acc = u.account(m, key, added)
            have = self._home_newer = (m, (last, added), acc["counts"]["update"], acc["wrong"])
        event = None
        if self.session is not None:
            try:
                with open(self.store.dir(self.session.id) / "history.jsonl", "rb") as f:
                    f.seek(max(0, f.seek(0, os.SEEK_END) - 64 * 1024))
                    for ln in reversed(f.read().decode("utf-8", "replace").splitlines()):
                        try:
                            event = json.loads(ln)
                        except ValueError:
                            continue
                        if isinstance(event, dict):
                            break
                        event = None
            except OSError:
                pass
        return {"read": self._read_at, "crashes": crashes, "last": event,
                "updates": {"newer": have[2] if have is not None and have[0] is m else 0, "wrong": have[3] if have is not None and have[0] is m else [], "asked": last.get("when") or 0, "going": going}}

    def tool_stop(self) -> dict:
        if self.tooljob is None:
            raise Bad("no tool was started from here")
        self.tooljob.stop()
        return self.tooljob.public()

    def _to_demaster(self, body: dict) -> list[str]:
        """The mods a dry run is for: the library's mods as the page names them, without those a demaster in place
        has taken out already (MT87). Those stay as they are; what is added is demastered on top of them."""
        mods = self._mods(body)
        if self.changes is None:
            return mods
        left = self.changes.waiting(mods)
        if mods and not left:
            raise Bad("every mod of the library is demastered already: tick another mod on Pick mods to add it")
        return left

    def dry_plan(self, body: dict) -> dict:
        if self._locked():
            raise Bad(self._locked())
        try:
            return dryrun.plan(self._need(), self._to_demaster(body)).public()
        except dryrun.Refused as e:
            raise Bad(str(e)) from None

    def dry_start(self, body: dict) -> dict:
        m = self._need()
        with self._lock:
            if self._busy():
                raise Bad("a dry run is already going")
            if self.unsettled():
                raise Bad(self.unsettled() + "; try again in a moment")
            if self._locked():
                raise Bad(self._locked())
            s = self.session
            try:
                p = dryrun.plan(m, self._to_demaster(body))
                base = self.store.dir(s.id) / "jobs" if s is not None else None
                job = dryrun.Job(m, p, dryrun.new_job_dir(base), launcher=self._launch, running=self.running,
                                 poll=self.poll, closer=self.closer, presser=self.presser)
            except dryrun.Refused as e:
                raise Bad(str(e)) from None
            job.on_end = self.save_log
            self.job = job
            if s is not None:
                s.last_job = job.id
                self.store.save(s)
        logbook.set_masks({"<modlist>": self.folder, "<game>": str(m.instance.game_dir) if m.instance.game_dir else None,
                           "<mods>": str(m.instance.mods_dir), "<job>": str(job.dir), "<modtrap>": str(paths.home())})
        job.start()
        return job.public()

    def _touched_for(self, mods: list[str]) -> tuple[dict | None, str]:
        """What dry runs of these mods told about the records they really change (XE01§18), and those dry runs'
        ids; (None, "") when no dry run at hand told it. The dry run in hand is looked at first, then this
        session's earlier ones: what a mod changes stays true after the modlist has moved on (WHY§66). A library
        whose mods were demastered in several goes (MT87) is told by the dry run of each go, newest first: what one
        told of a plugin is not overwritten by an older one."""
        want = set(mods)
        told: dict = {}
        counts: dict = {}
        ids: list[str] = []
        covered: set[str] = set()

        def take(plan_mods: object, res: object, name: str) -> None:
            if not isinstance(plan_mods, list) or not plan_mods or not set(plan_mods) <= want or set(plan_mods) <= covered:
                return
            if not isinstance(res, dict) or not res.get("touched") or not isinstance(res.get("changes"), dict):
                return                                   # told by a script that tells stakes (WHY§69), or not at all
            for k, v in res["touched"].items():
                told.setdefault(k, v)
            for k, v in res["changes"].items():
                counts.setdefault(k, v)
            covered.update(plan_mods)
            ids.append(name)

        job = self.job
        if job is not None:
            pub = job.public()
            if pub.get("state") == "done":
                take(pub.get("plan", {}).get("trapped_mods"), pub.get("result"), str(pub.get("id", "")))
        s = self.session
        if s is not None and covered != want:
            try:
                folders = sorted((p for p in (self.store.dir(s.id) / "jobs").iterdir()
                                  if p.is_dir() and p.name.startswith("dryrun-")), reverse=True)[:40]
            except OSError:
                folders = []
            for d in folders:
                if covered == want:
                    break
                if d.name in ids:
                    continue
                try:
                    with open(d / "job.json", "rb") as f:
                        meta = json.loads(f.read(4 * 1024 * 1024).decode("utf-8"))
                    plan_mods = meta.get("plan", {}).get("trapped_mods")
                    if not isinstance(plan_mods, list) or not plan_mods or not set(plan_mods) <= want or set(plan_mods) <= covered:
                        continue
                    with open(d / "result.json", "rb") as f:
                        res = json.loads(f.read(64 * 1024 * 1024).decode("utf-8"))
                except (OSError, ValueError, AttributeError, TypeError):
                    continue
                take(plan_mods, res, d.name)
        if not ids:
            return None, ""
        return dict(told, **{"": counts}), "+".join(ids)

    def steps(self, body: dict) -> dict:
        """The steps for the ticked mods (DESIGN§14). The part that reads folders takes seconds on a large list:
        it runs once, off the request, and the answer says while it is still going."""
        m = self._need()
        mods = body.get("mods")
        if not isinstance(mods, list) or len(mods) > 50 or not all(isinstance(x, str) and x for x in mods):
            raise Bad("the ticked mods did not arrive")
        touched, told_by = self._touched_for(mods)
        key = (id(m), tuple(sorted(mods)), told_by)
        with self._lock:
            started = key in self._deep
            if not started and mods:
                self._deep = {k: v for k, v in self._deep.items() if k[0] == id(m)}     # an older reading's are dropped
                self._deep[key] = None
        if not started and mods:
            def work() -> None:
                try:
                    found = steps.look_deeper(m, mods, touched)
                except Exception as e:
                    log.warn("looking into the ticked mods' folders failed: %s", logbook.why(e))
                    found = {}
                with self._lock:
                    self._deep[key] = found
            threading.Thread(target=work, name="steps-deep", daemon=True).start()
        deep = self._deep.get(key)
        job = self.job.public() if self.job else None
        out = steps.compile_steps(m, mods, job, deep, auto=self.changes is not None,
                                  going=self.changes is not None and self.changes.dm_state in ("working", "verified"),
                                  tools_run=self.changes.tools_run() if self.changes is not None else None,
                                  placed=self.changes is not None and self.changes._placed() is not None,
                                  judged_files=judged.load(), order=self._places_for(mods),
                                  self_run=self.settings().get("tools_self") is not False,
                                  checked=self._checked_for(mods) if mods else None, left=self._tools_left(mods) if mods else None)
        out["looking"] = bool(mods) and deep is None
        out["toolcheck"] = self._check_public()
        return out

    def _places_for(self, mods: list[str]) -> dict | None:
        """The places of the demaster in place (MT104), where it is a demaster of one of these mods."""
        got = self.changes.places_public() if self.changes is not None else None
        if got is None or not ({instance.fold(n) for n in mods} & {instance.fold(n) for n in got.get("for", [])}):
            return None
        return got

    # --- adding mods (MT21, DESIGN§16): read-only ------------------------------------------------------------------

    def add_resolve(self, body: dict) -> dict:
        """What the dropped files and folders are in this MO2, by their names (DESIGN§16.1)."""
        m = self._need()
        items = body.get("items")
        if (not isinstance(items, list) or not items or len(items) > 50 or not all(
                isinstance(x, dict) and isinstance(x.get("name"), str) and 0 < len(x["name"]) <= 300 for x in items)):
            raise Bad("what was dropped could not be used")
        inst = m.instance
        names = {instance.fold(x.name) for x in inst.mods if x.kind == "mod"}
        index: dict | None = {}
        if any(instance.fold(x["name"].strip()) not in names for x in items):
            hit = self._installed
            if hit is None or hit[0] is not m:
                hit = (m, adding.installed_from(inst))        # one small read of each mod's meta.ini
                self._installed = hit
            index = hit[1]
        got = adding.resolve(inst, [{"name": x["name"]} for x in items], index)
        log.info("add: %d dropped, %d found in MO2", len(got), sum(1 for g in got if g["mods"]))
        return {"items": got}

    # Archives taken in (DESIGN§16.1): kept and unpacked in the session's own folder, never in the modlist.

    def _incoming(self) -> Path:
        if self.session is None:
            raise Bad("open a modlist first: a dropped mod is kept with the session of its modlist")
        return self.store.dir(self.session.id) / "incoming"

    def _save_staged(self, rec: dict) -> None:
        try:
            paths.write_atomic(Path(rec["dir"]) / "staged.json", json.dumps(
                {k: rec.get(k, "") for k in ("id", "archive", "name", "state", "note", "root", "files", "kind", "source",
                                             "installer", "options", "raw", "picks", "updates", "meta")},
                ensure_ascii=False).encode("utf-8"))
        except OSError:
            pass

    def _load_staged(self) -> None:
        """The archives this session took in before, as they were left; one that was still being unpacked when
        ModTrap closed is marked so."""
        self._staged = {}
        try:
            base = self._incoming()
            folders = sorted(p for p in base.iterdir() if p.is_dir())
        except (OSError, Bad, sessions.Refused):
            return
        for d in folders:
            try:
                with open(d / "staged.json", "rb") as f:
                    rec = json.loads(f.read(1024 * 1024).decode("utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(rec, dict) or rec.get("id") != d.name:
                continue
            rec["dir"] = str(d)
            if rec.get("state") in ("copying", "unpacking"):
                rec["state"], rec["note"] = "failed", "ModTrap was closed while this was being unpacked. Drop it again."
            self._staged[d.name] = rec
        self._prune_staged()

    def _source_for(self, old: str, new: str, said: dict | None = None) -> dict:
        """What a newer version inherits of the older mod's source (WHY§109): MO2's name of the game and the mod's
        number at Nexus, or its web address; and the owner's own source link, which is kept for the new mod too. Where
        the older mod's own record names none, what ModTrap knows of it from elsewhere is handed on (MT126): the mark a
        browser left on its archive, the download's record, a meta file given, the Wabbajack file. That goes by the older
        mod or its archive, and would be lost with them. A release or a file that an address names is the older
        version's, and is left out: the newer one would be taken for it. An archive that says itself that it is of
        another page at Nexus (`said`, what its name tells) is of that page: the owner chose it by hand."""
        m = self.model
        mod = m.instance.mod(old) if m is not None else None
        if mod is None or mod.folder is None:
            return {}
        from . import sources
        g = sources._ini(mod.folder / "meta.ini").get("general", {})
        got = sources.mod_meta_of({"general": g})
        def whole(url: str) -> str:
            hit = sources.github_repo(url) if url else None
            if hit:
                return "https://github.com/" + hit[0]
            page = sources.NEXUS_PAGE.match(url or "")
            return "https://www.nexusmods.com/%s/mods/%s" % (page.group(1).lower(), page.group(2)) if page else url
        out = {"game": g.get("gamename", ""), "mod_id": got["mod_id"], "url": whole(got["url"])}
        if not out["mod_id"] and not out["url"]:
            try:
                row = next((r for r in self.updating.rows(m, *self._updates_for())[0] if r["mod"] == mod.name), None)
                if row is not None and row["host"] == "nexus" and row["mod_id"]:
                    said = self._source_said({"mod_id": row["mod_id"]})
                    if said and sources.nexus_game(said["game"]) == row["game"]:
                        out.update(game=said["game"], mod_id=row["mod_id"])
                    else:
                        out["url"] = "https://www.nexusmods.com/%s/mods/%d" % (row["game"], row["mod_id"])
                elif row is not None:
                    out["url"] = "https://github.com/" + row["repo"] if row["repo"] else whole(row["url"])
            except Exception as e:                          # the update goes on without it: a source can be given by hand
                log.warn("where “%s” came from could not be handed on: %s", old, logbook.why(e))
        page = sources.NEXUS_PAGE.match(out["url"])
        known = out["mod_id"] or (int(page.group(2)) if page else 0)
        moved = self._source_said(said) if said and said.get("mod_id") and said["mod_id"] != known else {}
        if moved:
            out = {"game": moved["game"], "mod_id": moved["mod_id"], "url": ""}
        try:
            key, _added = self._updates_for()
            given = sources.given_load()
            link = given["links"].get(key, {}).get(instance.fold(old))
            page = sources.NEXUS_PAGE.match(link or "")
            if link and said and said.get("mod_id") and (page is None or int(page.group(2)) != said["mod_id"]):
                link = None                                 # the archive names a page of its own
            favs = given["favourites"].get(key, [])
            fav = instance.fold(old) in favs and instance.fold(new) not in favs
            if link:
                given["links"].setdefault(key, {})[instance.fold(new)] = whole(link)
            if fav:
                given["favourites"][key] = sorted(set(favs) | {instance.fold(new)})     # a favourite's newer version is one too (MT49)
            if link or fav:
                sources.given_save(given)
        except Exception:
            pass
        return {k: v for k, v in out.items() if v}

    def _source_said(self, said: dict) -> dict:
        """A new mod's source as its download's name tells it (MT53): the mod's number at Nexus and the version, with
        MO2's own name for the game as the modlist's other mods carry it. So a mod installed from a file fetched at
        Nexus can be asked about for updates afterwards."""
        if not said.get("mod_id"):
            return {}
        m = self.model
        game = ""
        if m is not None:
            from . import sources
            for mod in m.instance.mods[:400]:
                if mod.kind == "mod" and mod.folder is not None:
                    game = sources._ini(mod.folder / "meta.ini").get("general", {}).get("gamename", "")
                    if game:
                        break
        return {k: v for k, v in {"game": game, "mod_id": said["mod_id"], "version": said.get("version", ""), "file_id": said.get("file_id", 0)}.items() if v} if game else {}

    def _file_said(self, archive: str, said: dict) -> dict | None:
        """Which file of a mod's page at Nexus an archive is, by the file's own code at the end of its name
        (TL01§31, WHY§151): {"id", "version", "label"}, from what is kept of the page, or from the page itself,
        asked once and waited for a few seconds. None where the name carries no code or the page does not answer."""
        if not said.get("mod_id") or not said.get("code"):
            return None
        from . import sources
        game = sources.nexus_game(self._source_said(said).get("game", ""))
        if not game:
            return None
        store = self.updating.store
        got = updates_mod.file_by_code(store, game, said["mod_id"], archive)
        if got is None:
            def ask() -> None:
                try:
                    why = updates_mod.ask_files({"host": "nexus", "game": game, "mod_id": said["mod_id"]}, self.updating.net, store)
                    if why:
                        log.info("which file of its page “%s” is could not be asked: %s", archive, why)
                except Exception as e:
                    log.warn("asking Nexus which file “%s” is failed: %s", archive, logbook.why(e))
            t = threading.Thread(target=ask, name="which-file", daemon=True)
            t.start()
            t.join(6.0)
            got = updates_mod.file_by_code(store, game, said["mod_id"], archive)
        return got

    def _new_staged(self, archive: str, source: str, updates: str = "", version: str = "") -> dict:
        """`updates`: the mod of the modlist this archive is a newer version of (MT40); the new mod is then named
        after it, with the version."""
        base = self._incoming()
        sid = secrets.token_hex(5)
        d = base / sid
        d.mkdir(parents=True, exist_ok=False)
        m = self.model
        taken = self._names_taken()
        if updates and m is not None and m.instance.mod(updates) is None:
            updates = ""
        said = adding.from_archive_name(archive)          # what a site wrote into the file's name (TL01§31)
        # A mod is named by its title and its version (MT67). The version: what the source said of the file where
        # it is known (the Updater, a download's own record), else what the file's name says; a file inside the
        # archive can still say it once it is unpacked. The title: the file's name without what the site added, or,
        # for a newer version, the name of the mod it replaces without that mod's version.
        # Where the name ends with a file's own code, as a download from Nexus does, the page says which file it is,
        # and that file's version is the one taken: the version written into such a name is not always the file's
        # (WHY§151). The page is asked once where nothing kept knows the file; without an answer the name stands.
        found = None if version or updates else self._file_said(archive, said)
        if found is not None and adding.clean_version(found["version"]):
            if adding.clean_version(found["version"]) != adding.clean_version(said.get("version", "")):
                log.info("“%s” is version %s by its page at Nexus (file %d); its name says %s", archive, found["version"], found["id"], said.get("version") or "nothing")
            said = dict(said, version=found["version"])
        if found is not None:
            said = dict(said, file_id=found["id"])
        version = adding.clean_version(version) or adding.clean_version(said.get("version", ""))
        title = said["stem"] or "New mod"
        if updates:
            old = m.instance.mod(updates)
            from . import sources
            was = sources.mod_meta(old.folder).get("version", "") if old is not None and old.folder is not None else ""
            title = adding.title_of(updates, was)
        name = adding.mod_name(title, version)
        if updates and not version:
            name = "%s (new)" % name
        wanted = self._wanted_names.pop(instance.fold(updates), "") if updates else ""      # the name the owner gave for this update (MT67)
        name = self._free_name(wanted or name, taken)
        rec = {"id": sid, "archive": archive, "name": name, "state": "copying", "note": "", "root": "", "files": 0,
               "kind": "", "source": source, "dir": str(d), "installer": "", "options": [], "raw": "", "picks": {},
               "updates": updates, "meta": self._source_for(updates, name, said) if updates else self._source_said(said),
               "version": version, "title": title, "named": bool(wanted), "already": []}
        if m is not None and not updates:                 # is this mod in the modlist already? (MT65)
            try:
                rec["already"] = dupes.same_as(m, self.updating.rows(m, *self._updates_for())[0], archive)
            except Exception as e:
                log.warn("whether “%s” is in the modlist already could not be told: %s", archive, logbook.why(e))
            for e in rec["already"]:
                log.info("“%s” is in the modlist already as “%s”%s (%s); the file given is %s", archive, e["mod"], " version %s" % e["version"] if e["version"] else "",
                         e["how"], "version %s" % e["mine"] if e["mine"] else "of no version its name tells")
        self._staged[sid] = rec
        self._save_staged(rec)
        return rec

    @staticmethod
    def _name_given(name: object) -> str:
        """A mod's name as the owner typed it, or Bad with what a name may not be."""
        new = re.sub(r"\s+", " ", name).strip() if isinstance(name, str) else ""
        if not new or len(new) > 200 or re.search(r'[<>:"/\\|?*\x00-\x1f]', new) or new[0] in "+-*#" or new.endswith(".") or new.lower().endswith("_separator"):
            raise Bad("give the mod a name of up to 200 characters, without any of  < > : \" / \\ | ? *  and not beginning with + - * or #")
        return new

    def add_name(self, body: dict) -> dict:
        """The owner's own name for a mod about to be installed (MT67): for an archive on the Installer tool's list
        (`id`), or for the update of a mod that is still to be fetched (`updates`)."""
        m = self._need()
        new = self._name_given(body.get("name"))
        taken = {instance.fold(x.name) for x in m.instance.mods}
        mod = body.get("updates")
        if isinstance(mod, str) and mod:
            if m.instance.mod(mod) is None:
                raise Bad("that is not a mod of this modlist")
            if instance.fold(new) in taken:
                raise Bad("MO2 already has a mod called “%s”: the newer version needs a name of its own, since the older one is kept" % new)
            self._wanted_names[instance.fold(mod)] = new
            return {"name": new, "updates": mod}
        rec = self._staged.get(body.get("id")) if isinstance(body.get("id"), str) else None
        if rec is None:
            raise Bad("that is not on the list")
        taken = self._names_taken(rec)
        if instance.fold(new) in taken:
            raise Bad("MO2 already has a mod called “%s”, or one is about to be installed under that name" % new)
        if new != rec["name"]:
            log.info("“%s” will be installed as “%s” (the owner's name for it; ModTrap's was “%s”)", rec["archive"], new, rec["name"])
            rec["name"], rec["named"] = new, True
            self._save_staged(rec)
            with self._lock:
                self._adding = {}                         # what was read of it was read under its other name
        return self._staged_public(rec)

    def add_propose(self, body: dict) -> dict:
        """The name ModTrap would give the newer version of a mod: its title, and the version the source names."""
        m = self._need()
        mod = m.instance.mod(body.get("updates")) if isinstance(body.get("updates"), str) else None
        if mod is None:
            raise Bad("that is not a mod of this modlist")
        row = next((r for r in self.updating.rows(m, *self._updates_for())[0] if r["mod"] == mod.name), None) or {}
        try:
            verdict = next((r for r in self.updates_state()["rows"] if r["mod"] == mod.name), {})
        except Exception:
            verdict = {}
        version = adding.clean_version(verdict.get("newest") or "")
        name = adding.mod_name(adding.title_of(mod.name, row.get("version") or ""), version)
        taken = {instance.fold(x.name) for x in m.instance.mods}
        return {"name": self._free_name(name if version else "%s (new)" % name, taken), "version": version, "was": row.get("version") or ""}

    WAITING = ("copying", "unpacking", "ready", "installer")     # an archive taken in whose mod is still to be installed

    def _names_taken(self, but: dict | None = None) -> set[str]:
        """The names a mod about to be installed cannot have (folded): every mod and folder of the modlist, and
        every archive taken in that is still to be installed. A record of an archive whose mod was installed, or
        that could not be taken in, holds no name (MT79): its mod is in the modlist under that name, and is found
        there; or the mod has left the modlist since, and the name is free again. Counting such a record gave a
        mod installed a second time "(2)" with no other mod of that name anywhere."""
        m = self.model
        taken = {instance.fold(x.name) for x in m.instance.mods} if m is not None else set()
        return taken | {instance.fold(r["name"]) for r in self._staged.values() if r is not but and r.get("state") in self.WAITING}

    @staticmethod
    def _free_name(name: str, taken: set[str]) -> str:
        out, n = name, 2
        while instance.fold(out) in taken:
            out, n = "%s (%d)" % (name, n), n + 1
        return out

    def _version_found(self, rec: dict, version: str, where: str) -> None:
        """A version that came to light after the archive was taken in (its download's own record, a file inside
        it): the mod is named with it, unless it has one already."""
        version = adding.clean_version(version)
        if not version or rec.get("version"):
            return
        taken = self._names_taken(rec)
        was = rec["name"]
        rec["version"] = version
        if not rec.get("named"):                          # a name the owner gave stays as given
            rec["name"] = self._free_name(adding.mod_name(rec.get("title") or adding.title_of(was), version), taken)
        if rec.get("meta") and not rec["meta"].get("version"):
            rec["meta"]["version"] = version
        for e in rec.get("already") or []:
            e["mine"], e["newer"] = version, dupes.newer(version, e.get("version", ""))
        log.info("“%s” is version %s by %s: the mod is named “%s”", rec["archive"], version, where, rec["name"])
        self._save_staged(rec)

    def _unpack(self, rec: dict, src: Path) -> None:
        """Off the request: unpack, then find the mod inside (DESIGN§16.1)."""
        d = Path(rec["dir"])
        try:
            got = unpack.unpack(src, d / "files", self.seven_zip)
            lay = unpack.layout(d / "files")
            rec.update(kind=got["kind"], files=got["files"], root=str(lay["root"]))
            self._version_found(rec, adding.info_version(Path(lay["root"])), "the mod's own installer file")
            if lay["installer"]:
                # An installer that asks which parts to install (DESIGN§16.1): the questions are asked on the
                # page; the answers build the mod's folder. One ModTrap cannot read is handed to MO2.
                rec.update(state="installer", raw=str(lay["root"]), root="", picks={},
                           installer="fomod" if lay["installer"] == "fomod" else "folders",
                           options=list(lay.get("options", []))[:200],
                           note="This mod asks which parts to install. Answer below; ModTrap then builds the mod "
                                "from your answers.")
                try:
                    self._installer_of(rec)
                except fomod.Unreadable as e:
                    rec.update(installer="", note="This mod comes with an installer ModTrap cannot read (%s) Install "
                               "it in MO2, leave it disabled, press Rescan here, and find it in the box above." % e)
            else:
                rec.update(state="ready", note="" if lay["sure"] else
                           "ModTrap did not find the usual game folders in this archive and took it as it is. If it "
                           "is not a mod for the game's Data folder, it does not belong in MO2's mod list.")
            log.info("add: unpacked “%s” (%s, %d files%s): %s", rec["archive"], got["kind"], got["files"],
                     "" if got["kind"] == "zip" else ", by " + got.get("by", "7-Zip"), rec["state"])
        except unpack.Refused as e:
            rec.update(state="failed", note=str(e))
            log.warn("add: “%s” was not taken in: %s", rec["archive"], e)
        except Exception as e:
            rec.update(state="failed", note="Unpacking failed: %s" % logbook.why(e))
            log.warn("add: unpacking “%s” failed: %s", rec["archive"], logbook.why(e))
        finally:
            self._save_staged(rec)

    def _installer_of(self, rec: dict) -> fomod.Installer:
        if rec.get("installer") == "fomod":
            path = fomod.find(Path(rec["raw"]))
            if path is None:
                raise fomod.Unreadable("its installer file is no longer there.")
            return fomod.read(path)
        if rec.get("installer") == "folders":
            return fomod.from_folders([str(x) for x in rec.get("options", [])])
        raise fomod.Unreadable("it has no installer ModTrap can read.")

    def _game_said(self, inst) -> dict:
        """The game's version for the page (MT106): the version, and the file it was read from."""
        g = gamever.of(inst)
        return {"version": gamever.short(g["version"]) if g["version"] else "", "file": g["game"], "folder": g["folder"],
                "extender": gamever.short(g["extender_version"]) if g["extender_version"] else "", "vr": g["vr"]}

    def _game(self) -> dict | None:
        """The game the modlist runs, as MO2 reads it (MT106): its program file's version and its script extender's."""
        m = self.model
        return gamever.of(m.instance) if m is not None else None

    def _plugin_state(self, name: str) -> str:
        """A plugin's standing in the load order, in an installer's words (MO02§5)."""
        m = self.model
        r = m.row(name) if m is not None else None
        if r is None or r.source is None:
            return "Missing"
        return "Active" if r.active else "Inactive"

    def _installer_rec(self, body: dict) -> tuple[dict, dict]:
        sid = body.get("id")
        rec = self._staged.get(sid) if isinstance(sid, str) else None
        if rec is None or not rec.get("installer"):
            raise Bad("that mod has no questions to answer")
        picks = body.get("picks", {})
        if not isinstance(picks, dict) or len(picks) > 2000 or not all(
                isinstance(k, str) and len(k) < 20 and isinstance(v, list) and len(v) < 2000 for k, v in picks.items()):
            raise Bad("the answers did not arrive")
        # A newer version begins with the answers the older one was installed with, where ModTrap has them (MT84);
        # every group the owner answers now is the owner's.
        before = self._installer_before(rec)
        # Under them, the answers this very archive was built from before (MT86): a build that is asked again, on
        # the Updater tool or after an update that did not go through, begins as it was answered.
        own = rec.get("picks") if isinstance(rec.get("picks"), dict) else {}
        if before.get("picks") or own:
            picks = {**(before.get("picks") or {}), **own, **picks}
        return rec, picks

    def add_installer_image(self, body: dict) -> dict:
        """The picture an installer shows for one of its options, from ModTrap's unpacked copy of the archive (MT86)."""
        sid, key = body.get("id"), body.get("option")
        rec = self._staged.get(sid) if isinstance(sid, str) else None
        if rec is None or rec.get("installer") != "fomod" or not isinstance(key, str) or len(key) > 40:
            raise Bad("that is not an option of an installer ModTrap has unpacked")
        try:
            data, kind = fomod.image(self._installer_of(rec), Path(rec["raw"]), key)
        except fomod.Unreadable as e:
            return {"none": str(e)}
        except OSError as e:
            return {"none": logbook.why(e)}
        return {"type": kind, "data": base64.b64encode(data).decode("ascii")}

    def _choices_keep(self, rec: dict) -> None:
        """Notes the answers a mod's installer was given, by name, in ModTrap's own folder (MT84): the next version's
        installer shows them, and begins with them. Nothing is written into the mod."""
        if rec.get("installer") != "fomod":
            return
        try:
            from . import sources
            v = fomod.view(self._installer_of(rec), rec.get("picks") or {}, self._plugin_state, self._game())
            key = self._updates_for()[0]
            given = sources.given_load()
            given["choices"].setdefault(key, {})[instance.fold(rec["name"])] = {
                "mod": rec["name"], "archive": rec.get("archive", ""), "when": time.strftime("%Y-%m-%dT%H:%M:%S"), "groups": fomod.chosen(v["steps"])}
            sources.given_save(given)
        except (fomod.Unreadable, OSError, ValueError) as e:
            log.warn("the answers given to the installer of “%s” could not be noted: %s", rec.get("name", ""), logbook.why(e))

    def _installer_before(self, rec: dict) -> dict:
        """What the older version of a mod being updated was installed with (MT84): {"mod": the older version,
        "by": "record" (the answers ModTrap noted at its install) or "files" (the options whose files are in its
        folder), "picks": those answers as picks for this installer (by record only), "options": the options
        marked, as "step.group.option"}. {} for a mod that is no update, or where nothing tells."""
        old = rec.get("updates") or ""
        if not old or rec.get("installer") != "fomod":
            return {}
        memo = self.__dict__.setdefault("_installer_befores", {})
        key = (rec["id"], old)
        if key in memo:
            return memo[key]
        out: dict = {}
        try:
            inst = self._installer_of(rec)
            from . import sources
            noted = sources.given_load()["choices"].get(self._updates_for()[0], {}).get(instance.fold(old))
            groups = noted.get("groups") if isinstance(noted, dict) else None
            if groups is None:
                # Installed by ModTrap before it noted answers: its unpacked copy still has them, by number.
                was = next((r for r in self._staged.values() if instance.fold(r.get("name", "")) == instance.fold(old) and r.get("installer") == "fomod"
                            and r.get("state") == "installed" and r.get("raw") and Path(r["raw"]).is_dir()), None)
                if was is not None:
                    groups = fomod.chosen(fomod.view(self._installer_of(was), was.get("picks") or {}, self._plugin_state, self._game())["steps"])
            if groups is not None:
                picks = fomod.prior_picks(inst, groups)
                kinds = {"%d.%d" % (si, gi): g.type for si, st in enumerate(inst.steps) for gi, g in enumerate(st.groups)}
                out = {"mod": old, "by": "record", "picks": picks,
                       "options": sorted(["%s.%d" % (k, i) for k, v in picks.items() for i in v] +
                                         ["%s.none" % k for k, v in picks.items() if not v and kinds.get(k) == "SelectAtMostOne"])}
            else:
                m = self.model
                mod = m.instance.mod(old) if m is not None else None
                if mod is not None and mod.folder is not None:
                    listed, cut = steps.walk(mod.folder)
                    if not cut:
                        older = {f.lower(): mod.folder / f for f in listed}
                        found = fomod.in_older(inst, Path(rec["raw"]), older)
                        if found:
                            out = {"mod": old, "by": "files", "picks": {}, "options": sorted(found)}
        except (fomod.Unreadable, OSError, ValueError, KeyError, TypeError) as e:
            log.warn("what “%s” was installed with could not be told: %s", old, logbook.why(e))
        if len(memo) > 40:
            memo.clear()
        memo[key] = out
        if out:
            log.info("add: the installer of “%s” shows what “%s” was installed with (%s): %d option(s)", rec["name"], old,
                     "the answers noted at its install" if out["by"] == "record" else "the options whose files are in its folder", len(out["options"]))
        return out

    def add_installer(self, body: dict) -> dict:
        """The installer's questions as they stand for the answers so far (DESIGN§16.1)."""
        rec, picks = self._installer_rec(body)
        try:
            v = fomod.view(self._installer_of(rec), picks, self._plugin_state, self._game())
        except fomod.Unreadable as e:
            raise Bad(str(e)) from None
        self._installer_marks(rec, v["steps"])
        before = self._installer_before(rec)
        marked = set(before.get("options") or [])
        for st in v["steps"]:
            for g in st["groups"]:
                if "%s.none" % g["key"] in marked:
                    g["none_before"] = before["by"]         # the older version was installed with none of this group
                for o in g["options"]:
                    if "%s.%d" % (g["key"], o["n"]) in marked:
                        o["before"] = before["by"]
        return {"id": rec["id"], "name": v["name"] or rec["name"], "steps": v["steps"], "problems": v["problems"],
                "files": len(v["files"]), "state": rec["state"],
                "before": {"mod": before["mod"], "by": before["by"], "options": len(marked)} if before else None}

    def _installer_marks(self, rec: dict, steps: list[dict]) -> None:
        """Marks each option of an installer with what it goes with in this modlist (MT81): the plugins its own
        conditions name and the masters of the plugins it installs, each as it stands in the load order. An option
        whose every such plugin is active is "there"; the game's own plugins say nothing and are left out."""
        memo = self.__dict__.setdefault("_installer_needs", {})
        got = memo.get(rec["id"])
        if got is None:
            def masters_of(path: Path) -> list[str]:
                try:
                    return list(plugin.read(path).masters)
                except (OSError, plugin.Unreadable):
                    return []
            try:
                got = fomod.needs(self._installer_of(rec), Path(rec["raw"]), masters_of) if rec.get("installer") == "fomod" else {}
            except (fomod.Unreadable, OSError):
                got = {}
            if len(memo) > 40:
                memo.clear()
            memo[rec["id"]] = got
        m = self.model
        for st in steps:
            for g in st["groups"]:
                for o in g["options"]:
                    have, lack = [], []
                    for name in got.get("%s.%d" % (g["key"], o["n"]), []):
                        r = m.row(name) if m is not None else None
                        if r is not None and r.source == instance.GAME:
                            continue
                        state = self._plugin_state(name).lower()
                        if state == "missing" and m is not None:
                            # Not in the load order, but a mod of the modlist that is disabled has it: said as that.
                            f = instance.fold(name)
                            held = next((x.name for x in m.instance.mods if x.kind == "mod" and any(instance.fold(p) == f for p in x.plugins)), "")
                            if held:
                                state = "disabled"
                        (have if state == "active" else lack).append({"name": name, "state": state})
                    if have or lack:
                        o["goes_with"] = {"there": not lack, "have": [x["name"] for x in have], "lack": lack}

    def add_choose(self, body: dict) -> dict:
        """Builds the mod's folder from the answers, in the session's folder; it is then analysed like any other."""
        rec, picks = self._installer_rec(body)
        if rec["state"] not in ("installer", "ready"):
            raise Bad("it is not ready to be answered")
        try:
            v = fomod.view(self._installer_of(rec), picks, self._plugin_state, self._game())
            if v["problems"]:
                raise Bad(" ".join(v["problems"]))
            d = Path(rec["dir"])
            n = 1
            while (d / ("built-%d" % n)).exists():
                n += 1
            got = fomod.build(v["files"], Path(rec["raw"]), d / ("built-%d" % n))
        except fomod.Unreadable as e:
            raise Bad(str(e)) from None
        except OSError as e:
            raise Bad("the mod could not be built from the answers: %s" % logbook.why(e)) from None
        if not got["copied"]:
            shutil.rmtree(d / ("built-%d" % n), ignore_errors=True)
            raise Bad("these answers install nothing")
        old = rec.get("root")
        rec.update(state="ready", root=str(d / ("built-%d" % n)), picks=picks, files=got["copied"],
                   note=("The installer names %d file(s) or folder(s) the archive does not have: %s. The mod may not "
                         "work as meant." % (len(got["missing"]), ", ".join(got["missing"][:5]))) if got["missing"] else "")
        if old and Path(old).parent == d and Path(old).name.startswith("built-"):
            shutil.rmtree(old, ignore_errors=True)
        self._save_staged(rec)
        log.info("add: built “%s” from its installer's answers (%d files)", rec["name"], got["copied"])
        return self._staged_public(rec)

    @staticmethod
    def _archive_name(name: object) -> str:
        if not isinstance(name, str):
            raise Bad("the dropped file has no usable name")
        name = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
        if not name or len(name) > 255 or name in (".", "..") or re.search(r'[<>:"|?*\x00-\x1f]', name):
            raise Bad("the dropped file has no usable name")
        return name

    def stage_fetched(self, path: Path, name: str, updates: str, version: str, meta: dict | None = None) -> dict:
        """A newer file ModTrap fetched for a mod (MT40): taken into the session's folder and unpacked, as a dropped
        archive is, and marked as a newer version of that mod."""
        self._need()
        name = self._archive_name(name)
        rec = self._new_staged(name, "fetched", updates=updates, version=version)
        rec["meta"] = {**rec.get("meta", {}), **{k: v for k, v in (meta or {}).items() if v}}
        target = Path(rec["dir"]) / "archive"
        try:
            shutil.move(str(path), str(target))
        except OSError as e:
            shutil.rmtree(rec["dir"], ignore_errors=True)
            self._staged.pop(rec["id"], None)
            raise Bad("the fetched file could not be taken in: %s" % logbook.why(e)) from None
        rec["state"] = "unpacking"
        self._save_staged(rec)
        log.info("add: took in “%s”, fetched as a newer version of “%s”", name, updates)
        threading.Thread(target=self._unpack, args=(rec, target), name="unpack", daemon=True).start()
        return self._staged_public(rec)

    def upload(self, name: str, length: int, stream, updates: str = "") -> dict:
        """A dropped archive, as its bytes: written into the session's folder as it arrives, then unpacked.
        `updates`: the mod of the modlist it is a newer version of, when the owner said so (MT40)."""
        self._need()
        name = self._archive_name(name)
        if updates and (not isinstance(updates, str) or self.model.instance.mod(updates) is None):
            raise Bad("that is not a mod of this modlist")
        if length <= 0:
            raise Bad("the dropped file is empty")
        base = self._incoming()
        base.mkdir(parents=True, exist_ok=True)
        try:
            free = shutil.disk_usage(base).free
        except OSError:
            free = None
        if free is not None and free < length * 2 + unpack.SPARE_BYTES:
            raise Bad("there is not enough room on the disk of ModTrap's work folder to take this file in and unpack "
                      "it (%s free)" % unpack.size_words(free))
        rec = self._new_staged(name, "upload", updates=updates)
        target = Path(rec["dir"]) / "archive"
        left = length
        try:
            with open(target, "wb") as f:
                while left:
                    block = stream.read(min(left, 1024 * 1024))
                    if not block:
                        break
                    f.write(block)
                    left -= len(block)
        except OSError as e:
            left = -1
            log.warn("add: “%s” could not be written: %s", name, logbook.why(e))
        if left:
            shutil.rmtree(rec["dir"], ignore_errors=True)
            self._staged.pop(rec["id"], None)
            raise Bad("the file did not arrive whole; drop it again")
        rec["state"] = "unpacking"
        self._save_staged(rec)
        log.info("add: took in “%s” (%s)", name, unpack.size_words(length))
        threading.Thread(target=self._unpack, args=(rec, target), name="unpack", daemon=True).start()
        return self._staged_public(rec)

    def add_take(self, body: dict) -> dict:
        """A dropped archive that is already in MO2's Downloads: read where it lies, no copy."""
        m = self._need()
        name = self._archive_name(body.get("name"))
        size = body.get("size")
        base = m.instance.downloads_dir
        src = base / name if base is not None else None
        try:
            ok = src is not None and src.is_file() and (not isinstance(size, int) or src.stat().st_size == size)
        except OSError:
            ok = False
        if not ok:
            raise Bad("that file is not in MO2's Downloads as it was dropped")
        rec = self._new_staged(name, "downloads")
        try:                                             # what MO2 and the browser recorded of the archive (WHY§109)
            from . import sources
            dl = sources.download_meta(base, name)
            url = dl.get("url") or sources.source_of_mark(sources.web_mark(src))
            rec["meta"] = {k: v for k, v in {"game": dl.get("game", ""), "mod_id": dl.get("mod_id", 0), "file_id": dl.get("file_id", 0),
                                             "version": dl.get("version", ""), "url": "" if dl.get("mod_id") else url}.items() if v}
        except Exception:
            rec["meta"] = {}
        rec["state"] = "unpacking"
        self._save_staged(rec)
        threading.Thread(target=self._unpack, args=(rec, src), name="unpack", daemon=True).start()
        return self._staged_public(rec)

    def _prune_staged(self) -> int:
        """ModTrap's unpacked copies of what is installed (MT81): the newest fifty are kept, for an Uninstall to put
        the mod back on the Installer tool's list; the older ones are removed from ModTrap's work folder. The mods
        themselves are in MO2 and are not touched; their Uninstall works without the copy. Archives that could not
        be taken in are kept by the same count."""
        gone = 0
        for kind in ("installed", "failed"):
            done = [r for r in self._staged.values() if r["state"] == kind]
            if len(done) <= STAGED_KEPT:
                continue

            def when(r: dict) -> float:
                try:
                    return (Path(r["dir"]) / "staged.json").stat().st_mtime
                except OSError:
                    return 0.0
            try:
                base = self._incoming()
            except (Bad, sessions.Refused):
                return gone
            for r in sorted(done, key=when)[:len(done) - STAGED_KEPT]:
                d = Path(r["dir"])
                if d.parent == base and re.fullmatch(r"[0-9a-f]{10}", d.name):
                    shutil.rmtree(d, ignore_errors=True)
                self._staged.pop(r["id"], None)
                gone += 1
        if gone:
            log.info("add: ModTrap's own unpacked copies of %d older install(s) were removed from its work folder; the newest %d are kept", gone, STAGED_KEPT)
        return gone

    def add_forget(self, body: dict) -> dict:
        """Takes an archive off the list and removes ModTrap's own copy of it. Nothing of the modlist is touched."""
        sid = body.get("id")
        rec = self._staged.get(sid) if isinstance(sid, str) else None
        if rec is None:
            raise Bad("that is not on the list")
        if rec["state"] in ("copying", "unpacking"):
            raise Bad("it is still being unpacked; take it off the list when that has ended")
        d = Path(rec["dir"])
        if d.parent == self._incoming() and re.fullmatch(r"[0-9a-f]{10}", d.name):
            shutil.rmtree(d, ignore_errors=True)
        self._staged.pop(sid, None)
        return {"forgotten": sid}

    @staticmethod
    def _staged_public(rec: dict) -> dict:
        out = {k: rec[k] for k in ("id", "archive", "name", "state", "note", "files", "kind")}
        out["updates"] = rec.get("updates", "")
        out["installer"] = bool(rec.get("installer"))
        out["picks"] = rec.get("picks") or {}
        out["already"] = rec.get("already") or []
        out["version"] = rec.get("version", "")
        out["title"] = rec.get("title", "")
        return out

    def add_status(self, body: dict) -> dict:
        """How the archives taken in stand, for the bulk installer (MT78): any number of them, and no analysis.
        {"staged": [as `_staged_public`], "gone": [ids no longer there]}"""
        self._need()
        ids = body.get("staged", [])
        if not isinstance(ids, list) or len(ids) > 5000 or not all(isinstance(x, str) for x in ids):
            raise Bad("which archives did not arrive")
        return {"staged": [self._staged_public(self._staged[i]) for i in ids if i in self._staged],
                "gone": [i for i in ids if i not in self._staged]}

    def add(self, body: dict) -> dict:
        """The analysis for the mods to add (DESIGN§16). It lists file names in many folders, which takes
        seconds on a large list: it runs once, off the request, and the answer says while it is still going."""
        m = self._need()
        mods = body.get("mods")
        if not isinstance(mods, list) or len(mods) > 20 or not all(isinstance(x, str) and 0 < len(x) <= 300 for x in mods):
            raise Bad("the mods to add did not arrive")
        ids = body.get("staged", [])
        if not isinstance(ids, list) or len(ids) > 20 or not all(isinstance(x, str) for x in ids):
            raise Bad("the mods to add did not arrive")
        recs = [self._staged[i] for i in ids if i in self._staged]
        status = [self._staged_public(r) for r in recs]
        gone = [i for i in ids if i not in self._staged]
        ready = [r for r in recs if r["state"] == "ready" and r["root"]]
        busy = any(r["state"] in ("copying", "unpacking") for r in recs)
        if not mods and not ready:
            return {"looking": False, "unpacking": busy, "mods": [], "steps": [], "staged": status, "gone": gone,
                    "summary": "Nothing to analyse yet.",
                    "added": self.changes.jobs() if self.changes is not None else []}
        # Which of the mods are newer versions of a mod of the modlist (MT49): the ones still unpacked say so
        # themselves; of the ones added, the add's own record says so, for as long as that add stands.
        before = body.get("before") or ""
        if not isinstance(before, str) or len(before) > 300:
            raise Bad("the place did not arrive")
        if before and before != adding.LAST:
            target = m.instance.mod(before)
            if target is None or target.kind not in ("mod", "separator", "foreign"):
                raise Bad("that is not an entry of MO2's mod list a mod can be put before")
        newer = {r["name"]: r["updates"] for r in ready if r.get("updates")}
        if self.changes is not None and mods:
            for j in self.changes.jobs():
                if j["state"] == "added":
                    for new_name, old_name in (j.get("updates") or {}).items():
                        if new_name in mods:
                            newer.setdefault(new_name, old_name)
        # A record answered again is built anew, in another folder: what was read of the first build is not it (MT86).
        key = (id(m), tuple(mods), tuple((r["id"], r.get("root") or "") for r in ready), tuple(sorted(newer.items())), before)
        with self._lock:
            started = key in self._adding
            if not started:
                self._adding = {k: v for k, v in self._adding.items() if k[0] == id(m)}
                self._adding[key] = None
        if not started:
            extra = [adding.staged_mod(r["name"], Path(r["root"])) for r in ready]

            def work() -> None:
                try:
                    found = adding.analyse(m, mods, read=self._cache.read, staged=extra, auto=self.changes is not None, updates=newer, before=before,
                                           seen_places=seen.load(self.store.dir(self.session.id)) if self.session is not None else None)
                    log.info("add: analysed %d mod(s): %s", len(found["mods"]), found["summary"])
                except Exception as e:
                    log.warn("analysing the mods to add failed: %s", logbook.why(e))
                    found = {"failed": "The analysis failed: %s" % logbook.why(e), "mods": [], "steps": []}
                with self._lock:
                    self._adding[key] = found
            threading.Thread(target=work, name="adding", daemon=True).start()
        got = self._adding.get(key)
        added = self.changes.jobs() if self.changes is not None else []
        rec = self.recjob.public() if self.recjob is not None else None
        if got is None:
            return {"looking": True, "unpacking": busy, "mods": [], "steps": [], "staged": status, "gone": gone,
                    "added": added, "records": rec}
        return dict(got, looking=False, unpacking=busy, staged=status, gone=gone, added=added, records=rec)

    def job_state(self) -> dict:
        """The dry run in hand, without its result (WHY§159). The page asks for this at every round; the result of
        a dry run of a mod half the list depends on is tens of megabytes, and sending and reading it every few
        seconds froze the page for as long each time. `has_result` says that there is one: `job_result` gives it
        once, without the records, and `job_file` one dependant's records when they are looked at."""
        pub = self._job_whole()
        if pub is None:
            return {"job": None}
        out = {k: v for k, v in pub.items() if k != "result"}
        out["has_result"] = bool(pub.get("result"))
        return {"job": out}

    def _job_whole(self) -> dict | None:
        """The dry run in hand with its result, for ModTrap's own use: never sent to the page as it is."""
        if not self.job:
            return None
        out = dict(self.job.public())
        # The modlist has been read again since (a demaster, a Rescan, a change in MO2): the result describes the
        # modlist as it was, and a demaster needs a fresh one (WHY§61).
        out["stale"] = bool(out.get("state") == "done" and not out.get("past")
                            and getattr(self.job, "model", None) is not self.model)
        return out

    JOB_ITEMS = 400            # the records of one dependant that the page is given, and of each the elements
    JOB_ELEMENTS = 40

    def job_result(self) -> dict:
        """The dry run's result for the page: every dependant with its counts and what would be done with it, and
        without its records."""
        pub = self.job.public() if self.job else None
        res = pub.get("result") if pub else None
        if not res:
            return {"id": pub.get("id", "") if pub else "", "result": None}
        files = [dict({k: v for k, v in f.items() if k != "items"}, item_count=len(f.get("items") or [])) for f in res.get("files", [])]
        return {"id": pub.get("id", ""), "result": {"files": files, "not_loaded": res.get("not_loaded", []),
                                                    "held_changed": res.get("held_changed", []), "missing": res.get("missing", [])}}

    def job_file(self, name: str) -> dict:
        """One dependant's records of the dry run in hand: the first `JOB_ITEMS`, each with its first elements."""
        pub = self.job.public() if self.job else None
        res = pub.get("result") if pub else None
        f = next((x for x in (res or {}).get("files", []) if x.get("name") == name), None) if isinstance(name, str) else None
        if f is None:
            raise Bad("that plugin is not in the dry run at hand")
        items = f.get("items") or []
        return {"id": pub.get("id", ""), "name": f["name"], "count": len(items),
                "items": [dict(it, elements=(it.get("elements") or [])[:self.JOB_ELEMENTS]) for it in items[:self.JOB_ITEMS]]}

    # --- answers ---------------------------------------------------------------------------------------------------

    def _need(self) -> model.Model:
        m = self.model
        if m is None:
            raise Bad("no modlist is open")
        return m

    # --- MO2: open or closed, for this modlist (WHY§58) ---------------------------------------------------------------

    def updated_on_disk(self) -> dict | None:
        """Have ModTrap's own files changed since this ModTrap started (WHY§67)? Then: the version now on disk
        (WHY§68). Looked at every few seconds."""
        when, was = self._code_seen
        if time.time() - when > 3:
            was = {"version": version.recorded()[0]} if version.code_mark() != version.STARTED else None
            self._code_seen = (time.time(), was)
        return was

    def _launch(self, cmd: list[str], cwd: str):
        """Starts MO2's command for a job. A MO2 that was not open before is then ModTrap's own for this run: it
        closes by itself afterwards, and until it has, nothing asks the owner whether to close it (WHY§67). The MO2
        plugin that fails after every run is switched off for it first, where Settings says so (MT92)."""
        if self.mo2()["state"] == "closed":
            self._mo2_plugin_off()
            self._mo2_ours = True
        return self.launcher(cmd, cwd)

    def mo2(self) -> dict:
        """Is MO2 open on this modlist? "open", "closed", or "unknown" (it cannot be told: then nothing that needs
        it closed is done). A MO2 of another modlist does not count: it has its own lists. Where it cannot be told
        which MO2 is running, a running MO2 counts as this one."""
        m = self.model
        mine = str(m.instance.root / dryrun.MO2_EXE) if m is not None else ""
        try:
            paths_now = self.program_paths(dryrun.MO2_EXE)
        except Exception:
            paths_now = None
        if paths_now is None:
            r = self.running(dryrun.MO2_EXE)
            st = {"state": "unknown" if r is None else "open" if r else "closed", "other": False}
        elif not paths_now:
            st = {"state": "closed", "other": False}
        elif not mine or any(dryrun.winauto.same_file(p, mine) for p in paths_now):
            st = {"state": "open", "other": False}
        else:
            st = {"state": "closed", "other": True}         # only the MO2 of another modlist is running
        if st["state"] == "closed":
            self._mo2_ours = False
        st["ours"] = st["state"] == "open" and self._mo2_ours
        return st

    def wait_mo2_gone(self, seconds: float = 45.0, poll: float = 0.5, ask_after: float = 5.0,
                      owners_too: bool = False) -> bool:
        """Waits for a MO2 that ModTrap itself started for a run to have gone, before a step that needs MO2 closed.
        Its end-of-run message is closed as it shows, and after some seconds it is asked to close (never ended).
        A MO2 the owner opened is left alone and not waited for, unless `owners_too`: the last step of a demaster
        whose confirmed plan said MO2 would be closed for it (WHY§67). True when no MO2 of this modlist is open."""
        m = self.model
        exe = str(m.instance.root / dryrun.MO2_EXE) if m is not None else ""
        start, asked = time.monotonic(), False
        while True:
            st = self.mo2()
            if st["state"] != "open":
                return st["state"] == "closed"
            if not (st.get("ours") or owners_too):
                return False
            waited = time.monotonic() - start
            if waited > seconds:
                return False
            try:
                dryrun.winauto.close_message(dryrun.MO2_EXE)
                if not asked and waited >= ask_after and exe:
                    asked = True
                    if self.ask_close(exe):
                        log.info("MO2 was asked to close%s (as a click on its X does)",
                                 ": ModTrap had started it for a run" if st.get("ours") else
                                 " for the demaster's last step, as its plan said")
            except Exception:
                pass
            time.sleep(poll)

    def mo2_closed(self) -> bool | None:
        st = self.mo2()["state"]
        return None if st == "unknown" else st == "closed"

    def mo2_close(self) -> dict:
        """Asks this modlist's MO2 to close, as a click on its X does: on the owner's word, and never by force."""
        m = self._need()
        if self._busy() or (self.changes is not None and self.changes.busy()) or \
                (self.tooljob is not None and self.tooljob.public().get("state") in ("starting", "preparing", "running")):
            raise Bad("ModTrap is running something through MO2 right now; wait until it has ended")
        if self.mo2()["state"] != "open":
            return {"asked": False, "mo2": self.mo2()}
        ours = self._mo2_ours
        asked = False
        try:
            asked = bool(self.ask_close(str(m.instance.root / dryrun.MO2_EXE)))
        except Exception:
            asked = False
        if not asked:
            raise Bad("MO2 could not be asked to close: close it yourself")
        log.info("MO2 was asked to close%s (as a click on its X does)",
                 ": ModTrap had started it for a run" if ours else ", on your word")
        self._mo2_seen = (0.0, {})
        return {"asked": True, "mo2": self.mo2()}

    def mo2_open(self) -> dict:
        """Starts this modlist's MO2, as a double click on it does."""
        m = self._need()
        exe = m.instance.root / dryrun.MO2_EXE
        if not exe.is_file():
            raise Bad("ModOrganizer.exe was not found in the modlist's folder")
        if self.mo2()["state"] == "open":
            return {"started": False, "mo2": self.mo2()}
        try:
            self.launcher([str(exe), "-p", m.instance.profile], str(m.instance.root))
        except OSError as e:
            raise Bad("MO2 could not be started: %s" % logbook.why(e)) from None
        self._mo2_ours = False                  # this one is the owner's to close
        log.info("MO2 was started for you (profile '%s')", m.instance.profile)
        self._mo2_seen = (0.0, {})
        return {"started": True, "mo2": self.mo2()}

    def process_public(self, dm: dict | None = None, pr: dict | None = None) -> list[dict]:
        """The demaster as stages and tasks, as far as ModTrap itself carries it (DESIGN§18, WHY§70): the probe,
        the dry run, the plan, the change on copies, putting it in place. Each task has a state the page colours:
        waiting, going, done, failed, skipped, yours (waits for the owner)."""
        P = process
        out: list[dict] = []

        def stage(key: str, title: str, who: str, tasks: list[dict], note: str = "") -> None:
            out.append({"key": key, "title": title, "who": who, "tasks": tasks, "state": P.stage_state(tasks),
                        "note": note})

        ch = self.changes
        # 1. The probe: ModTrap proves itself on this modlist with invented plugins, before it touches a real one.
        if ch is not None and ch.require_probe:
            pr = pr if pr is not None else ch.probe_public()
            known = {"passed": P.DONE, "failed": P.FAILED, "going": P.GOING, "skipped": P.SKIPPED}
            tasks = [{"key": s["key"], "text": s["title"], "state": known.get(s.get("result", ""), P.WAITING),
                      "note": s.get("detail", "") or ""} for s in pr.get("steps", [])]
            note = ""
            if not pr.get("reason") and pr.get("state") != "working":
                note = "Passed%s; it holds for this xEdit and these scripts." % (" on " + pr["when"].replace("T", " ") if pr.get("when") else "")
                if not tasks:
                    tasks = [{"key": "passed", "text": "The probe has passed on this modlist", "state": P.DONE, "note": ""}]
            elif not tasks:
                tasks = [{"key": k, "text": t, "state": P.WAITING, "note": ""} for k, t in probejob_steps()]
            if pr.get("state") == "failed" and pr.get("message") and not any(t["state"] == P.FAILED for t in tasks):
                tasks.append({"key": "why", "text": "The probe stopped", "state": P.FAILED, "note": pr["message"]})
            stage("probe", "Probe", "ModTrap", tasks, note or (pr.get("reason") or ""))
        # 2. The dry run.
        tasks = P.BOARD.tasks("dry")
        job = self._job_whole()
        dm = dm if dm is not None else ch.demaster_public() if ch is not None else {}
        in_hand = dm.get("state") in ("working", "verified", "installed") or bool(P.BOARD.tasks("change"))
        # A dry run of the modlist as it was (kept from an earlier start, or made before the modlist was read
        # again) is not this demaster's dry run: a new one is made (WHY§61, WHY§71).
        # Once a demaster is in hand or in place its dry run stays shown as done: it is that demaster's own.
        old = bool(not in_hand and job and job.get("state") == "done" and (job.get("past") or job.get("stale")))
        if old:
            job_note = "An earlier dry run is kept on the Dry run tab; the modlist has been read again since, so a new one is made."
            tasks = [dict(t, state=P.WAITING, note="") for t in tasks]
            job = None
        else:
            job_note = "" if not job else "For %s." % ", ".join(job.get("plan", {}).get("trapped_mods", [])[:4])
        if not tasks:
            tasks = [{"key": k, "text": t, "state": P.DONE if job and job.get("state") == "done" else P.WAITING, "note": ""}
                     for k, t in P.DRY]
        stage("dry", "Dry run", "ModTrap", tasks, job_note)
        # 3. The plan: what the dry run sorted, and the owner's word.
        files = (job or {}).get("result", {}).get("files", []) if job and job.get("state") == "done" else []
        sorted_task = {"key": "sort", "text": "Sort the dependants by what they take from the mod", "state": P.WAITING, "note": ""}
        if files:
            kinds: dict[str, int] = {}
            for fd in files:
                kinds[fd.get("reading", "?")] = kinds.get(fd.get("reading", "?"), 0) + 1
            sorted_task.update(state=P.DONE, note="; ".join("%d %s" % (n, k) for k, n in sorted(kinds.items())))
        going = in_hand
        confirm = {"key": "confirm", "text": "You read the plan and press “Go ahead”",
                   "state": P.DONE if going else P.YOURS if files and ch is not None else P.WAITING, "note": ""}
        stage("plan", "Plan", "you", [sorted_task, confirm])
        if ch is None:
            return out
        # 4. and 5. The change on copies, and putting it in place.
        tasks = P.BOARD.tasks("change") or [{"key": k, "text": t, "state": P.WAITING, "note": ""} for k, t in P.CHANGE]
        stage("change", "Demaster on copies", "ModTrap", tasks, dm.get("message", "") if dm.get("state") == "failed" else "")
        tasks = P.BOARD.tasks("install") or [{"key": k, "text": t, "state": P.WAITING, "note": ""} for k, t in P.INSTALL]
        if dm.get("state") == "verified" and not P.BOARD.tasks("install"):
            tasks[0] = dict(tasks[0], state=P.YOURS if dm.get("mo2_closed") is False else P.WAITING,
                            note="MO2 is open: ModTrap closes it in the one go, or asks you" if dm.get("mo2_closed") is False else "")
        stage("install", "Put in place", "ModTrap", tasks)
        # 6. The load order (MT104): every plugin the demaster in place touched, by the mod that gave it, with its
        # place then and now.
        stands = ch.places_public()
        if stands is not None and stands["mods"]:
            words = {"at its place": P.DONE, "moved": P.FAILED, "gone": P.SKIPPED, "unknown": P.SKIPPED}
            tasks = []
            for g in stands["mods"]:
                worst = P.FAILED if any(p["state"] == "moved" and p["role"] != places.OUT for p in g["plugins"]) else \
                    P.DONE if any(p["state"] == "at its place" for p in g["plugins"]) else P.SKIPPED
                tasks.append({"key": "mod:" + g["mod"], "text": "“%s”: %d plugin(s)" % (g["mod"], len(g["plugins"])), "state": worst,
                              "note": "; ".join(places.line(p) for p in g["plugins"][:40])})
            stage("order", "Load order", "ModTrap", tasks,
                  "%d plugin(s) do not stand where they stood: the Steps tab puts them back." % len(stands["moved"]) if stands["moved"] else
                  "Each plugin's place when the demaster went in place, and now.")
        return out

    def state(self) -> dict:
        with self._lock:
            out = {"name": NAME, "version": VERSION, "status": self.status, "message": self.message,
                   "changes": self.changes is not None,
                   "updated_on_disk": self.updated_on_disk(),
                   "settings": self.settings(),
                   "version_differs": version.DIFFERS,
                   "save": self.saver.public(),
                   "tool": self.tooljob.public() if self.tooljob is not None else None,
                   "folder": self.folder, "profile": self.profile}
            m = self.model
        if m is not None:
            when, seen = self._mo2_seen
            if time.time() - when > 1.5:
                seen = self.mo2()
                self._mo2_seen = (time.time(), seen)
                if seen.get("state") == "closed":
                    self._mo2_plugin_back()                 # ModTrap's run is over: the plugin's switch as it was (MT92)
            out["mo2"] = seen
        else:
            out["mo2"] = None
        out["demaster"] = self.changes.demaster_public() if self.changes is not None else None
        out["probe"] = self.changes.probe_public() if self.changes is not None else None
        out["process"] = self.process_public(out["demaster"], out["probe"]) if m is not None else []
        settings = paths.load_settings()
        out["recent"] = [r for r in settings.get("recent", []) if isinstance(r, str) and r][:8]
        out["log_epoch"] = self.log_epoch
        out["working"] = self.working()
        # Without the count of what was written: the Chat tab asks for that itself, and every word would else be news here.
        out["chat"] = {"on": self.agent.on(), "going": self._chat is not None and self._chat.going, "waiting": self.agent.asks.waiting("chat")}
        out["mission"] = self.mission_brief()
        out["asks"] = self.agent.asks.brief()
        every = self.store.all()
        live = [x for x in every if x.status != sessions.FINISHED]
        done = [x for x in every if x.status == sessions.FINISHED][-10:]
        out["sessions"] = [x.brief() for x in live + done[::-1]]
        s = self.session
        if s is not None:
            cur = next((x for x in every if x.id == s.id), s)           # as it is on disk now
            self.session = cur
            out["session"] = dict(cur.brief(), locked=self._locked(), ui=cur.ui)
        else:
            out["session"] = None
        if m is not None and out["status"] == "ready":
            inst = m.instance
            real = [x for x in inst.mods if x.kind == "mod"]
            rows = list(m.plugins.values())
            out.update({
                "game": inst.game_name, "profiles": list(inst.profiles), "game_version": self._game_said(inst),
                "mods": len(real), "mods_enabled": sum(x.enabled for x in real),
                "separators": sum(x.kind == "separator" for x in inst.mods),
                "plugins": sum(r.position is not None for r in rows), "plugins_active": sum(r.active for r in rows),
                "unreadable": sum(bool(r.unreadable) and r.source is not None for r in rows),
                "tools": self._tools(inst),
                "notes": [logbook.mask(n) for n in inst.notes] + (over := self._over_limit(m)), "over_limit": len(over),
                "issues": [{"plugin": i.plugin, "master": i.master, "what": i.what} for i in m.issues[:500]],
                "issue_count": len(m.issues),
                "scan": self.listscan_brief(m),
            })
        return out

    def mission_brief(self) -> dict:
        """The long job in hand, for the round: read from the session's folder the first time, where there could be one."""
        if self._missions is None:
            if self.session is None or not (self.store.dir(self.session.id) / "missions").is_dir():
                return {"rev": 0, "state": "", "kind": "", "title": "", "stage": "", "press": 0}
        self.missions.follow()
        return self.missions.brief()

    def mo2_message_closed(self, image: str = "") -> None:
        """MO2's own log, as it stands when ModTrap has closed the message MO2 stops at after a run (MT92, MO01§18).
        The message cannot be read from outside MO2, and it does not say which of MO2's plugins failed; MO2's log
        may. Its last part is kept with the session, once for a message, so that the session's file has it. Only
        read: nothing of MO2's is changed. Never raises."""
        try:
            m, s = self.model, self.session
            now = time.monotonic()
            if m is None or s is None or (image and image.casefold() != dryrun.MO2_EXE.casefold()) or now - self._mo2_said_at < 20.0:
                return
            self._mo2_said_at = now
            src = m.instance.root / "logs" / "mo_interface.log"
            with open(src, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - MO2_LOG_KEPT))
                raw = f.read(MO2_LOG_KEPT)
            name = "mo_interface-%s.log" % time.strftime("%Y%m%d-%H%M%S")
            keep = self.store.dir(s.id) / "tool-logs" / "MO2"
            keep.mkdir(parents=True, exist_ok=True)
            paths.write_atomic(keep / name, raw)
            log.info("MO2's own log, as it stood when its message was closed, is kept with the session (tool-logs/MO2/%s, its last %d KB): "
                     "it is where MO2 says which of its plugins failed", name, max(1, len(raw) // 1024))
            self._mo2_plugin_learn(raw.decode("utf-8", "replace"), m.instance.root, self.store.dir(s.id))
        except OSError as e:
            log.info("MO2's own log could not be read after its message was closed: %s", logbook.why(e))
        except Exception:
            pass

    # --- the MO2 plugin that fails after every run (MT92) --------------------------------------------------------------
    FAILING = "mo2-failing-plugin.json"
    SWITCHED = "mo2-plugin-switched.json"

    def _mo2_plugin_learn(self, text: str, root: Path, sdir: Path) -> dict | None:
        """Which MO2 plugin MO2's own log names after its "Failed to run": its file and line read, the plugin around
        that line found by its name (`mo2plugin`). Kept with the session. Never raises."""
        try:
            at = mo2plugin.failing(text)
            if at is None:
                return None
            got = mo2plugin.plugin_of(root / at["rel"], at["line"])
            known = self._json_of(sdir / self.FAILING)
            if got is None:
                if not known:
                    log.info("MO2's log names %s (line %d, %s) as what failed after the run; which of MO2's plugins that is could not be read from the file, "
                             "so ModTrap closes the message after each run, as before", at["rel"], at["line"], at["function"])
                return None
            switch = got["master"] or got["name"]
            rec = {"name": switch, "plugin": got["name"], "class": got["class"], "file": at["rel"], "line": at["line"],
                   "function": at["function"], "when": time.strftime("%Y-%m-%dT%H:%M:%S")}
            if not known or known.get("name") != switch:
                log.info("MO2's log names the plugin that fails after every run: “%s”%s (%s, %s). %s", got["name"],
                         ", which follows the switch of “%s”" % got["master"] if got["master"] else "", at["rel"], at["function"],
                         "ModTrap switches it off for its own runs and back on afterwards, as Settings says" if self.settings().get("mo2_plugin_off") is not False
                         else "Settings says to leave it as it is")
            paths.write_atomic(sdir / self.FAILING, (json.dumps(rec, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
            return rec
        except Exception as e:
            log.info("which MO2 plugin failed could not be read: %s", logbook.why(e))
            return None

    @staticmethod
    def _json_of(path: Path) -> dict:
        try:
            with open(path, "rb") as f:
                got = json.loads(f.read(1024 * 1024).decode("utf-8"))
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}

    def _mo2_plugin_off(self) -> str:
        """Before ModTrap starts MO2 for a run: the failing plugin switched off in MO2's settings file, with a copy kept
        first, where Settings says so and MO2 is closed. What it was is noted, to be put back after. Never raises."""
        try:
            m, s = self.model, self.session
            if m is None or s is None or self.settings().get("mo2_plugin_off") is False:
                return ""
            sdir = self.store.dir(s.id)
            rec = self._json_of(sdir / self.FAILING)
            if not rec.get("name") or (sdir / self.SWITCHED).is_file() or self.mo2()["state"] != "closed":
                return ""
            root = m.instance.root
            was = mo2plugin.enabled(root, rec["name"])
            if was == "false":
                return ""                                   # switched off already, by the owner
            kept = mo2plugin.set_enabled(root, rec["name"], "false", sdir / "tool-settings")
            paths.write_atomic(sdir / self.SWITCHED, (json.dumps({"name": rec["name"], "was": was, "root": str(root), "kept": kept,
                                                                  "when": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False) + "\n").encode("utf-8"))
            from . import history
            history.History(sdir).add("mo2 settings changed", file=mo2plugin.INI, was="the MO2 plugin “%s” switched on" % rec["name"],
                                      now="switched off for ModTrap's run", kept=kept,
                                      why="it fails after every program MO2 starts by command, and MO2 then stops at “Failed to run” (MT92)")
            log.info("the MO2 plugin “%s” is switched off for this run (it fails after every run started by command); it is switched back on "
                     "once the run is over and MO2 has closed. A copy of MO2's settings file is kept (%s)", rec["name"], kept)
            return rec["name"]
        except Exception as e:
            log.warn("the MO2 plugin that fails after every run could not be switched off: %s; ModTrap closes its message after the run, as before", logbook.why(e))
            return ""

    def _mo2_plugin_back(self) -> None:
        """The failing plugin's switch put back as it was, once ModTrap's run is over and no MO2 is running (also at a
        later start of ModTrap, after one that was ended in between). Never raises."""
        try:
            s = self.session
            if s is None:
                return
            sdir = self.store.dir(s.id)
            if not (sdir / self.SWITCHED).is_file():
                return
            if self.in_hand() or self.running(dryrun.MO2_EXE) is not False:
                return
            rec = self._json_of(sdir / self.SWITCHED)
            root = Path(rec.get("root") or "")
            if rec.get("name") and (root / mo2plugin.INI).is_file():
                if mo2plugin.enabled(root, rec["name"]) == "false":
                    mo2plugin.set_enabled(root, rec["name"], rec.get("was"), None)
                from . import history
                history.History(sdir).add("mo2 settings changed", file=mo2plugin.INI, was="the MO2 plugin “%s” switched off for ModTrap's run" % rec["name"],
                                          now="put back as it was" + (" (named on)" if rec.get("was") == "true" else " (MO2's own default: on)"),
                                          why="ModTrap's run is over (MT92)")
                log.info("the MO2 plugin “%s” is switched back on, as it was before ModTrap's run", rec["name"])
            (sdir / self.SWITCHED).unlink()
        except Exception as e:
            log.warn("the MO2 plugin ModTrap switched off could not be switched back on yet: %s", logbook.why(e))

    def _over_limit(self, m: model.Model) -> list[str]:
        """A modlist with more active plugins than the game loads says so for as long as it has them (MT102): an
        install at the limit is a warning, and the warning stays in sight until room is made. Counted once for
        each reading of the modlist."""
        kept = self.__dict__.get("_limit_seen")
        if kept is None or kept[0] is not m:
            rows = [r for r in m.plugins.values() if r.active and r.source is not None and r.position is not None]
            light = sum(1 for r in rows if adding.is_light(r.kind))
            said = []
            for n, most, word in ((len(rows) - light, adding.FULL_SLOTS, "full"), (light, adding.LIGHT_SLOTS, "light")):
                if n > most:
                    said.append("%d %s plugins are active, and the game loads %d at most: make room before the game is started "
                                "(disable a plugin you do not need, or flag one light)." % (n, word, most))
            kept = self._limit_seen = (m, said)
        return list(kept[1])

    def settings(self) -> dict:
        kept = paths.load_settings().get("options")
        kept = kept if isinstance(kept, dict) else {}
        return {k: (kept[k] if isinstance(kept.get(k), bool) else d) for k, d in SETTINGS.items()}

    def settings_set(self, body: dict) -> dict:
        name, value = body.get("name"), body.get("value")
        if name not in SETTINGS or not isinstance(value, bool):
            raise Bad("that is not a setting ModTrap has")
        now = self.settings()
        now[name] = value
        try:
            kept = paths.load_settings()
            kept["options"] = now
            paths.save_settings(kept)
        except OSError as e:
            raise Bad("the setting could not be kept: %s" % logbook.why(e)) from None
        log.info("setting “%s” is now %s", name, "on" if value else "off")
        if name == "console_window" and self.own_console:           # at once, not at the next start (MT63)
            console.show(console.MINIMISED if value else console.HIDE)
        if name == "start_from_page":
            self.start_link(value)
        if name == "agent_on" and not value:                        # switched off: what is going ends, what waits is let go
            self.agent.asks.stop()
            if self._chat is not None:
                self._chat.stop()
            if self._missions is not None:
                self._missions.pause("The agents were switched off.")
        if name in ("agent_claude", "agent_google") and not value:  # one of them: what it has in hand
            for talk, end in ((self._chat, lambda: self._chat.stop()), (self._missions.talk if self._missions is not None else None, lambda: self._missions.pause("The agent was switched off."))):
                if talk is None:
                    continue
                with talk._lock:                                    # a message that is just being sent is waited for, and ended
                    hit = bool(talk.by) and talk.agents[talk.by].option == name
                if hit:
                    end()
        return now

    def tools_made(self) -> dict:
        """What the modlist's tools made (WHY§74): each tool-made plugin with its records by kind, and for the
        patcher framework the patchers behind it. Read once for each reading of the modlist."""
        from . import toolmade
        m = self._need()
        hit = self._lists.get("tools_made")
        if hit and hit[0] is m:
            return hit[1]
        self._making_tools += 1
        try:
            out = toolmade.made(m)
        finally:
            self._making_tools -= 1
        self._lists["tools_made"] = (m, out)
        return out

    def scanner(self) -> dict:
        """The scanner's account of the modlist (WHY§98): the settings files in force, the kinds of them and the
        frameworks installed, each with whether ModTrap reads its files. Made once for each reading of the modlist."""
        from . import census
        m = self._need()
        hit = self._lists.get("scanner")
        if hit and hit[0] is m:
            return hit[1]
        self._scanning += 1
        try:
            c = census.scan(m.instance, census.known_plugins(m.instance))
        finally:
            self._scanning -= 1
        out = census.public(c)
        self._lists["scanner"] = (m, out)
        return out

    def _tools(self, inst: instance.Instance) -> list[dict]:
        """The executables set up in MO2 (DESIGN§13): title, program file, the mod its new files go to, and
        which one ModTrap would start as xEdit."""
        try:
            chosen = dryrun.find_xedit(inst)[0]
        except dryrun.Refused:
            chosen = ""
        return [{"title": e.title, "file": Path(e.binary.replace("\\", "/")).name,
                 "output_mod": inst.output_mods.get(e.title, ""), "xedit": e.title == chosen}
                for e in inst.executables]

    def mods(self) -> dict:
        m = self._need()
        hit = self._lists.get("mods")
        if hit and hit[0] is m:
            return hit[1]
        rows = []
        for mod in reversed(m.instance.mods):               # highest priority first, as MO2 lists them
            if mod.kind in ("game", "overwrite") and not mod.plugins:
                continue
            won = m.provided_by(mod)
            deps = m.dependants_of_mod(mod) if won else []
            # The mods tied to this one as a demaster sees it (WHY§59): those holding plugins that need one of
            # its plugins, and those whose plugins its own need.
            needed_by = sorted({r.source for r in deps if r.source and r.source != mod.name})
            needs = set()
            for r in won:
                for master in r.masters:
                    mr = m.plugins.get(instance.fold(master))
                    if mr is not None and mr.source and mr.source != mod.name and mr.source != instance.GAME:
                        needs.add(mr.source)
            rows.append({"name": mod.name, "priority": mod.priority, "enabled": mod.enabled, "kind": mod.kind,
                         "listed": mod.listed, "plugins": [r.name for r in won],
                         "files": len(mod.plugins), "dependants": len(deps),
                         "needed_by": needed_by, "needs": sorted(needs)})
        out = {"mods": rows}
        self._lists["mods"] = (m, out)                  # the lists are worked out once for each reading
        return out

    def plugins(self) -> dict:
        m = self._need()
        rows = []
        # MO2's own plugin groups, where this MO2 keeps them (MT73, MO05): each plugin's group as its file says it.
        groups = plugingroups.read(m.instance.profiles_dir / m.instance.profile)
        for f in m.order:
            r = m.plugins[f]
            # Masters this plugin loads before: the game would not find them in time (shown on its row, MT58).
            early = [x for x in r.masters if r.position is not None and r.active and (xr := m.plugins.get(instance.fold(x))) is not None
                     and xr.source is not None and xr.position is not None and xr.position > r.position]
            rows.append({"name": r.name, "position": r.position, "active": r.active, "kind": r.kind,
                         "mod": r.source or "", "mod_priority": r.source_priority, "primary": r.primary,
                         "masters": len(r.masters), "dependants": len(r.dependants),
                         "missing": r.missing_masters, "inactive": r.inactive_masters, "early": early,
                         "unreadable": r.unreadable, "also_in": list(r.also_in),
                         "mo2_group": (groups or {}).get(f, "")})
        return {"plugins": rows, "groups": "mo2" if groups is not None else "separators"}

    def plugin(self, name: str) -> dict:
        r = self._need().row(name)
        if r is None:
            raise Bad("no plugin of that name in this profile")
        return {"name": r.name, "position": r.position, "active": r.active, "kind": r.kind, "mod": r.source or "",
                "mod_priority": r.source_priority, "author": r.author, "description": r.description[:2000],
                "masters": list(r.masters), "dependants": list(r.dependants), "missing": r.missing_masters,
                "inactive": r.inactive_masters, "unreadable": r.unreadable, "also_in": list(r.also_in)}

    def mod(self, name: str) -> dict:
        m = self._need()
        mod = m.instance.mod(name)
        if mod is None:
            raise Bad("no mod of that name in this profile")

        def brief(r: model.PluginRow) -> dict:
            return {"name": r.name, "position": r.position, "kind": r.kind, "active": r.active,
                    "masters": len(r.masters)}

        return {"name": mod.name, "priority": mod.priority, "enabled": mod.enabled, "kind": mod.kind,
                "plugins": [dict(brief(r), master_names=list(r.masters)) for r in m.provided_by(mod)],
                "groups": [{"mod": g.mod.name, "priority": g.mod.priority, "enabled": g.mod.enabled,
                            "reading": g.reading, "others": g.others, "made_by": list(g.made_by),
                            "leftover": list(g.leftover), "evidence": list(g.evidence), "proposal": g.proposal,
                            "plugins": [brief(r) for r in g.dependants]}
                           for g in model.groups(m, mod)]}

    # --- the server's two entry points -----------------------------------------------------------------------------

    def get(self, path: str, query: dict[str, str]) -> tuple[int, object]:
        if path == "/api/state":
            return 200, self.state()
        if path == "/api/mods":
            return 200, self.mods()
        if path == "/api/plugins":
            return 200, self.plugins()
        if path == "/api/plugin":
            return 200, self.plugin(query.get("name", ""))
        if path == "/api/mod":
            return 200, self.mod(query.get("name", ""))
        if path == "/api/job":
            return 200, self.job_state()
        if path == "/api/job/result":
            return 200, self.job_result()
        if path == "/api/job/file":
            return 200, self.job_file(query.get("name", ""))
        if path == "/api/tools/made":
            return 200, self.tools_made()
        if path == "/api/tools/scan":
            return 200, self.scanner()
        if path == "/api/updates":
            return 200, self.updates_state()
        if path == "/api/updates/live":
            return 200, self.updating.live(self._need(), stage=self.updater.arrived if self.changes is not None and self.session is not None else None)
        if path == "/api/updater":
            return 200, self.updater.state()
        if path == "/api/installed":
            return 200, self.installed()
        if path == "/api/list":
            return 200, self.list_state()
        if path == "/api/selfupdate":
            return 200, self.self_state()
        if path == "/api/listscan":
            return 200, self.listscan()
        if path == "/api/modcols":
            return 200, self.modcols_state()
        if path == "/api/downloads":
            m = self.model
            return 200, {"rows": downloads.rows(self._updates_for()[0] if m is not None else "", m.instance.downloads_dir if m is not None else None),
                         "folder": str(downloads.folder()), "own": downloads.folder() == paths.home() / "downloads"}
        if path == "/api/history":
            return 200, self.history_events()
        if path == "/api/home":
            return 200, self.home()
        if path == "/api/guide":
            return 200, self.chat.guide()
        if path == "/api/crashes":
            return 200, crashpage.look(self, query.get("have", ""), seconds=1.0)
        if path == "/api/crashes/mark":
            return 200, crashpage.mark(self)
        if path == "/api/crashes/log":
            return 200, crashpage.text(self, query.get("log", ""), query.get("clean") == "1")
        if path == "/api/chat":
            try:
                after = int(query.get("after", "0"))
            except ValueError:
                after = 0
            return 200, self.chat.public(after)
        if path == "/api/mission":
            try:
                after = int(query.get("after", "0"))
            except ValueError:
                after = 0
            return 200, self.missions.public(after)
        if path == "/api/asks":
            return 200, {"asks": self.agent.asks.public()}
        if path == "/api/log":
            try:
                after = int(query.get("after", "0"))
            except ValueError:
                after = 0
            lines, newest = logbook.lines_after(after)
            return 200, {"lines": lines, "newest": newest}
        return 404, {"error": "not found"}

    def post(self, path: str, body: dict) -> tuple[int, object, Callable[[], None] | None]:
        if path in NEEDS_SAME_VERSION and self.updated_on_disk():
            on_disk = (self.updated_on_disk() or {}).get("version", "")
            raise Bad("This is ModTrap %s, still running, but the files in its folder have changed since it was "
                      "started%s. Quit ModTrap and start it again first: until then the program in memory and the "
                      "scripts on disk are of different versions, and nothing is started."
                      % (VERSION, " (they are version %s now)" % on_disk if on_disk and on_disk != VERSION else ""))
        if path in LAUNCHES_MO2 and self.model is not None and self.mo2().get("other"):
            raise Bad(OTHER_MO2)
        if path in LAUNCHES_MO2 and path != "/api/mo2/open" and self.model is not None:
            # A MO2 that ModTrap's own last run started may still stand at its end-of-run message (MO01§9). A new
            # command would be handed to it (WHY§162): the program then starts late, under a MO2 that is leaving,
            # and the run that asked for it has given up by then. So that MO2 is seen out first: its message is
            # closed, it is asked to close, and nothing is started while it stays.
            st = self.mo2()
            if st["state"] == "open" and st.get("ours") and not self.wait_mo2_gone(seconds=STALE_MO2_WAIT):
                raise Bad(STALE_MO2)
        if path == "/api/settings":
            return 200, self.settings_set(body), None
        if path == "/api/crashes/fixed":
            return 200, crashpage.set_fixed(self, body), None
        if path.startswith("/api/chat/"):
            answer, after = self.chat.do(path[len("/api/chat/"):], body)
            return 200, answer, after
        if path == "/api/mission/fetch":
            return 200, self.agent.getting.pressed(str(body.get("id") or "")), None
        if path.startswith("/api/mission/"):
            return 200, self.missions.act(path[len("/api/mission/"):], body), None
        if path.startswith("/api/asks/"):
            return 200, self.asks_do(path[len("/api/asks/"):], body), None
        if path.startswith("/api/updates/"):
            return 200, self.updates_do(path[len("/api/updates/"):], body), None
        if path.startswith("/api/updater/") or path == "/api/downloads/folder":
            return 200, self.updater_do(path[len("/api/"):], body), None
        if path == "/api/list/scan":
            return 200, self.list_scan(body), None
        if path == "/api/listscan/start":
            return 200, self.listscan_start(), None
        if path == "/api/mod/evaluate":
            return 200, self.mod_evaluate(body), None
        if path == "/api/mod/web":
            return 200, self.mod_web(body), None
        if path == "/api/mod/picture":
            return 200, self.mod_picture(body), None
        if path == "/api/selfupdate/apply":
            answer, after = self.self_apply(body)
            return 200, answer, after
        if path in NEEDS_SAME_VERSION:
            log.info("%s %s is asked for: %s", NAME, VERSION, path[len("/api/"):].replace("/", " "))
        if path == "/api/open":
            folder, profile = body.get("folder"), body.get("profile")
            if not isinstance(folder, str) or len(folder) > 1000:
                raise Bad("give the modlist's folder", "folder")
            if profile is not None and (not isinstance(profile, str) or len(profile) > 200):
                raise Bad("the profile's name is not usable", "profile")
            same = self.session is not None and sessions.modlist_key(folder.strip().strip('"') or ".") == self.session.key
            self.open(folder, profile or None, session=self.session if same else None)
            return 200, {"status": "reading"}, None
        if path == "/api/locate":
            return 200, self.locate(body), None
        if path == "/api/dryrun/plan":
            return 200, self.dry_plan(body), None
        if path == "/api/steps/judged":
            return 200, self.steps_judged(body), None
        if path == "/api/dryrun/decide":
            return 200, self.dryrun_decide(body), None
        if path == "/api/dryrun/start":
            return 200, self.dry_start(body), None
        if path == "/api/browse":
            where = body.get("path", "")
            if not isinstance(where, str):
                raise Bad("that is not a folder's path")
            try:
                return 200, browse.listing(where), None
            except browse.Refused as e:
                raise Bad(str(e)) from None
        if path == "/api/steps":
            return 200, self.steps(body), None
        if path == "/api/add":
            return 200, self.add(body), None
        if path == "/api/add/resolve":
            return 200, self.add_resolve(body), None
        if path == "/api/mod/folder":
            return 200, self.mod_folder(body), None
        if path == "/api/page/slow":
            return 200, self.page_slow(body), None
        if path == "/api/wait":
            return 200, self.wait(body), None
        if path == "/api/transfer/open":
            return 200, self.transfer_open(body), None
        if path == "/api/transfer":
            return 200, self.transfer_state(body), None
        if path == "/api/transfer/take":
            return 200, self.transfer_take(body), None
        if path == "/api/add/take":
            return 200, self.add_take(body), None
        if path == "/api/add/forget":
            return 200, self.add_forget(body), None
        if path == "/api/add/name":
            return 200, self.add_name(body), None
        if path == "/api/add/propose":
            return 200, self.add_propose(body), None
        if path == "/api/add/status":
            return 200, self.add_status(body), None
        if path == "/api/add/installer/image":
            return 200, self.add_installer_image(body), None
        if path == "/api/add/installer":
            return 200, self.add_installer(body), None
        if path == "/api/add/choose":
            return 200, self.add_choose(body), None
        if path == "/api/save/start":
            return 200, self.save_start(), None
        if path == "/api/records/start":
            return 200, self.records_start(body), None
        if path == "/api/records/stop":
            return 200, self.records_stop(), None
        if path == "/api/toolcheck/start":
            return 200, self.toolcheck_start(body), None
        if path == "/api/toolcheck/stop":
            return 200, self.toolcheck_stop(), None
        if path == "/api/steps/tool/leave":
            return 200, self.tool_leave(body), None
        if path == "/api/tool/start":
            return 200, self.tool_start(body), None
        if path == "/api/tool/stop":
            return 200, self.tool_stop(), None
        if path == "/api/mo2/close":
            return 200, self.mo2_close(), None
        if path == "/api/mo2/open":
            return 200, self.mo2_open(), None
        if path == "/api/job/stop":
            if self.job is None:
                raise Bad("no dry run is going")
            self.job.stop()
            return 200, self.job_state(), None
        if path == "/api/session/switch":
            return 200, self.session_switch(body), None
        if path == "/api/session/new":
            return 200, self.session_new(), None
        if path == "/api/session/rename":
            return 200, self.session_rename(body), None
        if path == "/api/session/finish":
            return 200, self.session_finish(body), None
        if path == "/api/session/ui":
            return 200, self.session_ui(body), None
        if path == "/api/quit":
            answer, after = self.quit(body)
            return 200, answer, after
        if self.changes is not None and path in self.changes.PATHS:
            return 200, self.changes.post(path, body), None
        if path == "/api/rescan":
            if not self.folder:
                raise Bad("no modlist is open")
            self._mod_files.clear()                     # a rescan asked for lists every mod's files anew (MT70)
            if self._busy():
                raise Bad("a dry run is going; rescan when it has ended")
            self.open(self.folder, self.profile or None, session=self.session)
            return 200, {"status": "reading"}, None
        return 404, {"error": "not found"}, None
