import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from modtrap import api, dryrun, instance, logbook, model
from modtrap.server import Bad
from tests import _fixtures as fx

FAKE = str(Path(__file__).with_name("fake_xedit.py"))


def fake_chain(*steps):
    """The chain the script writes for an element: its steps from the element up to its record."""
    return "\x1e".join("\x1f".join(str(x) for x in st) for st in steps)


def fake_launcher(extra=()):
    def start(cmd, cwd):
        return subprocess.Popen([sys.executable, FAKE, *cmd[1:], *extra], cwd=cwd)
    return start


class DryRunTests(unittest.TestCase):
    def setUp(self):
        logbook.set_console(False)
        logbook.clear()
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["MODTRAP_HOME"] = str(Path(self.tmp.name) / "home")
        self.root = fx.small_list(Path(self.tmp.name) / "Example List")
        fx.write(self.root / "ModOrganizer.exe", b"not a real program")
        self.m = model.build(instance.load(self.root))

    def tearDown(self):
        os.environ.pop("MODTRAP_HOME", None)
        self.tmp.cleanup()
        logbook.set_console(True)

    def snapshot(self):
        return sorted((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in self.root.rglob("*"))

    def test_plan(self):
        p = dryrun.plan(self.m, ["Bramble"])
        self.assertEqual(p.trapped, ["Bramble.esp"])
        self.assertEqual(p.dependants, ["Lantern.esp", "BrambleLanternPatch.esp", "Collection - Bramble.esp",
                                        "Generated.esp"])
        # The dependants and every master under them, in load order, and nothing else.
        self.assertEqual(p.load, ["Skyrim.esm", "Update.esm", "Bramble.esp", "Lantern.esp", "Quill.esp",
                                  "BrambleLanternPatch.esp", "Collection - Bramble.esp", "Generated.esp"])
        self.assertEqual((p.tool, p.profile), ("xEdit", "Default"))

    def test_plan_refusals(self):
        for mods, word in ((["Nobody"], "not a mod"), (["Old Lantern"], "disabled"), (["Tool Output"], "nothing depends"),
                           ([], "tick")):
            with self.subTest(mods=mods):
                with self.assertRaises(dryrun.Refused) as c:
                    dryrun.plan(self.m, mods)
                self.assertIn(word, str(c.exception))

    def test_command_and_job_files(self):
        p = dryrun.plan(self.m, ["Bramble"])
        job_dir = dryrun.new_job_dir()
        manifest = dryrun.prepare(self.m, p, job_dir)
        cmd = dryrun.command(p, job_dir)
        self.assertEqual(cmd[1:6], ["-p", "Default", "run", "-e", "-a"])
        self.assertEqual(cmd[-1], "xEdit")
        for part in ("-sse", '-script:"', '-P:"', "-nobuildrefs", '-B:"', '-R:"'):
            self.assertIn(part, cmd[6])
        # Where MO2 puts the modlist's files: without it xEdit looks the game up in the registry (XE01§11).
        self.assertIn('-D:"%s"' % (self.root / "Game" / "Data"), cmd[6])
        self.assertNotIn("-auto", cmd[6])                           # neither switch does anything with a script
        raw = (job_dir / "script" / "modtrap-job.txt").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))             # so that xEdit reads it as UTF-8
        job = raw.decode("utf-8-sig")
        self.assertIn("mode=report", job)
        self.assertIn("trap.0=Bramble.esp", job)
        self.assertIn("dep.3=Generated.esp", job)
        # xEdit's plugin list: the game's own plugins are not listed, the rest are starred, in load order.
        self.assertEqual((job_dir / "plugins.txt").read_bytes().decode().split(),
                         ["*Bramble.esp", "*Lantern.esp", "*Quill.esp", "*BrambleLanternPatch.esp",
                          "*Collection", "-", "Bramble.esp", "*Generated.esp"])
        self.assertEqual([f["name"] for f in manifest["dependants"]], p.dependants)
        self.assertEqual((job_dir / "safe" / "Lantern.esp").read_bytes(),
                         (self.root / "mods" / "Lantern" / "Lantern.esp").read_bytes())
        self.assertTrue((job_dir / "script" / "ModTrap.pas").is_file())

    def test_the_executables_own_arguments_are_carried_over(self):
        """MO2's -a replaces an executable's arguments, so what the modlist set for its xEdit must come along:
        its data folder above all. What would put xEdit into another mode, or clash with ModTrap's own, does not."""
        j = Path("C:/Work/job")
        own = '-D:"C:\\Modlists\\Example List\\Stock Game\\Data" -IgnoreESL -quickautoclean -autoexit -P:"other.txt" "Loose.esp" -cp:utf-8'
        got = dryrun.arguments(j, "ModTrap.pas", own, "C:\\Somewhere Else\\Data")
        parts = dryrun.split_arguments(got)
        self.assertEqual(parts[:3], ['-D:"C:\\Modlists\\Example List\\Stock Game\\Data"', "-IgnoreESL", "-cp:utf-8"])
        self.assertEqual([x for x in parts if dryrun.switch_name(x) == "d"], parts[:1])      # theirs, and only theirs
        self.assertEqual(len([x for x in parts if dryrun.switch_name(x) == "p"]), 1)
        for gone in ("quickautoclean", "autoexit", "Loose.esp", "other.txt"):
            self.assertNotIn(gone, got)
        # None of their own: MO2's game folder is named, without a closing slash before the quote.
        got = dryrun.arguments(j, "ModTrap.pas", "", "C:\\Modlists\\Example List\\Stock Game\\Data\\")
        self.assertIn('-D:"C:\\Modlists\\Example List\\Stock Game\\Data" ', got)
        self.assertEqual(dryrun.split_arguments('-x "a b" -D:"c d\\e"  y'), ["-x", '"a b"', '-D:"c d\\e"', "y"])
        self.assertEqual([dryrun.switch_name(x) for x in ("-D:x", "/IgnoreESL", "-cp=1", "plain", "")], ["d", "ignoreesl", "cp", "", ""])

    def test_of_several_entries_for_xedit_the_plain_one_is_taken(self):
        ini = self.root / "ModOrganizer.ini"
        text = ini.read_bytes().decode()
        head = text.split("[customExecutables]")[0]
        exe = (self.root / "tools/SSEEdit/SSEEdit64.exe").as_posix()
        ini.write_bytes((head + "[customExecutables]\r\nsize=3\r\n"
                         "1\\title=xEdit QAC\r\n1\\binary=%s\r\n1\\arguments=-quickautoclean\r\n1\\workingDirectory=\r\n"
                         "2\\title=xEdit64\r\n2\\binary=%s\r\n2\\arguments=-IgnoreESL\r\n2\\workingDirectory=\r\n"
                         "3\\title=xEdit VQSC\r\n3\\binary=%s\r\n3\\arguments=-vqsc\r\n3\\workingDirectory=\r\n" % (exe, exe, exe)).encode())
        p = dryrun.plan(model.build(instance.load(self.root)), ["Bramble"])
        self.assertEqual((p.tool, p.tool_args), ("xEdit64", "-IgnoreESL"))

    def test_xedit_is_closed_after_the_script_and_ended_if_it_stays(self):
        """It stays open after a script (XE01§11): asked to close; ended if it does not go."""
        calls = []
        alive = {"n": 3}

        def running(image):
            alive["n"] -= 1
            return alive["n"] > 0

        dryrun.close_xedit("SSEEdit64.exe", running, lambda image, force: calls.append((image, force)), poll=0.01, grace=5)
        self.assertEqual(calls, [("SSEEdit64.exe", False)])                 # it went when asked
        calls.clear()
        dryrun.close_xedit("SSEEdit64.exe", lambda image: True, lambda image, force: calls.append((image, force)), poll=0.01, grace=0.2)
        self.assertEqual(calls, [("SSEEdit64.exe", False), ("SSEEdit64.exe", True)])
        calls.clear()
        dryrun.close_xedit("SSEEdit64.exe", lambda image: False, lambda image, force: calls.append((image, force)))
        self.assertEqual(calls, [])                                         # already gone
        dryrun.close_xedit("SSEEdit64.exe", lambda image: None, lambda image, force: calls.append((image, force)))
        self.assertEqual(calls, [("SSEEdit64.exe", False)])                 # cannot be watched: asked once

    def test_a_mo2_started_for_the_run_that_stops_at_a_message_is_asked_to_close(self):
        """A plugin of MO2 failing at the end of a command-line run leaves MO2 showing a message (MO01§9)."""
        calls = []
        state = {"xedit": True, "mo2": True}

        def running(image):
            return state["mo2"] if image == dryrun.MO2_EXE else state["xedit"]

        def closer(image, force):
            calls.append((image, force))
            if image == "SSEEdit64.exe":
                state["xedit"] = False

        dryrun.close_xedit("SSEEdit64.exe", running, closer, poll=0.01, mo2_was_running=False, mo2_grace=0.1)
        self.assertEqual(calls, [("SSEEdit64.exe", False), (dryrun.MO2_EXE, False)])       # asked; never ended
        calls.clear()
        state.update(xedit=True, mo2=True)
        dryrun.close_xedit("SSEEdit64.exe", running, closer, poll=0.01, mo2_was_running=True, mo2_grace=0.1)
        self.assertEqual(calls, [("SSEEdit64.exe", False)])                                # the owner's own MO2: left alone
        calls.clear()
        state.update(xedit=True, mo2=False)
        dryrun.close_xedit("SSEEdit64.exe", running, closer, poll=0.01, mo2_was_running=False, mo2_grace=0.1)
        self.assertEqual(calls, [("SSEEdit64.exe", False)])                                # it closed by itself
        # Its message is closed the moment it shows, and MO2 then goes by itself: no need to ask MO2 to close.
        calls.clear()
        state.update(xedit=True, mo2=True)

        def dismiss(image):
            calls.append(("message", image))
            state["mo2"] = False
            return True

        dryrun.close_xedit("SSEEdit64.exe", running, closer, poll=0.01, mo2_was_running=False, mo2_grace=2, dismiss=dismiss)
        self.assertEqual(calls, [("SSEEdit64.exe", False), ("message", dryrun.MO2_EXE)])

    def test_xedit_loading_none_of_the_plugins_is_a_failure_that_says_where_it_looked(self):
        job = self.run_job(tool="absent")
        self.assertEqual(job.state, "failed")
        self.assertIn("did not load", job.message)
        self.assertIn("Elsewhere", job.message)                             # the folder xEdit read
        self.assertIn("Bramble.esp", job.message)

    def run_job(self, extra=(), tool=None):
        p = dryrun.plan(self.m, ["Bramble"])
        if tool:
            p.tool = tool
        job = dryrun.Job(self.m, p, dryrun.new_job_dir(), launcher=fake_launcher(extra), running=lambda image: None,
                         poll=0.05)
        job.start()
        job.join(20)
        return job

    def test_every_plugin_of_a_ticked_mod_is_loaded_not_only_the_ones_a_dependant_names(self):
        """MT98, WHY§167: a patch of the mod's own that nothing depends on still holds the versions of records a
        merged patch carries on. Not loaded, the script could not see that, and left to the owner what was the
        mod's own patch. One whose master is not there is left out and said, and stops nothing."""
        from modtrap import plugin
        b = plugin.build
        fx.write(self.root / "mods" / "Bramble" / "Bramble - Inn Patch.esp", b(("Skyrim.esm", "Bramble.esp", "Collection - Quill.esp")))
        fx.write(self.root / "mods" / "Bramble" / "Bramble - Gone Patch.esp", b(("Skyrim.esm", "Bramble.esp", "Nowhere.esp")))
        pdir = self.root / "profiles" / "Default"
        for n in ("loadorder.txt", "plugins.txt"):
            star = b"*" if n == "plugins.txt" else b""
            (pdir / n).write_bytes((pdir / n).read_bytes() + star + b"Bramble - Inn Patch.esp\r\n" + b"Bramble - Gone Patch.esp\r\n")
        m = model.build(instance.load(self.root))
        before = dryrun.plan(self.m, ["Bramble"])
        p = dryrun.plan(m, ["Bramble"])
        self.assertEqual(before.trapped, ["Bramble.esp"])
        self.assertEqual(p.trapped, ["Bramble.esp", "Bramble - Inn Patch.esp"])
        self.assertEqual(p.dependants, before.dependants)                         # the mod's own patch is no dependant
        self.assertEqual([n for n in p.load if n not in before.load], ["Collection - Quill.esp", "Bramble - Inn Patch.esp"])   # with the master it needs
        self.assertIn("Bramble - Gone Patch.esp, a plugin of a ticked mod, is not read: it needs Nowhere.esp, which no enabled mod provides", p.warnings)

    def test_a_run_reads_reports_and_changes_nothing(self):
        before = self.snapshot()
        job = self.run_job()
        self.assertEqual((job.state, job.unchanged), ("done", True), job.message)
        self.assertEqual(before, self.snapshot())                    # nothing in the instance was touched
        r = job.result
        self.assertEqual([f["name"] for f in r["files"]], job.plan.dependants)
        lantern = r["files"][0]
        self.assertEqual((lantern["own"], lantern["entries"], lantern["needs_you"], lantern["reading"]),
                         (1, 1, 1, "needs you"))
        # MT95, WHY§164: what it is that needs the owner is counted by kind of record, part and reason, and said.
        self.assertEqual(lantern["needs_kinds"], [{"signature": "NPC_", "part": "RNAM - Race", "why": "a single value this plugin sets itself", "records": 1}])
        self.assertEqual(dryrun.needs_words(lantern["needs_kinds"]), "1 NPC_ in “RNAM - Race” (a single value this plugin sets itself)")
        self.assertIn("what needs you in it: 1 NPC_ in “RNAM - Race”", "\n".join(x["text"] for x in logbook.lines_after(0)[0]))
        gen = r["files"][3]
        self.assertEqual((gen["own"], gen["entries"], gen["needs_you"], gen["reading"]), (1, 1, 0, "can be demastered"))
        self.assertEqual([i["would"] for i in gen["items"]], ["record", "entry"])
        self.assertTrue((job.dir / "result.json").is_file())
        self.assertIn("xEdit: finished", " ".join(ln["text"] for ln in logbook.lines_after(0)[0]))
        # The script is asked what the trapped plugin and the patches made for it really change (XE01§18), and the
        # result keeps what it told: the tools are judged from that (WHY§66).
        asked = (job.dir / "script" / "modtrap-job.txt").read_text(encoding="utf-8-sig")
        self.assertIn("touch.count=3\ntouch.0=Bramble.esp\ntouch.1=BrambleLanternPatch.esp\n"
                      "touch.2=Collection - Bramble.esp", asked.replace("\r\n", "\n"))
        self.assertEqual(r["touched"], {
            "Bramble.esp": [{"form": "00012345", "kind": "FLST", "owner": "Skyrim.esm", "fields": ["LNAM"]}],
            "BrambleLanternPatch.esp": [], "Collection - Bramble.esp": []})
        # A record it changes where other plugins say the same is counted, but is no stake (XE01§19, WHY§69).
        self.assertEqual(r["changes"], {"Bramble.esp": 2, "BrambleLanternPatch.esp": 0, "Collection - Bramble.esp": 0})
        self.assertIn("made.count=1\nmade.0=Generated.esp", asked.replace("\r\n", "\n"))
        self.assertEqual(json.loads((job.dir / "result.json").read_text(encoding="utf-8"))["touched"], r["touched"])

    def test_xedit_closing_early_is_a_failure_that_says_so(self):
        p = dryrun.plan(self.m, ["Bramble"])
        p.tool = "crash"
        looks = []

        def seen_then_gone(image):                                   # xEdit is there for a moment, then gone
            looks.append(image)
            return 1 < len(looks) <= 3                               # not before the start (that would be someone else's)
        job = dryrun.Job(self.m, p, dryrun.new_job_dir(), launcher=fake_launcher(), running=seen_then_gone, poll=0.05)
        never = dryrun.Job(self.m, p, dryrun.new_job_dir(), launcher=fake_launcher(), running=lambda image: False, poll=0.05)
        orig, grace = dryrun.time.time, dryrun.GONE_GRACE
        try:
            dryrun.time.time = lambda: orig() + 60                   # past the grace for a slow start
            dryrun.GONE_GRACE = 0.2
            job.start()
            job.join(30)
            self.assertEqual(job.state, "failed")
            self.assertIn("closed before the script finished", job.message)
            # WHY§162: a command MO2 took, with no xEdit ever seen, is "did not start", not "closed".
            never.start()
            never.join(30)
            self.assertEqual(never.state, "failed")
            self.assertIn("xEdit did not start: MO2 took the command and no xEdit was seen", never.message)
        finally:
            dryrun.time.time, dryrun.GONE_GRACE = orig, grace
        self.assertIn("xEdit left no log of its own", " ".join(ln["text"] for ln in logbook.lines_after(0)[0]))

    def test_a_changed_dependant_is_caught(self):
        job = self.run_job(extra=[str(self.root / "mods" / "Lantern" / "Lantern.esp")], tool="touch")
        self.assertEqual((job.state, job.unchanged), ("failed", False))
        self.assertIn("Lantern.esp", job.message)
        self.assertIn("safe folder", job.message)

    def test_through_the_api(self):
        a = api.Api()
        a.launcher, a.running, a.poll = fake_launcher(), (lambda image: None), 0.05
        a.open(str(self.root), wait=True)
        plan = a.dry_plan({"mods": ["Bramble"]})
        self.assertEqual((plan["load"], plan["tool_file"]), (8, "SSEEdit64.exe"))
        with self.assertRaises(Bad):
            a.dry_plan({"mods": ["Tool Output"]})
        a.dry_start({"mods": ["Bramble"]})
        a.job.join(20)
        state = a.job_state()["job"]
        self.assertEqual(state["state"], "done", state["message"])
        json.dumps(state)                                             # the page gets it as JSON
        # WHY§159: what the page asks for at every round holds no result; the result comes once, without the records,
        # and a dependant's records when its line is opened.
        self.assertEqual((state["has_result"], "result" in state), (True, False))
        self.assertLess(len(json.dumps(state)), 4000)
        res = a.job_result()
        files = res["result"]["files"]
        self.assertEqual((res["id"], len(files), [f for f in files if "items" in f]), (state["id"], len(a.job.result["files"]), []))
        self.assertEqual([f["item_count"] for f in files], [len(f["items"]) for f in a.job.result["files"]])
        some = next(f for f in files if f["item_count"])
        one = a.job_file(some["name"])
        self.assertEqual((one["name"], one["count"], len(one["items"])), (some["name"], some["item_count"], some["item_count"]))
        self.assertIn("signature", one["items"][0])
        limit, api.Api.JOB_ITEMS = api.Api.JOB_ITEMS, 1
        try:
            self.assertEqual((len(a.job_file(some["name"])["items"]), a.job_file(some["name"])["count"]), (1, some["item_count"]))
        finally:
            api.Api.JOB_ITEMS = limit
        with self.assertRaises(Bad):
            a.job_file("Nobody.esp")
        text = " ".join(ln["text"] for ln in logbook.lines_after(0)[0])
        self.assertIn("-script:'<job>", text)
        self.assertNotIn(self.tmp.name, text)                         # every path in the log is masked


class ReportTests(unittest.TestCase):
    def test_reading_of_a_file(self):
        ch = lambda *steps: "\x1e".join("\x1f".join(str(x) for x in st) for st in steps)   # noqa: E731
        alias = ch(("ALFR - Forced Reference", "etSubRecord", "dtFormID", 0, 3), ("Alias", "etSubRecordStruct", "dtStruct", 6, 1),
                   ("Aliases", "etSubRecordArray", "dtSubRecordArray", 3, 12))
        text = "\r\n".join([
            "H\tmodtrap-report/2\treport\t1", "F\tPatch.esp\t2\tSkyrim.esm,Bad.esp",
            "R\tPatch.esp\tMISC\t05000801\tBad.esp\t1\tA", "R\tPatch.esp\tMISC\t05000802\tBad.esp\t1\tB",
            "D\tPatch.esp\t2\t2", "F\tOther.esp\t9\tSkyrim.esm,Bad.esp",
            "R\tOther.esp\tQUST\t00011111\tSkyrim.esm\t0\tQ",
            "E\tOther.esp\t00011111\tQUST \\ Aliases \\ Alias \\ ALFR\tBad.esp\t05000801\t" + alias,
            "D\tOther.esp\t9\t1", "U\tOther.esp", "X\tok\t"])
        r = dryrun.parse_report(text)
        self.assertEqual([(f["name"], f["reading"]) for f in r["files"]],
                         [("Patch.esp", "patch only"), ("Other.esp", "needs you")])   # an alias list is not a safe list
        self.assertEqual((r["end"], r["held_changed"]), ("ok", ["Other.esp"]))
        e = r["files"][1]["items"][0]["elements"][0]
        self.assertEqual((e["kind"], e["entry"], e["array"], e["array_length"]), ("entry", "Alias", "Aliases", 3))

    def test_a_patch_named_for_the_mod_is_switched_off_whatever_it_holds(self):
        # Invented names. A patch says in its name what it is for: the mod's or the plugin's whole name, or their
        # initials as a word of its own (WHY§52).
        for name in ("Inn - Thorn Hedge Addon Patch.esp", "ThornHedgeAddon - Inn.esp", "THA_Inn.esp",
                     "Inn - THA patch.esp", "Inns Wear Hats - THA Patch.esp"):
            self.assertTrue(dryrun.named_for(name, ["ThornHedgeAddon.esp"], ["Thorn Hedge Add-On"]), name)
        for name in ("Big Patch - Gameplay.esp", "Thatch.esp", "Hedge Inn.esp", "PG_1.esp"):
            self.assertFalse(dryrun.named_for(name, ["ThornHedgeAddon.esp"], ["Thorn Hedge Add-On"]), name)
        self.assertFalse(dryrun.named_for("A - B.esp", ["B.esp"], ["B"]))          # too short a name to go by

        def report(name, masters):
            return "\r\n".join(["H\tmodtrap-report/3\treport\t1", "F\t%s\t9\t%s" % (name, ",".join(masters)),
                                 "R\t%s\tNPC_\t00054321\tSkyrim.esm\t0\tInventedPerson" % name,
                                 "E\t%s\t00054321\tNPC_ \\ RNAM - Race\tThornHedgeAddon.esp\t05000802\t%s" % (
                                     name, fake_chain(("RNAM - Race", "etSubRecord", "dtFormID", 0, 9))),
                                 "D\t%s\t9\t1" % name, "X\tok\t"])

        def read(name, masters):
            return dryrun.parse_report(report(name, masters), ["ThornHedgeAddon.esp"], ["Thorn Hedge Add-On"],
                                       ["Skyrim.esm", "Update.esm"])["files"][0]

        few = ["Skyrim.esm", "Update.esm", "Inn.esp", "ThornHedgeAddon.esp"]
        f = read("Inn - THA Patch.esp", few)
        self.assertEqual((f["reading"], f["why"], f["made_for"]), ("patch only", "named for the mod", True))
        # The same name on a plugin with many masters is one of the list's big patches: it is not switched off.
        f = read("Everything - THA Merge.esp", few + ["One.esp", "Two.esp", "Three.esp"])
        self.assertEqual((f["reading"], f["made_for"]), ("needs you", False))
        # And few masters without the name is a plugin that must go on working.
        self.assertEqual(read("Inn Overhaul.esp", few)["reading"], "needs you")
        # Without the trapped names (an old report read again) nothing is guessed.
        self.assertEqual(dryrun.parse_report(report("Inn - THA Patch.esp", few))["files"][0]["reading"], "needs you")

    def test_a_part_only_carried_on_from_the_mod_is_put_back(self):
        """MT4's case C (WHY§55). Invented names. Big Patch and Late Patch are two of a list's big patch files;
        "Inn - Bramble Patch" is a patch for the mod, and is switched off."""
        cond = lambda f, form, i, n: "E\t%s\t%s\tINFO \\ Conditions \\ Condition \\ CTDA \\ Parameter #1\tBramble.esp\t05000802\t%s" % (   # noqa: E731
            f, form, fake_chain(("Parameter #1", "etValue", "dtInteger", 0, 3), ("CTDA", "etSubRecord", "dtStruct", 9, 0),
                                ("Condition", "etSubRecordStruct", "dtStruct", 1, i), ("Conditions", "etSubRecordArray", "dtSubRecordArray", n, 4)))
        field = lambda f, form: "E\t%s\t%s\tINFO \\ PNAM - Previous INFO\tBramble.esp\t05000803\t%s" % (   # noqa: E731
            f, form, fake_chain(("PNAM - Previous INFO", "etSubRecord", "dtFormID", 0, 6)))
        rec = lambda f, form: "R\t%s\tINFO\t%s\tSkyrim.esm\t0\t" % (f, form)   # noqa: E731
        conds = lambda f, form, same, prev, state: "C\t%s\t%s\tConditions\tetSubRecordArray\t%s\t%s\t%s\t1\t0" % (f, form, same, prev, state)   # noqa: E731
        prev = lambda f, form, same, prev, state: "C\t%s\t%s\tPNAM - Previous INFO\tetSubRecord\t%s\t%s\t%s\t0\t0" % (f, form, same, prev, state)   # noqa: E731
        entry = lambda f, form, i, src, breaks: "G\t%s\t%s\tConditions\t%d\t%s\t%s" % (f, form, i, src, breaks)   # noqa: E731
        big, late, inn = "Big Patch.esp", "Late Patch.esp", "Inn - Bramble Patch.esp"
        many = "Skyrim.esm,Fixes.esp,Bramble.esp,One.esp,Two.esp,Three.esp"
        lines = ["H\tmodtrap-report/4\treport\t1",
                 "F\t%s\t3\tSkyrim.esm,Inn.esp,Bramble.esp" % inn, "D\t%s\t3\t0" % inn,
                 "F\t%s\t20\t%s" % (big, many),
                 # 1. The same part as the mod's own version: put back as the last master without the mod has it.
                 rec(big, "00000A01"), field(big, "00000A01"), prev(big, "00000A01", "Bramble.esp", "Fixes.esp", "present"),
                 # 2. The same as a patch that is switched off, and that master has no such part: taken out.
                 rec(big, "00000A02"), field(big, "00000A02"), prev(big, "00000A02", inn, "Skyrim.esm", "absent"),
                 # 3. A list the patch merged itself; the one entry that needs the mod is the mod's: entry taken out.
                 rec(big, "00000A03"), cond(big, "00000A03", 2, 3), conds(big, "00000A03", "", "Fixes.esp", "present"),
                 entry(big, "00000A03", 2, "Bramble.esp", "0"),
                 # 4. The same, but the entry is nobody else's: the patch wrote it. Needs the owner.
                 rec(big, "00000A04"), cond(big, "00000A04", 1, 3), conds(big, "00000A04", "", "Fixes.esp", "present"),
                 entry(big, "00000A04", 1, "", "0"),
                 # 5. The same, but taking the entry out would join the conditions around it differently.
                 rec(big, "00000A05"), cond(big, "00000A05", 1, 3), conds(big, "00000A05", "", "Fixes.esp", "present"),
                 entry(big, "00000A05", 1, "Bramble.esp", "1"),
                 # 6. The mod's own version, but the master's version would need a plugin the patch does not have.
                 rec(big, "00000A06"), field(big, "00000A06"), prev(big, "00000A06", "Bramble.esp", "Fixes.esp", "needs Elsewhere.esp"),
                 # 7. A single field that is the patch's own doing.
                 rec(big, "00000A07"), field(big, "00000A07"), prev(big, "00000A07", "", "Fixes.esp", "present"),
                 # 8. An older script: nothing said about where it comes from.
                 rec(big, "00000A08"), field(big, "00000A08"),
                 "D\t%s\t20\t8" % big,
                 "F\t%s\t9\t%s,%s" % (late, many, big),
                 # The later patch carries the earlier one's versions on, and gets what the earlier one gets.
                 rec(late, "00000A01"), field(late, "00000A01"), prev(late, "00000A01", big, "Fixes.esp", "present"),
                 rec(late, "00000A03"), cond(late, "00000A03", 2, 3), conds(late, "00000A03", big, "Fixes.esp", "present"),
                 entry(late, "00000A03", 2, big, "0"),
                 # ... but not where the earlier one goes back to another plugin's version than this one would.
                 rec(late, "00000A02"), field(late, "00000A02"), prev(late, "00000A02", big, "Fixes.esp", "present"),
                 "D\t%s\t9\t3" % late, "X\tok\t"]
        r = dryrun.parse_report("\r\n".join(lines), ["Bramble.esp"], ["Bramble"], ["Skyrim.esm"])
        files = {f["name"]: f for f in r["files"]}
        self.assertEqual(files[inn]["reading"], "patch only")
        got = {it["form"]: (it["would"], it["elements"][0]["would"], it["elements"][0].get("action", ""),
                            it["elements"][0].get("from", "")) for it in files[big]["items"]}
        self.assertEqual(got, {
            "00000A01": ("part", "part", "put back", "Fixes.esp"), "00000A02": ("part", "part", "take out", "Skyrim.esm"),
            "00000A03": ("entry", "entry", "", ""), "00000A04": ("needs you", "needs you", "", ""),
            "00000A05": ("needs you", "needs you", "", ""), "00000A06": ("needs you", "needs you", "", ""),
            "00000A07": ("needs you", "needs you", "", ""), "00000A08": ("needs you", "needs you", "", "")})
        self.assertEqual((files[big]["parts"], files[big]["entries"], files[big]["needs_you"], files[big]["reading"]),
                         (2, 1, 5, "needs you"))
        got = {it["form"]: (it["would"], it["elements"][0].get("action", "")) for it in files[late]["items"]}
        self.assertEqual(got, {"00000A01": ("part", "put back"), "00000A03": ("entry", ""), "00000A02": ("needs you", "")})

    def test_a_condition_a_patch_added_itself_is_read_and_the_rest_is_the_owners_word(self):
        """MT96. Invented names. A merged patch added, to lines of dialogue of other mods, a condition that tests a
        thing of the mod; no other plugin has that entry. What it says decides: one that holds anyway without the mod
        goes (nothing changes by it); one of several joined by "or" that cannot hold goes (the others decide); one
        that cannot hold, or that ModTrap cannot judge, stays with the owner, who may have it taken out; one that
        ends a group joined by "or" is never taken out."""
        big = "Big Patch.esp"
        e = lambda form, i, n, par=1: "E\t%s\t%s\tINFO \\ Conditions \\ Condition \\ CTDA - CTDA \\ Parameter #%d\tBramble.esp\t05000802\t%s" % (   # noqa: E731
            big, form, par, fake_chain(("Parameter #%d" % par, "etValue", "dtUnion", 0, 5), ("CTDA - CTDA", "etSubRecord", "dtStruct", 10, 0),
                                       ("Condition", "etSubRecordStruct", "", 1, i), ("Conditions", "etSubRecordArray", "", n, 6)))
        rec = lambda form: "R\t%s\tINFO\t%s\tInn.esp\t0\t" % (big, form)   # noqa: E731
        c = lambda form: "C\t%s\t%s\tConditions\tetSubRecordArray\t\tInn.esp\tpresent\t1\t0" % (big, form)   # noqa: E731
        g = lambda form, i, breaks="0", src="": "G\t%s\t%s\tConditions\t%d\t%s\t%s" % (big, form, i, src, breaks)   # noqa: E731
        k = lambda form, i, native, function, value: "K\t%s\t%s\tConditions\t%d\t%d\t(CTDA - CTDA=(Type=x;Comparison Value=%s;Function=%s;Parameter #1=Thing [FACT:05000802];Parameter #2=00 00 00 00;Run On=Subject;Reference=NULL - Null Reference [00000000];Parameter #3=-1;);)" % (   # noqa: E731
            big, form, i, native, value, function)
        EQ, OR, GE, LT = 0, 1, 3 << 5, 4 << 5
        rows = [("00000B01", 1, EQ, "GetInFaction", "0.000000", "0", 1),          # not in the mod's faction: holds anyway
                ("00000B02", 2, EQ, "GetInFaction", "1.000000", "0", 1),          # in it: cannot hold without the mod
                ("00000B03", 1, EQ, "GetGlobalValue", "1.000000", "0", 1),        # a value kept in a global: no plain answer
                ("00000B04", 0, EQ | OR, "GetInFaction", "1.000000", "0", 1),     # one of several joined by "or", and cannot hold
                ("00000B05", 1, EQ, "GetInFaction", "0.000000", "1", 1),          # ends a group joined by "or"
                ("00000B06", 1, GE, "GetFactionRank", "0.000000", "0", 1),        # a member: cannot hold
                ("00000B07", 1, LT, "GetFactionRank", "0.000000", "0", 1),        # not a member: holds anyway
                ("00000B08", 1, EQ, "GetInFaction", "0.000000", "0", 2),          # the thing is not what the function is asked about
                ("00000B09", 2, EQ, "GetInFaction", "1.000000", "0", 1)]          # the same condition as B02, in another record
        lines = ["H\tmodtrap-report/7\treport\t1", "F\t%s\t30\tSkyrim.esm,Inn.esp,Bramble.esp" % big]
        for form, i, native, function, value, breaks, par in rows:
            lines += [rec(form), e(form, i, 3, par), c(form), g(form, i, breaks), k(form, i, native, function, value)]
        lines += ["D\t%s\t30\t9" % big, "X\tok\t"]
        text = "\r\n".join(lines)
        r = dryrun.parse_report(text, ["Bramble.esp"], ["Bramble"], ["Skyrim.esm"])
        f = r["files"][0]
        got = {it["form"][-3:]: (it["would"], it["elements"][0].get("came", "")) for it in f["items"]}
        self.assertEqual(got, {"B01": ("entry", "always holds"), "B02": ("needs you", ""), "B03": ("needs you", ""), "B04": ("entry", "never holds"),
                               "B05": ("needs you", ""), "B06": ("needs you", ""), "B07": ("entry", "always holds"), "B08": ("needs you", ""),
                               "B09": ("needs you", "")})
        self.assertEqual((f["entries"], f["needs_you"], f["reading"]), (3, 6, "needs you"))
        self.assertEqual([(ch["records"], ch["words"], ch["taken"]) for ch in f["choices"]],
                         [(2, "GetInFaction(a thing of the mod) == 1 (it cannot hold without the mod)", False),
                          (1, "GetFactionRank(a thing of the mod) >= 0 (it cannot hold without the mod)", False),
                          (1, "GetGlobalValue(a thing of the mod) == 1", False),
                          (1, "GetInFaction(a thing of the mod) == 0 (the mod's thing is not the first the function is asked about)", False)])
        self.assertIn("2 INFO in “Conditions” (a condition this plugin added, which cannot hold without the mod: GetInFaction(a thing of the mod) == 1)",
                      dryrun.needs_words(f["needs_kinds"]))
        self.assertIn("1 INFO in “Conditions” (a condition that ends a group joined by “or”)", dryrun.needs_words(f["needs_kinds"]))
        # An older script's report says nothing of what a condition says: all of them stay with the owner, none to decide.
        old = dryrun.parse_report("\r\n".join(x for x in lines if not x.startswith("K\t")), ["Bramble.esp"], ["Bramble"], ["Skyrim.esm"])["files"][0]
        self.assertEqual((old["entries"], old["needs_you"], old["choices"]), (0, 9, []))
        # The owner's word, kept with the dry run: that kind of condition is taken out in every record that has it.
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp)
            data = {"id": "dryrun-x", "state": "done", "plan": {}, "result": r, "past": True}
            key = f["choices"][0]["key"]
            got = dryrun.decide(job_dir, data, "big patch.esp", key, True)
            self.assertEqual((got["needs_you"], got["reading"], got["choices"][0]["taken"]), (4, "needs you", True))
            self.assertEqual({it["form"][-3:]: (it["would"], it["elements"][0]["came"]) for it in f["items"] if it["form"][-3:] in ("B02", "B09")},
                             {"B02": ("entry", "decided"), "B09": ("entry", "decided")})
            self.assertEqual(json.loads((job_dir / "decisions.json").read_text()), ["big patch.esp|" + key])
            kept = json.loads((job_dir / "job.json").read_text())
            self.assertEqual((kept["result"]["files"][0]["needs_you"], "past" in kept), (4, False))
            for ch in list(f["choices"])[1:]:
                dryrun.decide(job_dir, data, big, ch["key"], True)
            self.assertEqual((f["needs_you"], f["reading"]), (1, "needs you"))              # B05 is not for a button: it ends a group
            self.assertEqual(dryrun.decide(job_dir, data, big, key, False)["needs_you"], 3)  # taken back
            with self.assertRaises(dryrun.Refused):
                dryrun.decide(job_dir, data, big, "condition|No|==|1|and", True)
            with self.assertRaises(dryrun.Refused):
                dryrun.decide(job_dir, data, "Nobody.esp", key, True)
            # The same words again when the report is read anew.
            again = dryrun.parse_report(text, ["Bramble.esp"], ["Bramble"], ["Skyrim.esm"], decided=dryrun.decisions_of(job_dir))["files"][0]
            self.assertEqual((again["needs_you"], [ch["taken"] for ch in again["choices"]]), (3, [False, True, True, True]))

    def test_the_owners_word_reaches_the_plan_and_comes_by_its_own_route(self):
        """MT96: what the owner had taken out goes to the script as entries taken out, the plan says so in words,
        and the page's route changes only ModTrap's reading of the report."""
        from modtrap import demaster
        name = "Lantern.esp"
        chain = fake_chain(("Parameter #1", "etValue", "dtUnion", 0, 5), ("CTDA - CTDA", "etSubRecord", "dtStruct", 10, 0),
                           ("Condition", "etSubRecordStruct", "", 1, 2), ("Conditions", "etSubRecordArray", "", 3, 6))
        lines = ["H\tmodtrap-report/7\treport\t1", "F\t%s\t5\tSkyrim.esm,Bramble.esp" % name]
        for form, value in (("00000C01", "1.000000"), ("00000C02", "1.000000"), ("00000C03", "0.000000")):
            lines += ["R\t%s\tINFO\t%s\tSkyrim.esm\t0\t" % (name, form),
                      "E\t%s\t%s\tINFO \\ Conditions \\ Condition \\ CTDA - CTDA \\ Parameter #1\tBramble.esp\t05000802\t%s" % (name, form, chain),
                      "C\t%s\t%s\tConditions\tetSubRecordArray\t\tSkyrim.esm\tpresent\t1\t0" % (name, form),
                      "G\t%s\t%s\tConditions\t2\t\t0" % (name, form),
                      "K\t%s\t%s\tConditions\t2\t0\t(CTDA - CTDA=(Type=Equal to;Comparison Value=%s;Function=GetInFaction;Parameter #1=T;);)" % (name, form, value)]
        lines += ["D\t%s\t5\t3" % name, "X\tok\t"]
        r = dryrun.parse_report("\r\n".join(lines), ["Bramble.esp"], ["Bramble"], ["Skyrim.esm"])
        f = r["files"][0]
        self.assertEqual((f["reading"], f["needs_you"], f["entries"]), ("needs you", 2, 1))
        with self.assertRaises(demaster.Refused):
            demaster.actions_for(f)
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["MODTRAP_HOME"] = str(Path(tmp) / "home")
            try:
                root = fx.small_list(Path(tmp) / "Example List")
                a = api.Api()
                a.open(str(root), wait=True)
                job_dir = Path(tmp) / "home" / "jobs" / "dryrun-20260101-000000"
                job_dir.mkdir(parents=True)
                plan = {"trapped_mods": ["Bramble"], "trapped": ["Bramble.esp"], "dependants": [name], "load": 3, "load_names": [], "profile": "Default",
                        "tool": "xEdit", "tool_file": "SSEEdit64.exe", "warnings": []}
                (job_dir / "job.json").write_text(json.dumps({"id": job_dir.name, "state": "done", "message": "", "plan": plan, "seconds": 1, "unchanged": True, "result": r}))
                a.job = dryrun.PastJob(job_dir)
                key = a.job.public()["result"]["files"][0]["choices"][0]["key"]
                with self.assertRaises(Bad):
                    a.post("/api/dryrun/decide", {"plugin": name, "key": "condition|x|==|1|and", "take": True})
                with self.assertRaises(Bad):
                    a.post("/api/dryrun/decide", {"plugin": name, "key": key})
                got = a.post("/api/dryrun/decide", {"plugin": name, "key": key, "take": True})[1]
                self.assertEqual((got["reading"], got["needs_you"]), ("can be demastered", 0))
                f = a.job.public()["result"]["files"][0]
                self.assertEqual(demaster.actions_for(f), ["00000C01|E|6/2|Condition", "00000C02|E|6/2|Condition", "00000C03|E|6/2|Condition"])
                # The plan says in words what goes, and by whose word.
                pl = demaster.plan(model.build(instance.load(root)), dict(a.job.public(), unchanged=True))
                self.assertIn(name, pl.demaster)
                self.assertTrue(any(n.startswith("Lantern.esp: 2 conditions are taken out: GetInFaction(a thing of the mod) == 1. By your word") for n in pl.notes), pl.notes)
                self.assertTrue(any(n.startswith("Lantern.esp: 1 condition is taken out: GetInFaction(a thing of the mod) == 0. Without the mod it holds anyway") for n in pl.notes), pl.notes)
                # Kept with the dry run: a ModTrap started again reads the same.
                self.assertEqual(dryrun.PastJob(job_dir).public()["result"]["files"][0]["reading"], "can be demastered")
                self.assertEqual(a.post("/api/dryrun/decide", {"plugin": name, "key": key, "take": False})[1]["reading"], "needs you")
            finally:
                os.environ.pop("MODTRAP_HOME", None)

    def test_a_patch_for_the_mod_by_what_it_holds_is_switched_off_and_what_is_carried_from_it_is_put_back(self):
        """MT99. Invented names. A patch whose name says nothing of the mod, with one master besides the mod, in
        which nine records in ten need the mod: it has no purpose without the mod and is switched off, like one
        named for it. A merged patch that carries its version of a part on gets that part put back as the
        record's own mod has it. With more masters, or fewer such records, it is a plugin like any other."""
        patch, merged, wide, thin = "Inn Lines Tie-in.esp", "Late Patch.esp", "Wide Tie-in.esp", "Thin Tie-in.esp"
        chain = fake_chain(("Parameter #1", "etValue", "dtUnion", 0, 5), ("CTDA - CTDA", "etSubRecord", "dtStruct", 10, 0),
                           ("Condition", "etSubRecordStruct", "", 1, 2), ("Conditions", "etSubRecordArray", "", 3, 6))

        def line(f, form, same, src):
            return ["R\t%s\tINFO\t%s\tInn.esp\t0\t" % (f, form),
                    "E\t%s\t%s\tINFO \\ Conditions \\ Condition \\ CTDA - CTDA \\ Parameter #1\tBramble.esp\t05000802\t%s" % (f, form, chain),
                    "C\t%s\t%s\tConditions\tetSubRecordArray\t%s\tInn.esp\tpresent\t1\t0" % (f, form, same),
                    "G\t%s\t%s\tConditions\t2\t%s\t0" % (f, form, src),
                    "K\t%s\t%s\tConditions\t2\t0\t(CTDA - CTDA=(Type=x;Comparison Value=1.000000;Function=GetGlobalValue;Parameter #1=T;);)" % (f, form)]
        lines = ["H\tmodtrap-report/7\treport\t1", "F\t%s\t10\tSkyrim.esm,Bramble.esp,Inn.esp" % patch]
        for i in range(9):
            lines += line(patch, "00000D%02d" % i, "", "")
        lines += ["D\t%s\t10\t9" % patch, "F\t%s\t10\tSkyrim.esm,Bramble.esp,Inn.esp,One.esp,Two.esp" % wide]
        for i in range(9):
            lines += line(wide, "00000E%02d" % i, "", "")
        lines += ["D\t%s\t10\t9" % wide, "F\t%s\t40\tSkyrim.esm,Bramble.esp,Inn.esp" % thin]
        for i in range(9):
            lines += line(thin, "00000F%02d" % i, "", "")
        lines += ["D\t%s\t40\t9" % thin, "F\t%s\t500\tSkyrim.esm,Inn.esp,One.esp,Two.esp,Three.esp,Bramble.esp" % merged]
        for i in range(9):
            lines += line(merged, "00000D%02d" % i, patch, patch)
        lines += ["D\t%s\t500\t9" % merged, "X\tok\t"]
        r = dryrun.parse_report("\r\n".join(lines), ["Bramble.esp"], ["Bramble"], ["Skyrim.esm"])
        f = {x["name"]: x for x in r["files"]}
        self.assertEqual((f[patch]["reading"], f[patch]["why"]), ("patch only", "nearly all of it needs the mod"))
        self.assertEqual((f[wide]["reading"], f[thin]["reading"]), ("needs you", "needs you"))
        self.assertEqual((f[merged]["reading"], f[merged]["parts"], f[merged]["needs_you"]), ("can be demastered", 9, 0))
        self.assertEqual({(e["would"], e["action"], e["from"]) for it in f[merged]["items"] for e in it["elements"]}, {("part", "put back", "Inn.esp")})
        # MT99, the owner's standing word (a setting): a condition that tests the mod is taken out with no asking.
        r = dryrun.parse_report("\r\n".join(lines), ["Bramble.esp"], ["Bramble"], ["Skyrim.esm"], conditions_out=True)
        f = {x["name"]: x for x in r["files"]}
        self.assertEqual((f[wide]["reading"], f[wide]["entries"], f[wide]["needs_you"]), ("can be demastered", 9, 0))
        self.assertEqual([(c["taken"], c["standing"], c["records"]) for c in f[wide]["choices"]], [(True, True, 9)])
        self.assertEqual({e["came"] for it in f[wide]["items"] for e in it["elements"]}, {"standing"})
        self.assertEqual(f[merged]["parts"], 9)                                  # what is carried on is still put back, not taken out

    def test_what_a_condition_comes_to_without_the_mod(self):
        c = lambda native, function, value: dryrun.read_condition(str(native), "(CTDA - CTDA=(Type=x;Comparison Value=%s;Function=%s;Parameter #1=T;);)" % (value, function))   # noqa: E731
        one = "INFO \\ Conditions \\ Condition \\ CTDA - CTDA \\ Parameter #1"
        self.assertEqual(c(0, "HasKeyword", "0.000000"), {"function": "HasKeyword", "op": "==", "or": False, "global": False, "value": 0.0})
        self.assertIs(dryrun.holds_without(c(0, "HasKeyword", "0.000000"), one), True)
        self.assertIs(dryrun.holds_without(c(1 << 5, "HasKeyword", "0.000000"), one), False)          # "is not nought"
        self.assertIs(dryrun.holds_without(c(2 << 5, "GetItemCount", "0.000000"), one), False)        # more than none
        self.assertIs(dryrun.holds_without(c(5 << 5, "GetStage", "10.000000"), one), True)            # at most stage ten
        self.assertIs(dryrun.holds_without(c(4, "HasKeyword", "0.000000"), one), None)                # compared with a global
        self.assertIs(dryrun.holds_without(c(0, "GetVMQuestVariable", "1.000000"), one), None)        # a script's value
        self.assertIs(dryrun.holds_without(c(0, "GetFactionRank", "-1.000000"), one), None)           # "not a member" is counted two ways
        self.assertIs(dryrun.holds_without(c(0, "HasKeyword", "0.000000"), one.replace("#1", "#2")), None)
        self.assertEqual(dryrun.read_condition("x", "nothing readable")["op"], "")
        self.assertEqual(dryrun.condition_words(c(3 << 5 | 1, "GetFactionRank", "2.500000")), "GetFactionRank(a thing of the mod) >= 2.5")

    def test_chains(self):
        ch = lambda *steps: "\x1e".join("\x1f".join(str(x) for x in st) for st in steps)   # noqa: E731
        # A keyword: the list is the value of one field (the field holds an array).
        kw = dryrun.read_chain(ch(("Keyword", "etValue", "dtFormID", 0, 2), ("KWDA - Keywords", "etSubRecord", "dtArray", 5, 4)))
        self.assertEqual((kw["kind"], kw["entry"], kw["array"], kw["array_length"]), ("entry", "Keyword", "KWDA - Keywords", 5))
        self.assertTrue(dryrun._safe_array("ARMO", kw["array"]))
        # A form list entry: the list is an element of its own.
        fl = dryrun.read_chain(ch(("LNAM - FormID", "etSubRecord", "dtFormID", 0, 0), ("FormIDs", "etSubRecordArray", "dtSubRecordArray", 9, 1)))
        self.assertEqual((fl["kind"], fl["array"]), ("entry", "FormIDs"))
        self.assertTrue(dryrun._safe_array("FLST", "FormIDs"))
        self.assertFalse(dryrun._safe_array("QUST", "FormIDs"))
        # A single field, with no list between it and its record.
        one = dryrun.read_chain(ch(("RNAM - Race", "etSubRecord", "dtFormID", 0, 9)))
        self.assertEqual(one["kind"], "field")
        self.assertEqual(dryrun.read_chain("")["kind"], "field")


    def test_a_script_property_that_points_at_the_mod_is_an_entry_to_take_out(self) -> None:
        """XE01§21, WHY§76: a plugin's own quest with a script whose property is a record of the mod. The property
        is an entry of the script's list of properties: taken out, the script finds nothing there."""
        c = fake_chain(("FormID", "etValue", "dtInteger", 0, 2), ("Object v2", "etStruct", "dtStruct", 3, 0),
                       ("Object Union", "etUnion", "dtUnion", 1, 0), ("Value", "etUnion", "dtUnion", 1, 3),
                       ("Property", "etStruct", "dtStruct", 4, 7), ("Properties", "etArray", "dtArray", 13, 2),
                       ("Script", "etStruct", "dtStruct", 3, 0), ("Scripts", "etArray", "dtArray", 1, 2),
                       ("VMAD - Virtual Machine Adapter", "etSubRecord", "dtStruct", 3, 1))
        lines = ["H\tmodtrap-report/6\treport\t1", "F\tSettings.esp\t4\tSkyrim.esm,One.esp,Two.esp,Three.esp,Bramble.esp",
                 "R\tSettings.esp\tQUST\tFE164800\tSettings.esp\t0\tInventedInitQuest",
                 "E\tSettings.esp\tFE164800\tQUST \\ VMAD\tBramble.esp\t05000801\t%s" % c,
                 "C\tSettings.esp\tFE164800\tVMAD - Virtual Machine Adapter\tetSubRecord\t\t\t\t0\t0",
                 "D\tSettings.esp\t4\t1", "X\tok\t"]
        fd = dryrun.parse_report("\r\n".join(lines), ["Bramble.esp"], ["Bramble"], ["Skyrim.esm"])["files"][0]
        self.assertEqual((fd["reading"], fd["entries"], fd["needs_you"]), ("can be demastered", 1, 0))
        e = fd["items"][0]["elements"][0]
        self.assertEqual((e["would"], e["array"], e["route"]), ("entry", "Properties", [1, 2, 0, 2, 7]))
        self.assertIn(e["array"], dryrun.SCRIPT_ARRAYS)
        # The owner's setting: script properties are left to them.
        fd = dryrun.parse_report("\r\n".join(lines), ["Bramble.esp"], ["Bramble"], ["Skyrim.esm"], script_props=False)["files"][0]
        self.assertEqual((fd["reading"], fd["needs_you"]), ("needs you", 1))

if __name__ == "__main__":
    unittest.main()
