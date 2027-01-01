"""Ways past the locks on what is private, each of which a second reader found open (WHY§213 to WHY§215): all names, keys and
numbers here are invented."""

from __future__ import annotations

import io
import json
import os
import string
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from modtrap import agent, agents, agenttools, chat, mission, private, sweep
from modtrap.server import Bad

from . import _fixtures as fx
from .test_agent import MAIL, Base
from .test_agents import Two
from .test_given import png

NAME = "Quillby Lanternson"
EDGE = "-" * 5 + "%s PRIVATE " + "KEY" + "-" * 5            # in pieces, so that no sweep takes this file for one that holds a key


def cleaner(*words: str) -> agent.Clean:
    return agent.Clean({}, "EXAMPLE-DESK", home="C:\\Users\\Someone", user="Someone", words=list(words))


class HowAWordCanBeWritten(unittest.TestCase):
    def test_every_usual_spelling_is_taken_out(self) -> None:
        clean = cleaner(NAME, "Zoë", "Ann", "O'Brien", "Müller", "山田太郎")
        for s in ("<Quillby Lanternson> hi", "Quillby%20Lanternson", "Quillby+Lanternson", "Quillby\nLanternson", "Quillby, Lanternson", "Quillby\\Lanternson", "Zo\\u00eb", "Zoe\u0308", "Zoe", "ZOË", "Zo%C3%AB", "x\\nann",
                  "Anns", "Ann's", "<Ann> hi", "O’Brien", "OBrien", "O&#39;Brien", "Mueller", "Muller", "MÜLLER", "M%C3%BCller", "これはQuillby Lanternsonです", "これはAnnです", "山田太郎さん", "ทดสอบAnnทดสอบ", "Ann는"):
            got = clean.text(s)
            self.assertIn("<private>", got, s)
            self.assertNotRegex(got.lower(), "quill|lantern|zo|ann|brien|ller|山田", s)
        for s in ("Annual", "Annex", "Cannot", "banner", "Anna", "Zoey", "<private> and <user> at <secret left out>", "<Lantern> hi"):
            self.assertEqual(clean.text(s), s)

    def test_no_answer_loses_a_part_over_it(self) -> None:
        clean = cleaner("name", "file", "Mueller", "private")
        self.assertEqual(clean.value({"name": 1, "file": 2, "Müller": 3, "Mueller": 4}), {"name": 1, "file": 2, "<private>": 3, "<private> (2)": 4})
        self.assertEqual(clean.text("<private>"), "<private>")


class NothingIsGuessed(Base):
    """A filter over the text as it stands would tell, try by try, what was taken out of it."""

    def setUp(self) -> None:
        for what in ("USER", "LOGNAME"):
            patched = mock.patch.dict(os.environ, {what: "Someone"})
            patched.start()
            self.addCleanup(patched.stop)
        super().setUp()
        private.keep([NAME])
        (self.root / "mods" / "Bramble").rename(self.root / "mods" / "Quillby Lanternson Bramble")
        for p in (self.root / "profiles").rglob("modlist.txt"):
            p.write_bytes(p.read_bytes().replace(b"Bramble", b"Quillby Lanternson Bramble"))
        fx.write(self.root / "mods" / "Quillby Lanternson Bramble" / "SKSE" / "Plugins" / "Quillby Lanternson.ini", "[Main]\nsBy=Quillby Lanternson\n")
        self.api.open(str(self.root), wait=True)
        self.log = self.docs / "My Games" / "Skyrim Special Edition" / "SKSE" / "lantern.log"
        self.text = "a line\nmade by Quillby\nLanternson\nmail %s %s\n%s\n%s\n%s\nthe end\n" % ("x" * 1185, MAIL, EDGE % "BEGIN", "MIIB" + "Ab3" * 20, EDGE % "END")
        fx.write(self.log, self.text)
        data = self.text.encode()
        self.api.chat.give("lantern.txt", len(data), io.BytesIO(data))

    def call(self, what: dict) -> dict:
        return self.api.agent.call({"tool": what["tool"], "args": {k: v for k, v in what.items() if k != "tool"}})

    def both(self, what: dict, key: str) -> None:
        """What is asked for by a part of a hidden name comes out as what is asked for by a part of nothing."""
        for guess in ("uillby", "by lan", "lanternson", "nternso"):
            got, none = (self.call(dict(what, **{key: x}))["text"] for x in (guess, "zzqzz"))
            self.assertEqual(got.lower().replace(guess, "#"), none.lower().replace("zzqzz", "#"), (what, guess))

    def test_no_filter_says_what_was_taken_out(self) -> None:
        game = next(r for r in json.loads(self.tool("game_logs", do="list")["text"])["logs"] if "lantern" in r).split(" | ")[0]
        for what in (dict(tool="given_files", do="read", file="lantern.txt"), dict(tool="game_logs", do="read", log=game), dict(tool="modlist", show="mods"), dict(tool="log", show="log"), dict(tool="log", show="history"),
                     dict(tool="files", do="read", mod="<private> Bramble", file="SKSE/Plugins/<private>.ini"), dict(tool="updates", show="all"), dict(tool="crashes", do="known")):
            self.assertFalse(self.call(what)["error"], (what, self.call(what)["text"][:400]))
            self.both(what, "find")
        for c in string.ascii_lowercase:
            self.assertNotIn("private", self.tool("files", do="find", pattern="SKSE/Plugins/%s*" % c)["text"])
            self.assertNotIn("private", self.tool("files", do="find", pattern="*%s*.ini" % ("lan" + c))["text"])
        for pattern in ("SKSE/Plugins/*.ini", "SKSE/Plugins/<private>.ini", "*<private>*"):
            self.assertIn("<private>.ini", self.tool("files", do="find", pattern=pattern)["text"])
        self.assertNotIn("private", self.tool("modlist", show="mod", name="Quillb")["text"].replace("Quillb", ""))          # nor do the names told as like it
        self.assertIn("<private> Bramble", self.tool("modlist", show="mods", find="bramble")["text"])                       # what can be read can be looked for

    def test_what_goes_over_several_lines_is_taken_out_whole(self) -> None:
        for start in range(1, 9):
            for args in (dict(tool="given_files", do="read", file="lantern.txt"), dict(tool="game_logs", do="read", log="lantern.log")):
                for limit in (1, 20):
                    got = self.call(dict(args, start=start, limit=limit))["text"]
                    for secret in ("Quillby", "Lanternson", "Ab3Ab3", MAIL.split("@")[0]):
                        self.assertNotIn(secret, got)

    def test_what_goes_to_a_site_is_looked_through_to_the_bottom(self) -> None:
        self.api.updating.net = mock.Mock(side_effect=AssertionError("it went out"))
        a = self.api.agent
        for args in ({"do": "plan_add", "rows": [{"do": "add", "name": "x", "source": "github:QuillbyLanternson/lantern"}]}, {"source": "github:<private>/x"}):
            with self.assertRaisesRegex(agent.ToolError, "nothing was looked up"):
                a._leaving("mission", args)
        a._leaving("mission", {"do": "plan_add", "rows": [{"name": NAME, "source": "nexus:123"}]})         # the name stays here


class TheList(Base):
    def test_one_that_cannot_be_looked_at_is_not_gone(self) -> None:
        private.keep([NAME])
        real = Path.stat

        def stat(p, **k):
            if p.name == private.FILE:
                raise PermissionError("no")
            return real(p, **k)
        with mock.patch.object(Path, "stat", stat):
            got = self.tool("status")
        self.assertTrue(got["error"])
        self.assertIn("could not be read", got["text"])

    def test_the_sweep_sees_over_its_own_seams_and_to_a_line_s_end(self) -> None:
        clean = cleaner(NAME)
        for at in (sweep.BLOCK - 1, 2 * sweep.BLOCK - 1):
            lines = ["fine"] * (3 * sweep.BLOCK)
            lines[at:at + 2] = ["by Quillby", "Lanternson"]
            self.assertEqual([r["line"] for r in sweep.find("\n".join(lines), clean)], [at + 1])
        phone = "+" + "39 333 123 4567"
        for before in (10, sweep.LONG - 8, 3 * sweep.LONG):
            self.assertIn("maybe a telephone number", [r["kind"] for r in sweep.maybe("x " * (before // 2) + phone)])


class WhoMayRead(Two):
    def call(self, **more) -> dict:
        return self.api.agent.call({"tool": "status", "args": {}, **more})

    def test_leave_for_one_serves_no_other(self) -> None:
        self.api.settings_set({"name": "agent_on", "value": False})
        self.use("antigravity")
        self.assertIn("Claude Code is not switched on", self.call()["text"])                                # the owner's own window
        self.assertIn("Claude Code is not switched on", self.call(talk="chat", agent="claude")["text"])     # one that was left over
        self.assertFalse(self.call(talk="chat", agent="antigravity")["error"])
        self.assertFalse(self.call(talk="chat")["error"])
        self.use("claude")
        self.api.settings_set({"name": "agent_google", "value": False})
        self.assertTrue(self.call(talk="chat", agent="antigravity")["error"])
        self.assertFalse(self.call()["error"])
        for k in self.kinds:
            self.assertEqual(agents.bridge("chat", k)["env"]["MODTRAP_AGENT"], k)

    def at_the_start(self, kind, what) -> threading.Thread:
        """Does something in the very moment in which a message is being sent."""
        start, t = kind.start, threading.Thread(target=what)

        def slow(*a):
            t.start()
            time.sleep(0.2)
            return start(*a)
        patched = mock.patch.object(kind, "start", slow)
        patched.start()
        self.addCleanup(patched.stop)
        return t

    def test_switched_off_while_it_is_sent_it_is_ended(self) -> None:
        self.use("antigravity")
        for name in ("agent_google", "agent_on"):
            self.api.settings_set({"name": "agent_on", "value": True})
            self.use("antigravity")
            with self.subTest(name):
                kind = self.kinds["antigravity"]
                start = kind.start
                t = self.at_the_start(kind, lambda: self.api.settings_set({"name": name, "value": False}))
                began = time.monotonic()
                self.chat.send("wait")
                t.join()
                self.until(lambda: not self.chat.going)
                self.assertLess(time.monotonic() - began, 15)
                self.assertEqual(self.chat.public()["rows"][-1]["text"], "Stopped.")
                kind.start = start

    def test_a_job_paused_while_a_message_is_sent_stands_still(self) -> None:
        m = self.api.missions
        t = self.at_the_start(self.kinds["claude"], lambda: m.pause("You paused it."))
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_DOES": "wait"}):
            self.api.post("/api/mission/start", {"kind": "convert", "options": {"copy": False}})
        t.join()
        self.until(lambda: not m.talk.going)
        self.assertEqual((m.now["state"], m.now["note"]), ("paused", "You paused it."))
        with mock.patch.object(self.kinds["claude"], "start", side_effect=AssertionError("it was sent")):
            m._tell("go on", None)                                          # one that was on its way when the pause came
        self.assertEqual((m.now["state"], m.now["note"]), ("paused", "You paused it."))

    def test_a_picture_goes_to_the_one_it_was_shown_for(self) -> None:
        give = lambda who: self.chat.give("lamp.png", len(png()), io.BytesIO(png()), True, who)
        see = lambda who: self.api.agent.call({"tool": "given_files", "args": {"do": "see", "file": "lamp.png"}, "talk": "chat", "agent": who})
        give("claude")
        self.use("antigravity")
        self.assertIn("image", see("claude"))
        self.assertIn("was not told that it goes to Google", see("antigravity")["text"])
        with self.assertRaisesRegex(Bad, "give it again"):
            self.chat.send("look", ["lamp.png"])
        give("antigravity")
        self.assertIn("image", see("antigravity"))
        self.assertIn("image", see("claude"))
        self.chat.do("files/delete", {"name": "lamp.png", "given": True})
        give("antigravity")                                                 # another of that name, or the same anew
        self.assertNotIn("image", see("claude"))

    def test_one_that_comes_with_tools_or_goes_elsewhere_is_ended(self) -> None:
        self.use("antigravity")
        for word, said in (("equipped", "came with tools of its own (run_command, write_file)"), ("elsewhere", "went for a tool of its own (call_mcp_tool)")):
            began = time.monotonic()
            rows = self.send(word)
            self.assertIn(said, rows[-1]["text"])
            self.assertLess(time.monotonic() - began, 15)
        self.assertIn("You said", self.send("hello")[-1]["text"])

    def test_both_conversations_learn_of_the_models(self) -> None:
        talk = self.api.missions.talk
        talk.choice["antigravity"] = {"model": "gemini-4-neon", "effort": "xhigh"}
        self.use("antigravity")
        self.until(lambda: self.agent("antigravity")["models"][-1]["id"] == "plain-one")
        self.until(lambda: talk.choice["antigravity"] == {"model": "", "effort": ""})
        self.chat.choice["antigravity"] = {"model": "gone", "effort": "xhigh"}          # and what slipped through is not sent
        self.send("hello")
        self.assertFalse({"--model", "--effort"} & set(self.starts("antigravity")[-1]["args"]))


class WhatIsHandedOver(Two):
    def test_it_is_cleaned_before_it_is_cut_and_its_frame_stays(self) -> None:
        private.keep([NAME, "Owner", "record"])
        edge = chat.HANDED_EACH
        with self.chat._lock:
            self.chat._follow()
            for back in range(4, 24, 4):
                self.chat._add("you", "x" * (edge - len("Owner: ") - back - 1) + " " + NAME, by="claude")
                self.chat._add("claude", "y" * (edge - len("Claude: ") - back - 1) + " " + MAIL, by="claude")
        self.use("antigravity")
        self.send("go on")
        text = self.starts("antigravity")[0]["text"]
        for part in ("Quillby", "Lanternson", MAIL[:6]):
            self.assertNotIn(part, text)
        self.assertIn("| Owner: ", text)
        self.assertTrue(text.startswith("[ModTrap: you take up a conversation"))
        self.assertIn("as a record:", text)

    def test_a_question_and_its_answer_are_handed_over(self) -> None:
        self.send("first")
        asks = self.api.agent.asks
        t = threading.Thread(target=lambda: self.api.agent.call({"tool": "ask_owner", "args": {"question": "Which lamp?", "options": [{"label": "blue"}, {"label": "red"}]}, "talk": "chat", "agent": "claude"}))
        t.start()
        self.until(lambda: asks.waiting("chat"))
        asks.answer(asks.public()[-1]["id"], ["blue"], "the small one")
        t.join()
        self.assertEqual(self.chat.public()["rows"][-1]["text"], "You answered “Which lamp?”: “blue”; the small one")
        self.use("antigravity")
        self.send("go on")
        self.assertIn("asked the owner: “Which lamp?”. They answered: “blue”; the small one)", self.starts("antigravity")[0]["text"])

    def test_a_list_spoilt_in_the_middle_of_an_answer_hangs_nothing(self) -> None:
        private.keep([NAME])
        came = self.chat._came_to

        def spoilt(*a):
            (self.dir / "home" / private.FILE).write_text("{ broken", encoding="utf-8")
            return came(*a)
        with mock.patch.object(self.chat, "_came_to", spoilt):
            self.chat.send("silent now")
            self.until(lambda: not self.chat.going)
        self.assertIn("could not be read", self.chat.rows[-1]["text"])
        private.keep([NAME])
        self.assertIn("You said", self.send("hello")[-1]["text"])


class WhatAJobIsTold(Two):
    def setUp(self) -> None:
        super().setUp()
        self.m = self.api.missions
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_DOES": "wait"}):
            self.api.post("/api/mission/start", {"kind": "convert", "options": {"copy": False}})
        self.until(lambda: self.m.talk.going)
        self.api.post("/api/mission/say", {"text": "mind the lamp"})
        self.assertEqual(len(self.m.inbox), 1)
        self.m.pause("You paused it.")
        self.until(lambda: not self.m.talk.going)

    def go_on(self) -> None:
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_DOES": "plain", "FAKE_AGY_DOES": "limit"}), mock.patch.object(self.m, "turned") as turned:       # one message, and no going on
            self.api.post("/api/mission/on", {})
            self.until(lambda: turned.called)

    def test_it_is_not_lost_when_the_next_start_fails(self) -> None:
        kind = self.kinds["claude"]
        find, kind.find = kind.find, lambda: ([], "it is gone")
        kind.found(True)
        self.api.post("/api/mission/on", {})
        self.assertEqual((self.m.now["state"], self.m.now["note"]), ("paused", "it is gone"))
        kind.find = find
        kind.found(True)
        self.go_on()
        texts = [x["text"] for x in self.starts("claude")]
        self.assertEqual(sum("mind the lamp" in t for t in texts), 1, texts)
        self.assertIn("Owner: mind the lamp", next(t for t in texts if "mind the lamp" in t))

    def test_it_is_told_once_to_another_agent(self) -> None:
        self.m.talk.do("connect", {"agent": "antigravity"})
        self.go_on()
        text = self.starts("antigravity")[0]["text"]
        self.assertEqual(text.count("mind the lamp"), 1)
        self.assertIn("The owner said meanwhile:\nmind the lamp", text)

    def test_it_outlives_modtrap(self) -> None:
        self.m.talk._keep()
        talk = mission.Talk(self.api, self.api.agent, self.m)
        talk.take(False)
        mine = next(r for r in talk.rows if r["who"] == "you" and r["text"] == "mind the lamp")
        self.assertTrue(mine.get("unheard"))
        self.assertNotIn("queued", mine)


if __name__ == "__main__":
    unittest.main()
