"""The sweep, the owner's own private words, and what holds the agents to both (MT136, DESIGN§83). Every name, number and key is
invented; what looks like a key is put together here, so that none stands in this file."""

from __future__ import annotations

import json
import unittest
import zipfile
from unittest import mock

from modtrap import agent, agentdefs, agenttools, knowncrashes, paths, private, savelog, sweep
from modtrap.server import Bad
from tests.test_agent import FAR, LETTERS, MAIL, Base

KEY = "sk" + "-" + LETTERS
PHONE = "+" + "39 333 123 4567"
CARD = " ".join(("4111",) + ("1111",) * 3)
NAME = "Quillby Lanternson"


def cleaner(*words: str) -> agent.Clean:
    return agent.Clean({"<modlist>": "C:\\Lists\\Example"}, "EXAMPLE-DESK", home="C:\\Users\\Someone", user="Someone", words=list(words))


class WhatIsFound(unittest.TestCase):
    def test_it_finds_what_the_cleaning_takes_out_and_nothing_else(self) -> None:
        clean = cleaner(NAME, "Port Example")
        lines = ["nothing here", "mail " + MAIL, "key " + KEY, "C:\\Lists\\Example\\mods\\x.esp", "by Someone", "on EXAMPLE-DESK", "%s of Port Example" % NAME, "host " + FAR + ":8080", "SkyrimSE.exe +0CB5A3A 1.5.97.0"]
        text = "\n".join(lines)
        got = sweep.find(text, clean)
        self.assertEqual([(r["line"], r["kind"]) for r in got], [(2, sweep.KINDS["<address>"]), (3, sweep.KINDS["<secret left out>"]), (4, sweep.FOLDER), (5, sweep.KINDS["<user>"]), (6, sweep.KINDS["<computer>"]),
                                                                 (7, sweep.KINDS["<private>"]), (8, sweep.KINDS["<address>"])])
        self.assertEqual([n for n, x in enumerate(lines, 1) if clean.text(x) != x], [r["line"] for r in got])
        for r in got:                                                       # what it says shows none of it
            for secret in (MAIL, KEY, "Someone", "EXAMPLE-DESK", "Quillby", "Port", FAR):
                self.assertNotIn(secret, r["shown"])
        self.assertEqual(sweep.find(clean.text(text), clean), [])

    def test_a_thing_over_several_lines_is_found(self) -> None:
        text = "a\n-----BEGIN " + "PRIVATE KEY-----\n" + "MIIB" + "x" * 40 + "\n-----END " + "PRIVATE KEY-----\nb"
        self.assertEqual([r["kind"] for r in sweep.find(text, cleaner())][:1], [sweep.KINDS["<secret left out>"]])

    def test_a_long_one_is_gone_through_fast(self) -> None:
        import time
        text = "\n".join("[01/01/2026 - 10:00:00AM] error: Cannot call GetActorBase() on a None object, line %d" % i for i in range(30000)) + "\nmail " + MAIL
        t = time.monotonic()
        self.assertEqual([r["line"] for r in sweep.find(text, cleaner())], [30001])
        self.assertLess(time.monotonic() - t, 15)

    def test_what_may_be_private(self) -> None:
        for line, kind in (("call " + PHONE, "maybe a telephone number"), ("card " + CARD, "maybe a payment card's number"), ("see " + "84.20" + ".30.40", "maybe an address on the internet"),
                           ("x aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3z", "maybe a key"), ("as Lantern#1234", "maybe the name of an account"), ("The owner's name is Quillby", "maybe something about a person"),
                           ("the owner lives in a town by the sea", "maybe something about a person"), ("the user works as a baker", "maybe something about a person"), ("My wife plays too", "maybe something about a person")):
            got = sweep.maybe(line)
            self.assertEqual([r["kind"] for r in got], [kind], line)
            if "person" not in kind:
                self.assertIn("<maybe private>", got[0]["shown"])
        for line in ("version 1.5.97.0, build 1.6.1170.0", "SkyrimSE.exe +0CB5A3A +10 12", "sha256 " + "9f86d081884c7d659a2feaa0c55ad015" * 2, "the mod's name is Lantern", "Lydia's husband is a guard", "file 0001-2345-6789-0000",
                     "?AVBSTEventSink@VTESHitEvent@@@@ 1234", "the owner confirmed the fix", "the owner wants fewer patches", "https://www.nexusmods.com/skyrimspecialedition/mods/1234", "LanternQuillScriptExtenderPlugin2024Release"):
            self.assertEqual(sweep.maybe(line), [], line)

    def test_code_that_could_send_something_out(self) -> None:
        diff = "--- a/modtrap/x.py\n+++ b/modtrap/x.py\n@@ -1,2 +10,5 @@\n a = 1\n-import urllib.request\n+import requests\n+b = 2\n+fetch ('/api/x')\n+n = 'curl'\n"
        self.assertEqual([(r["where"], r["line"]) for r in sweep.sends(diff)], [("x.py", 11), ("x.py", 13), ("x.py", 14)])


class TheOwnersWords(Base):
    def test_they_are_kept_apart_and_taken_out(self) -> None:
        self.assertEqual(private.keep([" " + NAME + " ", NAME.lower(), "", "Port  Example"]), [NAME, "Port Example"])
        self.assertNotIn("Quillby", paths.home().joinpath("settings.json").read_text(encoding="utf-8"))
        clean = self.api.agent.clean()
        self.assertEqual(clean.text("by %s, quillby_lanternson, QuillbyLanternsonPatch.esp in Port Example" % NAME), "by <private>, <private>, <private>Patch.esp in <private>")
        private.keep([])
        self.assertFalse((paths.home() / private.FILE).exists())
        self.assertIn("Quillby", self.api.agent.clean().text(NAME))
        for bad in ("x", None, ["ab"], ["--"], [1], ["x" * 200], ["word %d" % i for i in range(300)]):
            with self.assertRaises(private.Refused):
                private.keep(bad)

    def test_a_list_that_cannot_be_read_stops_everything(self) -> None:
        private.keep([NAME])
        (paths.home() / private.FILE).write_text("{ broken", encoding="utf-8")
        got = self.api.agent.call({"tool": "status", "args": {}})
        self.assertTrue(got["error"])
        self.assertIn("private words could not be read", got["text"])
        with self.assertRaises(Bad):
            self.api.chat.do("private", {})
        self.api.chat.do("private/keep", {"words": [NAME]})                 # kept anew, it goes on
        self.assertFalse(self.api.agent.call({"tool": "status", "args": {}})["error"])

    def test_the_page_has_them_and_no_agent_does(self) -> None:
        self.assertEqual(self.api.chat.do("private/keep", {"words": [NAME]})[0]["words"], [NAME])
        self.assertEqual(self.api.chat.do("private", {})[0]["words"], [NAME])
        with self.assertRaises(Bad):
            self.api.chat.do("private/keep", {"words": ["ab"]})
        for args in ({"do": "read", "file": private.FILE}, {"do": "read", "file": "../" + private.FILE}):
            self.assertTrue(self.api.agent.call({"tool": "modtrap_code", "args": args})["error"])
        self.assertNotIn("Quillby", self.api.agent.call({"tool": "notes", "args": {"do": "add", "text": "asked by " + NAME}})["text"])
        self.assertIn("asked by <private>", agenttools.notes_text(self.api))


class TheTool(Base):
    def setUp(self) -> None:
        super().setUp()
        private.keep([NAME])
        self.agent = self.api.agent

    def sweep(self, **args) -> dict:
        got = self.agent.call({"tool": "sweep", "args": args})
        self.assertFalse(got["error"], got["text"])
        self.assertNotIn("Quillby", got["text"])
        return json.loads(got["text"])

    def dirty(self) -> None:
        """Private things that came in some other way than through the tools, or before a word was on the list."""
        for name, text in (("found.md", "fine\nby %s\n" % NAME), ("clean.txt", "fine\n")):
            self.agent.shelf.write(name, text)
        self.agent.shelf.pack("pack.zip", [("in/found.md", 0.0, lambda: [("key " + KEY + "\n").encode("utf-8")]), ("fine.txt", 0.0, lambda: [b"fine"])])
        notes = agenttools.notes_file(self.api)
        notes.parent.mkdir(parents=True, exist_ok=True)
        notes.write_text("- %s asked\n- call them at %s\n" % (NAME, PHONE), encoding="utf-8")
        other = notes.with_name("0123456789abcdef.md")
        other.write_text("- mail %s\n" % MAIL, encoding="utf-8")

    def test_everything_is_looked_through_and_cleaned(self) -> None:
        self.dirty()
        got = self.sweep()
        where = " ".join(r["where"] for r in got["private"])
        for part in ("the file “found.md”", "“in/found.md”, inside “pack.zip”", "the notes on this modlist", "the notes on another modlist"):
            self.assertIn(part, where)
        self.assertNotIn("clean.txt", where)
        self.assertEqual(got["still_there"], 4)
        self.assertEqual([r["kind"] for r in got["maybe"]], ["maybe a telephone number"])
        self.assertIn(NAME, self.agent.shelf.text("found.md"))              # only looked at
        got = self.sweep(fix=True)
        self.assertEqual((got["taken_out"], got.get("still_there", 0)), (4, 0))
        self.assertEqual(self.agent.shelf.text("found.md"), "fine\nby <private>\n")
        with zipfile.ZipFile(self.agent.shelf.path("pack.zip")) as z:
            self.assertEqual(z.read("in/found.md"), b"key <secret left out>\n")
            self.assertEqual(z.read("fine.txt"), b"fine")
        self.assertIn("- <private> asked", agenttools.notes_text(self.api))
        self.assertEqual(self.sweep().get("still_there", 0), 0)

    def test_a_7z_archive_is_packed_anew_too(self) -> None:
        self.agent.shelf.pack("pack.7z", [("found.md", 0.0, lambda: [("by %s\n" % NAME).encode("utf-8")])])
        self.assertEqual(self.sweep(what="files")["still_there"], 1)
        self.assertEqual(self.sweep(what="files", fix=True)["taken_out"], 1)
        self.assertEqual(self.sweep(what="files")["result"], "nothing private was found")

    def test_what_cannot_be_looked_into_is_told(self) -> None:
        self.agent.shelf.write("a.zip.txt", "x")
        self.agent.shelf.pack("b.zip", [("x.bin", 0.0, lambda: [b"\x00\x01\x02\x00" * 50])])
        self.assertEqual([(r["kind"], r["where"]) for r in self.sweep()["maybe"]], [("could not be looked into", "“x.bin”, inside “b.zip”")])
        self.agent.shelf.path("b.zip").write_bytes(b"PK no archive")
        self.assertEqual([r["where"] for r in self.sweep()["maybe"]], ["the file “b.zip”"])

    def test_one_text_or_some_files(self) -> None:
        self.dirty()
        self.assertEqual(self.sweep(what="text", text="by " + NAME)["private"][0]["line"], 1)
        self.assertEqual(self.sweep(files=["clean.txt"])["result"], "nothing private was found")
        self.assertTrue(self.agent.call({"tool": "sweep", "args": {"files": ["nothing.txt"]}})["error"])
        self.assertTrue(self.agent.call({"tool": "sweep", "args": {"what": "text"}})["error"])

    def test_nothing_is_shared_unswept(self) -> None:
        self.dirty()
        chat = self.api.chat
        chat.going = True
        try:
            got = self.agent.call({"tool": "make_files", "args": {"do": "share", "files": ["found.md", "pack.zip", "clean.txt"]}, "talk": "chat"})
        finally:
            chat.going = False
        self.assertFalse(got["error"], got["text"])
        self.assertIn("what was private is taken out now", got["text"])
        self.assertEqual(chat.rows[-1]["swept"], {"taken": 2, "maybe": []})
        self.assertNotIn("Quillby", self.agent.shelf.text("found.md"))
        sizes = {r["name"]: r["size"] for r in self.agent.shelf.rows()}
        self.assertEqual({f["name"]: f["size"] for f in chat.rows[-1]["files"]}, {n: sizes[n] for n in ("found.md", "pack.zip", "clean.txt")})
        self.agent.shelf.write("tel.md", "call " + PHONE)
        got = self.agent.call({"tool": "make_files", "args": {"do": "share", "files": ["tel.md"]}})
        self.assertIn("maybe a telephone number", got["text"])
        self.agent.shelf.write("more.md", "by " + NAME)
        with mock.patch.object(self.agent.shelf, "write", side_effect=OSError("no room")):
            got = self.agent.call({"tool": "make_files", "args": {"do": "share", "files": ["more.md"]}})
        self.assertTrue(got["error"])
        self.assertIn("not shared", got["text"])

    def test_what_is_noted_is_cleaned_and_doubts_are_told(self) -> None:
        got = self.agent.call({"tool": "notes", "args": {"do": "add", "text": "The owner's name is Lantern. Call " + PHONE}})
        self.assertIn("maybe a telephone number", got["text"])
        self.assertIn("maybe something about a person", got["text"])

    def test_the_owner_presses_for_it_too(self) -> None:
        self.dirty()
        got = self.api.chat.do("sweep", {})[0]
        self.assertEqual(got["still_there"], 4)
        self.assertEqual(self.api.chat.do("sweep", {"fix": True})[0]["still_there"], 0)

    def test_the_list_of_known_crashes(self) -> None:
        rows = [{"id": "k1", "title": "By " + NAME, "cause": "c", "fix": "f", "when": 1.0, "confirmed": 2.0, "signs": [], "mods": []}]
        with mock.patch.object(knowncrashes, "entries", lambda: [dict(r) for r in rows]), mock.patch.object(knowncrashes, "_write", lambda new: rows.__setitem__(slice(None), new)):
            self.assertEqual(self.sweep(what="crashes")["still_there"], 1)
            self.assertEqual(self.sweep(what="crashes", fix=True)["taken_out"], 1)
            self.assertEqual((rows[0]["title"], rows[0]["cause"], rows[0]["confirmed"]), ("By <private>", "c", 2.0))

    def test_the_change_to_modtrap_is_looked_at(self) -> None:
        self.agent.call({"tool": "modtrap_code", "args": {"do": "new", "file": "extra_invented.py", "text": "import urllib.request\n# by the lantern, %s\n" % PHONE}})
        got = self.sweep(what="code")
        self.assertEqual(sorted(r["kind"] for r in got["maybe"]), ["could send something out of this PC, or fetch something", "maybe a telephone number"])
        self.agent.workshop._seen = None
        self.assertIn("extra_invented.py, line 1", self.agent.workshop.public()["sends"][0])


class WhatTheyAreTold(unittest.TestCase):
    def test_privacy_the_sweep_and_that_nothing_leaves(self) -> None:
        for text in (agentdefs.INSTRUCTIONS, agentdefs.CHAT, agentdefs.MISSION):
            for part in ("Keep nothing private about them, anywhere", "Sweep for it with the tool sweep", "Nothing leaves this PC by your hand", "Never upload, post, mail or message", "<private>"):
                self.assertIn(part, text)
        self.assertIn("never about the owner", agentdefs.BY_NAME["notes"]["description"])
        self.assertIn("sweep", agentdefs.ALONE)

    def test_what_is_saved_for_others_has_the_words_taken_out_too(self) -> None:
        import inspect
        self.assertIn("agent_mod.Clean(folders)", inspect.getsource(__import__("modtrap.api", fromlist=["Api"]).Api))
        self.assertNotIn(private.FILE, inspect.getsource(savelog))


if __name__ == "__main__":
    unittest.main()
