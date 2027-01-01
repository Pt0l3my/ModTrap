"""The long jobs Claude carries out with the owner (MT129 to MT135, DESIGN§77 to §82), on invented modlists: the plan and the
owner's approval, what it covers, questions that wait, the profile made as a copy, a demaster and an install from begin to end.
Claude is played by a list of steps; what each step calls are the real tools."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from modtrap import agent, aifit, api, changes, getting, instance, logbook, lookup, mission, plugin, program, works
from modtrap.server import Bad

from . import _fixtures as fx
from .test_intake import snapshot
from .test_unpack import zipped
from .test_updates import FakeNet

FAKE = str(Path(__file__).with_name("fake_xedit.py"))
SKY = "Skyrim.esm"
REPO = {"full_name": "someone/heather", "description": "An invented <b>AI</b> mod", "stargazers_count": 7, "pushed_at": "2026-12-01T00:00:00Z"}
ASSET = "https://github.com/someone/heather/releases/download/v2.1/Heather-2.1.zip"
RELEASES = [{"tag_name": "v2.1", "published_at": "2026-12-01T00:00:00Z", "body": "- new", "assets": [{"name": "Heather-2.1.zip", "size": 900, "browser_download_url": ASSET}]}]
HUB = {"schema": 2, "plugins": [
    {"plugin_id": "someone.gossip", "type": "bundle", "title": "Gossip", "tagline": "Tales go round", "author": "someone", "tags": ["social"], "nsfw": False, "version": "1.0", "stats": {"downloads": 50}, "mods": []},
    {"plugin_id": "someone.heather", "type": "listing", "title": "Heather", "tagline": "A mod of its own", "author": "someone", "tags": [], "nsfw": False, "version": "2.1", "stats": {"downloads": 90}, "external_url": "https://github.com/someone/heather", "mods": []},
    {"plugin_id": "someone.bios", "type": "bundle", "title": "Bios for Quill", "tagline": "Characters", "author": "someone", "tags": ["bios"], "nsfw": False, "version": "1", "stats": {}, "mods": [{"name": "Quill", "file": "Quill.esp", "required": True}]},
    {"plugin_id": "someone.adult", "type": "bundle", "title": "Adult thing", "tagline": "x", "author": "someone", "tags": [], "nsfw": True, "version": "1", "stats": {"downloads": 999}, "mods": []}]}


class Jobs(unittest.TestCase):
    """An invented modlist whose demaster runs through the stand-in for xEdit, and Claude as a list of turns."""

    def setUp(self) -> None:
        logbook.set_console(False)
        logbook.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        os.environ["MODTRAP_HOME"] = str(self.dir / "home")
        self.root = fx.small_list(self.dir / "Example List")
        fx.write(self.root / "ModOrganizer.exe", b"not a real program")
        self.api = api.Api()
        self.api.poll = 0.03
        self.mo2: list[str] = []
        self.api.program_paths = lambda image: list(self.mo2) if image == "ModOrganizer.exe" else []
        self.api.running = lambda image: bool(self.mo2) if image == "ModOrganizer.exe" else None
        self.api.ask_close = lambda path: (self.mo2.clear(), True)[1]
        self.api.launcher = lambda cmd, cwd: subprocess.Popen([sys.executable, FAKE, *cmd[1:-1], "clean", "--mods", str(self.root / "mods")], cwd=cwd)
        self.api.changes = changes.Changes(self.api, require_probe=False)
        self.net = self.api.updating.net = FakeNet({"api.github.com/repos/someone/heather/releases": (200, {}, RELEASES), "api.github.com/repos/someone/heather/readme": (404, {}, None),
                                                    "api.github.com/repos/someone/heather": (200, {}, REPO), "index.json": (200, {}, HUB)})
        self.net.files = {ASSET: zipped({"Heather.esp": plugin.build((SKY, "Quill.esp")), "SKSE/Plugins/SkyrimNet_Heather.ini": b"[a]\n"})}
        self.api.open(str(self.root), wait=True)
        self.api.settings_set({"name": "agent_on", "value": True})
        self.turns: list = []               # what Claude does at each message, one after another
        self.heard: list[str] = []          # the messages it got
        self.shown: list[dict] = []         # every ask the owner saw
        self.fault: list[BaseException] = []
        self.threads: list[threading.Thread] = []
        for what, to in ((mission.Talk, "found"), (mission.Talk, "send")):
            p = mock.patch.object(what, to, {"found": lambda t, again=False: (["claude"], ""), "send": self._send}[to])
            p.start()
            self.addCleanup(p.stop)
        self.m = self.api.missions
        self.api.agent.works.wait_most = 20

    def tearDown(self) -> None:
        self.turns = []
        self.m.stop() if self.m.now is not None else None
        self.api.agent.asks.stop()
        for t in self.threads:
            t.join(20)
        if self.api.changes._dm_thread is not None:
            self.api.changes._dm_thread.join(20)
        self.until(lambda: self.api.status != "reading" and not self.api.agent.works.going())
        os.environ.pop("MODTRAP_HOME", None)
        self.tmp.cleanup()
        logbook.set_console(True)
        if self.fault:
            raise self.fault[0]

    def until(self, what, seconds: float = 30) -> None:
        end = time.monotonic() + seconds
        while not what():
            if self.fault:
                raise self.fault.pop()
            if time.monotonic() > end:
                self.fail("it did not come to that in time: %s" % json.dumps({"now": self.m.now, "heard": self.heard[-3:]}, default=str)[:3000])
            time.sleep(0.01)

    def _send(self, text, names=None, shown=None, you="", carried=()) -> None:
        """Claude Code's place: the next turn is played."""
        self.heard.append(text)
        talk = self.api.missions.talk
        talk.reached(carried)
        talk.going = True

        def play() -> None:
            used = [0]

            def call(tool, **args):
                used[0] += 1
                got = self.api.agent.call({"tool": tool, "args": args, "talk": "mission"})
                return got if args.get("_raw") else got
            try:
                if self.turns:
                    self.turns.pop(0)(call)
            except BaseException as e:
                self.fault.append(e)
            talk.going = False
            try:
                self.api.missions.turned(used[0], "")
            except Exception as e:
                self.fault.append(e)
        t = threading.Thread(target=play, daemon=True)
        self.threads.append(t)
        t.start()

    def waiting(self) -> dict:
        self.until(lambda: self.api.agent.asks.waiting())
        return next(r for r in self.api.agent.asks.public() if r["state"] == "waiting")

    def good(self, got: dict) -> object:
        self.assertFalse(got["error"], got["text"])
        try:
            return json.loads(got["text"])
        except ValueError:
            return got["text"]

    def act(self, what: str, **body) -> dict:
        if what == "approve" and "ask" not in body:             # the page says which plan it shows
            body["ask"] = next((r["id"] for r in self.api.agent.asks.public() if r["state"] == "waiting" and r["kind"] == "plan"), "")
        return self.api.post("/api/mission/" + what, body)[1]

    def start(self, kind: str = "convert", **more) -> dict:
        return self.act("start", kind=kind, **more)


class AConversion(Jobs):
    def test_from_the_survey_to_the_report_in_a_profile_of_its_own(self) -> None:
        before = {p: p.read_bytes() for p in (self.root / "profiles" / "Default").iterdir()}
        mods_before = {str(p): p.read_bytes() for p in (self.root / "mods").rglob("*") if p.is_file()}

        def first(call) -> None:
            state = self.good(call("mission", do="state"))
            self.assertEqual(state["stages"][0], "survey: waiting")
            self.assertIn("meaning", self.good(call("mission", do="guide")))
            self.good(call("mission", do="stage", stage="survey"))
            self.good(call("ai_census", show="list"))
            self.assertIn("Bios for Quill", json.dumps(self.good(call("ai_census", show="bios"))))
            hub = self.good(call("look_up", what="hub"))
            self.assertEqual((hub["found"], hub["plugins"][0][:7]), (3, "Heather"))        # the adult one is not among them
            got = self.good(call("mission", do="plan_add", rows=[
                {"do": "remove", "name": "bramble", "why": "It scripts a follower's talk."}, {"do": "remove", "name": "Patch Collection", "why": "Not wanted."}, {"do": "remove", "name": "Bramble - Lantern Patch", "why": "A patch for it alone."}, {"do": "add", "name": "Heather", "source": "hub:someone.heather", "why": "AI talk."},
                {"do": "todo", "name": "Gossip", "source": "hub:someone.gossip", "why": "In the game."}, {"do": "add", "name": "Adult thing", "source": "hub:someone.adult", "why": "x"}, {"do": "remove", "name": "Nothing Such", "why": "x"}]))
            self.assertEqual([x.split(" (")[0] for x in got["on_the_plan"]], ["r1 remove Bramble", "r2 remove Patch Collection", "r3 remove Bramble - Lantern Patch", "a1 add Heather", "y1 todo Gossip"])
            self.assertEqual(len(got["not_taken"]), 2)
            said = call("get_mod", do="install", ids=["x"])
            self.assertTrue(said["error"])
            said = self.good(call("mission", do="propose", text="Two go, one comes."))
            self.assertIn("Approved: r1 Bramble, r3 Bramble - Lantern Patch, a1 Heather, y1 Gossip. Left out, and not to be done: r2 Patch Collection", said)
            self.assertIn("be careful", said)
            # What the plan covers is done without another ask; what breaks others is not done on that word.
            got = call("ask_to_do", do="disable_mods", mods=["Bramble"], why="on the plan")
            self.assertTrue(got["error"])
            self.assertIn("demaster tool first", got["text"])
            found = self.good(call("demaster", do="dry_run", mods=["Bramble"]))
            self.assertEqual(found["mods"], ["Bramble"])
            self.assertIn("into", self.good(call("demaster", do="plan")))
            self.good(call("demaster", do="run"))
            self.assertTrue(self.good(call("demaster", do="steps", mods=["Bramble"]))["steps"])

        def second(call) -> None:
            row = self.good(call("get_mod", do="fetch", source="hub:someone.heather", name="Heather"))
            got = self.good(call("get_mod", do="wait", ids=[row["id"]]))
            self.assertEqual(got["downloads"][0]["state"], "ready")
            self.assertIn("summary", self.good(call("get_mod", do="check", ids=[row["id"]])))
            self.assertIn("Heather", self.good(call("get_mod", do="install", ids=[row["id"]]))["installed"][0])
            self.assertTrue(call("mission", do="finish", text="Done.")["error"])            # the to-do is not told of yet
            self.good(call("mission", do="row", ids=["y1"], state="yours", text="In the game, under Content Library."))
            self.assertIn("is done", self.good(call("mission", do="finish", text="One mod went, one came.")))

        self.turns = [first, second]
        self.start(options={"wishes": "calm"})
        self.assertEqual(self.api.profile, "Default - AI")
        ask = self.waiting()
        self.assertEqual(ask["kind"], "plan")
        with self.assertRaises(Bad):
            self.act("approve", ticks=[], words="", again=True)
        self.act("approve", ticks=["r1", "r3", "a1", "y1"], words="be careful")
        self.until(lambda: self.m.now["state"] == "done")
        self.assertIn("calm", self.heard[0])
        self.assertEqual([r["state"] for r in self.m.now["rows"]], ["done", "skipped", "done", "done", "yours"])
        self.assertEqual([r for r in self.api.agent.asks.public() if r["kind"] == "allow"], [])          # nothing was asked a second time
        # The owner's own profile, and every file of every mod there was, are as they were.
        self.assertEqual({p: p.read_bytes() for p in (self.root / "profiles" / "Default").iterdir()}, before)
        self.assertEqual({k: Path(k).read_bytes() for k in mods_before}, mods_before)
        inst = instance.load(self.root, "Default - AI")
        self.assertFalse(inst.mod("Bramble").enabled)
        self.assertTrue(any(x.enabled and x.name.startswith("Heather") for x in inst.mods))
        self.assertTrue(instance.load(self.root, "Default").mod("Bramble").enabled)
        self.until(lambda: self.m.now.get("file"))          # the report is written a moment after the job is called done
        self.assertTrue(any("AI conversion" in r["name"] for r in self.api.agent.shelf.rows()))
        # Undoing belongs to the profile it was done in.
        job = self.api.changes.demaster_jobs()[0]["job"]
        self.act("back")
        self.until(lambda: self.api.status == "ready")
        self.assertEqual(self.api.profile, "Default")
        self.assertEqual(self.api.changes.demaster_jobs(), [])
        with self.assertRaisesRegex(Bad, "Default - AI"):
            self.api.post("/api/demaster/revert", {"job": job})
        self.assertEqual(self.api.get("/api/history", {})[1]["jobs"], [])

    def test_a_job_is_the_session_s_and_outlives_modtrap(self) -> None:
        self.turns = [lambda call: (self.good(call("mission", do="say", text="Looking.")), self.hold.wait(10))]
        self.hold = threading.Event()
        self.start(options={"copy": False})
        self.assertEqual(self.api.profile, "Default")
        self.until(lambda: any(x["text"] == "Looking." for x in self.m.now["report"]))
        self.act("pause")
        self.hold.set()
        self.until(lambda: not self.m.talk.going)
        self.assertEqual(self.m.now["state"], "paused")
        again = api.Api()
        again.changes = changes.Changes(again, require_probe=False)
        again.restore()
        self.until(lambda: again.status == "ready")
        self.assertEqual(again.state()["mission"]["state"], "paused")
        self.assertEqual(again.missions.now["report"][-1]["text"], "Looking.")
        with self.assertRaises(Bad):
            self.start()                                    # one at a time
        self.act("stop")
        self.assertEqual(self.m.now["state"], "stopped")
        self.act("clear")
        self.assertEqual((self.m.now, len(self.m.past())), (None, 1))

    def test_a_question_waits_for_as_long_as_it_takes_and_its_answer_goes_on_with_the_job(self) -> None:
        def ask(call) -> None:
            got = self.good(call("ask_owner", question="Which one?", options=[{"label": "This", "note": "the better"}, {"label": "That"}], why="Both do it."))
            self.assertIn("not answered yet", got)

        def after(call) -> None:
            self.good(call("mission", do="finish", text="Done."))
        self.turns = [ask, after]
        with mock.patch.object(works, "KEPT_WAIT", 0.05), mock.patch("modtrap.agentwork.KEPT_WAIT", 0.05):
            self.start(options={"copy": False})
            row = self.waiting()
            self.until(lambda: self.m.now["state"] == "yours")
        self.assertEqual(self.api.state()["asks"], [[row["id"], "question", "mission"]])
        self.assertEqual((self.api.state()["mission"]["state"], self.api.state()["chat"]["waiting"]), ("yours", 0))
        for wrong in ({"picked": ["Other"]}, {"picked": ["This", "That"]}, {"picked": []}):
            with self.assertRaises(Bad):
                self.api.post("/api/asks/answer", {"id": row["id"], **wrong})
        with self.assertRaises(Bad):
            self.act("on")                                  # the answer comes first
        self.api.post("/api/asks/answer", {"id": row["id"], "picked": ["That"], "words": "but gently"})
        self.until(lambda: self.m.now["state"] == "done")
        self.assertIn("“That”; but gently", self.heard[1])

    def test_it_goes_on_by_itself_and_stands_still_when_nothing_is_done(self) -> None:
        self.turns = [lambda call: self.good(call("status")), lambda call: None, lambda call: None]
        self.start(options={"copy": False})
        self.until(lambda: self.m.now["state"] == "paused")
        self.assertEqual(len(self.heard), 3)
        self.assertIn("without ending the job", self.m.now["note"])
        self.turns = [lambda call: self.good(call("mission", do="finish", text="Done."))]
        self.act("on")
        self.until(lambda: self.m.now["state"] == "done")

    def test_what_the_owner_writes_meanwhile_reaches_claude_with_the_next_tool(self) -> None:
        go, said = threading.Event(), []

        def work(call) -> None:
            self.good(call("status"))
            go.wait(10)
            said.append(call("mission", do="state")["text"])
            self.good(call("mission", do="finish", text="Done."))
        self.turns = [work]
        self.start(options={"copy": False})
        self.until(lambda: self.m.talk.going)
        self.act("say", text="leave the trees alone")
        go.set()
        self.until(lambda: self.m.now["state"] == "done")
        self.assertIn("leave the trees alone", said[0])

    def test_the_job_s_leave_is_the_job_s_alone(self) -> None:
        self.turns = [lambda call: (self.good(call("mission", do="plan_add", rows=[{"do": "remove", "name": "Patch Collection", "why": "x"}])), self.good(call("mission", do="propose", text="One goes.")), self.hold.wait(20))]
        self.hold = threading.Event()
        self.start(options={"copy": False})
        self.waiting()
        self.act("approve", ticks=["r1"])
        self.until(lambda: self.m.now["rows"][0]["approved"])
        # The Chat asks for the same: the owner is asked, as ever (MT114).
        got = []
        t = threading.Thread(target=lambda: got.append(self.api.agent.call({"tool": "ask_to_do", "args": {"do": "disable_mods", "mods": ["Patch Collection"], "why": "x"}, "talk": "chat"})))
        t.start()
        row = self.waiting()
        self.assertEqual((row["kind"], row["talk"]), ("allow", "chat"))
        self.api.post("/api/asks/allow", {"id": row["id"], "allow": False})
        t.join(10)
        self.assertTrue(got[0]["error"])
        self.assertTrue(self.api.agent.call({"tool": "mission", "args": {"do": "state"}, "talk": "chat"})["error"])
        # And in the job it is done without one.
        got = self.api.agent.call({"tool": "ask_to_do", "args": {"do": "disable_mods", "mods": ["Patch Collection"], "why": "x"}, "talk": "mission"})
        self.assertFalse(got["error"], got["text"])
        self.assertFalse(instance.load(self.root).mod("Patch Collection").enabled)
        self.hold.set()

    def test_what_was_approved_for_one_profile_is_not_done_to_another(self) -> None:
        self.hold = threading.Event()
        got: list[dict] = []
        self.turns = [lambda call: (self.good(call("mission", do="plan_add", rows=[{"do": "remove", "name": "Patch Collection", "why": "x"}])), self.good(call("mission", do="propose", text="One goes.")), self.hold.wait(20),
                                    got.append(call("ask_to_do", do="disable_mods", mods=["Patch Collection"], why="x")))]
        self.start()
        self.waiting()
        self.act("approve", ticks=["r1"])
        self.until(lambda: self.m.now["rows"][0]["approved"])
        self.api.open(str(self.root), "Default", wait=True, session=self.api.session)           # the owner goes back to their own profile meanwhile
        self.hold.set()
        self.until(lambda: got)
        self.assertTrue(got[0]["error"])
        self.until(lambda: self.m.now["state"] == "paused")
        self.assertIn("Default - AI", self.m.now["note"])
        self.assertTrue(instance.load(self.root, "Default").mod("Patch Collection").enabled)
        self.until(lambda: not self.m.talk.going)
        with self.assertRaisesRegex(Bad, "Default - AI"):
            self.act("on")

    def test_without_the_switch_or_the_leave_to_change_there_is_no_job(self) -> None:
        self.api.settings_set({"name": "agent_on", "value": False})
        with self.assertRaisesRegex(Bad, "not switched on"):
            self.start()
        self.api.settings_set({"name": "agent_on", "value": True})
        self.api.changes, was = None, self.api.changes
        with self.assertRaisesRegex(Bad, "leave to change"):
            self.start()
        self.api.changes = was
        self.mo2.append(str(self.root / "ModOrganizer.exe"))
        with self.assertRaisesRegex(Bad, "close MO2"):
            self.start()
        self.assertIsNone(self.m.now)


class OverTheRealBridge(Jobs):
    """Claude Code's place is taken by tests/fake_claude.py, a program of its own: it is started as Claude Code is, reads the
    bridge's settings it is given, and calls ModTrap's tools through them."""

    def test_a_job_from_the_start_to_the_report(self) -> None:
        from modtrap import chat, handover, server
        app = server.App(self.api)
        httpd = server.Server(0, app)
        self.api.port = httpd.port
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        handover.note(httpd.port, app.handover, app.agent)
        turns = [[["mission", {"do": "state"}], "I look around.", ["mission", {"do": "plan_add", "rows": [{"do": "remove", "name": "Patch Collection", "why": "x"}]}], ["mission", {"do": "propose", "text": "One goes."}]],
                 [["ask_to_do", {"do": "disable_mods", "mods": ["Patch Collection"], "why": "on the plan"}], ["mission", {"do": "row", "ids": ["r1"], "state": "done", "text": "disabled"}], ["mission", {"do": "finish", "text": "One mod is off."}]]]
        script = self.dir / "job.json"
        script.write_text(json.dumps(turns), encoding="utf-8")
        fake = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]
        with mock.patch.dict(os.environ, {"FAKE_JOB": str(script), "FAKE_CLAUDE_LOG": str(self.dir / "claude.log")}), mock.patch.object(mission.Talk, "send", chat.Chat.send), \
                mock.patch.object(mission.Talk, "found", lambda t, again=False: (fake, "")):
            self.start(options={"copy": False})
            self.assertEqual(self.waiting()["kind"], "plan")
            self.act("approve", ticks=["r1"])
            self.until(lambda: self.m.now["state"] in ("done", "paused"))
            self.until(lambda: not self.m.talk.going)
        self.assertEqual((self.m.now["state"], self.m.now["note"]), ("done", ""))
        self.assertFalse(instance.load(self.root).mod("Patch Collection").enabled)
        said = [r for r in self.m.talk.rows if r["who"] == "claude"]
        self.assertEqual(said[0]["text"], "I look around.")
        args = json.loads((self.dir / "claude.log").read_text(encoding="utf-8").splitlines()[0])["args"]
        told = Path(args[args.index("--system-prompt-file") + 1]).read_text(encoding="utf-8")
        self.assertIn("AI gameplay", told)


class ADemasterWithClaude(Jobs):
    def test_one_allow_covers_the_whole_of_it(self) -> None:
        def work(call) -> None:
            self.assertEqual(self.good(call("mission", do="state"))["mods"], ["Bramble"])
            self.good(call("demaster", do="dry_run"))
            self.good(call("demaster", do="found", plugin="Lantern.esp"))
            got = self.good(call("demaster", do="run", why="Everything is settled."))
            self.assertIn("in_place", got)
            self.good(call("demaster", do="steps"))
            self.good(call("mission", do="finish", text="Bramble is out."))
        self.turns = [work]
        before = snapshot(self.root)
        self.start("demaster", mods=["Bramble"])
        row = self.waiting()
        self.assertIn("Demaster “Bramble”", row["title"])
        self.assertTrue(any("Revert" in x for x in row["lines"]))
        self.assertEqual({k: v for k, v in snapshot(self.root).items() if "profiles" in k or "mods" in k}, {k: v for k, v in before.items() if "profiles" in k or "mods" in k})
        self.api.post("/api/asks/allow", {"id": row["id"], "allow": True})
        self.until(lambda: self.m.now["state"] == "done")
        self.assertEqual(self.api.profile, "Default")                       # a demaster works where the owner asked for it
        self.assertFalse(instance.load(self.root).mod("Bramble").enabled)
        with self.assertRaises(Bad):
            self.act("back")

    def test_it_needs_mods_that_are_there(self) -> None:
        for mods in (None, [], ["Nothing Such"], ["Outputs_separator"]):
            with self.assertRaises(Bad):
                self.start("demaster", mods=mods)


class ACopiedProfile(Jobs):
    def setUp(self) -> None:
        super().setUp()
        ini = self.root / "ModOrganizer.ini"
        ini.write_bytes(ini.read_bytes().replace(b"size=1\r\n", b"size=2\r\n2\\title=Invented Patcher\r\n2\\binary=C:/Tools/patcher.exe\r\n"))
        self.api.open(str(self.root), wait=True)

    def test_a_tool_never_writes_over_what_the_other_profile_uses(self) -> None:
        self.assertEqual(self.api.own_output("Invented Patcher"), "")       # the owner's own profile: as it always was
        kept = (self.root / "mods" / "Tool Output" / "Generated.esp").read_bytes()
        self.api.copy_profile("Tryout")
        self.assertEqual(self.api.shared_with("Tool Output"), ["Default"])
        said = self.api.own_output("Invented Patcher")
        self.assertIn("Tool Output", said)
        self.assertEqual(self.api.own_output("Invented Patcher"), "")       # once is enough
        here, there = instance.load(self.root, "Tryout"), instance.load(self.root, "Default")
        mine = here.output_mods["Invented Patcher"]
        self.assertTrue(here.mod(mine).enabled and not here.mod("Tool Output").enabled and there.mod("Tool Output").enabled)
        self.assertEqual(there.output_mods["Invented Patcher"], "Tool Output")
        self.assertEqual((here.mod(mine).folder / "Generated.esp").read_bytes(), kept)
        self.assertEqual([n for n, a in here.load_order if a], [n for n, a in there.load_order if a])      # its plugin keeps its place and stays active
        self.assertFalse(there.mod(mine) is not None and there.mod(mine).enabled)

    def test_a_tool_with_no_output_of_its_own_gets_one(self) -> None:
        settings = self.root / "profiles" / "Default" / "settings.ini"
        settings.unlink()
        ini = self.root / "ModOrganizer.ini"
        ini.write_bytes(ini.read_bytes().replace(b"size=2\r\n", b"size=3\r\n3\\title=Synthesis\r\n3\\binary=C:/Tools/Synthesis.exe\r\n"))
        self.api.copy_profile("Tryout")
        self.assertEqual(self.api.own_output("Invented Patcher"), "")       # not known to write anything: the game itself stands in that list too
        self.assertEqual(self.api.own_output("xEdit"), "")
        self.assertTrue(self.api.own_output("Synthesis"))
        here = instance.load(self.root, "Tryout")
        self.assertTrue(here.mod(here.output_mods["Synthesis"]).enabled)
        self.assertFalse(settings.exists())

    def test_a_copy_leaves_the_saves_and_needs_mo2_closed(self) -> None:
        fx.write(self.root / "profiles" / "Default" / "saves" / "Save1.ess", b"x")
        fx.write(self.root / "profiles" / "Default" / "skyrim.ini", b"[General]\r\n")
        self.mo2.append(str(self.root / "ModOrganizer.exe"))
        with self.assertRaises(Bad):
            self.api.copy_profile("Tryout")
        self.assertFalse((self.root / "profiles" / "Tryout").exists())
        self.mo2.clear()
        for bad in ("", "a/b", "Default", "dot."):
            with self.assertRaises(Bad):
                self.api.copy_profile(bad)
        self.api.copy_profile("Tryout")
        self.assertEqual(self.api.profile, "Tryout")
        made = sorted(p.name for p in (self.root / "profiles" / "Tryout").iterdir())
        self.assertEqual(made, sorted(p.name for p in (self.root / "profiles" / "Default").iterdir() if p.name != "saves"))


class AProgramForMO2(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fx.small_list(Path(self.tmp.name) / "list")
        self.got = Path(self.tmp.name) / "unpacked"
        fx.write(self.got / "New Patcher" / "Patcher.exe", b"MZ")
        fx.write(self.got / "New Patcher" / "unins000.exe", b"MZ")
        fx.write(self.got / "New Patcher" / "data" / "rules.json", b"{}")
        self.keep = Path(self.tmp.name) / "kept"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_it_is_entered_as_mo2_writes_it_and_taken_out_again(self) -> None:
        ini = self.root / "ModOrganizer.ini"
        was = ini.read_bytes()
        inst = instance.load(self.root)
        self.assertEqual(program.found(self.got), ["New Patcher/Patcher.exe"])
        for closed in (False, None):
            with self.assertRaises(program.Refused):
                program.place(inst, "New Patcher", self.got, "New Patcher/Patcher.exe", "", closed, self.keep)
        for name, exe in (("../x", "New Patcher/Patcher.exe"), ("xEdit", "New Patcher/Patcher.exe"), ("New", "New Patcher/unins000.exe"), ("New", "../../x.exe")):
            with self.assertRaises(program.Refused):
                program.place(inst, name, self.got, exe, "", True, self.keep)
        self.assertEqual(ini.read_bytes(), was)
        program.place(inst, "New Patcher", self.got, "New Patcher/Patcher.exe", '-o:"a b"', True, self.keep)
        now = instance.load(self.root)
        self.assertEqual([e.title for e in now.executables], ["xEdit", "New Patcher"])
        new = now.executables[1]
        self.assertEqual((Path(new.binary), new.arguments), (self.root / program.FOLDER / "New Patcher" / "New Patcher" / "Patcher.exe", '-o:"a b"'))
        self.assertTrue(Path(new.binary).is_file() and (Path(new.binary).parent / "data" / "rules.json").is_file())
        self.assertEqual((self.keep / next(p.name for p in self.keep.iterdir() if p.is_file())).read_bytes(), was)
        self.assertEqual(ini.read_bytes().count(b"[customExecutables]"), 1)
        program.remove(now, "New Patcher", True, self.keep)
        self.assertEqual([e.title for e in instance.load(self.root).executables], ["xEdit"])
        self.assertFalse((self.root / program.FOLDER / "New Patcher").exists())
        self.assertTrue(list((self.keep / "programs").iterdir()))
        with self.assertRaises(program.Refused):
            program.remove(now, "xEdit", True, self.keep)

    def test_values_are_written_as_qt_writes_them(self) -> None:
        self.assertEqual(program._key("Pandora Engine+ (new) \u00e9\u0151"), "Pandora%20Engine%2B%20%28new%29%20%E9%U0151")
        for text in ("plain", 'say "x"', "C:\\a b\\c.exe", "a;b", "Zolt\u00e1nad", "", " edge "):
            self.assertEqual(instance.ini_value(program._value(text)), text)


class WhatModsScript(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "list"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_counts_are_of_the_six_kinds_and_kept_between_looks(self) -> None:
        from modtrap import model
        fx.small_list(self.root)
        m = model.build(instance.load(self.root))
        kept = Path(self.tmp.name) / "census.json"
        got = aifit.look(m, aifit.Census(kept))
        self.assertEqual((got["left"], got["looked"]), ([], got["of"]))
        self.assertTrue(kept.is_file())
        with mock.patch.object(aifit, "count", side_effect=AssertionError("read again")):
            self.assertEqual(aifit.look(m, aifit.Census(kept))["mods"], got["mods"])


class LookingUp(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.net = FakeNet({"index.json": (200, {}, HUB)})
        self.look = lookup.Lookup(lambda: self.net, lambda: Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_the_hub_is_asked_once_in_some_hours_and_used_when_it_is_away(self) -> None:
        self.assertEqual([p["id"] for p in self.look.plugins()["plugins"]], ["someone.heather", "someone.gossip", "someone.bios"])
        self.assertEqual(self.look.plugins("adult", adult=True)["found"], 1)
        self.assertEqual(self.look.plugins(mods=True)["plugins"][0]["source"], "github:someone/heather")
        self.assertEqual(len(self.net.asked), 1)
        again = lookup.Lookup(lambda: self.net, lambda: Path(self.tmp.name))
        self.assertEqual(list(again.made_for({"quill.esp"})), ["quill.esp"])
        self.assertEqual(len(self.net.asked), 1)
        self.net.answers = {}
        self.assertEqual(len(again.hub(True)["rows"]), 4)
        with self.assertRaises(lookup.Refused):
            lookup.Lookup(lambda: self.net).hub()

    def test_a_search_asks_for_whole_words_then_for_parts_and_gives_text_without_markup(self) -> None:
        node = {"modId": 5, "name": "Heather AI", "version": "1", "summary": "[b]Talks[/b]&amp;amp;more<br />x", "endorsements": 3, "downloads": 9, "updatedAt": "2026-12-01T00:00:00Z", "createdAt": "2026-11-01T00:00:00Z", "category": "NPC", "uploader": {"name": "someone"}, "game": {"domainName": "skyrimspecialedition"}}
        self.net.public = lambda q: (200, {}, {"data": {"mods": {"totalCount": 1 if "WILDCARD" in q else 0, "nodes": [node] if "WILDCARD" in q else []}}})
        got = self.look.search('heath" }', since_days=30)
        self.assertEqual((got["found"], got["mods"][0]["summary"]), (1, "Talks&more\nx"))
        self.assertEqual(len(self.net.questions), 2)
        for q in self.net.questions:
            self.assertIn('"heath\\" }"', q)                 # what is looked for cannot end its own quotes
            self.assertIn("adultContent", q)
        self.net.public = lambda q: (200, {}, {"data": {"game": {"id": 77}}} if "game(" in q else {"data": {"mod": dict(node, description="[list][*]a[*]b[/list]", modRequirements={"nexusRequirements": {"nodes": [{"modId": "9", "modName": "Base", "notes": ""}]}})}})
        got = self.look.mod(5, tools=True)
        self.assertIn('gameId: "77"', self.net.questions[-1])
        self.assertEqual((got["about"], got["needs"]), ("- a\n- b", ["Base (nexus:9)"]))
        self.net.public = lambda q: (200, {}, {"errors": [{"message": "no such field"}]})
        with self.assertRaisesRegex(lookup.Refused, "no such field"):
            self.look.search("x")


class ADownloadOfTheOwners(Jobs):
    FILE = {"fileId": 31, "uri": "Heather-4711-2-1-1700000000.zip", "name": "Heather", "version": "2.1", "category": "MAIN", "primary": 1, "date": 1700000000, "sizeInBytes": "900", "sqid": "abc"}

    def setUp(self) -> None:
        super().setUp()
        self.net.public = lambda q: (200, {}, {"data": {"modFiles": [self.FILE], "game": {"id": 1704}}})

    def test_the_page_is_opened_by_the_owner_and_the_file_is_taken_when_it_is_here(self) -> None:
        get = self.api.agent.getting
        row = get.begin("nexus:4711", called="Heather")
        self.assertEqual(row["state"], "press")
        with self.assertRaises(Bad):
            get.pressed("zz")
        with mock.patch.object(self.api.updating, "_watch", lambda: None):
            self.assertIn("file_id=31", self.api.post("/api/mission/fetch", {"id": row["id"]})[1]["open"])
            name = getting.KEY + row["id"]
            self.assertTrue(get.mine(name) and not get.mine("Heather"))
            came = []
            get.came = came.append
            here = self.dir / "Downloads" / self.FILE["uri"]
            fx.write(here, zipped({"Heather.esp": plugin.build((SKY,))}))
            self.api.updater.arrived(here, self.FILE["uri"], name, "2.1", {})
            self.until(lambda: row["state"] == "ready")
            self.until(lambda: came)
        self.assertEqual(self.api._staged[row["staged"]]["meta"]["mod_id"], 4711)
        self.assertIs(get.begin("nexus:4711"), row)          # the same file is not got twice
        with self.assertRaises(Bad):
            get.begin("file:C:/x.zip")

    def test_the_job_stands_still_for_it_and_goes_on_when_it_is_left_out(self) -> None:
        def fetch(call) -> None:
            self.good(call("mission", do="plan_add", rows=[{"do": "add", "name": "Heather", "source": "nexus:4711", "why": "x"}]))

        self.net.public = lambda q: (200, {}, {"data": {"mod": {"modId": 4711, "name": "Heather", "version": "2.1"}} if "{ mod(" in q else {"modFiles": [self.FILE]}})

        def first(call) -> None:
            fetch(call)
            self.good(call("mission", do="propose", text="One comes."))
            self.assertEqual(self.good(call("get_mod", do="fetch", source="nexus:4711", name="Heather"))["state"], "press")

        def second(call) -> None:
            self.good(call("mission", do="row", ids=["a1"], state="skipped", text="left out"))
            self.good(call("mission", do="finish", text="Done."))
        self.turns = [first, second]
        self.start(options={"copy": False})
        self.waiting()
        self.act("approve", ticks=["a1"])
        self.until(lambda: self.m.now["state"] == "yours")
        self.assertIn("1 download(s)", self.m.now["note"])
        self.act("skip", id=self.api.agent.getting.waiting()[0]["id"])
        self.until(lambda: self.m.now["state"] == "done")


class TheModlistsTools(Jobs):
    """Tools for Claude outside a job: each asks the owner (MT114), and says what is theirs to do in the tool's window."""

    def setUp(self) -> None:
        super().setUp()
        ini = self.root / "ModOrganizer.ini"
        ini.write_bytes(ini.read_bytes().replace(b"size=1\r\n", b"size=2\r\n2\\title=Invented Patcher\r\n2\\binary=C:/Tools/patcher.exe\r\n"))
        self.api.open(str(self.root), wait=True)

    def asked(self, allow: bool, name_: str, /, **args) -> tuple[dict, dict]:
        """A tool's call from the Chat, with the owner's answer to its ask: (what it said, what was asked)."""
        got: list[dict] = []
        t = threading.Thread(target=lambda: got.append(self.api.agent.call({"tool": name_, "args": args, "talk": "chat"})))
        t.start()
        row = self.waiting()
        self.api.post("/api/asks/allow", {"id": row["id"], "allow": allow})
        t.join(30)
        return got[0], row

    def test_a_tool_is_started_waited_for_and_told_of(self) -> None:
        self.assertIn("Invented Patcher", self.api.agent.call({"tool": "run_tool", "args": {"do": "list"}})["text"])
        got = self.api.agent.call({"tool": "run_tool", "args": {"do": "start", "tool": "invented patcher", "why": "x"}})
        self.assertTrue(got["error"])                       # one the owner works by hand needs the words for it
        self.assertIn("give text", got["text"])

        class Tool:
            state, n = "running", 0

            def public(self):
                self.n += 1
                if self.n > 2:
                    self.state = "done"
                return {"title": "Invented Patcher", "state": self.state, "message": "", "seconds": 1, "drive": "", "drive_note": "", "changed": ["C:/x/Generated.esp"], "changed_count": self.count, "hint": "it was closed early", "retry": "",
                        "before": [], "output_mod": "Tool Output"}
        tool = Tool()
        tool.count = 3

        def start(body):
            self.assertEqual(body, {"title": "Invented Patcher"})
            self.api.tooljob = tool
            return tool.public()
        with mock.patch.object(self.api, "tool_start", start):
            got, row = self.asked(True, "run_tool", do="start", tool="Invented Patcher", text="Press Run.\nClose it.", why="New records.")
            self.assertIn("files_written\":3", got["text"])
            self.assertIn("Press Run.", row["lines"])
            tool.state, tool.n, tool.count = "running", 0, 0
            got, _row = self.asked(True, "run_tool", do="start", tool="Invented Patcher", text="Press Run.", why="Again.")
            self.assertTrue(got["error"])
            self.assertIn("without writing anything new", got["text"])
            got, _row = self.asked(False, "run_tool", do="start", tool="Invented Patcher", text="Press Run.", why="Again.")
            self.assertIn("refused", got["text"])
        self.api.tooljob = None

    def test_the_web_is_asked_only_at_the_owners_word_and_never_with_their_name(self) -> None:
        got, row = self.asked(False, "look_up", what="hub")
        self.assertTrue(got["error"] and not self.net.asked)
        self.assertIn("nothing of your modlist", row["lines"][0])
        with mock.patch.object(self.api.agent, "clean", lambda: agent.Clean({}, "", home="C:\\Users\\" + "Quillby", user="Quillby")):
            self.net.public = lambda q: (200, {}, {"data": {"mods": {"totalCount": 0, "nodes": []}}})
            for args in (dict(what="search", words="<user>'s patch"), dict(what="search", words="patch by Quillby"), dict(what="search", text="a patch of Quillby's"), dict(what="repo", source="github:quillby/x")):
                got = self.api.agent.call({"tool": "look_up", "args": args, "talk": "chat"})                # not even the owner is asked
                self.assertIn("nothing was looked up", got["text"], args)
                self.assertNotIn("uillby", got["text"])
            self.assertFalse(self.api.agent.asks.waiting() or getattr(self.net, "questions", []))
            got, _row = self.asked(True, "look_up", what="search", words="lantern patch")
            self.assertFalse(got["error"], got["text"])
            self.assertFalse(self.api.agent.call({"tool": "look_up", "args": {"what": "hub"}})["error"])      # once is enough
        self.assertTrue(self.net.questions)

    def test_a_new_program_is_set_up_at_the_owners_word_only(self) -> None:
        self.net.files = {ASSET: zipped({"Patcher/Patcher.exe": b"MZ", "Patcher/readme.txt": b"x"})}
        got, _row = self.asked(True, "get_mod", do="fetch", source="github:someone/heather", name="New Patcher", why="It is newer.")
        ident = json.loads(got["text"])["id"]
        self.until(lambda: self.api.agent.getting.one(ident)["state"] == "ready")
        self.assertIn("[\"Patcher.exe\"]", self.api.agent.call({"tool": "run_tool", "args": {"do": "programs", "ids": [ident]}})["text"])
        was = (self.root / "ModOrganizer.ini").read_bytes()
        got, row = self.asked(False, "run_tool", do="setup", ids=[ident], tool="New Patcher", program="Patcher.exe", why="x")
        self.assertTrue(got["error"] and any("github.com/someone/heather" in x for x in row["lines"]))
        self.assertEqual((self.root / "ModOrganizer.ini").read_bytes(), was)
        got, _row = self.asked(True, "run_tool", do="setup", ids=[ident], tool="New Patcher", program="Patcher.exe", why="x")
        self.assertFalse(got["error"], got["text"])
        self.assertIn("New Patcher", [e.title for e in self.api.model.instance.executables])
        got, _row = self.asked(True, "run_tool", do="remove", tool="New Patcher", why="x")
        self.assertFalse(got["error"], got["text"])
        self.assertNotIn("New Patcher", [e.title for e in self.api.model.instance.executables])

    def test_an_installers_questions_are_answered_and_the_mod_goes_in_and_out(self) -> None:
        from .test_intake import FOMOD_XML
        self.net.files = {ASSET: zipped({"fomod/ModuleConfig.xml": FOMOD_XML.encode(), "Core/Heather.esp": plugin.build((SKY,)), "Purple/textures/a.dds": b"p", "White/textures/a.dds": b"w"})}
        got, _row = self.asked(True, "get_mod", do="fetch", source="github:someone/heather", name="Heather", why="x")
        ident = json.loads(got["text"])["id"]
        self.until(lambda: self.api.agent.getting.one(ident)["state"] == "questions")
        call = lambda **args: self.api.agent.call({"tool": "get_mod", "args": args, "talk": "chat"})
        self.assertIn("questions", call(do="install", ids=[ident], why="x")["text"])
        asked = json.loads(call(do="questions", ids=[ident])["text"])["questions"]
        self.assertTrue(asked[0]["options"][0].startswith("0: Purple [chosen, recommended]"))
        self.assertTrue(call(do="answer", ids=[ident], picks=["0.0=white"])["error"])
        self.assertIn("White", call(do="answer", ids=[ident], picks=["%s=1" % asked[0]["group"]])["text"])
        self.mo2.append(str(self.root / "ModOrganizer.exe"))            # open: it is closed at the owner's word, by a second ask
        out: list[dict] = []
        t = threading.Thread(target=lambda: out.append(call(do="install", ids=[ident], why="x")))
        t.start()
        for title in ("Install", "Close MO2"):
            row = self.waiting()
            self.assertIn(title, row["title"])
            self.api.post("/api/asks/allow", {"id": row["id"], "allow": True})
            self.until(lambda: not any(r["id"] == row["id"] and r["state"] == "waiting" for r in self.api.agent.asks.public()))
        t.join(30)
        done = json.loads(out[0]["text"])
        new = next(x for x in instance.load(self.root).mods if x.name.startswith("Heather"))
        self.assertEqual((new.folder / "textures" / "a.dds").read_bytes(), b"w")
        got, _row = self.asked(True, "get_mod", do="undo", job=done["job"], why="x")
        self.assertFalse(got["error"], got["text"])
        self.assertFalse(any(x.name.startswith("Heather") and x.enabled for x in instance.load(self.root).mods))


if __name__ == "__main__":
    unittest.main()
