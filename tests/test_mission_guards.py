"""What an approval covers in a job of Claude's, and what it never covers (WHY§203): each of these was a fault that a review
found before the jobs were first released. Claude is played by a list of steps, as in tests/test_mission.py."""

from __future__ import annotations

import json
import threading
import time
import unittest
from unittest import mock

from modtrap import agentwork, instance, mission, plugin, program
from modtrap.server import Bad

from . import _fixtures as fx
from .test_mission import ASSET, REPO, SKY, Jobs
from .test_unpack import zipped

OTHER = "https://github.com/other/thing/releases/download/v1/Other-1.zip"
HEATHER = {"do": "add", "name": "Heather", "source": "hub:someone.heather", "why": "x"}


class Guards(Jobs):
    def setUp(self) -> None:
        super().setUp()
        release = [{"tag_name": "v1", "published_at": "2026-12-01T00:00:00Z", "body": "", "assets": [{"name": "Other-1.zip", "size": 900, "browser_download_url": OTHER}]}]
        self.net.answers = {"repos/other/thing/releases": (200, {}, release), "repos/other/thing/readme": (404, {}, None), "repos/other/thing": (200, {}, dict(REPO, full_name="other/thing")), **self.net.answers}
        self.net.files[OTHER] = zipped({"Other.esp": plugin.build((SKY,))})
        self.out: list = []

    def planned(self, rows: list[dict], ticks: list[str], work, kind: str = "convert", **more) -> None:
        """A job whose plan is approved with these ticks; `work(call)` is what Claude then does, and what it gives is kept."""
        def turn(call) -> None:
            self.good(call("mission", do="plan_add", rows=rows))
            self.good(call("mission", do="propose", text="x"))
            self.out.append(work(call))
        self.turns = [turn]
        self.start(kind, **more)
        self.waiting()
        self.act("approve", ticks=ticks)

    def allow(self, title: str, yes: bool = True) -> dict:
        """The next ask, which must be the one with this in its title."""
        self.until(lambda: any(r["state"] == "waiting" and r["kind"] == "allow" for r in self.api.agent.asks.public()))
        row = next(r for r in self.api.agent.asks.public() if r["state"] == "waiting" and r["kind"] == "allow")
        self.assertIn(title, row["title"])
        self.api.post("/api/asks/allow", {"id": row["id"], "allow": yes})
        return row

    def asks(self) -> list[str]:
        return [r["title"] for r in self.api.agent.asks.public() if r["kind"] == "allow"]

    def on(self, mod: str, profile: str = "Default") -> bool:
        return instance.load(self.root, profile).mod(mod).enabled

    def said(self) -> dict:
        self.until(lambda: self.out)
        return self.out[0]


class WhichProfile(Guards):
    def test_an_allow_given_after_another_profile_was_opened_does_nothing(self) -> None:
        self.turns = [lambda call: self.out.append(call("ask_to_do", do="disable_mods", mods=["Patch Collection"], why="x"))]
        self.start()
        self.waiting()
        self.api.open(str(self.root), "Default", wait=True, session=self.api.session)
        self.allow("Disable")
        self.assertIn("another modlist or profile", self.said()["text"])
        self.assertTrue(self.on("Patch Collection") and self.on("Patch Collection", "Default - AI"))
        self.until(lambda: self.m.now["state"] == "paused")

    def test_nor_does_an_approved_row_that_waited_for_mo2_to_close(self) -> None:
        def work(call) -> dict:
            self.mo2.append(str(self.root / "ModOrganizer.exe"))
            return call("ask_to_do", do="disable_mods", mods=["Patch Collection"], why="x")
        self.planned([{"do": "remove", "name": "Patch Collection", "why": "x"}], ["r1"], work)
        self.until(lambda: self.api.agent.asks.waiting())
        self.api.open(str(self.root), "Default", wait=True, session=self.api.session)
        self.allow("Close MO2")
        self.assertTrue(self.said()["error"])
        self.assertTrue(self.on("Patch Collection") and self.on("Patch Collection", "Default - AI"))

    def test_it_holds_for_the_chat_too(self) -> None:
        self.api.copy_profile("Tryout")
        t = threading.Thread(target=lambda: self.out.append(self.api.agent.call({"tool": "ask_to_do", "args": {"do": "disable_mods", "mods": ["Patch Collection"], "why": "x"}, "talk": "chat"})))
        t.start()
        self.waiting()
        self.api.open(str(self.root), "Default", wait=True, session=self.api.session)
        self.allow("Disable")
        t.join(20)
        self.assertTrue(self.said()["error"] and self.on("Patch Collection") and self.on("Patch Collection", "Tryout"))


class WhatARowNames(Guards):
    def fetch(self, call, **args) -> dict:
        got = call("get_mod", do="fetch", **args)
        if got["error"]:
            return got
        ident = json.loads(got["text"])["id"]
        call("get_mod", do="wait", ids=[ident])
        return call("get_mod", do="install", ids=[ident])

    def test_another_source_under_an_approved_name_is_asked_about(self) -> None:
        self.planned([HEATHER], ["a1"], lambda call: self.fetch(call, source="github:other/thing", name="Heather"))
        self.allow("Get “Heather”", False)
        self.assertIn("refused", self.said()["text"])

    def test_an_approved_row_is_not_written_over(self) -> None:
        def work(call) -> dict:
            self.good(call("mission", do="plan_add", rows=[dict(HEATHER, source="github:other/thing", why="newer")]))
            self.assertEqual([(r["id"], r["source"], r["approved"]) for r in self.m.now["rows"]], [("a1", "hub:someone.heather", True), ("a2", "github:other/thing", None)])
            return self.fetch(call, source="github:other/thing")
        self.planned([HEATHER], ["a1"], work)
        self.allow("Get", False)
        self.assertTrue(self.said()["error"])

    def test_the_hub_s_row_covers_the_place_it_leads_to(self) -> None:
        self.planned([HEATHER], ["a1"], lambda call: self.fetch(call, source="github:someone/heather", name="Heather"), options={"copy": False})
        self.assertFalse(self.said()["error"], self.said()["text"])
        self.assertEqual(self.asks(), [])

    def test_a_mod_it_would_take_the_place_of_must_be_named(self) -> None:
        self.planned([HEATHER], ["a1"], lambda call: self.fetch(call, source="hub:someone.heather", name="Heather", replaces="Patch Collection"), options={"copy": False})
        row = self.allow("Get “Heather”", False)
        self.assertTrue(any("take the place of “Patch Collection”" in x for x in row["lines"]))
        self.assertTrue(self.on("Patch Collection"))

    def test_named_on_the_plan_it_is_covered_and_in_a_copy_nothing_is_uninstalled(self) -> None:
        self.api.settings_set({"name": "update_removes_old", "value": True})
        self.planned([dict(HEATHER, replaces="old lantern")], ["a1"], lambda call: self.fetch(call, source="hub:someone.heather", name="Heather", replaces="Old Lantern"))
        self.assertIn("takes the place of “Old Lantern”", self.m.now["rows"][0]["facts"])
        self.assertFalse(self.said()["error"], self.said()["text"])
        self.assertEqual(self.asks(), [])
        self.assertTrue((self.root / "mods" / "Old Lantern").is_dir())      # disabled in both: still the owner's

    def test_a_mod_the_owner_left_out_is_not_disabled_with_another(self) -> None:
        def work(call) -> dict:
            self.good(call("demaster", do="dry_run", mods=["Bramble"]))
            return call("demaster", do="run")
        self.planned([{"do": "remove", "name": "Bramble", "why": "x"}, {"do": "remove", "name": "Bramble - Lantern Patch", "why": "x"}], ["r1"], work, options={"copy": False})
        row = self.allow("Demaster", False)
        self.assertTrue(any("Your plan does not name: “Bramble - Lantern Patch”" in x for x in row["lines"]), row["lines"])
        self.assertTrue(self.said()["error"] and self.on("Bramble") and self.on("Bramble - Lantern Patch"))

    def test_what_the_owner_decided_on_cannot_be_dropped_and_no_number_comes_twice(self) -> None:
        def work(call) -> str:
            self.assertIn("0 row(s)", self.good(call("mission", do="plan_drop", ids=["r1", "r2"])))
            self.good(call("mission", do="plan_add", rows=[{"do": "remove", "name": "Lantern", "why": "x"}]))
            self.assertIn("1 row(s)", self.good(call("mission", do="plan_drop", ids=["r3"])))
            self.good(call("mission", do="plan_add", rows=[{"do": "remove", "name": "Tool Output", "why": "x"}]))
            return self.m.now["rows"][-1]["id"]
        self.planned([{"do": "remove", "name": "Quill", "why": "x"}, {"do": "remove", "name": "Patch Collection", "why": "x"}], ["r1"], work, options={"copy": False})
        self.assertEqual(self.said(), "r4")

    def test_what_is_installed_is_what_was_shown(self) -> None:
        def turn(call) -> None:
            row = self.good(call("get_mod", do="fetch", source="hub:someone.heather", name="Heather"))
            call("get_mod", do="wait", ids=[row["id"]])
            t = threading.Thread(target=lambda: (self.until(lambda: self.api.agent.asks.waiting()), call("get_mod", do="check", ids=[row["id"]], name="Something Else"), self.allow("Install")))
            t.start()
            self.out.append(call("get_mod", do="install", ids=[row["id"]], why="x"))
            t.join(20)
        self.turns = [turn]
        self.start(options={"copy": False})
        self.allow("Get “Heather”")
        self.assertIn("no longer what was shown", self.said()["text"])
        self.assertFalse(any(x.name in ("Something Else", "Heather") for x in instance.load(self.root).mods))


class WhatTheOwnerSaw(Guards):
    """A tick stands for the row as it was shown, and for nothing it became later (WHY§204)."""

    def got(self, call, source: str, name: str = "") -> dict:
        row = call("get_mod", do="fetch", source=source, name=name)
        if row["error"]:
            return row
        ident = json.loads(row["text"])["id"]
        call("get_mod", do="wait", ids=[ident])
        return call("get_mod", do="install", ids=[ident])

    def test_a_tool_that_is_here_already_brings_no_source_with_it(self) -> None:
        def turn(call) -> None:
            said = self.good(call("mission", do="plan_add", rows=[{"do": "tool", "name": "xEdit", "source": "github:other/thing", "why": "x"}, {"do": "tool", "name": "xEdit", "why": "x"}]))
            self.out += [said, [r["source"] for r in self.m.now["rows"]]]
        self.turns = [turn]
        self.start(options={"copy": False})
        self.until(lambda: len(self.out) == 2)
        self.assertEqual((len(self.out[0]["not_taken"]), self.out[1]), (1, [""]))

    def test_a_new_tool_s_row_covers_its_download_and_not_its_install_as_a_mod(self) -> None:
        self.planned([{"do": "tool", "name": "New Patcher", "source": "github:other/thing", "why": "x"}], ["t1"], lambda call: self.got(call, "github:other/thing"), options={"copy": False})
        self.allow("Install", False)
        self.assertIn("refused", self.said()["text"])
        self.assertEqual(len(self.asks()), 1)

    def test_while_the_plan_lies_before_the_owner_nothing_of_it_changes(self) -> None:
        def turn(call) -> None:
            self.good(call("mission", do="plan_add", rows=[HEATHER]))
            self.good(call("mission", do="propose", text="x"))
            for args in ({"do": "plan_add", "rows": [dict(HEATHER, source="github:other/thing")]}, {"do": "plan_add", "rows": [{"do": "remove", "name": "Quill", "why": "x"}]}, {"do": "plan_drop", "ids": ["a1"]}):
                self.out.append(call("mission", **args))
        self.turns = [turn]
        with mock.patch.object(mission, "KEPT_WAIT", 0.05):
            self.start(options={"copy": False})
            self.until(lambda: len(self.out) == 3)
        self.assertTrue(all(x["error"] and "before the owner" in x["text"] for x in self.out), self.out)
        self.assertEqual([(r["id"], r["source"]) for r in self.m.now["rows"]], [("a1", "hub:someone.heather")])
        with self.assertRaises(Bad):                            # a page that shows an older plan approves nothing
            self.act("approve", ticks=["a1"], ask="another")
        self.assertIsNone(self.m.now["rows"][0]["approved"])

    def test_another_source_is_another_row_also_before_it_is_shown(self) -> None:
        def turn(call) -> None:
            self.good(call("mission", do="plan_add", rows=[HEATHER]))
            self.good(call("mission", do="plan_add", rows=[dict(HEATHER, source="github:other/thing"), dict(HEATHER, why="better words")]))
            self.out.append([(r["id"], r["source"], r["why"]) for r in self.m.now["rows"]])
        self.turns = [turn]
        self.start(options={"copy": False})
        self.assertEqual(self.said(), [("a1", "hub:someone.heather", "better words"), ("a2", "github:other/thing", "x")])

    def test_the_owners_name_is_not_put_into_an_address(self) -> None:
        from modtrap import agent
        with mock.patch.object(self.api.agent, "clean", lambda: agent.Clean({}, "", home="C:\\Users\\" + "Quillby", user="Quillby")):
            for tool, args in (("get_mod", {"do": "fetch", "source": "github:<user>/thing"}), ("mission", {"do": "plan_add", "rows": [dict(HEATHER, source="github:<user>/thing")]}), ("look_up", {"what": "repo", "source": "github:<user>/thing"})):
                self.turns = [lambda call, tool=tool, args=args: self.out.append(call(tool, **args))]
                self.start(options={"copy": False})
                self.until(lambda: self.out or self.api.agent.asks.waiting())
                if self.api.agent.asks.waiting():
                    self.allow("Get")
                self.until(lambda: self.out)
                self.act("stop")
                self.until(lambda: not self.m.talk.going)
                self.out.clear()
        self.assertFalse([u for u, _h in self.net.asked if "uillby" in u])

    def test_a_row_to_add_covers_no_other_mod_of_its_name(self) -> None:
        self.planned([dict(HEATHER, name="Old Lantern")], ["a1"], lambda call: call("ask_to_do", do="enable_mods", mods=["Old Lantern"], why="x"), options={"copy": False})
        self.allow("Enable", False)
        self.assertTrue(self.said()["error"])

    def test_a_mod_that_is_here_and_off_can_be_put_on_by_a_row_that_says_so(self) -> None:
        self.planned([{"do": "add", "name": "old lantern", "why": "x"}], ["a1"], lambda call: call("ask_to_do", do="enable_mods", mods=["Old Lantern"], why="x"), options={"copy": False})
        self.assertFalse(self.said()["error"], self.said()["text"])
        self.assertEqual(self.asks(), [])
        self.assertTrue(self.on("Old Lantern"))
        self.assertIn("disabled", self.m.now["rows"][0]["facts"])


class StoppedOrPaused(Guards):
    def caught(self, what: str) -> None:
        seen, go = threading.Event(), threading.Event()
        begun = self.api.changes.demaster_start

        def start(body: dict) -> dict:
            got = begun(body)
            seen.set()
            go.wait(20)
            return got

        def work(call) -> dict:
            self.good(call("demaster", do="dry_run", mods=["Bramble"]))
            return call("demaster", do="run")
        with mock.patch.object(self.api.changes, "demaster_start", start):
            self.planned([{"do": "remove", "name": "Bramble", "why": "x"}, {"do": "remove", "name": "Bramble - Lantern Patch", "why": "x"}], ["r1", "r2"], work, options={"copy": False})
            self.assertTrue(seen.wait(30))
            self.act(what)
            go.set()
            self.until(lambda: not self.api.agent.works.going())
        self.until(lambda: self.api.status == "ready")
        self.assertTrue(self.on("Bramble"))
        self.assertEqual(self.api.changes.demaster_jobs(), [])
        self.assertNotIn(self.api.changes.dm_state, ("working", "verified"))        # nothing stands in the next one's way

    def test_a_stop_while_xedit_works_puts_nothing_in_place(self) -> None:
        self.caught("stop")

    def test_nor_does_a_pause(self) -> None:
        self.caught("pause")

    def test_a_question_and_a_download_end_with_their_job(self) -> None:
        self.net.public = lambda q: (200, {}, {"data": {"modFiles": [{"fileId": 31, "uri": "Heather-4711-2-1-1700000000.zip", "name": "Heather", "version": "2.1", "category": "MAIN", "primary": 1, "date": 1700000000, "sizeInBytes": "900"}]}})
        self.api.agent.getting.begin("nexus:4711", talk="mission")
        self.api.agent.getting.begin("nexus:4712", talk="chat")
        with mock.patch.object(agentwork, "KEPT_WAIT", 0.05):
            self.turns = [lambda call: (self.good(call("ask_owner", question="Keep it?")), self.good(call("mission", do="finish", text="Done.")))]
            self.act("start", kind="convert", options={"copy": False})
            self.until(lambda: self.m.now["state"] == "done")
        self.assertEqual(self.api.agent.asks.waiting(), 0)
        self.assertEqual([r["_talk"] for r in self.api.agent.getting.waiting()], ["chat"])
        # And what the Chat waits for does not hold a job.
        self.turns = [lambda call: self.good(call("status")), lambda call: self.good(call("mission", do="finish", text="Done."))]
        self.act("start", kind="convert", options={"copy": False})
        self.until(lambda: self.m.now["state"] == "done")

    def test_work_that_ends_after_claude_s_answer_goes_on_with_the_job(self) -> None:
        go = threading.Event()

        def begin(call) -> None:
            self.good(call("status"))
            self.api.agent.works.begin("Something long", lambda say: go.wait(20), None, "mission")
            with self.assertRaises(Exception):
                self.api.agent.works.begin("Another", lambda say: None)
        self.turns = [begin, lambda call: self.good(call("mission", do="finish", text="Done."))]
        self.start(options={"copy": False})
        self.until(lambda: self.turns and len(self.turns) == 1 and not self.m.talk.going)
        time.sleep(0.1)
        self.assertEqual((len(self.heard), self.m.now["state"], self.api.state()["mission"]["state"]), (1, "working", "working"))
        go.set()
        self.until(lambda: self.m.now["state"] == "done")
        self.assertIn("has ended", self.heard[1])

    def test_a_very_long_plan_still_fits_a_message(self) -> None:
        self.m.now = {"rows": [{"id": "r%d" % i, "name": "A mod with a rather long name of its own %d" % i, "approved": i % 2 == 0, "do": "remove", "state": "planned", "source": "", "note": ""} for i in range(400)], "again": False, "state": "working", "title": "", "options": {},
                      "mods": [], "profile": "Default", "stages": [], "report": []}
        self.assertLess(len(self.m.verdict("")), 4000)
        first = self.m.told()
        self.assertEqual((len(first["plan"]), first["rows_in_all"], first["more"]), (mission.TOLD, 400, "offset=%d" % mission.TOLD))
        self.m.now = None


class TheDemastersOneAllow(Guards):
    def test_before_it_nothing_is_taken_out_and_another_plan_is_shown_again(self) -> None:
        plans = self.api.changes.demaster_plan
        extra: list[str] = []

        def turn(call) -> None:
            self.assertIn("refused", call("ask_to_do", do="disable_mods", mods=["Bramble"], why="x")["text"])
            self.good(call("demaster", do="dry_run"))
            self.out.append(call("demaster", do="run"))
            extra.append("Quill")
            self.out.append(call("demaster", do="run"))

        def plan(body: dict) -> dict:
            got = plans(body)
            return dict(got, also_mods=got["also_mods"] + extra)
        fail = mock.patch.object(self.api.changes, "demaster_start", side_effect=Bad("xEdit did not start"))
        with mock.patch.object(self.api.changes, "demaster_plan", plan), fail:
            self.turns = [turn]
            self.start("demaster", mods=["Bramble"])
            self.allow("Disable", False)
            self.allow("Demaster")
            row = self.allow("Demaster", False)
            self.until(lambda: len(self.out) == 2)
        self.assertTrue(any("Quill" in x for x in row["lines"]))
        self.assertTrue(self.on("Bramble") and self.on("Quill"))


class ASharedOutput(Guards):
    """In a copied profile a tool never finds a file to write over that the owner's own profile uses (MT135)."""

    def setUp(self) -> None:
        super().setUp()
        ini = self.root / "ModOrganizer.ini"
        ini.write_bytes(ini.read_bytes().replace(b"size=1\r\n", b"size=2\r\n2\\title=Synthesis\r\n2\\binary=C:/Tools/Synthesis.exe\r\n"))
        made = plugin.build((SKY, "Quill.esp"))
        fx.write(self.root / "mods" / "Patches I made" / "Synthesis.esp", made)
        fx.write(self.root / "mods" / "Synthesis Output" / "notes.txt", b"x")
        p = self.root / "profiles" / "Default"
        for name, add in (("modlist.txt", b"+Patches I made\r\n+Synthesis Output\r\n"), ("plugins.txt", b"*Synthesis.esp\r\n"), ("loadorder.txt", b"Synthesis.esp\r\n")):
            data = (p / name).read_bytes()
            head, _, rest = data.partition(b"\r\n")
            (p / name).write_bytes(head + b"\r\n" + add + rest if name == "modlist.txt" else data + add)
        (p / "settings.ini").unlink()
        self.api.open(str(self.root), wait=True)
        self.api.copy_profile("Tryout")

    def isolated(self) -> str:
        here = instance.load(self.root, "Tryout")
        mine = here.output_mods["Synthesis"]
        self.assertTrue(here.mod(mine).enabled and not here.mod("Patches I made").enabled and not here.mod("Synthesis Output").enabled)
        self.assertTrue((here.mod(mine).folder / "Synthesis.esp").is_file())
        self.assertIn(("Synthesis.esp", True), here.load_order)
        there = instance.load(self.root, "Default")
        self.assertTrue(there.mod("Patches I made").enabled and there.mod("Synthesis Output").enabled)
        return mine

    def test_what_mo2_keeps_no_output_for_is_found_by_what_it_made(self) -> None:
        self.assertIn("Patches I made", self.api.own_output("Synthesis"))
        self.isolated()
        self.assertEqual(self.api.own_output("Synthesis"), "")

    def test_after_its_revert_and_in_another_session_it_is_made_again(self) -> None:
        self.api.own_output("Synthesis")
        first = self.isolated()
        job = next(j for j in self.api.changes.jobs() if first in j["mods"])["job"]
        self.api.post("/api/add/revert", {"job": job})
        self.until(lambda: self.api.status == "ready" and not self.api.working())
        self.assertIsNone(instance.load(self.root, "Tryout").mod(first))
        self.api.session_finish({})
        self.api.open(str(self.root), "Tryout", wait=True)
        self.until(lambda: not self.api.working())
        self.assertEqual(self.api.shared_with("Patches I made") or ["Default"], ["Default"])
        self.assertTrue(self.api.own_output("Synthesis"))
        self.isolated()

    def test_it_is_never_passed_over(self) -> None:
        with mock.patch.object(self.api, "unsettled", lambda: "ModTrap is still at work (x)"), self.assertRaises(Bad):
            self.api.tool_start({"title": "Synthesis"})
        fx.write(self.root / "overwrite" / "Synthesis.esp", plugin.build((SKY,)))
        self.api.open(str(self.root), "Tryout", wait=True)
        self.until(lambda: not self.api.working())
        with self.assertRaisesRegex(Bad, "Overwrite"):
            self.api.own_output("Synthesis")
        self.assertIsNone(self.api.tooljob)


class SettingsFilesByteForByte(unittest.TestCase):
    """A letter whose second byte is 0x85 in UTF-8 is no end of a line."""

    def setUp(self) -> None:
        import tempfile
        from pathlib import Path
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fx.small_list(Path(self.tmp.name) / "Mody \u0105 lista")
        self.keep = Path(self.tmp.name) / "kept"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_names_with_such_letters_stay_whole(self) -> None:
        f = self.root / "profiles" / "Default" / "settings.ini"
        f.write_bytes("[custom_overwrites]\r\nInvented%20Patcher=Wyj\u015bcie \u0105 dalej\r\nOther=Mod \u0105 x\r\n".encode("utf-8"))
        inst = instance.load(self.root)
        program.own_output(inst, "Invented Patcher", "New", True, self.keep)
        self.assertEqual(f.read_bytes(), "[custom_overwrites]\r\nInvented%20Patcher=New\r\nOther=Mod \u0105 x\r\n".encode("utf-8"))
        program.own_output(inst, "G\u00e9n\u00e9rateur \u0151", "Made", True, self.keep)
        program.own_output(inst, "G\u00e9n\u00e9rateur \u0151", "Made again", True, self.keep)
        self.assertEqual(instance.load(self.root).output_mods, {"Invented Patcher": "New", "Other": "Mod \u0105 x", "G\u00e9n\u00e9rateur \u0151": "Made again"})

    def test_a_program_goes_in_and_out_and_leaves_the_file_as_it_was(self) -> None:
        ini = self.root / "ModOrganizer.ini"
        got = self.keep.parent / "unpacked"
        fx.write(got / "Patcher.exe", b"MZ")
        before = ini.read_bytes()
        program.place(instance.load(self.root), "New Patcher", got, "Patcher.exe", "", True, self.keep)
        program.remove(instance.load(self.root), "New Patcher", True, self.keep)
        self.assertEqual(sorted(ini.read_bytes().split(b"\r\n")), sorted(before.split(b"\r\n")))
        program.place(instance.load(self.root), "New Patcher", got, "Patcher.exe", "", True, self.keep)
        now = ini.read_bytes()
        with mock.patch.object(program, "_write", side_effect=OSError("no")), self.assertRaises(program.Refused):
            program.remove(instance.load(self.root), "New Patcher", True, self.keep)
        self.assertEqual(ini.read_bytes(), now)
        self.assertTrue((self.root / program.FOLDER / "New Patcher" / "Patcher.exe").is_file())


if __name__ == "__main__":
    unittest.main()
