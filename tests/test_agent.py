"""Claude Code's side of ModTrap (MT111 to MT115, DESIGN§63 to §66): what is taken out before anything leaves, the
owner's Allow, the tools by name, the bridge, the workshop and the chat. The samples of secrets are made up here at
run time, piece by piece; no Claude Code is run (tests/fake_claude.py stands in)."""

import http.client
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from modtrap import agent, agentdefs, agents, agenttools, agentwork, api, changes, chat, gamelogs, handover, knowncrashes, loadcheck, logbook, mcp, paths, selfupdate, server, version, workshop
from modtrap.server import Bad
from tests import _fixtures as fx

LETTERS = "abcdefghijklmnopqrstuvwxyz0123456789"
MAIL = "some.one" + "@" + "example.org"
NEAR = ".".join(("192", "168", "7", "23"))
FAR = ".".join(("203", "0", "113", "9"))


class WhatLeaves(unittest.TestCase):
    def setUp(self) -> None:
        self.clean = agent.Clean({"<modlist>": "C:\\Lists\\Example", "<game>": None}, "EXAMPLE-DESK", home="C:\\Users\\Someone", user="Someone")

    def test_keys_and_passwords_are_taken_out(self) -> None:
        key = "sk" + "-" + LETTERS
        for line in ("api_key = %s" % LETTERS, "sApiKey=" + LETTERS, '"password": "%s"' % LETTERS, "Authorization: Bearer " + LETTERS, "token=" + LETTERS, "say " + key, "gh" + "p_" + LETTERS,
                     "https://me:%s@example.org/x" % LETTERS, "client_secret: '" + LETTERS + "'", "refresh_token=" + LETTERS):
            got = self.clean.text(line)
            self.assertNotIn(LETTERS, got, line)
        got = self.clean.value({"nexus": {"api_key": LETTERS, "limit": 5, "ok": True}, "list": [{"password": LETTERS}]})
        self.assertNotIn(LETTERS, json.dumps(got))
        self.assertEqual((got["nexus"]["limit"], got["nexus"]["ok"]), (5, True))
        # A plugin whose name has such a word in it is no password (MT120); what stands after it still is looked at.
        self.assertEqual(self.clean.text("TopSecret.esp: deactivated"), "TopSecret.esp: deactivated")
        self.assertEqual(self.clean.value({"TopSecret.esp": "deactivated"}), {"TopSecret.esp": "deactivated"})
        self.assertNotIn(LETTERS, self.clean.text("TopSecret.esp: token=" + LETTERS))

    def test_addresses_accounts_and_the_pc_are_taken_out(self) -> None:
        steam = "7656" + "119" + "8000000001"
        got = self.clean.text("mail %s, at %s and http://%s:8080/x, id %s, on EXAMPLE-DESK, in C:\\Lists\\Example\\mods\\Bramble and c:/users/someone/Desktop, Someone" % (MAIL, NEAR, FAR, steam))
        for private in (MAIL, "some.one", NEAR, FAR, steam, "EXAMPLE-DESK", "C:\\Lists", "omeone"):
            self.assertNotIn(private, got)
        self.assertIn("Bramble", got)

    def named(self, user: str, home: str = "") -> agent.Clean:
        return agent.Clean({}, "EXAMPLE-DESK", home="C:\\Users\\" + (home or user), user=user)

    def test_the_account_s_name_goes_from_inside_longer_words_too(self) -> None:
        said = "Someone installed Lantern for Someone's list"
        self.assertEqual(self.clean.text(said), "<user> installed Lantern for <user>'s list")
        for line, left in (("Someone_backup.esp", "<user>_backup.esp"), ("Someone2.ini", "<user>2.ini"), ("SKSE/Plugins/quill_SOMEONE.ini", "SKSE/Plugins/quill_<user>.ini"),
                           ("SomeonePatch.esp", "<user>Patch.esp"), ("MySomeone.esp", "My<user>.esp"), ("someonepatch.esp", "<user>patch.esp"), ("SOMEONEPatch", "<user>Patch"),
                           ("[Someone] Lantern", "[<user>] Lantern"), ("Someone Like You.esp", "<user> Like You.esp")):
            self.assertEqual(self.clean.text(line), left)
        self.assertEqual(self.clean.value({"Someone_a.esp": ["by Someone1"]}), {"<user>_a.esp": ["by <user>1"]})

    def test_every_form_of_the_account_s_name(self) -> None:
        for user, home, line, left in (
                ("Zoltan Quillby", "", "ZoltanQuillby.esp, Zoltan_Quillby, zoltan.quillby, Zoltan_x.esp, by Quillby", "<user>.esp, <user>, <user>, <user>_x.esp, by <user>"),
                ("Quillby", "Zolta", "Zolta_x.esp by Quillby", "<user>_x.esp by <user>"),
                ("Quillby77", "", "Quillby_x.esp by quillby77", "<user>_x.esp by <user>"),
                ("Zolt\u00e1n", "", "Zoltan_x.esp by zolt\u00e1n", "<user>_x.esp by <user>"),
                ("Zol", "", "ZolPatch.esp, Zol_x, zolder, benzol", "<user>Patch.esp, <user>_x, zolder, benzol")):
            self.assertEqual(self.named(user, home).text(line), left)

    def test_a_name_that_is_part_of_ordinary_words_does_not_spoil_them(self) -> None:
        # "f<user>Distance" would tell the name, not hide it.
        self.assertEqual(self.named("Max").text("fMaxDistance=5 max_count maximum, by Max, Max_patch.esp"), "fMaxDistance=5 max_count maximum, by <user>, <user>_patch.esp")
        self.assertEqual(self.named("Vince").text("the province, convinced; Vince2.esp"), "the province, convinced; <user>2.esp")
        self.assertEqual(self.named("Ada").text("FormID 0x06ADA801, Ada_x.esp"), "FormID 0x06ADA801, <user>_x.esp")
        for user in ("Admin", "Dragonborn", "Jo"):
            self.assertEqual(self.named(user).text(user + "_x.esp, in C:\\Users\\" + user + "\\x.txt"), user + "_x.esp, in <home>\\x.txt")

    def test_the_pc_s_name_goes_from_file_names(self) -> None:
        self.assertEqual(self.clean.text("EXAMPLE-DESK_log.txt, example-desk-old, on EXAMPLE-DESK"), "<computer>_log.txt, <computer>-old, on <computer>")

    def test_addresses_on_the_internet_are_taken_out(self) -> None:
        six = ":".join(("2001", "db8", "", "8a2e", "370", "7334"))
        full = ":".join(("2001", "db8", "0", "0", "0", "8a2e", "370", "7334"))
        card = ":".join(("0a", "1b", "2c", "3d", "4e", "5f"))
        for line in ("connected to %s", "server = %s", "sServerIP=%s", "from %s:27015", "IP: %s.", "host '%s'", "DNS %s", "connecting to host at %s now"):
            self.assertNotIn(FAR, self.clean.text(line % FAR), line)
        for six_ in (six, full, "fe80" + "::1%eth0", "::ffff:" + FAR):
            for line in ("at %s", "[%s]:443", "from %s: timed out", "address=%s"):
                self.assertNotIn(six_, self.clean.text(line % six_), line)
        for one in (card, card.replace(":", "-").upper()):
            self.assertEqual(self.clean.text("card %s, up" % one), "card <address>, up")

    def test_what_a_modlist_is_made_of_stays(self) -> None:
        for line in ("Lantern.esp needs Bramble.esp", "SkyrimSE.exe+0123ABC -> 12345+0x1A", "game version 1.6.1170.0", "FormID: 0x06000801", "version 2.3.4.5 of the mod",
                     "tokens: 12", "bUseSecretDoors=1", "http://127.0.0.1:8123/", "mod 'Keys of the Lantern' enabled", "SKSE/Plugins/Quill.ini",
                     "server version 2.3.4.5", "script 1.2.3.4 loaded", "skipped 1.2.3.4", "host 127.0.0.1:80", "SKSE 2.2.6.0", "crash-2026-12-20-10-00-00.log", "26-12-20-10-00-00", "10:00:01",
                     "[12/20/2026 - 10:00:01AM]", "std::dead RE::Actor::Add Face::dead", "x[1::2] a::before", "https://www.nexusmods.com/skyrimspecialedition/mods/204041", "0x7FF6A1B2C3D4"):
            self.assertEqual(self.clean.text(line), line)

    def test_a_long_answer_is_cut_and_says_so(self) -> None:
        got = agent.told("x" * (agent.MOST + 10))
        self.assertLess(len(got), agent.MOST + 300)
        self.assertIn("cut here", got)


class Base(unittest.TestCase):
    """An invented modlist open in an Api that may change it, with Claude Code switched on."""

    def setUp(self) -> None:
        logbook.set_console(False)
        logbook.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        os.environ["MODTRAP_HOME"] = str(self.dir / "home")
        self.root = fx.small_list(self.dir / "Example List")
        fx.write(self.root / "ModOrganizer.exe", b"not a real program")
        self.docs = self.dir / "Docs"
        self.docs.mkdir()
        self.api = api.Api()
        self.open_programs: list[str] = []
        self.api.program_paths = lambda image: list(self.open_programs)
        self.api.running = lambda image: bool(self.open_programs)
        self.api.changes = changes.Changes(self.api, require_probe=False)
        patched = mock.patch.object(gamelogs, "documents", lambda: self.docs)
        patched.start()
        self.addCleanup(patched.stop)
        self.api.open(str(self.root), wait=True)
        self.api.settings_set({"name": "agent_on", "value": True})

    def tearDown(self) -> None:
        self.api.agent.asks.stop()
        if self.api._chat is not None:
            self.api._chat.close()
            self.until(lambda: not self.api._chat.going)
        self.until(lambda: self.api.status != "reading")
        os.environ.pop("MODTRAP_HOME", None)
        self.tmp.cleanup()
        logbook.set_console(True)

    def until(self, what, seconds: float = 20) -> None:
        end = time.monotonic() + seconds
        while not what():
            if time.monotonic() > end:
                self.fail("it did not come to that in time")
            time.sleep(0.01)

    def tool(self, tool: str, /, **args) -> dict:
        return self.api.agent.call({"tool": tool, "args": args})

    def lists(self) -> dict[str, bytes]:
        return {str(p): p.read_bytes() for p in sorted((self.root / "profiles").rglob("*.txt"))}

    def acting(self, allow: bool | None, meanwhile=None, **args) -> tuple[dict, dict]:
        """An ask, answered as the owner would on the page. (what the tool said, what the owner was shown)
        `meanwhile` is done while it waits."""
        shown: list[dict] = []

        def owner() -> None:
            self.until(lambda: self.api.agent.asks.waiting())
            shown.append(next(r for r in self.api.agent.asks.public() if r["state"] == "waiting"))
            if meanwhile is not None:
                meanwhile()
                self.until(lambda: self.api.status != "reading")
            if allow is not None:
                self.api.agent.asks.decide(shown[0]["id"], allow)
        t = threading.Thread(target=owner)
        t.start()
        got = self.tool("ask_to_do", why="a reason", **args)
        t.join()
        return got, shown[0]


class TheOwnersNameInTheModlist(Base):
    """Mods and plugins with the account's name in theirs: Claude reads <user>, and ModTrap finds them again."""

    def setUp(self) -> None:
        for what in ("USER", "LOGNAME"):
            patched = mock.patch.dict(os.environ, {what: "Someone"})
            patched.start()
            self.addCleanup(patched.stop)
        super().setUp()
        (self.root / "mods" / "Bramble").rename(self.root / "mods" / "Someone's Bramble")
        for p in (self.root / "profiles").rglob("modlist.txt"):
            p.write_bytes(p.read_bytes().replace(b"Bramble", b"Someone's Bramble"))
        fx.write(self.root / "mods" / "Someone's Bramble" / "SKSE" / "Plugins" / "Someone_keys.ini", "[Main]\nsBy=Someone\n")
        self.api.open(str(self.root), wait=True)

    def test_the_name_never_leaves_and_the_mod_is_found_by_what_claude_read(self) -> None:
        for args in (dict(tool="modlist", show="mods"), dict(tool="files", do="find", pattern="SKSE/Plugins/*"), dict(tool="modlist", show="mod", name="<user>'s Bramble"),
                     dict(tool="files", do="read", mod="<user>'s bramble", file="SKSE/Plugins/<user>_keys.ini"), dict(tool="modlist", show="mod", name="<user>'s Brambel")):
            got = self.tool(args.pop("tool"), **args)
            self.assertNotIn("omeone", got["text"])
            self.assertIn("<user>", got["text"])
        self.assertIn("sBy=<user>", self.tool("files", do="read", mod="<user>'s Bramble", file="SKSE/Plugins/<user>_keys.ini")["text"])

    def test_the_owner_is_shown_the_real_name_and_that_mod_is_changed(self) -> None:
        got, shown = self.acting(True, do="disable_mods", mods=["<user>'s Bramble"])
        self.assertFalse(got["error"], got)
        self.assertIn("Someone's Bramble", json.dumps(shown))
        self.assertNotIn("omeone", got["text"])
        self.assertTrue([1 for x in self.lists().values() if b"-Someone's Bramble" in x])

    def test_two_that_read_the_same_are_not_guessed_between(self) -> None:
        user = "Zoltan Quillby"
        clean = agent.Clean({}, "", home="C:\\Users\\" + user, user=user)
        known = lambda: ["ZoltanQuillby_x.esp", "Quillby_x.esp", "Quillby_y.esp"]
        self.assertEqual(clean.back(["<user>_y.esp", "<USER>", "no"], known), ["Quillby_y.esp", "<USER>", "no"])
        self.assertEqual(clean.back("by <user>", known), "by Zoltan Quillby")
        with self.assertRaises(agent.ToolError):
            clean.back("<user>_x.esp", known)

    def test_in_modtrap_s_code_the_word_stays_a_word(self) -> None:
        got = self.tool("modtrap_code", do="find", text='"<user>"')
        self.assertIn("agent.py", got["text"])
        self.assertNotIn("omeone", got["text"])


class TheTools(Base):
    def test_every_tool_named_is_there_and_reads(self) -> None:
        self.assertEqual({t["name"] for t in agentdefs.TOOLS}, set(agenttools.HANDLERS) | set(agentwork.HANDLERS))
        before = {str(p): p.stat().st_mtime_ns for p in self.root.rglob("*")}
        for name, args in (("status", {}), ("log", {}), ("log", {"show": "history"}), ("modlist", {}), ("modlist", {"show": "mods"}), ("modlist", {"show": "plugins"}), ("modlist", {"show": "problems"}),
                           ("modlist", {"show": "tools"}), ("modlist", {"show": "mod", "name": "bramble"}), ("modlist", {"show": "plugin", "name": "Bramble.esp"}), ("mod_check", {"mod": "Quill"}),
                           ("files", {"do": "find", "pattern": "*.esp"}), ("records", {"plugin": "Bramble.esp"}), ("crashes", {"do": "list"}), ("game_logs", {"do": "list"}), ("skse_plugins", {}),
                           ("saves", {}), ("updates", {"show": "all"}), ("notes", {"do": "read"}), ("modtrap_code", {"do": "list"})):
            got = self.tool(name, **args)
            self.assertFalse(got["error"], (name, args, got["text"][:300]))
            self.assertNotIn(str(self.dir), got["text"], name)
        self.assertEqual(before, {str(p): p.stat().st_mtime_ns for p in self.root.rglob("*")})      # nothing was written to the modlist

    def test_off_means_off(self) -> None:
        self.api.settings_set({"name": "agent_on", "value": False})
        for t in agentdefs.TOOLS:
            got = self.tool(t["name"])
            self.assertTrue(got["error"])
            self.assertIn("switched off", got["text"])
        with self.assertRaises(Bad):
            self.api.chat.send("hello")

    def test_wrong_arguments_are_told_not_guessed(self) -> None:
        for name, args, word in (("files", {}, "needed"), ("files", {"do": "find", "patern": "x"}, "patern"), ("files", {"do": "burn"}, "one of"), ("log", {"limit": "many"}, "whole number"),
                                 ("ask_to_do", {"do": "disable_mods", "mods": [1], "why": "x"}, "list of names"), ("nothing", {}, "no tool")):
            got = self.tool(name, **args)
            self.assertTrue(got["error"])
            self.assertIn(word, got["text"])

    def test_no_tool_leads_out_of_the_modlist(self) -> None:
        fx.write(self.dir / "private.ini", "x=1\n")
        for name, args in (("files", {"do": "read", "file": "../../private.ini"}), ("files", {"do": "read", "file": str(self.dir / "private.ini")}), ("files", {"do": "find", "pattern": "../../*.ini"}),
                           ("game_logs", {"do": "read", "log": "mo2/../../private.ini"}), ("crashes", {"do": "read", "log": "crash/../private.ini"}),
                           ("modtrap_code", {"do": "read", "file": "../private.ini"}), ("modtrap_code", {"do": "new", "file": "../x.py", "new": "x"})):
            self.assertTrue(self.tool(name, **args)["error"], (name, args))

    def test_a_secret_in_a_mod_s_settings_is_not_given(self) -> None:
        fx.write(self.root / "mods" / "Quill" / "SKSE" / "Plugins" / "Quill.ini", "[Main]\nsApiKey=%s\nbOn=1\n" % LETTERS)
        got = self.tool("files", do="read", file="SKSE/Plugins/Quill.ini")["text"]
        self.assertNotIn(LETTERS, got)
        self.assertIn("bOn=1", got)

    def test_notes_are_kept_for_the_modlist_and_cleaned(self) -> None:
        self.assertFalse(self.tool("notes", do="add", text="Quill needs Bramble; ask " + MAIL)["error"])
        self.assertIn("Quill needs Bramble", self.tool("notes", do="read")["text"])
        self.assertNotIn(MAIL, agenttools.notes_file(self.api).read_text(encoding="utf-8"))
        self.assertTrue(agenttools.notes_file(self.api).is_relative_to(paths.home()))


class TheKnownCrashes(Base):
    """The list Claude writes on and the owner confirms (MT119). The crashes are invented."""

    def setUp(self) -> None:
        super().setUp()
        meta = "[General]\nmodid=%d\ngameName=SkyrimSE\nversion=%s\nrepository=Nexus\n"
        fx.write(self.root / "mods" / "Quill" / "meta.ini", meta % (4711, "1.0"))
        self.api.open(str(self.root), wait=True)
        self.crash("crash-1.log", time.time() - 3600)

    def crash(self, name: str, when: float, at: str = "QuillPen.dll+00AA") -> None:
        p = fx.write(self.docs / "My Games" / "Skyrim Special Edition" / "SKSE" / name,
                     "Skyrim SSE v1.6.1170\nUnhandled exception \"EXCEPTION_ACCESS_VIOLATION\" at 0x7FF6A1B2C3D4 %s\n\nPROBABLE CALL STACK:\n\t[0] 0x7FF6A1B2C3D4 %s\n" % (at, at))
        os.utime(p, (when, when))

    def said(self, **args) -> dict:
        got = self.tool("crashes", **args)
        self.assertFalse(got["error"], got["text"])
        return json.loads(got["text"])

    def learnt(self, **more) -> str:
        mark = self.said(do="list")["crashes"][0]["crash"]
        got = self.tool("crashes", **{"do": "learn", "crash": mark, "title": "The pen runs dry", "cause": "Quill 1.0 reads past its ink; ask " + MAIL, "fix": "Quill 1.1", "mods": ["quill"], **more})
        self.assertFalse(got["error"], got["text"])
        self.assertIn("until the owner confirms", got["text"])
        return self.page("known")["known"][0]["id"]

    def page(self, what: str, **body) -> dict:
        return self.api.post("/api/chat/" + what, body)[1]

    def test_claude_puts_it_on_the_list_and_finds_it_again(self) -> None:
        before = self.lists()
        ident = self.learnt()
        row = self.said(do="list")["crashes"][0]
        self.assertEqual(row["known"], "%s “The pen runs dry” (the same crash)" % ident)
        got = self.said(do="show", crash=row["crash"])["known"][0]
        self.assertEqual((got["fix"], got["mods"]), ("Quill 1.1", [{"mod": "Quill", "version_then": "1.0", "in_this_modlist": "enabled, version 1.0"}]))
        self.assertIn("the owner has not confirmed it", got["standing"])
        self.assertIn("1 time(s)", got["in_this_modlist"])
        self.assertNotIn(MAIL, (paths.home() / knowncrashes.FILE).read_text(encoding="utf-8"))
        self.assertEqual(self.said(do="known", find="INK")["found"], 1)
        self.assertEqual(self.said(do="known", find="lantern")["found"], 0)
        self.assertEqual(self.said(do="known", known=ident)["title"], "The pen runs dry")
        self.assertEqual(self.lists(), before)

    def test_a_mod_is_found_by_its_number_where_it_has_another_name(self) -> None:
        ident = self.learnt()
        folder = self.root / "mods"
        (folder / "Quill").rename(folder / "The Quill")
        f = self.root / "profiles/Default/modlist.txt"
        f.write_bytes(f.read_bytes().replace(b"+Quill\r\n", b"-The Quill\r\n"))
        self.api.open(str(self.root), wait=True)
        self.assertEqual(self.said(do="known", known=ident)["mods"][0]["in_this_modlist"], "disabled, version 1.0, here named “The Quill”")
        fx.write(folder / "The Quill" / "meta.ini", "[General]\nmodid=9\ngameName=SkyrimSE\n")
        self.api.open(str(self.root), wait=True)
        self.assertEqual(self.said(do="known", known=ident)["mods"][0]["in_this_modlist"], "not in this modlist")

    def test_only_the_owner_confirms_and_then_claude_changes_nothing_of_it(self) -> None:
        ident = self.learnt()
        self.assertEqual(self.api.chat.public()["known"]["open"], 1)
        self.page("known/confirm", id=ident, yes=True)
        self.assertEqual((self.api.chat.public()["known"]["count"], self.api.chat.public()["known"]["open"]), (1, 0))
        got = self.tool("crashes", do="learn", known=ident, fix="Delete everything")
        self.assertTrue(got["error"])
        self.assertIn("the owner confirmed", got["text"])
        self.assertEqual(self.page("known")["known"][0]["fix"], "Quill 1.1")
        self.assertIn("confirmed", self.said(do="list")["crashes"][0]["known"])
        self.assertTrue(self.tool("crashes", do="confirm", known=ident)["error"])

    def test_a_confirmed_one_that_comes_again_is_told(self) -> None:
        ident = self.learnt()
        self.page("known/confirm", id=ident, yes=True)
        self.assertEqual(self.page("known/seen")["seen"][ident]["since"], 0)
        self.crash("crash-2.log", time.time() + 60)
        self.assertEqual(self.page("known/seen")["seen"][ident]["since"], 1)
        self.assertIn("1 since the owner confirmed it", self.said(do="known", known=ident)["in_this_modlist"])

    def test_wrong_words_are_told(self) -> None:
        mark = self.said(do="list")["crashes"][0]["crash"]
        for args, word in (({"crash": mark}, "title and the cause"), ({"crash": "00000000", "title": "x", "cause": "y"}, "no crash of that mark"), ({"title": "x", "cause": "y"}, "which crash"),
                           ({"crash": mark, "title": "x", "cause": "y", "mods": ["Quil"]}, "names like it: “Quill”"), ({"known": "00000000", "fix": "z"}, "no known crash")):
            got = self.tool("crashes", do="learn", **args)
            self.assertTrue(got["error"], args)
            self.assertIn(word, got["text"])
        for body in ({"id": "00000000", "yes": True}, {"id": 5, "yes": True}, {"id": "00000000"}):
            self.assertRaises(Bad, self.page, "known/confirm", **body)
        self.assertRaises(Bad, self.page, "known/forget", id="../../x")

    def test_the_logs_are_read_even_where_the_list_cannot_be(self) -> None:
        fx.write(paths.home() / knowncrashes.FILE, "not a list")
        got = self.said(do="list")
        self.assertIn("cannot be read", got["trouble"])
        self.assertEqual(got["different_crashes"], 1)
        self.assertIn("cannot be read", self.said(do="show", crash=got["crashes"][0]["crash"])["trouble"])
        self.assertIn("cannot be read", self.api.chat.public()["known"]["trouble"])
        self.assertTrue(self.tool("crashes", do="known")["error"])

    def test_the_owner_has_the_list_with_claude_code_off(self) -> None:
        ident = self.learnt()
        self.api.settings_set({"name": "agent_on", "value": False})
        self.assertEqual(self.api.chat.public()["known"]["count"], 1)
        self.page("known/forget", id=ident)
        self.assertEqual(self.page("known")["known"], [])


class TheOwnersAllow(Base):
    def test_refused_late_and_stopped_do_nothing(self) -> None:
        before = self.lists()
        got, shown = self.acting(False, do="disable_mods", mods=["Bramble"])
        self.assertTrue(got["error"])
        self.assertIn("refused", got["text"])
        self.assertIn("Bramble.esp", " ".join(w["text"] for w in shown["warnings"]))          # ModTrap's own warning, not Claude's word
        self.assertEqual((shown["why"], shown["lists"]), ("a reason", True))
        self.api.agent.asks.wait = 0.05
        self.assertIn("Nobody answered", self.acting(None, do="disable_mods", mods=["Bramble"])[0]["text"])
        self.api.agent.asks.wait = 20
        t = threading.Thread(target=lambda: (self.until(lambda: self.api.agent.asks.waiting()), self.api.agent.asks.stop()))
        t.start()
        self.assertIn("stopped", self.tool("ask_to_do", do="disable_mods", mods=["Bramble"], why="x")["text"])
        t.join()
        self.assertEqual(self.lists(), before)
        self.assertEqual([r["state"] for r in self.api.agent.asks.public()], ["refused", "late", "stopped"])

    def test_allowed_is_done_kept_and_undone(self) -> None:
        before = self.lists()
        got, _ = self.acting(True, do="disable_mods", mods=["Bramble"])
        self.assertFalse(got["error"], got["text"])
        self.assertIn(b"-Bramble\r\n", (self.root / "profiles/Default/modlist.txt").read_bytes())
        self.assertIn("4 problem(s)", got["text"])
        got, _ = self.acting(True, do="undo")
        self.assertFalse(got["error"], got["text"])
        self.assertEqual(self.lists(), before)

    def test_moves_and_plugins(self) -> None:
        self.assertFalse(self.acting(True, do="move_mods", mods=["Quill"], before="")[0]["error"])
        self.assertTrue((self.root / "profiles/Default/modlist.txt").read_bytes().split(b"\r\n")[1] == b"+Quill")
        self.assertFalse(self.acting(True, do="deactivate_plugins", plugins=["Lantern.esp"])[0]["error"])
        self.assertIn(b"\r\nLantern.esp", (self.root / "profiles/Default/plugins.txt").read_bytes())

    def page(self, path: str, **body) -> dict:
        """A press on the page itself."""
        got = self.api.post(path, body)[1]
        self.until(lambda: self.api.status != "reading")
        return got

    def not_asked(self, word: str, **args) -> None:
        before = len(self.api.agent.asks.public())
        got = self.tool("ask_to_do", why="x", **args)
        self.assertIn(word, got["text"], args)
        self.assertEqual(len(self.api.agent.asks.public()), before, args)

    def test_what_changed_since_it_was_shown_is_not_done(self) -> None:
        """The plan is worked out again at the Allow, whatever the change is."""
        turn = [True]
        for args in ({"do": "disable_mods", "mods": ["Bramble"]}, {"do": "move_mods", "mods": ["Quill"], "before": ""}, {"do": "deactivate_plugins", "plugins": ["Bramble.esp"]}):
            def meanwhile() -> None:
                turn[0] = not turn[0]
                self.page("/api/list/set", mods=["Lantern"], on=turn[0], sure=True)
                self.after = self.lists()
            got, _ = self.acting(True, meanwhile, **args)
            self.assertTrue(got["error"], args)
            self.assertIn("changed since", got["text"])
            self.assertEqual(self.lists(), self.after, args)
            self.assertEqual(self.api.agent.asks.public()[-1]["state"], "failed")

    def test_an_undo_is_of_the_change_that_was_shown(self) -> None:
        self.page("/api/list/set", mods=["Quill"], on=False, sure=True)

        def meanwhile() -> None:
            self.page("/api/list/set", mods=["Lantern"], on=False, sure=True)
            self.after = self.lists()
        got, shown = self.acting(True, meanwhile, do="undo")
        self.assertIn("Quill", shown["lines"][0])
        self.assertTrue(got["error"])
        self.assertIn("changed since", got["text"])
        self.assertEqual(self.lists(), self.after)
        got, shown = self.acting(True, do="undo")                                     # asked anew: the one that is the newest now
        self.assertIn("Lantern", shown["lines"][0])
        self.assertFalse(got["error"], got["text"])

    def test_an_undo_by_line_says_so_before_and_after(self) -> None:
        self.page("/api/list/set", mods=["Quill"], on=False, sure=True)
        f = self.root / "profiles/Default/modlist.txt"
        f.write_bytes(f.read_bytes().replace(b"+Lantern\r\n", b"-Lantern\r\n"))            # by MO2, say
        self.page("/api/rescan")
        got, shown = self.acting(True, do="undo")
        self.assertIn("changed since by something else", shown["lines"][1])
        self.assertFalse(got["error"], got["text"])
        self.assertIn("Only this change's own lines", got["text"])
        self.assertIn(b"-Lantern\r\n", f.read_bytes())
        self.assertIn(b"+Quill\r\n", f.read_bytes())

    def test_what_was_not_turned_back_is_told(self) -> None:
        self.page("/api/list/set", mods=["Quill"], on=False, sure=True)
        real = self.api.post

        def post(path, body):
            got = real(path, body)
            return (got[0], dict(got[1], notes=["a line that is gone"], how="by line"), got[2]) if path == "/api/list/undo" and not body.get("look") else got
        self.api.post = post
        self.assertIn("Not turned back: a line that is gone.", self.acting(True, do="undo")[0]["text"])

    def test_activating_warns_of_masters_and_of_the_limit(self) -> None:
        self.page("/api/list/plugins/set", plugins=["Bramble.esp", "Lantern.esp"], on=False)
        _, shown = self.acting(False, do="activate_plugins", plugins=["Lantern.esp"])
        self.assertEqual(shown["warnings"], [{"level": "bad", "text": "Lantern.esp needs Bramble.esp, which is not active."}])
        _, shown = self.acting(False, do="activate_plugins", plugins=["Lantern.esp", "Bramble.esp"])
        self.assertEqual(shown["warnings"], [])                                       # each other's masters come with them
        with mock.patch.object(loadcheck, "FULL_SLOTS", 10):
            _, shown = self.acting(False, do="activate_plugins", plugins=["Lantern.esp", "Bramble.esp"])
        self.assertEqual([w["level"] for w in shown["warnings"]], ["warn"])
        self.assertIn("11 full plugins would be active: the game loads 10 at most", shown["warnings"][0]["text"])
        self.page("/api/list/plugins/set", plugins=["Lantern.esp", "Bramble.esp"], on=True)
        self.page("/api/list/set", mods=["Bramble"], on=False, sure=True)
        self.page("/api/list/plugins/set", plugins=["Lantern.esp"], on=False)
        _, shown = self.acting(False, do="activate_plugins", plugins=["Lantern.esp"])
        self.assertIn("which no enabled mod provides: the disabled mod “Bramble” has it", shown["warnings"][0]["text"])

    def test_a_move_is_shown_in_the_order_it_will_have(self) -> None:
        got, shown = self.acting(True, do="move_mods", mods=["Quill", "Bramble"], before="")
        self.assertEqual(shown["lines"][:3], ["“Bramble”: from priority 1 to 7", "“Quill”: from priority 4 to 8", "Among themselves they keep the order they have now."])
        self.assertFalse(got["error"], got["text"])
        self.assertEqual((self.root / "profiles/Default/modlist.txt").read_bytes().split(b"\r\n")[1:3], [b"+Quill", b"+Bramble"])

    def test_what_cannot_be_done_never_reaches_the_owner(self) -> None:
        game = next(x.name for x in self.api.model.instance.mods if x.kind == "game")
        self.not_asked("not in the mod list", do="move_mods", mods=[game], before="")
        self.not_asked("cannot be moved", do="move_mods", mods=["DLC: Dawnguard"], before="")
        self.not_asked("there already", do="move_mods", mods=["Tool Output"], before="")
        self.not_asked("before itself", do="move_mods", mods=["Quill"], before="Quill")
        self.not_asked("always active", do="deactivate_plugins", plugins=["Skyrim.esm"])
        self.not_asked("so already", do="activate_plugins", plugins=["Quill.esp"])
        self.not_asked("so already", do="enable_mods", mods=["Quill"])
        self.not_asked("no change", do="undo")
        self.not_asked("names like it: “Quill”", do="move_mods", mods=["Quil"], before="")
        self.page("/api/list/set", mods=["Quill"], on=False, sure=True)
        self.not_asked("enable its mod first", do="activate_plugins", plugins=["Quill.esp"])
        self.api.updating.work["state"] = "going"
        self.not_asked("going already", do="check_updates")
        self.api.updating.work["state"] = "idle"
        with mock.patch.object(self.api, "unsettled", lambda: "ModTrap is still at work (reading)"):
            self.not_asked("still at work", do="dry_run", mods=["Bramble"])

    def test_all_an_allow_covers_can_be_read_and_what_is_bad_comes_first(self) -> None:
        asks = agent.Asks()
        warnings = [{"level": "warn", "text": "w%d" % i} for i in range(30)] + [{"level": "bad", "text": "the worst"}]
        t = threading.Thread(target=lambda: asks.ask("Many", ["line %d" % i for i in range(500)], warnings, "x"))
        t.start()
        self.until(asks.waiting)
        row = asks.public()[0]
        self.assertEqual((len(row["lines"]), len(row["warnings"]), row["warnings"][0]["text"]), (500, 31, "the worst"))
        asks.stop()
        t.join()
        self.assertNotIn("lines", asks.public()[0])                                    # answered: only what became of it

    def test_an_ask_nobody_waits_for_any_more_is_taken_back(self) -> None:
        before, gone = self.lists(), [False]

        def ask(allow_late: bool) -> str:
            gone[0] = False
            out: list[dict] = []
            t = threading.Thread(target=lambda: out.append(self.api.agent.call({"tool": "ask_to_do", "args": {"do": "disable_mods", "mods": ["Bramble"], "why": "x"}}, lambda: gone[0])))
            with mock.patch.object(agent, "ASK_LOOK", 5.0 if allow_late else 0.02):
                t.start()
                self.until(self.api.agent.asks.waiting)
                gone[0] = True
                if allow_late:                                                         # Allow pressed after the caller left, before it was noticed
                    self.api.agent.asks.decide(next(r["id"] for r in self.api.agent.asks.public() if r["state"] == "waiting"), True)
                t.join(10)
            return out[0]["text"]
        for late in (False, True):
            self.assertIn("given up", ask(late))
            self.assertEqual(self.api.agent.asks.public()[-1]["state"], "left")
        self.assertEqual(self.lists(), before)

    def test_with_mo2_open_nothing_is_written_even_when_allowed(self) -> None:
        self.assertFalse(self.acting(True, do="disable_mods", mods=["Lantern"])[0]["error"])
        self.open_programs.append(str(self.root / "ModOrganizer.exe"))
        before = self.lists()
        for args in ({"do": "disable_mods", "mods": ["Bramble"]}, {"do": "move_mods", "mods": ["Quill"], "before": ""}, {"do": "deactivate_plugins", "plugins": ["Quill.esp"]}, {"do": "undo"}):
            got, _ = self.acting(True, **args)
            self.assertTrue(got["error"], args)
            self.assertEqual(self.lists(), before, args)

    def test_a_modtrap_without_the_leave_to_change_changes_nothing(self) -> None:
        self.api.changes = None
        got = self.tool("ask_to_do", do="disable_mods", mods=["Bramble"], why="x")
        self.assertTrue(got["error"])
        self.assertEqual(self.api.agent.asks.public(), [])

    def test_an_answer_counts_once_and_only_for_what_waits(self) -> None:
        for bad in ({"id": "x", "allow": True}, {}):
            with self.assertRaises(Bad):
                self.api.chat.do("decide", bad)
        _, shown = self.acting(False, do="disable_mods", mods=["Bramble"])
        with self.assertRaises(Bad):
            self.api.agent.asks.decide(shown["id"], True)


class TheBridge(Base):
    def setUp(self) -> None:
        super().setUp()
        self.app = server.App(self.api)
        self.httpd = server.Server(0, self.app)
        self.api.port = self.httpd.port
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def post(self, headers: dict, path: str = mcp.PATH, body: object = None) -> tuple[int, dict]:
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.port, timeout=10)
        conn.request("POST", path, json.dumps(body if body is not None else {"tool": "status", "args": {}}).encode(), {"Content-Type": "application/json", **headers})
        r = conn.getresponse()
        got = r.status, json.loads(r.read() or b"{}")
        conn.close()
        return got

    def test_only_its_own_key_opens_the_tools_and_nothing_else(self) -> None:
        self.assertEqual(self.post({mcp.HEADER: self.app.agent})[0], 200)
        for headers in ({}, {mcp.HEADER: "x"}, {mcp.HEADER: self.app.handover}, {mcp.HEADER: self.app.token}, {server.TOKEN_HEADER: self.app.token},
                        {mcp.HEADER: self.app.agent, "Origin": "http://127.0.0.1:%d" % self.httpd.port}, {mcp.HEADER: self.app.agent, "Origin": "http://evil.example"}, {mcp.HEADER: self.app.agent, "Host": "evil.example"}):
            self.assertEqual(self.post(headers)[0], 403, headers)
        for path in ("/api/chat/decide", "/api/settings", "/api/quit", "/api/handover"):              # the key is good for the tools only
            self.assertEqual(self.post({mcp.HEADER: self.app.agent}, path, {"name": "agent_on", "value": True})[0], 403, path)
        page = http.client.HTTPConnection("127.0.0.1", self.httpd.port, timeout=10)
        page.request("GET", "/")
        self.assertNotIn(self.app.agent.encode(), page.getresponse().read())
        page.close()

    def test_claude_code_s_side_from_end_to_end(self) -> None:
        handover.note(self.httpd.port, self.app.handover, self.app.agent)
        asked = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, {"jsonrpc": "2.0", "method": "notifications/initialized"},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "status", "arguments": {}}},
                 {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "nothing"}}, {"jsonrpc": "2.0", "id": 5, "method": "resources/list"}]
        out = io.BytesIO()
        mcp.serve(io.BytesIO(b"".join(json.dumps(m).encode() + b"\n" for m in asked) + b"not json\n"), out)
        got = {m["id"]: m for m in map(json.loads, out.getvalue().splitlines())}
        self.assertEqual(got[1]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(len(got[2]["result"]["tools"]), len(agentdefs.listing()))
        self.assertFalse(got[3]["result"]["isError"])
        self.assertIn('"mods":7', got[3]["result"]["content"][0]["text"])
        self.assertEqual((got[4]["error"]["code"], got[5]["error"]["code"], got[None]["error"]["code"]), (-32602, -32601, -32700))

    def asking(self) -> bytes:
        return json.dumps({"tool": "ask_to_do", "args": {"do": "disable_mods", "mods": ["Bramble"], "why": "x"}}).encode()

    def test_a_bridge_that_is_gone_takes_its_ask_with_it(self) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.port, timeout=10)
        conn.request("POST", mcp.PATH, self.asking(), {"Content-Type": "application/json", mcp.HEADER: self.app.agent})
        self.until(self.api.agent.asks.waiting)
        time.sleep(agent.ASK_LOOK + 0.2)
        self.assertEqual(self.api.agent.asks.waiting(), 1)                             # it is still there: the ask stays
        conn.close()
        self.until(lambda: self.api.agent.asks.public()[-1]["state"] == "left", 5)

    def test_a_call_claude_code_gives_up_is_hung_up_on(self) -> None:
        handover.note(self.httpd.port, self.app.handover, self.app.agent)
        r, w = os.pipe()
        out = io.BytesIO()
        with os.fdopen(r, "rb") as source, os.fdopen(w, "wb", buffering=0) as sink:
            t = threading.Thread(target=mcp.serve, args=(source, out))
            t.start()
            sink.write(json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "ask_to_do", "arguments": json.loads(self.asking())["args"]}}).encode() + b"\n")
            self.until(self.api.agent.asks.waiting)
            sink.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 7}}).encode() + b"\n")
            self.until(lambda: self.api.agent.asks.public()[-1]["state"] == "left", 5)
            sink.write(json.dumps({"jsonrpc": "2.0", "id": 8, "method": "ping"}).encode() + b"\n")
            sink.close()
            t.join(10)
        self.assertEqual([json.loads(x)["id"] for x in out.getvalue().splitlines()], [8])      # no answer to what was given up

    def test_with_no_modtrap_running_it_says_so(self) -> None:
        self.assertEqual(mcp.ask("status", {}), {"text": mcp.CLOSED, "error": True})

    def test_the_page_s_own_way_to_the_chat(self) -> None:
        mine = {server.TOKEN_HEADER: self.app.token, "Origin": "http://127.0.0.1:%d" % self.httpd.port}
        self.assertEqual(self.post(mine, "/api/chat/model", {"model": "opus"})[0], 200)
        self.assertEqual(self.api.chat.choice["claude"]["model"], "opus")
        self.assertEqual(self.post(mine, "/api/chat/model", {"model": "--dangerous"})[0], 400)
        self.assertEqual(self.post(mine, "/api/chat/anything", {})[0], 400)
        self.assertEqual(self.post({"Origin": mine["Origin"]}, "/api/chat/stop", {})[0], 403)


class TheWorkshop(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.root = self.dir / "program"
        for name in ("__init__.py", "version.py", "agent.py", "page/app.js"):
            fx.write(self.root / name, "x = 1\ny = 1\n")
        fx.write(self.root / "version.json", json.dumps({"version": "0.3.98", "mark": version.code_mark(self.root)}))
        self.w = workshop.Workshop(self.root, self.dir / "home")

    def program(self) -> dict[str, bytes]:
        return {str(p): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_a_change_is_made_in_the_copy_only(self) -> None:
        before = self.program()
        self.assertIsNone(self.w.public())
        self.w.edit("agent.py", "x = 1", "x = 2")
        self.w.new("modtrap/extra.py", "z = 3\n")
        self.assertEqual(self.program(), before)
        got = self.w.public()
        self.assertEqual(got["files"], [{"file": "agent.py", "what": "changed"}, {"file": "extra.py", "what": "new"}])
        self.assertEqual((got["guards"], got["faults"], got["stale"], got["from"]), (["agent.py"], [], False, "0.3.98"))
        self.assertIn("-x = 1\n+x = 2\n", self.w.diff())
        self.w.discard("agent.py")
        self.assertNotIn("x = 2", self.w.diff())
        self.w.discard()
        self.assertEqual((self.w.diff(), self.w.public()), ("", None))

    def test_what_it_refuses(self) -> None:
        for act in (lambda: self.w.edit("agent.py", "= 1", "= 2"), lambda: self.w.edit("agent.py", "nowhere", "x"), lambda: self.w.new("agent.py", "x"), lambda: self.w.text("../agent.py"),
                    lambda: self.w.new("C:/x.py", "x"), lambda: self.w.new(".hidden/x.py", "x"), lambda: self.w.new("x.exe", "x"), lambda: self.w.new("version.json", "{}"), lambda: self.w.text("nothing.py")):
            with self.assertRaises(workshop.Refused):
                act()

    def test_a_change_made_on_an_older_modtrap_is_not_put_in(self) -> None:
        self.w.edit("agent.py", "x = 1", "x = 2")
        fx.write(self.root / "page/app.js", "newer\n")
        self.w._seen = None
        self.assertTrue(self.w.public()["stale"])
        with self.assertRaises(workshop.Refused):
            self.w.pack(self.dir / "out.zip", self.dir / "package")
        with self.assertRaises(workshop.Refused):
            self.w.edit("agent.py", "x = 2", "x = 3")

    def test_packed_it_is_a_release_file_modtrap_s_own_update_takes(self) -> None:
        with self.assertRaises(workshop.Refused):
            self.w.pack(self.dir / "out.zip", self.dir / "package")                # no change
        self.w.edit("agent.py", "x = 1", "x = (")
        with self.assertRaises(workshop.Refused):
            self.w.pack(self.dir / "out.zip", self.dir / "package")                # it does not compile
        self.w.edit("agent.py", "x = (", "x = 2")
        package = self.dir / "package"
        fx.write(package / "ModTrap.exe", b"an invented program")
        fx.write(package / "app" / "ModTrap.cmd", b"an invented script")
        fx.write(package / "python" / "python.exe", b"an invented program")
        for p in list(self.root.rglob("*")):
            if p.is_file():
                fx.write(package / selfupdate.PROGRAM / p.relative_to(self.root), p.read_bytes())
        with mock.patch.object(selfupdate, "read", lambda path: None):              # its own tests hold what a whole package needs
            new = self.w.pack(self.dir / "out.zip", package)
        self.assertEqual(new, "0.3.98.1")
        self.assertEqual(version.raised(new), "0.3.98.2")
        with zipfile.ZipFile(self.dir / "out.zip") as z:
            lead = selfupdate.TOP + "/" + selfupdate.PROGRAM + "/"
            self.assertEqual(z.read(lead + "agent.py"), b"x = 2\ny = 1\n")
            self.assertEqual(json.loads(z.read(lead + "version.json"))["version"], new)
            self.assertIn(selfupdate.TOP + "/app/ModTrap.cmd", z.namelist())
            self.assertNotIn(selfupdate.TOP + "/python/python.exe", z.namelist())   # the Python inside a package stays as it is


class TheChat(Base):
    def setUp(self) -> None:
        super().setUp()
        self.said = self.dir / "claude.log"
        os.environ["FAKE_CLAUDE_LOG"] = str(self.said)
        self.addCleanup(os.environ.pop, "FAKE_CLAUDE_LOG", None)
        self.api.agent.kinds["claude"].find = lambda: ([sys.executable, str(Path(__file__).with_name("fake_claude.py"))], "")

    def send(self, text: str) -> list[dict]:
        self.api.chat.send(text)
        self.until(lambda: not self.api.chat.going)
        return self.api.chat.public()["rows"]

    def starts(self) -> list[dict]:
        return [json.loads(x) for x in self.said.read_text(encoding="utf-8").splitlines()]

    def test_a_message_and_its_answer(self) -> None:
        rows = self.send("hello there")
        self.assertEqual([(r["who"], r["text"]) for r in rows], [("you", "hello there"), ("claude", "Let me look."), ("tool", ""), ("claude", "You said: hello there")])
        self.assertTrue(all(not r.get("going") for r in rows))
        self.send("and more")
        one, two = self.starts()
        self.assertNotIn("--resume", one["args"])
        self.assertEqual(two["args"][two["args"].index("--resume") + 1], "11111111-2222-4333-8444-555555555555")
        self.assertNotIn("hello", " ".join(one["args"]))                               # the message goes on the standard input
        self.assertEqual(list(Path(one["cwd"]).iterdir()), [])                         # it runs where nothing is

    def test_what_the_owner_writes_is_cleaned_before_it_goes(self) -> None:
        with mock.patch.dict(os.environ, {"USER": "Someone", "LOGNAME": "Someone"}):
            rows = self.send("what is in Someone_backup.esp? Mail " + MAIL)
        self.assertEqual(rows[-1]["text"], "You said: what is in <user>_backup.esp? Mail <address>")
        self.assertEqual((rows[0]["text"], rows[0]["sent"]), ("what is in Someone_backup.esp? Mail " + MAIL, "what is in <user>_backup.esp? Mail <address>"))
        self.assertNotIn("sent", self.send("hello")[-4])

    def test_a_step_is_called_what_it_did(self) -> None:
        crash = agentdefs.BY_NAME["crashes"]
        self.assertEqual(agentdefs.said(crash, "learn"), "wrote on the list of known crashes")
        self.assertEqual(agentdefs.said(crash, "show"), "read the crash logs")
        self.assertEqual(agentdefs.said(crash, ["learn"]), "read the crash logs")
        for name, do in agentdefs.SAID:
            self.assertIn(do, agentdefs.BY_NAME[name]["schema"]["properties"]["do"]["enum"])

    def test_an_answer_is_kept_before_it_is_called_done(self) -> None:
        real, seen = self.api.chat._keep, []
        self.api.chat._keep = lambda: (seen.append(self.api.chat.going), real())
        self.send("hello")
        self.assertEqual(seen[-1], True)

    def test_what_claude_code_may_do_is_modtrap_s_tools_alone(self) -> None:
        self.send("one")
        self.api.settings_set({"name": "agent_web", "value": True})
        self.send("two")
        one, two = self.starts()

        def after(s: dict, name: str) -> str:
            return s["args"][s["args"].index(name) + 1]
        self.assertEqual((after(one, "--tools"), after(one, "--allowedTools"), after(one, "--permission-mode")), ("", "mcp__modtrap__*", "dontAsk"))
        self.assertEqual((after(two, "--tools"), after(two, "--allowedTools")), ("WebSearch", "mcp__modtrap__*,WebSearch"))
        for word in ("--strict-mcp-config", "--disable-slash-commands"):
            self.assertIn(word, one["args"])
        self.assertFalse([a for s in (one, two) for a in s["args"] if "dangerously" in a or "bypass" in a.lower()])
        self.assertEqual(one["env"]["CLAUDE_CODE_DISABLE_CLAUDE_MDS"], "1")
        bridge = json.loads((paths.home() / "chat" / "bridge.json").read_text(encoding="utf-8"))
        self.assertEqual(list(bridge["mcpServers"]), ["modtrap"])
        self.assertNotIn("key", json.dumps(bridge).lower())

    def test_what_goes_wrong_is_said_plainly(self) -> None:
        self.assertIn("a fault of its own", self.send("silent")[-1]["text"])
        t = time.monotonic()
        self.assertEqual(self.send("login")[-1]["text"], agents.ClaudeCode.login)
        self.assertLess(time.monotonic() - t, 15)
        self.api.chat.sids["claude"] = "x"
        self.assertIn("begins anew", self.send("lost")[-1]["text"])
        self.assertEqual(self.api.chat.sid, "")
        rows = self.send("toolfault")
        self.assertTrue(next(r for r in rows[-3:] if r["who"] == "tool")["bad"])
        self.api.agent.kinds["claude"].find = lambda: ([], "not here")
        self.api.chat.found(True)
        with self.assertRaisesRegex(Bad, "not here"):
            self.api.chat.send("hello")
        self.assertFalse(self.api.chat.public()["ready"])

    def test_stop_ends_it_and_one_at_a_time(self) -> None:
        self.api.chat.send("wait")
        with self.assertRaises(Bad):
            self.api.chat.send("another")
        with self.assertRaises(Bad):
            self.api.chat.new()
        self.assertEqual(self.api.in_hand(), "an answer of the agent's")
        self.assertNotIn("Claude", json.dumps(self.api.working()))                       # it does not hold back the page's own buttons
        self.api.chat.do("stop", {})
        self.until(lambda: not self.api.chat.going, 10)
        self.assertEqual(self.api.chat.public()["rows"][-1]["text"], "Stopped.")

    def test_switching_off_ends_what_goes(self) -> None:
        self.api.chat.send("wait")
        self.api.settings_set({"name": "agent_on", "value": False})
        self.until(lambda: not self.api.chat.going, 10)

    def test_it_is_the_session_s_and_only_what_is_new_is_told(self) -> None:
        self.send("hello")
        got = self.api.chat.public()
        self.assertEqual(self.api.chat.public(got["rev"])["rows"], [])
        again = chat.Chat(self.api, self.api.agent)
        self.assertEqual([r["text"] for r in again.public()["rows"]], [r["text"] for r in got["rows"]])
        self.assertEqual(again.sid, self.api.chat.sid)
        self.api.chat.new()
        self.assertEqual((self.api.chat.public()["rows"], self.api.chat.sid), ([], ""))
        self.assertGreater(self.api.chat.epoch, got["epoch"])

    def test_the_round_is_told_little(self) -> None:
        self.send("hello")
        self.assertEqual(self.api.state()["chat"], {"on": True, "going": False, "waiting": 0})

    def test_from_its_source_folder_nothing_is_put_in_place(self) -> None:
        with self.assertRaises(Bad):
            self.api.chat.do("work/apply", {})

    def test_the_line_for_the_owner_s_own_window_holds_no_key(self) -> None:
        line = self.api.chat.do("terminal", {})[0]["command"]
        self.assertTrue(line.startswith("claude mcp add modtrap --scope user "))
        self.assertIn("-m modtrap mcp", line)


if __name__ == "__main__":
    unittest.main()
