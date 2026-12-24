"""The Crashes page (MT122, DESIGN§70): what it is told, the owner's marks, and a log to be read or copied. Every log and
mod here is invented."""

import json
import os
import re
import time
import unittest
from pathlib import Path
from unittest import mock

from modtrap import agenttools, crashlogs, crashpage, gamelogs, knowncrashes, paths
from modtrap.server import Bad
from tests import _fixtures as fx
from tests.test_agent import Base

DAY = 86400


class TheCrashesPage(Base):
    def setUp(self) -> None:
        super().setUp()
        self.now = time.time()
        self.folder = self.docs / "My Games" / "Skyrim Special Edition" / "SKSE"

    def crash(self, name: str, ago: float, at: str = "QuillPen.dll+00AA", *calls: str, files: tuple = (), more: str = "") -> None:
        p = fx.write(self.folder / name, "Skyrim SSE v1.6.1170\nUnhandled exception \"EXCEPTION_ACCESS_VIOLATION\" at 0x7FF6A1B2C3D4 %s\n%s\nPROBABLE CALL STACK:\n%s\nREGISTERS:\n%s\n" % (
            at, more, "".join("\t[%d] 0x7FF6A1B2C3D4 %s\n" % x for x in enumerate((at, *calls))), "".join('\t\tFile: "%s"\n' % f for f in files)))
        os.utime(p, (self.now - ago,) * 2)

    def page(self, have: str = "") -> dict:
        status, got = self.api.get("/api/crashes", {"have": have})
        self.assertEqual(status, 200)
        json.dumps(got)
        return got

    def one(self) -> dict:
        got = self.page()["crashes"]
        self.assertEqual(len(got), 1)
        return got[0]

    def fixed(self, crash: str, fixed: object = True, note: object = "") -> dict:
        return self.api.post("/api/crashes/fixed", {"crash": crash, "fixed": fixed, "note": note})[1]

    def learnt(self) -> str:
        p = crashlogs.groups(self.api.model.instance, None)["crashes"][0]["parsed"]
        return knowncrashes.learn(p, title="The pen runs dry", cause="It reads past its ink.", fix="Quill 1.1")[0]["id"]

    def test_no_log_at_all(self) -> None:
        got = self.page()
        self.assertEqual((got["crashes"], got["logs"], got["logger"], got["known"]), ([], 0, "", []))
        fx.write(self.root / "mods" / "Quill" / "SKSE" / "Plugins" / "CrashLogger.dll", b"MZ")
        self.api.open(str(self.root), wait=True)
        self.assertEqual(self.page()["logger"], "Quill")                        # what may write one is there

    def test_each_crash_once_with_how_often_and_whose_file_it_is(self) -> None:
        fx.write(self.root / "mods" / "Quill" / "SKSE" / "Plugins" / "quillpen.DLL", b"MZ")
        self.api.open(str(self.root), wait=True)
        self.crash("crash-1.log", 9 * DAY, "QuillPen.dll+00AA")
        self.crash("crash-2.log", DAY, "QuillPen.dll+0AA", "Elsewhere.dll+01", files=("Lantern.esp", "Nowhere.esp", "Nowhere.esp"))
        self.crash("crash-3.log", 3 * DAY, "SkyrimSE.exe+0123")
        self.crash("crash-4.log", 4 * DAY, "ntdll.dll+0777", "KERNELBASE.dll+01", "Elsewhere.dll+02")
        fx.write(self.folder / "crash-5.log", "a file that says nothing of a fault")
        got = self.page()
        self.assertEqual([(c["at"], c["where"], c["times"], c["week"], c["state"]) for c in got["crashes"]],
                         [("QuillPen.dll+AA", "file", 2, 1, "again"), ("SkyrimSE.exe+123", "game", 1, 1, "once"), ("Elsewhere.dll+2", "file", 1, 1, "once")])
        self.assertEqual((got["logs"], got["read"], got["unread"]), (5, 5, ["crash/crash-5.log"]))
        c = got["crashes"][0]
        self.assertEqual((c["mod"], c["way"]), ("Quill", [{"file": "QuillPen.dll", "mod": "Quill"}, {"file": "Elsewhere.dll", "mod": ""}]))
        self.assertEqual([x["plugin"] for x in c["plugins"]], ["Nowhere.esp", "Lantern.esp"])
        self.assertEqual((c["plugins"][0]["mod"], c["plugins"][0]["active"]), ("", False))
        self.assertTrue(c["plugins"][1]["mod"])
        self.assertEqual([x["id"] for x in c["logs"]], ["crash/crash-2.log", "crash/crash-1.log"])
        self.assertEqual(got["crashes"][2]["fault"], "ntdll.dll+777")             # Windows' own, and the first place before it

    def test_what_came_more_than_once_but_long_ago_is_not_told_as_coming_still(self) -> None:
        self.crash("crash-1.log", 90 * DAY)
        self.crash("crash-2.log", 31 * DAY)
        self.assertEqual(self.one()["state"], "quiet")
        self.crash("crash-3.log", 60)
        self.assertEqual(self.one()["state"], "again")

    def test_marked_as_fixed_and_come_back(self) -> None:
        self.crash("crash-1.log", 2 * DAY)
        lists = self.lists()
        got = self.fixed(self.one()["crash"], note="  A newer Quill ")["crashes"][0]
        self.assertEqual((got["state"], got["by"], got["marked"], got["note"], got["since"]), ("fixed", "mark", True, "A newer Quill", 0))
        self.crash("crash-2.log", -60)
        got = self.one()
        self.assertEqual((got["state"], got["since"], got["times"]), ("back", 1, 2))
        self.assertEqual(self.fixed(got["crash"], False)["crashes"][0]["state"], "again")
        self.assertEqual(self.lists(), lists)                                      # nothing of the modlist is changed by it

    def test_a_mark_is_refused_for_what_is_no_crash_here(self) -> None:
        self.crash("crash-1.log", DAY)
        good = self.one()["crash"]
        for crash, fixed, note in (("00000000", True, ""), (None, True, ""), (["x"], True, ""), (good, "yes", ""), (good, None, ""), (good, True, 5)):
            with self.subTest(crash=crash, fixed=fixed), self.assertRaises(Bad):
                self.fixed(crash, fixed, note)
        self.assertEqual(self.one()["state"], "once")

    def test_the_marks_are_the_modlists_and_those_of_a_session_are_taken_along(self) -> None:
        self.crash("crash-1.log", DAY)
        key = self.one()["crash"]
        old = self.api.store.dir(self.api.session.id)
        old.mkdir(parents=True, exist_ok=True)
        crashlogs.set_mark(old, key, True, "as it was kept before")
        got = self.one()
        self.assertEqual((got["state"], got["note"]), ("fixed", "as it was kept before"))
        keep = agenttools.crash_keep(self.api)
        self.assertTrue(keep.is_relative_to(paths.home() / "notes"))
        self.fixed(key, False)
        self.assertEqual(self.one()["state"], "once")                              # and only once: a word taken back stays so

    def test_claude_and_the_page_mark_the_same(self) -> None:
        self.crash("crash-1.log", DAY)
        key = self.one()["crash"]
        self.assertFalse(self.tool("crashes", do="mark_fixed", crash=key, note="said by Claude")["error"])
        self.assertEqual(self.one()["note"], "said by Claude")
        self.fixed(key, False)
        self.assertEqual(json.loads(self.tool("crashes", do="show", crash=key)["text"]).get("state", ""), "")

    def test_a_known_crash_is_told_with_it(self) -> None:
        self.crash("crash-1.log", DAY)
        ident = self.learnt()
        got = self.page()
        c = got["crashes"][0]
        self.assertEqual((c["state"], [(k["id"], k["level"]) for k in c["known"]]), ("found", [(ident, knowncrashes.SAME)]))
        self.assertEqual((got["known"][0]["title"], got["seen"][ident]["times"]), ("The pen runs dry", 1))
        self.api.post("/api/chat/known/confirm", {"id": ident, "yes": True})
        c = self.one()
        self.assertEqual((c["state"], c["by"], c["marked"]), ("fixed", ident, False))
        self.crash("crash-2.log", -60)
        c = self.one()
        self.assertEqual((c["state"], c["since"]), ("back", 1))
        self.fixed(c["crash"], note="the later word counts")
        with mock.patch.object(crashpage.time, "time", return_value=self.now + 120):
            self.assertEqual(self.fixed(c["crash"])["crashes"][0]["state"], "fixed")

    def test_a_fix_that_is_only_perhaps_the_same_calls_nothing_known(self) -> None:
        self.crash("crash-1.log", DAY)
        self.learnt()
        (self.folder / "crash-1.log").unlink()
        self.crash("crash-2.log", DAY, "QuillPen.dll+0FFF")
        got = self.one()
        self.assertEqual((got["state"], got["known"][0]["level"]), ("once", knowncrashes.MAYBE))

    # One place in the game, reached in two ways: A is the known crash, B another that ends there too.
    PLACE = "SkyrimSE.exe+0ABCDEF"
    A = ("LanternGlow.dll+01A2B3", "SkyrimSE.exe+0111111", "SkyrimSE.exe+0222222")
    B = ("BrambleBones.dll+0777", "SkyrimSE.exe+0333333", "SkyrimSE.exe+0444444")

    def confirmed(self, ago: float) -> str:
        """A is on the list, and its fix was confirmed that long ago."""
        self.crash("crash-0.log", 9 * DAY, self.PLACE, *self.A)
        ident = self.learnt()
        with mock.patch.object(knowncrashes.time, "time", return_value=self.now - ago):
            self.api.post("/api/chat/known/confirm", {"id": ident, "yes": True})
        return ident

    def test_a_known_crash_that_came_back_is_not_counted_with_another_at_its_place(self) -> None:
        ident = self.confirmed(5 * DAY)
        self.crash("crash-1.log", 3 * DAY, self.PLACE, *self.B)
        self.crash("crash-2.log", DAY, self.PLACE, *self.A)                          # A is the newest
        got = self.page()
        c = got["crashes"][0]
        self.assertEqual((c["times"], c["state"], c["by"], c["since"]), (3, "back", ident, 1))
        self.assertEqual(got["seen"][ident]["since"], 1)                            # both halves of the page say the same

    def test_a_known_crash_that_came_back_is_told_when_another_is_the_newest(self) -> None:
        ident = self.confirmed(5 * DAY)
        self.crash("crash-1.log", 3 * DAY, self.PLACE, *self.A)
        self.crash("crash-2.log", DAY, self.PLACE, *self.B)
        got = self.page()
        c = got["crashes"][0]
        self.assertEqual((c["state"], c["by"], c["since"], got["seen"][ident]["since"]), ("back", ident, 1, 1))
        self.assertEqual([(k["id"], k["level"], k["logs"]) for k in c["known"]], [(ident, knowncrashes.SAME, 2)])

    def test_a_fix_that_held_does_not_call_the_other_crash_at_its_place_fixed(self) -> None:
        ident = self.confirmed(5 * DAY)
        self.crash("crash-1.log", DAY, self.PLACE, *self.B)
        c = self.one()
        self.assertEqual((c["state"], c["by"], c["since"]), ("once", "", 0))
        self.assertEqual([(x["id"], x["state"], x["times"]) for x in c["causes"]], [("", "once", 1), (ident, "fixed", 1)])
        self.crash("crash-2.log", 60, self.PLACE, *self.B)
        self.assertEqual(self.one()["state"], "again")

    def test_the_owners_mark_is_of_the_place_and_speaks_for_all_that_ends_there(self) -> None:
        ident = self.confirmed(5 * DAY)
        self.crash("crash-1.log", 4 * DAY, self.PLACE, *self.B)
        with mock.patch.object(crashlogs.time, "time", return_value=self.now - 3 * DAY):
            self.assertEqual(self.fixed(self.one()["crash"])["crashes"][0]["state"], "fixed")
        self.crash("crash-2.log", 2 * DAY, self.PLACE, *self.A)
        self.crash("crash-3.log", DAY, self.PLACE, *self.B)
        c = self.one()
        self.assertEqual((c["state"], c["by"], c["since"], len(c["causes"])), ("back", "mark", 2, 2))
        self.api.post("/api/chat/known/confirm", {"id": ident, "yes": False})
        self.api.post("/api/chat/known/confirm", {"id": ident, "yes": True})              # a later word, for A alone
        c = self.one()
        self.assertEqual((c["state"], c["by"], c["since"]), ("back", "mark", 1))

    def test_many_logs_are_read_in_steps_the_newest_first(self) -> None:
        for i in range(6):
            self.crash("crash-%d.log" % i, i * DAY + 60)
        got = crashpage.look(self.api, seconds=1e-9)
        self.assertEqual((got["read"], got["more"], got["mark"], got["crashes"][0]["logs"][0]["id"]), (1, 5, "", "crash/crash-0.log"))
        with mock.patch.object(crashlogs, "parse", wraps=crashlogs.parse) as parse:
            got = crashpage.look(self.api, seconds=1e-9)
            self.assertEqual((got["read"], got["more"], parse.call_count), (2, 4, 1))      # it goes on, and reads none twice
            self.assertEqual(self.fixed(got["crashes"][0]["crash"])["crashes"][0]["times"], 6)      # a press waits for them all
            got = self.page()
            self.assertEqual((got["read"], got["more"], parse.call_count), (6, 0, 5))
        self.assertTrue(got["mark"])

    def test_a_very_long_log_is_cut_at_a_lines_end_before_it_is_cleaned(self) -> None:
        self.crash("crash-1.log", DAY, more="\n".join("line %04d of an invented part" % i for i in range(200)))
        with mock.patch.object(crashpage, "SHOWN", 2000), mock.patch.object(crashlogs, "without_machine", wraps=crashlogs.without_machine) as cleaned:
            for clean in ("", "1"):
                got = self.api.get("/api/crashes/log", {"log": "crash/crash-1.log", "clean": clean})[1]
                self.assertTrue(got["cut"])
                self.assertRegex(got["text"], r"line \d{4} of an invented part$")
        self.assertLessEqual(len(cleaned.call_args.args[0]), 2000)

    def test_a_damaged_list_of_known_crashes_hides_no_log(self) -> None:
        self.crash("crash-1.log", DAY)
        with mock.patch.object(knowncrashes, "entries", side_effect=knowncrashes.Refused("the list cannot be read")):
            got = crashpage.look(self.api)
        self.assertEqual((len(got["crashes"]), got["trouble"]), (1, "the list cannot be read"))

    def test_nothing_is_read_again_while_nothing_is_new(self) -> None:
        self.crash("crash-1.log", DAY)
        with mock.patch.object(crashlogs, "parse", wraps=crashlogs.parse) as parse:
            mark = self.page()["mark"]
            self.assertEqual(self.page(mark), {"mark": mark, "same": True})
            self.assertEqual(self.api.get("/api/crashes/mark", {})[1], {"mark": mark})
            self.assertEqual(parse.call_count, 1)
            self.crash("crash-2.log", 60)
            self.assertNotEqual(self.api.get("/api/crashes/mark", {})[1]["mark"], mark)
            self.assertEqual(self.page(mark)["logs"], 2)
            self.assertEqual(parse.call_count, 2)                                   # the new one only

    def test_the_waiting_page_is_told_of_a_new_log(self) -> None:
        also = [["/api/crashes/mark", None]]
        before = self.api.wait({"mark": "", "also": also}, longest=0)["mark"]
        self.assertEqual(self.api.wait({"mark": before, "also": also}, longest=0)["mark"], before)
        self.crash("crash-1.log", 0)
        self.assertNotEqual(self.api.wait({"mark": before, "also": also}, longest=0)["mark"], before)

    def test_a_log_is_read_as_it_stands_and_copied_cleaned(self) -> None:
        who = "Some" + "body"
        self.crash("crash-1.log", DAY, more="\nSYSTEM SPECS:\n\tCPU: Invented Processor 9000\n\nMODULES:\n\tC:\\Users\\%s\\Quill.dll\n" % who)
        got = self.api.get("/api/crashes/log", {"log": "crash/crash-1.log"})[1]
        self.assertEqual((got["name"], got["cut"], who in got["text"], "9000" in got["text"]), ("crash-1.log", False, True, True))
        got = self.api.get("/api/crashes/log", {"log": "crash/crash-1.log", "clean": "1"})[1]["text"]
        self.assertIn("QuillPen.dll+00AA", got)
        self.assertNotIn(who, got)
        self.assertNotIn("9000", got)

    def test_only_a_crash_log_can_be_read_there(self) -> None:
        self.crash("crash-1.log", DAY)
        fx.write(self.folder / "skse64.log", "another log")
        self.assertIsNotNone(gamelogs.find(self.api.model.instance, "skse/skse64.log"))
        for ident in ("", "skse/skse64.log", "crash/../../../../secret.txt", "crash/crash-2.log", str(self.root / "ModOrganizer.ini")):
            with self.subTest(ident=ident), self.assertRaises(Bad):
                self.api.get("/api/crashes/log", {"log": ident})

    def test_the_page_has_a_word_for_every_state_the_server_tells(self) -> None:
        root = Path(crashpage.__file__).parent
        words = (root / "page" / "crashes.js").read_text(encoding="utf-8").partition("const CRASH_STATE = {")[2].partition("\n};")[0]
        body = Path(crashpage.__file__).read_text(encoding="utf-8")
        told = {w for line in body.splitlines() if 'c["state"] = ' in line or 'return "once" if' in line for w in re.findall(r'(?:\(|return |else )"(\w+)"', line)}
        self.assertEqual(told, {"back", "fixed", "found", "once", "again", "quiet"})
        self.assertEqual(set(re.findall(r"^  (\w+): \[", words, re.MULTILINE)), told)

    def test_a_modlist_must_be_open(self) -> None:
        self.api.model = None
        for path in ("/api/crashes", "/api/crashes/mark", "/api/crashes/log"):
            with self.subTest(path=path), self.assertRaises(Bad):
                self.api.get(path, {})


if __name__ == "__main__":
    unittest.main()
