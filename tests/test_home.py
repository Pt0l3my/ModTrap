"""The Home page's own small question to ModTrap, /api/home (MT121, DESIGN§69)."""
import json
import os
import time
import unittest
from unittest import mock

from modtrap import crashlogs
from tests import _fixtures as fx
from tests.test_agent import Base


class TheHomePage(Base):
    def home(self) -> dict:
        status, got = self.api.get("/api/home", {})
        self.assertEqual(status, 200)
        json.dumps(got)
        return got

    def crash(self, name: str, when: float, at: str) -> None:
        p = fx.write(self.docs / "My Games" / "Skyrim Special Edition" / "SKSE" / name,
                     "Skyrim SSE v1.6.1170\nUnhandled exception \"EXCEPTION_ACCESS_VIOLATION\" at 0x7FF6A1B2C3D4 %s\n\nPROBABLE CALL STACK:\n\t[0] 0x7FF6A1B2C3D4 %s\n" % (at, at))
        os.utime(p, (when, when))

    def test_a_modlist_with_nothing_to_tell(self) -> None:
        got = self.home()
        self.assertEqual(got["crashes"], {"logs": 0, "when": 0.0, "at": ""})
        self.assertIsNone(got["last"])
        self.assertEqual(got["updates"], {"newer": 0, "wrong": [], "asked": 0, "going": False})
        self.assertLess(abs(time.time() - got["read"]), 60)

    def test_the_newest_crash_is_told_and_only_it_is_read(self) -> None:
        now = time.time()
        self.crash("crash-1.log", now - 7200, "QuillPen.dll+00AA")
        self.crash("crash-2.log", now - 60, "LanternGlow.dll+01BB")
        with mock.patch.object(crashlogs, "parse", wraps=crashlogs.parse) as parse:
            got = self.home()["crashes"]
            self.home()
        self.assertEqual(parse.call_count, 1)                                      # the newest, once: kept until it changes
        self.assertEqual(got["logs"], 2)
        self.assertLess(abs(got["when"] - (now - 60)), 2)
        self.assertIn("LanternGlow.dll", got["at"])

    def test_the_last_change_is_told(self) -> None:
        self.acting(True, do="disable_mods", mods=["Quill"])
        self.until(lambda: self.api.status == "ready")
        last, every = self.home()["last"], self.api.history_events()["events"]
        self.assertIn(last, every)
        self.assertEqual(last["when"], max(e["when"] for e in every))

    def test_newer_versions_are_counted_once_for_a_reading(self) -> None:
        with mock.patch.object(self.api.updating, "account", wraps=self.api.updating.account) as account:
            for _ in range(3):
                self.home()
            self.assertEqual(account.call_count, 1)
            self.api.open(str(self.root), wait=True)
            self.home()
        self.assertEqual(account.call_count, 2)

    def test_the_state_tells_how_many_notes_are_of_the_games_limit(self) -> None:
        s = self.api.state()
        self.assertEqual(s["over_limit"], 0)
        with mock.patch.object(self.api, "_over_limit", lambda m: ["300 full plugins are active: make room"]):
            s = self.api.state()
        self.assertEqual(s["over_limit"], 1)
        self.assertEqual(s["notes"][-1], "300 full plugins are active: make room")

    def test_it_only_reads(self) -> None:
        before = self.lists()
        self.home()
        self.assertEqual(self.lists(), before)


if __name__ == "__main__":
    unittest.main()
