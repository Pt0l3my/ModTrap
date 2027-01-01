"""The files the owner gives Claude in the Chat (MT127, DESIGN§75): what is taken and what is refused, what Claude reads
of them, and how they go with a message. Every name, log and mod here is made up."""

import base64
import http.client
import io
import json
import os
import struct
import sys
import tempfile
import threading
import unittest
import urllib.parse
import zipfile
import zlib
from pathlib import Path
from unittest import mock

from modtrap import crashlogs, instance, mcp, savelog, server, sevenz, shelf
from modtrap.server import Bad
from tests import _fixtures as fx
from tests.test_agent import MAIL, Base
from tests import test_shelf

CRASH = test_shelf.CRASH.replace("0x7FF6 ", "0x7FF6A1B2C3D4 ")
PAPYRUS = ("[12/20/2026 - 10:00:01AM] Papyrus log opened (PC)\n[12/20/2026 - 10:00:02AM] error: Cannot call Go() on a None object, aborting function call\nstack:\n"
           "\t[Lantern (06000801)].LanternQuest.OnInit() - \"LanternQuest.psc\" Line 12\n")


def zipped(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("SKSE/", b"")
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


class TheShelf(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "given"
        self.s = shelf.Given(lambda: self.dir)

    def take(self, name: str, data: bytes) -> dict:
        return self.s.take(name, len(data), io.BytesIO(data))

    def names(self) -> list[str]:
        return sorted(p.name for p in self.dir.iterdir()) if self.dir.is_dir() else []

    def test_a_text_of_any_kind_is_taken_and_read_in_its_encoding(self) -> None:
        for name, data in (("crash-1.log", CRASH.encode()), ("notes", "no ending".encode()), ("Quest.psc", b"Scriptname Quest\r\n"), ("old.txt", "caf\u00e9".encode("cp1252")), ("wide.ini", "[A]\nb=\u00e9".encode("utf-16"))):
            got = self.take(name, data)
            self.assertEqual((got["name"], got["size"], got["fresh"]), (name, len(data), True))
        self.assertEqual([self.s.body(n)[0] for n in ("notes", "old.txt", "wide.ini")], ["no ending", "caf\u00e9", "[A]\nb=\u00e9"])
        self.assertEqual(len(self.names()), 5)

    def test_what_is_no_text_is_refused_in_words_that_help_and_leaves_nothing(self) -> None:
        for name, data, said in (("shot.png", b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR", "was not shown to you first"), ("Lantern.esp", b"TES4\x2b\0\0\0", "is a plugin"), ("Save 1.ess", b"TESV_SAVEGAME\x20\0\0", "is a save"),
                                 ("Lantern.dll", b"MZ\x90\0\x03\0\0\0", "is no text"), ("mods.rar", b"Rar!\x1a\x07\x01\0\0", "is a .rar"), ("logs.zip", b"not one", "no such archive"),
                                 ("logs.zip", b"PK\x03\x04 and then nothing", "could not be opened"), ("a.7z", sevenz_like(), "could not be opened"), ("empty.log", b"", "is empty")):
            with self.assertRaisesRegex(shelf.Refused, said, msg=name):
                self.take(name, data)
        self.assertEqual(self.names(), [])

    def test_one_that_does_not_arrive_whole_leaves_nothing(self) -> None:
        with self.assertRaisesRegex(shelf.Refused, "did not arrive whole"):
            self.s.take("a.log", 100, io.BytesIO(b"only this"))
        self.assertEqual(self.names(), [])

    def test_a_name_stays_in_the_folder(self) -> None:
        for name, kept in (("../../session.json", "session.json"), ("C:\\x\\a.log", "C x a.log"), ("con.log", "file con.log"), (".hidden.log", "hidden.log"), ("", "file"), ("a.log. ", "a.log"),
                           ("x" * 200 + ".log", "x" * 116 + ".log"), ("a\u202egol.txt", "a gol.txt")):
            got = self.take(name, name.encode("utf-8") + b"!")["name"]
            self.assertEqual(got, kept)
            self.assertEqual((self.dir / got).parent, self.dir)
            self.assertEqual(shelf.bare(got), "")
        self.assertEqual(sorted(p.name for p in self.dir.parent.iterdir()), ["given"])

    def test_nothing_goes_over_a_file_and_the_same_one_is_kept_once(self) -> None:
        self.assertEqual(self.take("a.log", b"one"), {"name": "a.log", "size": 3, "fresh": True})
        self.assertEqual(self.take("A.LOG", b"one"), {"name": "a.log", "size": 3, "fresh": False})
        self.assertEqual(self.take("a.log", b"two")["name"], "a (2).log")
        self.assertEqual(self.take("a.log", b"two"), {"name": "a (2).log", "size": 3, "fresh": False})
        self.assertEqual((self.s.body("a.log")[0], self.names()), ("one", ["a (2).log", "a.log"]))

    def test_there_is_an_end_to_the_room(self) -> None:
        with mock.patch.object(shelf, "GIVEN_MOST", 10), self.assertRaisesRegex(shelf.Refused, "is larger than"):
            self.take("a.log", b"x" * 11)
        self.take("a.log", b"x" * 8)
        with mock.patch.object(shelf, "ROOM", 10), self.assertRaisesRegex(shelf.Refused, "together"):
            self.take("b.log", b"y" * 8)
        with mock.patch.object(shelf, "FILES_MOST", 1), self.assertRaisesRegex(shelf.Refused, "1 files here already"):
            self.take("b.log", b"y")

    def test_both_archives_are_read_without_being_unpacked(self) -> None:
        held = {"SKSE/skse64.log": b"runtime\n", "Lantern.dll": b"MZ\0\0"}
        self.take("a.zip", zipped(held))
        packed = Path(self.tmp.name) / "a.7z"
        w = sevenz.Writer(packed)
        for name, data in held.items():
            w.add(name, 0.0, [data])
        w.close()
        self.take("a.7z", packed.read_bytes())
        for name in ("a.zip", "a.7z"):
            self.assertEqual([x["name"] for x in self.s.holds(name)], list(held))
            self.assertEqual(self.s.body(name, "skse\\SKSE64.log"), ("runtime\n", False))
            for inside, said in (("Lantern.dll", "is no text"), ("absent.log", "there is no"), ("", "say which file")):
                with self.assertRaisesRegex(shelf.Refused, said):
                    self.s.body(name, inside)
        self.assertEqual(self.names(), ["a.7z", "a.zip"])

    def test_an_archive_with_a_password_is_told(self) -> None:
        data = bytearray(zipped({"a.log": b"secret"}))
        for sign, at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):          # the mark of a password, in the entry and in the list at the end
            for i in range(len(data)):
                if data[i:i + 4] == sign:
                    data[i + at] |= 1
        self.take("a.zip", bytes(data))
        with self.assertRaisesRegex(shelf.Refused, "could not be read"):
            self.s.body("a.zip", "a.log")

    def test_the_page_and_the_server_know_the_same_limit(self) -> None:
        self.assertEqual(server.GIVE_MAX, shelf.GIVEN_MOST)


def png(*more: tuple[bytes, bytes], sides: tuple[int, int] = (3, 2)) -> bytes:
    """A small invented picture; `more` are parts put in before its end."""
    part = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", *sides, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress((b"\0" + b"\x10\x20\x30" * sides[0]) * sides[1])) \
        + b"".join(part(k, d) for k, d in more) + part(b"IEND", b"")


def jpg(*more: tuple[int, bytes]) -> bytes:
    """The build of a .jpg, with no picture in it that a browser would show."""
    part = lambda kind, data: bytes((0xFF, kind)) + struct.pack(">H", len(data) + 2) + data
    return b"\xff\xd8" + part(0xE0, b"JFIF\0\1\1\0\0\1\0\1\0\0") + b"".join(part(k, d) for k, d in more) + part(0xC0, b"\x08" + struct.pack(">HH", 2, 3) + b"\1\1\x11\0") + part(0xDA, b"\1\1\0\0\x3f\0") + b"\x12\x34\xff\xd9"


class Pictures(unittest.TestCase):
    """MT128: a picture comes in only as the page makes it, with nothing in the file besides."""

    def test_the_two_kinds_and_their_sides(self) -> None:
        for data, kind in ((png(), "image/png"), (png((b"sRGB", b"\0"), (b"pHYs", b"\0" * 9)), "image/png"), (jpg(), "image/jpeg")):
            self.assertEqual(shelf.picture(data), (data, kind, 3, 2))

    def test_what_is_not_to_be_seen_in_it_is_cut_out(self) -> None:
        for data in (png((b"tEXt", b"Author\0Someone")), png((b"eXIf", b"MM\0*")), png((b"iTXt", b"x")), png((b"tIME", b"\0" * 7)), png((b"prVt", b"x")), png() + b"Someone"):
            self.assertEqual(shelf.picture(data)[0], png())
        for data in (jpg((0xE1, b"Exif\0\0MM")), jpg((0xFE, b"by Someone \xff\xd9")), jpg((0xED, b"Photoshop")), jpg() + b"Someone"):
            self.assertEqual(shelf.picture(data)[0], jpg())
        two = jpg()[:-2] + b"\xff\xfe\0\x05abc" + jpg()[-14:]                                       # one of several passes, a comment between them
        self.assertNotIn(b"abc", shelf.picture(two)[0])

    def test_what_is_no_whole_picture_is_refused(self) -> None:
        for data in (b"", b"GIF89a", png()[:-13], png()[:-1], png()[:20], jpg()[:9], jpg()[:-2], jpg()[:-1], b"\x89PNG\r\n\x1a\n", b"<svg/>"):
            with self.assertRaisesRegex(shelf.Refused, "no whole"):
                shelf.picture(data)


def sevenz_like() -> bytes:
    return b"7z\xbc\xaf\x27\x1c\0\4" + b"\0" * 40


class Giving(Base):
    def setUp(self) -> None:
        patched = mock.patch.dict(os.environ, {"USER": "Someone", "LOGNAME": "Someone"})
        patched.start()
        self.addCleanup(patched.stop)
        super().setUp()
        self.skse = self.docs / "My Games" / "Skyrim Special Edition" / "SKSE"

    def give(self, name: str, data: bytes, shown: bool = False) -> dict:
        return self.api.chat.give(name, len(data), io.BytesIO(data), shown)


class TheTool(Giving):
    def ask(self, fails: bool = False, **args) -> str:
        got = self.tool("given_files", **args)
        self.assertEqual(got["error"], fails, got["text"])
        return got["text"]

    def test_what_claude_reads_is_cleaned_and_what_is_kept_is_not(self) -> None:
        said = CRASH + "read by Someone, " + MAIL + "\n"
        self.give("crash-Someone.log", said.encode())
        self.assertIn("crash-<user>.log | ", self.ask(do="list"))
        for name in ("crash-<user>.log", "given/crash-<user>.log"):                             # as it reads the name
            got = self.ask(do="read", file=name)
            self.assertIn("read by <user>, <address>", got)
            for private in ("Someone", MAIL, "Invented Processor"):
                self.assertNotIn(private, got)
        self.assertIn("do=crash takes it apart", got)
        self.assertEqual(self.api.agent.given.path("crash-Someone.log").read_text(encoding="utf-8"), said)
        look = self.api.chat.do("files/look", {"name": "crash-Someone.log", "given": True})[0]             # the owner sees just what Claude gets
        self.assertIn("read by <user>, <address>", look["text"])
        self.assertNotIn("Invented Processor", look["text"])

    def test_a_crash_log_is_held_against_this_modlist(self) -> None:
        self.give("theirs.txt", CRASH.encode())
        got = json.loads(self.ask(do="crash", file="theirs.txt"))
        self.assertEqual((got["exception"], got["crash"]), ("EXCEPTION_ACCESS_VIOLATION", crashlogs.mark(crashlogs.parse(CRASH))))
        self.assertEqual(got["extender_plugins"], [{"file": "Lantern.dll", "mod": None}])
        self.assertEqual(got["in_this_modlists_own_crash_logs"], "not among them")
        fx.write(self.skse / "crash-2026-12-01-10-00-00.log", CRASH)
        self.assertEqual(json.loads(self.ask(do="crash", file="theirs.txt"))["in_this_modlists_own_crash_logs"]["times"], 1)
        self.give("plain.txt", b"nothing of the kind")
        self.assertIn("no crash was found", self.ask(True, do="crash", file="plain.txt"))

    def test_an_archive_is_listed_and_read_inside(self) -> None:
        self.give("logs.zip", zipped({"crash-1.log": CRASH.encode(), "Papyrus.0.log": PAPYRUS.encode(), "x.dds": b"DDS \0"}))
        got = json.loads(self.ask(do="list", file="logs.zip", find=".log"))
        self.assertEqual((got["found"], [x.split(" | ")[0] for x in got["holds"]]), (2, ["crash-1.log", "Papyrus.0.log"]))
        self.assertIn("Lantern.dll", self.ask(do="read", file="logs.zip", inside="crash-1.log", find="stack") + self.ask(do="read", file="logs.zip", inside="crash-1.log"))
        self.assertEqual(json.loads(self.ask(do="crash", file="logs.zip", inside="crash-1.log"))["extender_plugins"][0]["file"], "Lantern.dll")
        self.assertEqual(json.loads(self.ask(do="papyrus", file="logs.zip", inside="Papyrus.0.log"))["groups"][0]["script"], "LanternQuest")
        for args, said in (({"do": "read"}, "is needed"), ({"do": "read", "file": "logs.zip"}, "say which file"), ({"do": "read", "file": "../session.json"}, "there is no file"),
                           ({"do": "read", "file": "logs.zip", "inside": "x.dds"}, "the owner was not shown"), ({"do": "papyrus", "file": "logs.zip", "inside": "crash-1.log"}, "no error or warning")):
            self.assertIn(said, self.ask(True, **args))

    def test_a_picture_is_seen_as_it_was_shown_to_the_owner(self) -> None:
        with self.assertRaisesRegex(Bad, "was not shown to you first"):
            self.give("Someone.png", png())
        self.assertEqual(self.give("Someone.png", png((b"tEXt", b"Author\0Someone")), True), {"name": "Someone.png", "size": len(png()), "fresh": True})
        got = self.api.agent.call({"tool": "given_files", "args": {"do": "see", "file": "<user>.png"}})
        self.assertEqual((got["text"], got["error"], got["image"]), ("“<user>.png”, a picture the owner gave you, 3 × 2", False, {"data": base64.b64encode(png()).decode(), "mimeType": "image/png"}))
        # Over the bridge, as the protocol has a picture; a text's answer has none.
        said = mcp.answer({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "given_files", "arguments": {"do": "see"}}}, lambda tool, args: got)
        self.assertEqual(said["result"]["content"], [{"type": "text", "text": got["text"]}, {"type": "image", **got["image"]}])
        self.assertNotIn("image", self.api.agent.call({"tool": "given_files", "args": {"do": "list"}}))
        self.assertEqual(self.api.chat.do("files/look", {"name": "Someone.png", "given": True})[0]["picture"], "data:image/png;base64," + got["image"]["data"])
        self.assertIn("do=see", self.ask(True, do="read", file="Someone.png"))
        self.give("a.log", b"x")
        self.assertIn("is no picture", self.ask(True, do="see", file="a.log"))

    def test_what_is_called_shown_is_still_looked_at(self) -> None:
        for name, data in (("a.png", b"words"), ("a.jpg", png()), ("a.png", jpg()), ("a.log", png()), ("a.png", png(sides=(9000, 1))), ("a.log", b"words")):
            with self.assertRaisesRegex(Bad, "was not taken"):
                self.give(name, data, True)
        with mock.patch.object(shelf, "PICTURE_MOST", 20), self.assertRaisesRegex(Bad, "the most a picture can be"):
            self.give("a.png", png(), True)
        with self.assertRaisesRegex(Bad, "is called a picture, and is none"):
            self.give("a.png", b"words")
        self.assertEqual(self.api.agent.given.rows(), [])

    def test_a_given_log_can_go_into_an_archive_for_someone_else(self) -> None:
        self.give("theirs.log", (CRASH + "by Someone\n").encode())
        got = self.tool("make_files", do="pack", name="for them.zip", files=["given/theirs.log"])
        self.assertFalse(got["error"], got["text"])
        with zipfile.ZipFile(self.api.agent.shelf.path("for them.zip")) as z:
            text = z.read("given/theirs.log").decode()
        self.assertIn("by <user>", text)
        self.assertNotIn("Invented Processor", text)

    def test_switched_off_nothing_is_taken(self) -> None:
        self.api.settings_set({"name": "agent_on", "value": False})
        with self.assertRaisesRegex(Bad, "switched on"):
            self.give("a.log", b"x")
        self.assertEqual(self.api.agent.given.rows(), [])

    def test_the_owner_deletes_them_and_a_saved_session_does_not_hold_them(self) -> None:
        self.tool("make_files", do="write", name="a.log", text="Claude's own")
        for name in ("a.log", "b.log", "c.log"):
            self.give(name, name.encode())
        got = savelog.collect(self.api.store.dir(self.api.session.id), None, self.dir / "home", {})
        self.assertFalse([name for name, _what in got if "b.log" in name or "chat-given" in name])
        self.api.chat.do("files/delete", {"name": "a.log", "given": True})
        self.assertEqual((sorted(r["name"] for r in self.api.agent.given.rows()), len(self.api.agent.shelf.rows())), (["b.log", "c.log"], 1))
        self.api.chat.do("files/delete", {"all": True, "given": True})
        self.assertEqual((self.api.agent.given.rows(), len(self.api.agent.shelf.rows())), ([], 1))


class WithAMessage(Giving):
    def setUp(self) -> None:
        super().setUp()
        self.said = self.dir / "claude.log"
        os.environ["FAKE_CLAUDE_LOG"] = str(self.said)
        self.addCleanup(os.environ.pop, "FAKE_CLAUDE_LOG", None)
        self.api.agent.kinds["claude"].find = lambda: ([sys.executable, str(Path(__file__).with_name("fake_claude.py"))], "")

    def send(self, body: dict) -> str:
        self.api.chat.do("send", body)
        self.until(lambda: not self.api.chat.going)
        return json.loads(self.said.read_text(encoding="utf-8").splitlines()[-1])["text"]

    def test_claude_is_told_what_came_with_it(self) -> None:
        self.give("Someone.log", b"x")
        self.give("logs.zip", zipped({"a.log": b"x", "b.log": b"y"}))
        text = self.send({"text": "hello there", "files": ["Someone.log", "logs.zip"]})
        self.assertTrue(text.startswith("hello there\n\n[ModTrap: with this message the owner gave you 2 files, to be read with given_files:"), text)
        self.assertIn("- “<user>.log”: a text, 1 KB\n- “logs.zip”: an archive of 2 files, 1 KB]", text)
        self.give("shot.jpg", jpg(), True)
        self.assertIn("- “shot.jpg”: a picture of 3 × 2, for do=see, 1 KB]", self.send({"text": "hello", "files": ["shot.jpg"]}))
        row = self.api.chat.public()["rows"][0]
        self.assertEqual((row["text"], [f["name"] for f in row["files"]], "sent" in row), ("hello there", ["Someone.log", "logs.zip"], False))
        self.assertNotIn("given_files", self.send({"text": "hello again"}))

    def test_files_alone_are_a_message_and_one_that_is_gone_is_told(self) -> None:
        self.give("a.log", b"x")
        self.assertTrue(self.send({"text": "", "files": ["a.log"]}).startswith("[ModTrap: with this message the owner gave you a file"))
        for body, said in (({"text": "hello", "files": ["b.log"]}, "no longer among"), ({"text": "hello", "files": "a.log"}, "at most"), ({"text": " ", "files": []}, "write something"),
                           ({"text": "hello", "files": ["a.log"] * 21}, "at most")):
            with self.assertRaisesRegex(Bad, said):
                self.api.chat.do("send", body)


class ThePage(Base):
    def setUp(self) -> None:
        super().setUp()
        self.app = server.App(self.api)
        self.httpd = server.Server(0, self.app)
        self.api.port = self.httpd.port
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def post(self, name: str, data: bytes, **headers) -> tuple[int, dict]:
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.port, timeout=10)
        conn.request("POST", server.GIVE_PATH + "?name=" + urllib.parse.quote(name), body=data, headers=headers)
        r = conn.getresponse()
        got = r.status, json.loads(r.read())
        conn.close()
        return got

    def test_a_file_comes_in_from_this_page_only(self) -> None:
        mine = {server.TOKEN_HEADER: self.app.token, "Origin": "http://127.0.0.1:%d" % self.httpd.port}
        self.assertEqual(self.post("Überblick 1.log", b"x" * 300_000, **mine), (200, {"name": "Überblick 1.log", "size": 300_000, "fresh": True}))
        self.assertEqual(self.post("a.log", b"x")[0], 403)
        self.assertEqual(self.post("a.log", b"x", **dict(mine, Origin="https://example.invalid"))[0], 403)
        status, said = self.post("shot.png", b"\x89PNG\0\0" + b"x" * 200_000, **mine)
        self.assertEqual(status, 400)
        self.assertIn("was not shown to you first", said["error"])
        self.assertEqual([r["name"] for r in self.api.agent.given.rows()], ["Überblick 1.log"])
        self.assertEqual(self.post("shot.png&shown=1", png(), **mine)[0], 400)                       # said in the name, it says nothing


class ThePluginLists(unittest.TestCase):
    """WHY§193: Skyrim writes plugins.txt too, the inactive plugins first. That is no other order."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = fx.small_list(Path(self.tmp.name) / "Example List")
        profile = self.root / "profiles" / "Default"
        self.plugins, self.order = profile / "plugins.txt", profile / "loadorder.txt"

    def notes(self, names: list[str]) -> list[str]:
        self.plugins.write_bytes("\r\n".join(["# This file is used by Skyrim to keep track of your downloaded content.", *names, ""]).encode())
        when = self.order.stat().st_mtime + 60
        os.utime(self.plugins, (when, when))
        return instance.load(self.root).notes

    def test_only_active_plugins_in_another_order_are_told(self) -> None:
        now = [x for x in self.plugins.read_text().splitlines() if x and not x.startswith("#")]
        self.assertEqual(self.notes(["Quill.esp", *(x for x in now if x != "*Quill.esp")]), [])
        got = self.notes(["*Quill.esp", *(x for x in now if x != "*Quill.esp")])
        self.assertEqual(len(got), 1)
        self.assertIn("MO2 goes by loadorder.txt when it is started", got[0])


if __name__ == "__main__":
    unittest.main()
