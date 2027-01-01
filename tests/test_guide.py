"""The User guide (MT123): its words are held to the page it speaks of, so that a page or a button that moves or gets
another name fails here until the guide says so too."""

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from modtrap import agents, chat, server

PAGE = Path(server.PAGE_DIR)
STRING = r'"((?:[^"\\]|\\.)*)"'


class TheGuide(unittest.TestCase):
    def setUp(self) -> None:
        self.js = (PAGE / "guide.js").read_text(encoding="utf-8")
        self.html = (PAGE / "index.html").read_text(encoding="utf-8")
        self.words = self.js[self.js.index("const GUIDE_WHAT = ["):self.js.index("// --- a guide on the page")]
        self.places = dict(re.findall(r'(\w+): \["(\w*)", "[^"]+"', self.js[self.js.index("const GUIDE_PLACES"):self.js.index("// --- the words of a guide")]))
        self.selectors = dict(re.findall(r'(\w+): \["\w*", "([^"]+)"', self.js[self.js.index("const GUIDE_PLACES"):self.js.index("// --- the words of a guide")]))
        self.guides = re.findall(r'\{ id: "(\w+)", name:', self.words)
        self.texts = re.findall(STRING, self.words)
        # Every other word of ModTrap: the page, its other scripts, and what the program itself says.
        self.rest = self.html + "".join((PAGE / n).read_text(encoding="utf-8") for n in server.PAGE_JS if n != "guide.js") + "".join(p.read_text(encoding="utf-8") for p in PAGE.parent.glob("*.py"))

    def pages(self) -> list[str]:
        return re.findall(r'data-tab="(\w+)"', self.html[self.html.index('<nav id="tabs"'):self.html.index("</nav>")])

    def test_every_page_has_its_place_in_a_guide(self) -> None:
        self.assertEqual(set(self.places.values()) - {""} - set(self.pages()), set())
        named = set(re.findall(r'\["(\w+)", \[\[', self.words)) | {self.places[k] for k in re.findall(r'\]\((\w+)\)', self.words) + re.findall(r'go: "(\w+)"', self.words) if k in self.places}
        # Home tells what it is by itself, and the guide need not explain itself.
        self.assertEqual(set(self.pages()) - named - {"home", "guide"}, set())

    def test_every_place_is_on_the_page(self) -> None:
        for key, sel in self.selectors.items():
            for one in sel.split(", "):
                for ident in re.findall(r"#([\w-]+)", one):
                    if ident.startswith("set-"):
                        self.assertRegex(self.rest, r'\["%s", "' % ident[4:], key)               # a setting's own row
                    else:
                        self.assertIn('id="%s"' % ident, self.html, key)
                for cls in re.findall(r"\.([\w-]+)", one):
                    self.assertRegex(self.rest, r'class(?:="|: ")[^"]*\b%s\b' % re.escape(cls), key)
        used = set(re.findall(r'\]\((\w+)\)', self.words) + re.findall(r'go: "(\w+)"', self.words))
        self.assertEqual(set(self.places) - used, set())

    def test_every_link_leads_somewhere(self) -> None:
        for to in re.findall(r"\]\(([^)]+)\)", self.words) + re.findall(r'go: "([^"]+)"', self.words):
            if to.startswith("guide:"):
                self.assertIn(to[6:], self.guides)
            else:
                self.assertTrue(to in self.places or to in chat.GUIDE, to)
        self.assertEqual(set(self.guides), {"start"} | set(re.findall(r'^  \["(\w+)", "\w+", "', self.words, re.M)))

    def test_the_buttons_have_the_names_they_have_on_the_page(self) -> None:
        named = {m for t in self.texts for m in re.findall(r"\{([^{}]+)\}", t)}
        self.assertGreater(len(named), 30)
        self.assertEqual({n for n in named if n not in self.rest}, set())
        drawn = {re.search(STRING, x)[1] for x in re.findall(r'\["btn", \d+, [\d.]+, ("[^"]+")', self.words)}
        self.assertEqual({n for n in drawn if n not in self.rest} - {"Authorise", "Slow download"}, set())          # those two are other sites' own
        for said in ("Claude Code was not found", "Claude Code is not signed in on this PC", "Antigravity is not signed in on this PC", "(agy) was not found on this PC", "Anthropic did not answer", "could not reach ModTrap's tools", "Get what the mod needs", "Another modlist's MO2 is open", "ModTrap is not answering", "The probe has not been run on this modlist yet"):
            self.assertIn("“" + said + "”", self.words)
            self.assertTrue(said in self.rest or said[0].lower() + said[1:] in self.rest, said)

    def test_the_steps_are_counted_through_and_the_pictures_name_steps_that_are_there(self) -> None:
        for body in re.split(r'\n  \{ id: "', self.words)[1:]:
            part, count = body.split("picture:")[0][:12], 0
            for chunk in re.split(r"(?=\bsteps: \[)", body)[1:]:
                # what stands before this part's steps says from where it is counted
                before = body[:body.index(chunk)]
                start = re.search(r"from: (\d+), $", before)
                self.assertEqual(int(start[1]) if start else 1, count + 1, part)
                count += len(re.findall(r'\bname: "', re.split(r"\n      \{ title:|\n    parts:", chunk)[0]))
            flow = re.search(r"\n    flow: \[(.*?)\n    \],", body, re.S)
            count += len(re.findall(r'name: "', flow[1])) if flow else 0
            picture = body[body.index("picture:"):body.index("legend:")]
            numbers = {int(n) for m in re.findall(r'\], \[((?:"\d", )*"\d")\]\]', picture) for n in re.findall(r"\d", m)}
            self.assertTrue(numbers, part)
            self.assertLessEqual(max(numbers), count, part)

    def test_it_asks_nothing_by_a_clock_and_writes_no_markup(self) -> None:
        self.assertNotRegex(self.js, r"setInterval|setTimeout|innerHTML|insertAdjacent|https?://")
        self.assertIn('try { const got = await api("/api/chat/setup", { agent: id });', self.js)          # at a press only
        self.assertEqual(self.js.count("/api/chat/setup"), 1)

    def test_it_can_be_read_before_a_modlist_is_open(self) -> None:
        app = (PAGE / "app.js").read_text(encoding="utf-8")
        self.assertIn('t.hidden = !(guide.alone && t.id === "tab-guide")', app)
        self.assertIn("if (guide.alone && (ready || s.status === \"reading\")) guideAlone(false);", app)
        self.assertIn('id="guide-read"', self.html[self.html.index('id="welcome"'):self.html.index('id="reading"')])


class TheCheck(unittest.TestCase):
    """What the Chat guide's check asks Claude Code, and what it takes from the answer."""

    def setUp(self) -> None:
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(agents, "work_folder", lambda: self.dir))

    def says(self, text: str, code: int = 0) -> list[str]:
        f = self.dir / "says.py"
        f.write_text("import sys\nassert sys.argv[1:] == ['auth', 'status']\nsys.stdout.write(%r)\nsys.exit(%d)\n" % (text, code), encoding="utf-8")
        return [sys.executable, str(f)]

    def test_only_yes_or_no_is_taken(self) -> None:
        self.assertIs(agents.signed_in(self.says(json.dumps({"loggedIn": True, "account": "invented"}))), True)
        self.assertIs(agents.signed_in(self.says(json.dumps({"loggedIn": False}), 1)), False)
        for odd in ("", "error: unknown command 'auth'", "[]", '{"loggedIn": "invented"}', "{}"):
            self.assertIsNone(agents.signed_in(self.says(odd, 1)), odd)
        self.assertIsNone(agents.signed_in([str(self.dir / "not-there")]))
        with mock.patch.object(agents, "STATUS_WAIT", .2):
            f = self.dir / "slow.py"
            f.write_text("import time\ntime.sleep(20)\n", encoding="utf-8")
            self.assertIsNone(agents.signed_in([sys.executable, str(f)]))

    def test_antigravity_tells_by_how_it_ends(self) -> None:
        f = self.dir / "agy.py"
        for code, want in ((0, True), (1, False), (2, None)):
            f.write_text("import sys\nassert sys.argv[1:] == ['login', '--status']\nprint('someone invented')\nsys.exit(%d)\n" % code, encoding="utf-8")
            self.assertIs(agents.agy_signed_in([sys.executable, str(f)]), want)
        self.assertIsNone(agents.agy_signed_in([str(self.dir / "not-there")]))

    def test_the_answer_to_the_page(self) -> None:
        with mock.patch.dict(os.environ, {"MODTRAP_HOME": str(self.dir)}):
            c = chat.Chat(mock.Mock(), mock.Mock(kinds=agents.make()))
            for who in ("claude", "antigravity"):
                k = c.agents[who]
                k.find, k.asker = lambda: (["it"], ""), lambda cmd: cmd == ["it"]
                self.assertEqual(c.do("setup", {"agent": who}), ({"found": True, "why": "", "signed": True}, None))
                k.find = lambda: ([], "not here")
                self.assertEqual(c.do("setup", {"agent": who}), ({"found": False, "why": "not here", "signed": None}, None))
            with self.assertRaises(server.Bad):
                c.do("setup", {"agent": "another"})

    def test_what_is_typed_is_the_makers_own(self) -> None:
        g = chat.GUIDE
        self.assertEqual(sorted(g), ["about", "agy_about", "agy_config", "agy_install", "agy_login", "agy_terms", "install", "login"])
        self.assertRegex(g["install"], r"^irm https://claude\.ai/install\.ps1 \| iex$")
        self.assertTrue(g["about"].startswith("https://code.claude.com/docs/"))


if __name__ == "__main__":
    unittest.main()
