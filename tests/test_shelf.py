"""The files Claude makes for the owner (MT125, DESIGN§73): what may be named, what is taken out of them, the archives,
the card in the chat, and the owner's own presses. Every name, log and mod here is made up."""

import http.client
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.parse
import zipfile
from pathlib import Path
from unittest import mock

from modtrap import agentdefs, agenttools, savelog, server, sevenz_read, shelf
from modtrap.server import Bad
from tests import _fixtures as fx
from tests.test_agent import FAR, LETTERS, MAIL, Base

CRASH = "Skyrim SSE v1.6.1170\nUnhandled exception \"EXCEPTION_ACCESS_VIOLATION\" at 0x7FF6A1B2C3D4 Lantern.dll+01A2B3\n\nSYSTEM SPECS:\n\tCPU: Invented Processor 9000\n\nPROBABLE CALL STACK:\n\t[0] 0x7FF6 Lantern.dll+01A2B3\n"


class TheShelf(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "files"
        self.s = shelf.Shelf(lambda: self.dir)

    def names(self) -> list[str]:
        return sorted(p.name for p in self.dir.iterdir()) if self.dir.is_dir() else []

    def test_only_a_bare_name_of_a_kind_that_does_not_run(self) -> None:
        for name in ("", " ", "../x.md", "a/b.md", "a\\b.md", "C:x.md", "C:\\x.md", ".md", ".x.md", "x.md ", " x.md", "x", "x.exe", "x.bat", "x.md.cmd", "x.ps1", "x.html", "x.js", "x.esp", "x.py", "x.reg", "con.md", "NUL.log",
                     "a\x00.md", "a\n.md", "a\u202egol.md", "a?.md", "x" * 120 + ".md", None, 7, ["x.md"]):
            with self.assertRaises(shelf.Refused, msg=repr(name)):
                self.s.write(name, "x")
        self.assertEqual(self.names(), [])
        for name in ("Report.md", "what I found (2).txt", "Überblick.log", "a.b.json", "console.md"):
            self.s.write(name, "x")
        self.assertEqual(len(self.names()), 5)
        with self.assertRaises(shelf.Refused):
            self.s.write("x.zip", "not an archive")
        with self.assertRaises(shelf.Refused):
            self.s.pack("x.md", [])

    def test_written_added_to_and_changed(self) -> None:
        self.s.write("Report.md", "# One\nfirst line")
        self.s.append("report.MD", "second line\n")                                 # Windows tells no capitals apart
        self.assertEqual(self.s.text("Report.md"), "# One\nfirst line\nsecond line\n")
        self.s.edit("Report.md", "first", "the first")
        self.assertEqual(self.s.text("report.md"), "# One\nthe first line\nsecond line\n")
        for old, said in (("absent", "is not in"), ("line", "2 times"), ("", "is not in")):
            with self.assertRaisesRegex(shelf.Refused, said):
                self.s.edit("Report.md", old, "x")
        self.s.write("REPORT.md", "new")
        self.assertEqual((self.names(), self.s.text("Report.md")), (["Report.md"], "new"))
        with self.assertRaises(shelf.Refused):
            self.s.append("another.md", "x")

    def test_both_archives_hold_what_was_put_in(self) -> None:
        when = time.mktime((2026, 12, 20, 10, 0, 0, 0, 0, -1))
        items = [("Report.md", when, lambda: [b"one ", b"two"]), ("crash/a.log", when, lambda: [b"x" * 3_000_000]), ("crash/A.log", when, lambda: [b"other"]), ("empty.txt", 0, lambda: [])]
        want = {"Report.md": b"one two", "crash/a.log": b"x" * 3_000_000, "crash/A (2).log": b"other", "empty.txt": b""}
        got = self.s.pack("All.zip", items)
        self.assertEqual((got["files"], got["unpacked"]), (4, 3_000_012))
        with zipfile.ZipFile(self.dir / "All.zip") as z:
            self.assertIsNone(z.testzip())
            self.assertEqual({n: z.read(n) for n in z.namelist()}, want)
            self.assertEqual(z.getinfo("Report.md").date_time, (2026, 12, 20, 10, 0, 0))
        self.assertLess(self.s.pack("All.7z", items)["size"], 20_000)
        with sevenz_read.Archive(self.dir / "All.7z") as a:
            self.assertEqual({e.name: b"".join(blocks) for e, blocks in a.extract()} | {"empty.txt": b""}, want)
        for name in ("All.zip", "All.7z"):
            self.assertEqual({x["name"]: x["size"] for x in self.s.look(name)["holds"]}, {k: len(v) for k, v in want.items()})
            self.assertEqual(self.s.look(name, "Report.md")["text"], "one two")
            self.assertEqual(self.s.look(name, "crash/A (2).log")["text"], "other")
            self.assertEqual(self.s.look(name, "empty.txt")["text"], "")
            got = self.s.look(name, "crash/a.log")
            self.assertEqual((len(got["text"]), got["cut"]), (shelf.SHOWN, True))
            for inside in ("nothing.md", "../Report.md", ""):
                with self.assertRaises(shelf.Refused):
                    self.s.look(name, inside)
        self.s.pack("Both.zip", [("All.7z", when, lambda: shelf.blocks_of(self.dir / "All.7z"))])
        with self.assertRaisesRegex(shelf.Refused, "no text"):                      # an archive in an archive is told of, not opened
            self.s.look("Both.zip", "All.7z")
        self.assertEqual(self.names(), ["All.7z", "All.zip", "Both.zip"])

    def test_a_pack_that_fails_leaves_what_was_there(self) -> None:
        self.s.pack("a.zip", [("one.txt", 1, lambda: [b"1"])])
        self.s.pack("a.7z", [("one.txt", 1, lambda: [b"1"])])
        before = {n: (self.dir / n).read_bytes() for n in self.names()}

        def torn():
            yield "one.txt", 1, lambda: [b"2"]
            raise OSError("gone")
        for name in ("a.zip", "a.7z"):
            with self.assertRaises(OSError):
                self.s.pack(name, torn())
            with self.assertRaises(shelf.Refused):
                self.s.pack(name, [])
        self.assertEqual({n: (self.dir / n).read_bytes() for n in self.names()}, before)

    def test_a_file_in_use_is_told_in_plain_words(self) -> None:
        for name in ("a.md", "b.md", "c.md"):
            self.s.write(name, name)
        held, real_unlink, real_replace = {"b.md"}, Path.unlink, os.replace

        def unlink(path, *more, **how):
            if path.name in held:
                raise PermissionError(13, "in use")
            return real_unlink(path, *more, **how)

        def replace(part, path):
            if Path(path).name in held:
                raise PermissionError(13, "in use")
            return real_replace(part, path)
        with mock.patch.object(shelf, "TRY_AGAIN", 0.001), mock.patch.object(shelf.paths.time, "sleep"), mock.patch.object(Path, "unlink", unlink), mock.patch.object(os, "replace", replace):
            for do in (lambda: self.s.forget("b.md"), lambda: self.s.write("b.md", "x"), self.s.forget_all):
                with self.assertRaisesRegex(shelf.Refused, "“b.md” is in use just now"):
                    do()
            self.assertEqual((self.names(), self.s.text("b.md")), (["b.md"], "b.md"))        # the others went all the same
            held.add("a.zip")
            with self.assertRaisesRegex(shelf.Refused, "in use just now"):
                self.s.pack("a.zip", [("x.txt", 1, lambda: [b"x"])])
        self.assertNotIn("a.zip", self.names())
        self.assertFalse([n for n in self.names() if n == ".packing.tmp"])

    def test_a_file_in_use_for_a_moment_is_waited_for(self) -> None:
        self.s.write("a.md", "x")
        real, tried = Path.unlink, []

        def unlink(path, *more, **how):
            tried.append(path.name)
            if len(tried) < 4:
                raise PermissionError(13, "in use")
            return real(path, *more, **how)
        with mock.patch.object(shelf, "TRY_AGAIN", 0.001), mock.patch.object(Path, "unlink", unlink):
            self.s.forget("a.md")
        self.assertEqual((len(tried), self.names()), (4, []))

    def test_there_is_an_end_to_the_room(self) -> None:
        with mock.patch.object(shelf, "FILES_MOST", 2):
            self.s.write("a.md", "x")
            self.s.write("b.md", "x")
            with self.assertRaisesRegex(shelf.Refused, "2 files"):
                self.s.write("c.md", "x")
            self.s.write("a.md", "again")
        with mock.patch.object(shelf, "ROOM", 100):
            self.s.write("a.md", "x" * 90)
            with self.assertRaises(shelf.Refused):
                self.s.write("b.md", "x" * 20)
            with self.assertRaises(shelf.Refused):
                self.s.pack("c.zip", [("x.txt", 1, lambda: [b"x" * 60]), ("y.txt", 1, lambda: [b"x" * 60])])
        with mock.patch.object(shelf, "TEXT_MOST", 10), self.assertRaises(shelf.Refused):
            self.s.write("a.md", "x" * 11)
        self.assertEqual((self.names(), self.s.text("b.md")), (["a.md", "b.md"], "x"))

    def test_what_is_no_file_of_its_own_is_not_there(self) -> None:
        self.s.write("a.md", "x")
        fx.write(self.dir / "stray.exe", b"MZ")
        (self.dir / "folder.md").mkdir()
        outside = fx.write(self.dir.parent / "outside.md", "private")
        try:
            os.symlink(outside, self.dir / "link.md")
        except OSError:                                                             # Windows, without the leave for links
            pass
        self.assertEqual([r["name"] for r in self.s.rows()], ["a.md"])
        for name in ("stray.exe", "folder.md", "link.md", "../outside.md", "", None):
            for do in (self.s.path, self.s.look, self.s.forget):
                with self.assertRaises(shelf.Refused):
                    do(name)
        self.assertEqual(self.s.forget_all(), 1)
        self.assertTrue(outside.is_file() and (self.dir / "stray.exe").is_file())

    def test_with_no_modlist_there_is_no_shelf(self) -> None:
        none = shelf.Shelf(lambda: None)
        self.assertEqual(none.rows(), [])
        with self.assertRaises(shelf.Refused):
            none.write("a.md", "x")

    def test_a_damaged_archive_is_told(self) -> None:
        for name in ("a.zip", "a.7z"):
            fx.write(self.dir / name, b"nothing of the kind")
            with self.assertRaisesRegex(shelf.Refused, "could not be read"):
                self.s.look(name)


class TheTool(Base):
    def setUp(self) -> None:
        for what in ("USER", "LOGNAME"):
            patched = mock.patch.dict(os.environ, {what: "Someone"})
            patched.start()
            self.addCleanup(patched.stop)
        super().setUp()
        skse = self.docs / "My Games" / "Skyrim Special Edition" / "SKSE"
        for n in (1, 2, 3):
            fx.write(skse / ("crash-2026-12-0%d-10-00-00.log" % n), CRASH + "read by Someone at " + str(self.root) + "\n")
        fx.write(skse / "skse64.log", "SKSE64 runtime: initialize\nserver %s:27015\n" % FAR)

    def make(self, do: str, fails: bool = False, **args) -> str:
        got = self.tool("make_files", do=do, **args)
        self.assertEqual(got["error"], fails, got["text"])
        return got["text"]

    def held(self, name: str) -> dict[str, str]:
        path = self.api.agent.shelf.path(name)
        if name.endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                return {n: z.read(n).decode() for n in z.namelist()}
        with sevenz_read.Archive(path) as a:
            return {e.name: b"".join(blocks).decode() for e, blocks in a.extract()}

    def test_a_report_and_its_logs_in_one_archive(self) -> None:
        before = {str(p): p.stat().st_mtime_ns for d in (self.root, self.docs) for p in d.rglob("*")}
        self.make("write", name="Report.md", text="# What I found\n")
        self.make("append", name="Report.md", text="Lantern.dll is behind it.")
        self.make("edit", name="Report.md", old="is behind it", new="may be behind it")
        self.assertIn("2: Lantern.dll may be behind it.", self.make("read", name="report.md"))
        for name in ("For the author.7z", "For the author.zip"):
            said = self.make("pack", name=name, files=["Report.md", "crash/*", "skse/skse64.log", "modtrap/log.txt", "modlist/*"])
            self.assertIn("not in the chat until you share it", said)
            held = self.held(name)
            self.assertEqual(sorted(held), ["Report.md", "crash/crash-2026-12-01-10-00-00.log", "crash/crash-2026-12-02-10-00-00.log", "crash/crash-2026-12-03-10-00-00.log",
                                            "modlist/loadorder.txt", "modlist/modlist.txt", "modlist/plugins.txt", "modtrap/log.txt", "skse/skse64.log"])
            self.assertIn("Lantern.dll+01A2B3", held["crash/crash-2026-12-01-10-00-00.log"])
            self.assertIn("Bramble.esp", held["modlist/loadorder.txt"])
            for private in ("omeone", str(self.root), FAR, "Invented Processor"):
                self.assertNotIn(private, json.dumps(held))
        self.assertIn("crash/crash-2026-12-01-10-00-00.log", self.make("read", name="For the author.7z"))
        self.assertIn("For the author.zip", self.make("list"))
        self.assertEqual(before, {str(p): p.stat().st_mtime_ns for d in (self.root, self.docs) for p in d.rglob("*")})     # logs and modlist are only read

    def test_what_is_written_is_cleaned_and_the_name_is_not_put_back(self) -> None:
        said = self.make("write", name="a.md", text="by Someone, %s, api_key = %s, in %s" % (MAIL, LETTERS, self.root))
        self.assertIn("Private parts", said)
        self.make("append", name="a.md", text="and <user> again")
        text = self.api.agent.shelf.text("a.md")
        for private in ("omeone", MAIL, LETTERS, str(self.root)):
            self.assertNotIn(private, text)
        self.assertTrue(text.endswith("and <user> again"))
        self.make("write", name="Someone's report.md", text="x")
        self.assertEqual({r["name"] for r in self.api.agent.shelf.rows()}, {"a.md", "user's report.md"})       # two written in one moment come in either order
        self.make("write", name="<user>'s report.md", text="y")                     # as Claude reads it: the same file
        self.assertEqual(self.api.agent.shelf.text("user's report.md"), "y")

    def test_logs_put_beside_them(self) -> None:
        self.make("copy", files=["crash/crash-2026-12-01-10-00-00.log", "SKSE/skse64.log"])
        self.assertEqual({r["name"] for r in self.api.agent.shelf.rows()}, {"crash-2026-12-01-10-00-00.log", "skse64.log"})
        self.assertNotIn("Invented Processor", self.api.agent.shelf.text("crash-2026-12-01-10-00-00.log"))
        self.make("pack", name="both.zip", files=["skse64.log", "crash-2026-12-01-10-00-00.log"])
        self.assertEqual(len(self.held("both.zip")), 2)

    def test_a_copy_goes_over_nothing(self) -> None:
        fx.write(self.root / "logs" / "skse64.log", "of the same name, in another folder\n")
        self.make("write", name="skse64.log", text="Claude's own words")
        self.assertIn("as skse64 (2).log", self.make("copy", files=["skse/skse64.log"]))
        said = self.make("copy", files=["mo2/skse64.log", "crash/crash-2026-12-01-10-00-00.log"])
        self.assertIn("mo2/skse64.log as skse64 (3).log", said)
        self.assertIn(", crash-2026-12-01-10-00-00.log (", said)
        shelf_ = self.api.agent.shelf
        self.assertEqual(shelf_.text("skse64.log"), "Claude's own words")
        self.assertIn("runtime", shelf_.text("skse64 (2).log"))
        self.assertIn("another folder", shelf_.text("skse64 (3).log"))
        before = {r["name"] for r in shelf_.rows()}
        self.assertNotIn(" as ", self.make("copy", files=["crash/crash-2026-12-01-10-00-00.log"]))   # the same once more is the same file
        self.assertIn("as skse64 (2).log", self.make("copy", files=["skse/skse64.log"]))
        self.assertEqual({r["name"] for r in shelf_.rows()}, before)

    def test_what_is_not_there_is_told(self) -> None:
        for do, args, said in (("pack", dict(name="a.zip", files=["crash/nothing.log"]), "no file or log"), ("pack", dict(name="a.zip", files=["../../x"]), "no file or log"), ("copy", dict(files=["C:\\x.log"]), "no file or log"),
                               ("pack", dict(name="a.zip"), "is needed"), ("pack", dict(name="a.zip", files=["a.zip"]), "into itself"), ("pack", dict(name="a.rar", files=["crash/*"]), "no kind of file"),
                               ("share", dict(files=["a.zip"]), "no file"), ("write", dict(name="a.md", text=" "), "no text"), ("write", dict(name="../a.md", text="x"), "bare name"), ("write", dict(text="x"), "needs a name"),
                               ("read", dict(name="a.md"), "no file"), ("append", dict(name="a.md", text="x"), "no file"), ("copy", dict(files=["mods/*"]), "no file or log")):
            self.assertIn(said, self.make(do, fails=True, **args), (do, args))
        self.assertEqual(self.api.agent.shelf.rows(), [])
        self.assertNotIn(str(self.dir), self.make("write", fails=True, name=str(self.dir / "a.md"), text="x"))

    def test_a_log_that_cannot_be_read_is_left_out_and_told(self) -> None:
        real = agenttools.gamelogs.text

        def text(path, *more):
            if path.name == "skse64.log":
                raise PermissionError(13, "in use")
            return real(path, *more)
        with mock.patch.object(agenttools.gamelogs, "text", text):
            said = self.make("pack", name="a.7z", files=["crash/*", "skse/*"])
        self.assertIn("left out: skse/skse64.log", said)
        self.assertEqual(len(self.held("a.7z")), 3)

    def test_given_up_it_keeps_nothing(self) -> None:
        got = self.api.agent.call({"tool": "make_files", "args": {"do": "pack", "name": "a.7z", "files": ["crash/*"]}}, lambda: True)
        self.assertTrue(got["error"])
        self.assertEqual(self.api.agent.shelf.rows(), [])
        self.assertEqual(list(self.api.agent.shelf.folder().iterdir()), [])

    def test_shared_in_the_talk_or_listed_beside_it(self) -> None:
        self.make("write", name="a.md", text="x")
        self.assertIn("Listed for the owner", self.make("share", files=["a.md"]))                    # from the owner's own window
        chat = self.api.chat
        self.assertEqual(chat.public()["rows"], [])
        chat.going = True
        try:
            self.assertIn("Shown in the chat", self.make("share", files=["A.md"], note="For Someone."))
        finally:
            chat.going = False
        row = chat.public()["rows"][0]
        self.assertEqual((row["who"], row["text"], [f["name"] for f in row["files"]]), ("file", "For <user>.", ["a.md"]))
        self.assertEqual(chat.public()["files"], row["files"])

    def test_switched_off_claude_makes_none_and_the_owner_still_has_them(self) -> None:
        self.make("write", name="a.md", text="x")
        self.api.settings_set({"name": "agent_on", "value": False})
        self.make("write", fails=True, name="b.md", text="x")
        self.assertEqual([f["name"] for f in self.api.chat.public()["files"]], ["a.md"])
        self.assertEqual(self.api.chat.do("files/look", {"name": "a.md"})[0]["text"], "x")

    def test_the_owner_deletes_one_or_all(self) -> None:
        for name in ("a.md", "b.md", "c.md"):
            self.make("write", name=name, text="x")
        self.api.chat.do("files/delete", {"name": "b.md"})
        self.assertEqual({r["name"] for r in self.api.agent.shelf.rows()}, {"a.md", "c.md"})
        for body in ({}, {"name": "b.md"}, {"name": "../session.json"}, {"all": "yes"}):
            with self.assertRaises(Bad):
                self.api.chat.do("files/delete", body)
        self.api.chat.do("files/delete", {"all": True})
        self.assertEqual(self.api.agent.shelf.rows(), [])
        self.assertTrue((self.api.store.dir(self.api.session.id) / "session.json").is_file())

    def test_a_saved_session_does_not_hold_them(self) -> None:
        self.make("write", name="a.md", text="only for the owner")
        got = savelog.collect(self.api.store.dir(self.api.session.id), None, self.dir / "home", {})
        self.assertFalse([name for name, _what in got if "a.md" in name or "chat-files" in name])

    def test_each_step_has_its_words_and_every_kind_is_named(self) -> None:
        tool = agentdefs.BY_NAME["make_files"]
        for do in tool["schema"]["properties"]["do"]["enum"]:
            self.assertNotEqual(agentdefs.said(tool, do), tool["label"], do)
        for end in shelf.TEXTS + shelf.PACKED:
            self.assertIn(end, tool["description"])


class ThePage(Base):
    """What the browser is handed, over the real server."""

    def setUp(self) -> None:
        super().setUp()
        self.app = server.App(self.api)
        self.httpd = server.Server(0, self.app)
        self.api.port = self.httpd.port
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def get(self, name: str, **headers) -> tuple[int, dict, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.port, timeout=10)
        conn.request("GET", server.FILE_PATH + "?name=" + urllib.parse.quote(name), headers=headers)
        r = conn.getresponse()
        got = r.status, dict(r.getheaders()), r.read()
        conn.close()
        return got

    def test_a_file_is_handed_to_this_page_only_to_save_and_stays(self) -> None:
        mine = {server.TOKEN_HEADER: self.app.token}
        self.tool("make_files", do="write", name="Überblick 1.md", text="<script>alert(1)</script>")
        for _ in range(2):
            status, headers, body = self.get("Überblick 1.md", **mine)
            self.assertEqual((status, body), (200, b"<script>alert(1)</script>"))
        self.assertEqual((headers["Content-Type"], headers["X-Content-Type-Options"]), ("application/octet-stream", "nosniff"))
        self.assertEqual(headers["Content-Disposition"], 'attachment; filename="-berblick-1.md"')
        self.assertEqual(self.get("Überblick 1.md")[0], 403)
        for name in ("../session.json", "nothing.md", "", "chat-files", "%2e%2e/session.json"):
            self.assertEqual(self.get(name, **mine)[0], 400, name)


if __name__ == "__main__":
    unittest.main()
