"""The Updater (MT50): one press takes a mod to its newer version, and no file is downloaded twice."""

import os
import tempfile
import time
import unittest
from pathlib import Path

from modtrap import api, changes, downloads, history, instance, listjob, logbook, model, sources, updating
from tests import _fixtures as fx
from tests.test_updates import FakeNet, a_zip, files_answer, meta, public_service


class TheUpdater(unittest.TestCase):
    def setUp(self):
        logbook.set_console(False)
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["MODTRAP_HOME"] = str(Path(self.tmp.name) / "home")
        self.root = fx.small_list(Path(self.tmp.name) / "Example List")
        mods = self.root / "mods"
        fx.write(mods / "Quill" / "meta.ini", meta(gameName="SkyrimSE", modid=4321, version="1.2", installationFile="Quill-4321-1-2.7z", files=[(4321, 111)]))
        self.data = a_zip({"Quill.esp": (mods / "Quill" / "Quill.esp").read_bytes(), "textures/quill/new.dds": b"newer"})
        self.cdn = "https://cf-files.nexus-cdn.com/1704/4321/Quill-4321-1-4.zip?token=x"
        self.net = FakeNet({"/mods/4321/files/113/download_link": (200, {}, [{"name": "CDN", "short_name": "CDN", "URI": self.cdn}])})
        self.net.files = {self.cdn: self.data}
        self.net.public = public_service({4321: {"updated": "2026-11-21T00:00:00Z", "files": [
            (111, "Quill-4321-1-2.7z", "1.2", 4, 1700000000, 42, "Quill", 1000, "Aa1OlderCode"),
            (113, "ab/cd/ef/0123456789abcdef", "1.4", 1, 1795219200, 42, "Quill", len(self.data), "Zx9InventedQ")]}})
        self.browser = Path(self.tmp.name) / "Browser Downloads"
        self.browser.mkdir()
        self.kept = updating.LOOK_EVERY
        updating.LOOK_EVERY = 0.05
        self.api = api.Api()
        self.api.updating.net = self.net
        self.api.running = lambda image: False
        self.api.open(str(self.root), wait=True)
        self.api.changes = changes.Changes(self.api, require_probe=False)
        self.api.post("/api/updates/folder", {"path": str(self.browser)})
        for _ in range(400):                              # the scan begun at launch
            st = self.api.get("/api/updates", {})[1]
            if st["scan"]["state"] != "going" and st["last"]:
                break
            time.sleep(0.02)

    def tearDown(self):
        updating.LOOK_EVERY = self.kept
        for r in self.api.updater.runs.values():
            r["_stop"] = True
        time.sleep(0.15)
        os.environ.pop("MODTRAP_HOME", None)
        self.tmp.cleanup()
        logbook.set_console(True)

    def ended(self, run_id, seconds=30):
        end = time.time() + seconds
        while time.time() < end:
            run = next(r for r in self.api.get("/api/updater", {})[1]["runs"] if r["id"] == run_id)
            if run["state"] not in ("going",) and not (run["state"] == "yours" and not run["handed"] and run["waits_page"]):
                if run["state"] != "yours" or run["handed"]:
                    return run
            time.sleep(0.05)
        self.fail("the update did not end: %s" % [(s["key"], s["state"], [t["text"] for t in s["tasks"]]) for s in run["stages"]])

    def stages(self, run):
        return [(s["key"], s["state"]) for s in run["stages"]]

    def test_one_press_and_the_owners_press_on_the_site_take_the_mod_to_its_newer_version(self):
        got = self.api.post("/api/updater/start", {"mod": "Quill"})[1]
        self.assertEqual(got["open"], "https://www.nexusmods.com/skyrimspecialedition/mods/4321?tab=files&file_id=113")
        run = self.api.get("/api/updater", {})[1]["runs"][0]
        self.assertEqual((run["mod"], run["version"], run["waits_page"]), ("Quill", "1.4", True))
        self.assertEqual(self.stages(run)[:2], [("find", "done"), ("download", "yours")])
        # The owner presses the site's download button: the browser saves the file, under a name of the site's own.
        saved = fx.write(self.browser / "Quill 4321 1.4 2026-11-21T00-00Z Zx9InventedQ.zip", self.data)
        run = self.ended(got["run"])
        self.assertEqual((run["state"], self.stages(run)), ("done", [(k, "done") for k, _t in __import__("modtrap.updater", fromlist=["STAGES"]).STAGES]))
        self.assertEqual(run["summary"], "“Quill” is updated to 1.4: “Quill 1.4” is enabled right after it, and the older version is disabled, not deleted.")
        inst = instance.load(self.root)
        old, new = inst.mod("Quill"), inst.mod("Quill 1.4")
        self.assertEqual((old.enabled, new.enabled, new.priority), (False, True, old.priority + 1))
        self.assertTrue((self.root / "mods" / "Quill" / "Quill.esp").is_file())                    # the older version is only disabled
        # The download is in ModTrap's own folder now, moved there, with where it came from.
        self.assertFalse(saved.exists())
        rows = self.api.get("/api/downloads", {})[1]["rows"]
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["file"], r["size"], r["there"], r["where"]), ("Quill 4321 1.4 2026-11-21T00-00Z Zx9InventedQ.zip", len(self.data), True, "ModTrap's downloads folder"))
        self.assertEqual((r["host"], r["mod_id"], r["file_id"], r["version"], r["for_mod"], r["installed_as"]), ("nexus", 4321, 113, "1.4", "Quill", "Quill 1.4"))
        self.assertEqual(r["page"], "https://www.nexusmods.com/skyrimspecialedition/mods/4321?tab=files&file_id=113")
        self.assertTrue((downloads.folder() / r["file"]).is_file())
        # Installed mods: the newer version, with the install it came by.
        listed = self.api.get("/api/installed", {})[1]
        self.assertEqual(listed["total"], len(listed["rows"]))                       # MT81: the newest two hundred are listed, and their count said
        inst_rows = listed["rows"]
        self.assertEqual([(x["mod"], x["updates"], x["job"], x["enabled"], x["archive"]) for x in inst_rows],
                         [("Quill 1.4", "Quill", run["job"], True, "Quill 4321 1.4 2026-11-21T00-00Z Zx9InventedQ.zip")])
        # The Updates list: the older version as such, the newer one up to date.
        st = self.api.get("/api/updates", {})[1]
        self.assertEqual({x["mod"]: x["state"] for x in st["rows"] if x["mod"].startswith("Quill")}, {"Quill": "disabled", "Quill 1.4": "current"})
        # Taken out again and pressed once more: the file is here, no page is opened, nothing is downloaded.
        self.api.post("/api/add/revert", {"job": run["job"]})
        for _ in range(400):
            if not self.api.unsettled():
                break
            time.sleep(0.02)
        asked = len(self.net.asked) if hasattr(self.net, "asked") else 0
        again = self.api.post("/api/updater/start", {"mod": "Quill"})[1]
        self.assertEqual(again["open"], "")
        run2 = self.ended(again["run"])
        self.assertEqual((run2["state"], self.stages(run2)[:2]), ("done", [("find", "done"), ("download", "skipped")]))
        self.assertIn("it is on this PC already, in ModTrap's downloads folder: it is not downloaded again", [t["text"] for t in run2["stages"][0]["tasks"]])
        self.assertEqual(len(self.api.get("/api/downloads", {})[1]["rows"]), 1)                     # kept once
        self.assertTrue(instance.load(self.root).mod("Quill 1.4").enabled)
        del asked

    def settle(self):
        for _ in range(600):
            if not self.api.unsettled() and self.api.status == "ready":
                return
            time.sleep(0.02)

    def test_with_the_owners_setting_the_older_version_is_removed_after_the_update_and_comes_back(self):
        """MT82: installed, enabled, checked; then the older one is uninstalled, by the uninstall of MT66."""
        self.api.post("/api/settings", {"name": "update_removes_old", "value": True})
        fx.write(self.browser / "Quill 4321 1.4 2026-11-21T00-00Z Zx9InventedQ.zip", self.data)
        before = {p.relative_to(self.root / "mods" / "Quill").as_posix(): p.read_bytes() for p in (self.root / "mods" / "Quill").rglob("*") if p.is_file()}
        order = [n for n, _a in instance.load(self.root).load_order]
        got = self.api.post("/api/updater/start", {"mod": "Quill"})[1]
        run = self.ended(got["run"])
        self.assertEqual(run["state"], "done", run["summary"])
        self.assertEqual(run["summary"], "“Quill” is updated to 1.4: “Quill 1.4” is enabled in its place, and the older version is taken out of the modlist "
                                         "(kept by ModTrap; “Uninstall” puts it back).")
        self.assertIn("“Quill”, the older version: taken out of the modlist too (your setting). Its folder is kept by ModTrap, and “Uninstall” puts it back",
                      [t["text"] for st in run["stages"] for t in st["tasks"]])
        self.settle()
        inst = instance.load(self.root)
        self.assertIsNone(inst.mod("Quill"))
        self.assertTrue(inst.mod("Quill 1.4").enabled)
        self.assertFalse((self.root / "mods" / "Quill").exists())
        kept = list((self.root / listjob.REMOVED).glob("*/Quill"))
        self.assertEqual(len(kept), 1)                                                              # moved aside whole: nothing is deleted
        self.assertEqual({p.relative_to(kept[0]).as_posix(): p.read_bytes() for p in kept[0].rglob("*") if p.is_file()}, before)
        self.assertEqual(([n for n, _a in inst.load_order], model.build(inst).issues), (order, []))  # the plugin is the newer version's now, at its place
        kinds = [(e["kind"], e.get("mod")) for e in history.History(self.api.store.dir(self.api.session.id)).all()]
        self.assertIn(("mod uninstalled", "Quill"), kinds)
        # Taking the update out again puts the older version back first, then takes the newer one out: all as it was.
        self.api.post("/api/updater/revert", {"run": got["run"]})
        self.settle()
        inst = instance.load(self.root)
        self.assertTrue(inst.mod("Quill").enabled)
        self.assertIsNone(inst.mod("Quill 1.4"))
        self.assertEqual({p.relative_to(self.root / "mods" / "Quill").as_posix(): p.read_bytes() for p in (self.root / "mods" / "Quill").rglob("*") if p.is_file()}, before)
        self.assertEqual(([n for n, _a in inst.load_order], model.build(inst).issues), (order, []))
        self.assertEqual(list((self.root / listjob.REMOVED).glob("*/Quill")), [])

    def test_an_older_version_another_profile_has_enabled_is_left_where_it_is(self):
        self.api.post("/api/settings", {"name": "update_removes_old", "value": True})
        here = self.root / "profiles" / instance.load(self.root).profile
        other = self.root / "profiles" / "Another"
        other.mkdir()
        for name in ("modlist.txt", "plugins.txt", "loadorder.txt"):
            (other / name).write_bytes((here / name).read_bytes())
        self.api.open(str(self.root), wait=True)
        self.settle()
        fx.write(self.browser / "Quill 4321 1.4 2026-11-21T00-00Z Zx9InventedQ.zip", self.data)
        run = self.ended(self.api.post("/api/updater/start", {"mod": "Quill"})[1]["run"])
        self.assertEqual(run["state"], "done", run["summary"])
        self.assertIn("the older version is disabled, not deleted", run["summary"])
        self.assertIn("“Quill”, the older version, stays in the modlist, disabled: the profile “Another” has it enabled", [t["text"] for st in run["stages"] for t in st["tasks"]])
        self.settle()
        inst = instance.load(self.root)
        self.assertEqual((inst.mod("Quill").enabled, inst.mod("Quill 1.4").enabled), (False, True))
        self.assertTrue((self.root / "mods" / "Quill" / "Quill.esp").is_file())

    def test_an_archive_from_nexus_is_named_by_the_version_its_page_states(self):
        """WHY§151: the version in a download's name is not always the file's; the code at its end names the file."""
        rec = self.api._new_staged("Quill AE V1.4 4321 1.5 2026-11-21T00-00Z Zx9InventedQ.zip", "upload")
        self.assertEqual((rec["name"], rec["version"], rec["meta"].get("file_id"), rec["meta"].get("version")), ("Quill AE V1.4", "1.4", 113, "1.4"))
        # Nothing kept knows the page: it is asked, once, and the answer is kept.
        self.api.updating.store["nexus"].clear()
        asked = len(self.net.questions)
        rec = self.api._new_staged("Quill AE V1.4 4321 1.5 2026-11-21T00-00Z Zx9InventedQ.zip", "upload")
        self.assertEqual((rec["version"], rec["meta"].get("file_id")), ("1.4", 113))
        once = len(self.net.questions)
        self.assertGreater(once, asked)
        self.api._new_staged("Quill AE V1.4 4321 1.5 2026-11-21T00-00Z Zx9InventedQ.zip", "upload")
        self.assertEqual(len(self.net.questions), once)                              # kept: not asked a second time
        # A code the page does not have, or a page that does not answer: the name's own version stands.
        rec = self.api._new_staged("Quill AE V1.4 4321 1.5 2026-11-21T00-00Z NotOfThisPage.zip", "upload")
        self.assertEqual((rec["version"], rec["meta"].get("file_id")), ("1.5", None))
        self.api.updating.store["nexus"].clear()
        self.net.public = lambda query: (0, {"why": "no answer"}, None)
        rec = self.api._new_staged("Quill AE V1.4 4321 1.5 2026-11-21T00-00Z Zx9InventedQ.zip", "upload")
        self.assertEqual((rec["name"].startswith("Quill AE V1.4 1.5"), rec["version"]), (True, "1.5"))

    INSTALLER = """<config><moduleName>Quill</moduleName>
<requiredInstallFiles><file source="Core\\Quill.esp" destination="Quill.esp"/></requiredInstallFiles>
<installSteps order="Explicit"><installStep name="Colour"><optionalFileGroups><group name="Pick a colour" type="SelectExactlyOne"><plugins order="Explicit">
<plugin name="Purple"><description/><files><folder source="Purple" destination=""/></files><typeDescriptor><type name="Recommended"/></typeDescriptor></plugin>
<plugin name="White"><description/><files><folder source="White" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
</plugins></group></optionalFileGroups></installStep></installSteps></config>"""

    def asking(self, name: str = "Quill-2.0.zip") -> tuple[dict, dict]:
        """An update whose archive has an installer, started and waiting for its answers."""
        esp = (self.root / "mods" / "Quill" / "Quill.esp").read_bytes()
        path = fx.write(Path(self.tmp.name) / "given" / name, a_zip({"fomod/ModuleConfig.xml": self.INSTALLER.encode(), "Core/Quill.esp": esp,
                                                                    "Purple/textures/quill/c.dds": b"purple", "White/textures/quill/c.dds": b"white"}))
        pub = self.api.stage_where_it_lies(path, name, "Quill", "2.0", {"version": "2.0"})
        got = self.api.post("/api/updater/start", {"mod": "Quill", "staged": pub["id"]})[1]
        for _ in range(600):
            run = next(r for r in self.api.get("/api/updater", {})[1]["runs"] if r["id"] == got["run"])
            if run["asks"] or run["state"] not in ("going", "yours"):
                break
            time.sleep(0.02)
        return pub, run

    def test_an_installers_questions_are_answered_on_the_updater_tool_and_the_update_goes_on(self):
        """MT83: the run waits for the answers; it is not handed to Install mods and left there."""
        pub, run = self.asking()
        self.assertEqual((run["state"], run["asks"], run["handed"], run["staged"]), ("yours", True, False, pub["id"]))
        self.assertEqual(self.stages(run)[2:4], [("unpack", "yours"), ("check", "waiting")])
        self.assertTrue(self.api.get("/api/updater", {})[1]["going"])                          # the page keeps asking how it stands
        self.assertFalse(self.api._busy())                                                     # and nothing else of ModTrap waits with it
        v = self.api.post("/api/add/installer", {"id": pub["id"], "picks": {}})[1]
        self.assertEqual([o["name"] for o in v["steps"][0]["groups"][0]["options"]], ["Purple", "White"])
        self.api.post("/api/add/choose", {"id": pub["id"], "picks": {"0.0": [1]}})
        run = self.ended(run["id"])
        self.assertEqual((run["state"], run["asks"], [s for s in self.stages(run) if s[1] != "done"]), ("done", False, [("find", "skipped"), ("download", "skipped")]), run["summary"])
        self.assertIn("its installer's questions are answered: the mod is built from the answers (2 file(s))", [t["text"] for t in run["stages"][2]["tasks"]])
        self.settle()
        inst = instance.load(self.root)
        new = inst.mod(run["new"])
        self.assertEqual((inst.mod("Quill").enabled, new.enabled), (False, True))
        self.assertEqual((new.folder / "textures" / "quill" / "c.dds").read_bytes(), b"white")
        self.assertTrue(run["job"])

    def options(self, pub: dict) -> tuple[dict, list]:
        v = self.api.post("/api/add/installer", {"id": pub["id"], "picks": {}})[1]
        return v, [(o["name"], o["chosen"], o.get("before")) for o in v["steps"][0]["groups"][0]["options"]]

    def test_a_newer_versions_installer_shows_and_begins_with_what_the_older_one_was_installed_with(self):
        """MT84: the answers are noted at the install, by name, and the next version's installer has them."""
        pub, run = self.asking()
        v, opts = self.options(pub)
        self.assertEqual((v["before"], opts), (None, [("Purple", True, None), ("White", False, None)]))        # "Quill" itself came without an installer's answers... and its files tell nothing: it has none of these
        self.api.post("/api/add/choose", {"id": pub["id"], "picks": {"0.0": [1]}})
        run = self.ended(run["id"])
        self.assertEqual(run["state"], "done", run["summary"])
        self.settle()
        new = run["new"]
        from modtrap import sources
        kept = sources.given_load()["choices"]
        self.assertEqual([v2[instance.fold(new)]["groups"] for v2 in kept.values()], [[{"step": "Colour", "group": "Pick a colour", "options": ["White"]}]])
        # The next version, with its options the other way round: the same answer, found by its name.
        esp = (self.root / "mods" / "Quill" / "Quill.esp").read_bytes()
        turned = self.INSTALLER.replace('<plugin name="Purple">', '<plugin name="@">').replace('<plugin name="White">', '<plugin name="Purple">').replace('<plugin name="@">', '<plugin name="White">') \
            .replace('source="Purple"', 'source="@"').replace('source="White"', 'source="Purple"').replace('source="@"', 'source="White"')
        path = fx.write(Path(self.tmp.name) / "given" / "Quill-3.0.zip", a_zip({"fomod/ModuleConfig.xml": turned.encode(), "Core/Quill.esp": esp,
                                                                              "Purple/textures/quill/c.dds": b"purple 3", "White/textures/quill/c.dds": b"white 3"}))
        pub3 = self.api.stage_where_it_lies(path, "Quill-3.0.zip", new, "3.0", {"version": "3.0"})
        self.api.post("/api/updater/start", {"mod": new, "staged": pub3["id"]})
        for _ in range(600):
            if any(r["asks"] and r["staged"] == pub3["id"] for r in self.api.get("/api/updater", {})[1]["runs"]):
                break
            time.sleep(0.02)
        v, opts = self.options(pub3)
        self.assertEqual(v["before"], {"mod": new, "by": "record", "options": 1})
        self.assertEqual(opts, [("White", True, "record"), ("Purple", False, None)])                  # chosen to begin with, though the installer suggests the other
        # The owner's own answer stands over it; and with none given, the older answers build the mod.
        v = self.api.post("/api/add/installer", {"id": pub3["id"], "picks": {"0.0": [1]}})[1]
        self.assertEqual([(o["name"], o["chosen"], o.get("before")) for o in v["steps"][0]["groups"][0]["options"]], [("White", False, "record"), ("Purple", True, None)])
        self.api.post("/api/add/choose", {"id": pub3["id"], "picks": {}})
        run3 = self.ended(next(r["id"] for r in self.api.get("/api/updater", {})[1]["runs"] if r["staged"] == pub3["id"]))
        self.assertEqual(run3["state"], "done", run3["summary"])
        self.settle()
        self.assertEqual((instance.load(self.root).mod(run3["new"]).folder / "textures" / "quill" / "c.dds").read_bytes(), b"white 3")
        # A rename carries the note to the new name.
        self.api.post("/api/list/rename", {"name": run3["new"], "to": "Quill the Third"})
        self.settle()
        self.assertIn(instance.fold("Quill the Third"), next(iter(sources.given_load()["choices"].values())))

    def test_without_a_note_the_older_versions_files_tell_what_it_was_installed_with(self):
        """MT84: a mod that came with the modlist, or was installed in MO2: the options whose files are in it."""
        fx.write(self.root / "mods" / "Quill" / "textures" / "quill" / "c.dds", b"white")
        self.api.open(str(self.root), wait=True)
        self.settle()
        pub, run = self.asking()
        v, opts = self.options(pub)
        self.assertEqual(v["before"], {"mod": "Quill", "by": "files", "options": 1})
        self.assertEqual(opts, [("Purple", True, None), ("White", False, "files")])                 # shown, not chosen: the files tell, nobody noted it
        self.api.post("/api/updater/stop", {"run": run["id"]})
        self.ended(run["id"])
        # Two options that would put the same file there, and neither is the same as what is there: nothing is said.
        fx.write(self.root / "mods" / "Quill" / "textures" / "quill" / "c.dds", b"another colour")
        self.api.open(str(self.root), wait=True)
        self.settle()
        pub, run = self.asking("Quill-2.1.zip")
        v, opts = self.options(pub)
        self.assertEqual((v["before"], opts), (None, [("Purple", True, None), ("White", False, None)]))
        self.api.post("/api/updater/stop", {"run": run["id"]})

    PLUGINS = """<config><moduleName>Quill</moduleName>
<installSteps order="Explicit"><installStep name="Plugin"><optionalFileGroups><group name="Which plugin" type="SelectExactlyOne"><plugins order="Explicit">
<plugin name="Renamed"><description/><files><folder source="Renamed" destination=""/></files><typeDescriptor><type name="Recommended"/></typeDescriptor></plugin>
<plugin name="As before"><description/><files><folder source="Same" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
</plugins></group></optionalFileGroups></installStep></installSteps></config>"""

    def run_of(self, run_id):
        return next(r for r in self.api.get("/api/updater", {})[1]["runs"] if r["id"] == run_id)

    def asks(self, run_id):
        for _ in range(800):
            run = self.run_of(run_id)
            if run["asks"] or run["state"] not in ("going", "yours"):
                return run
            time.sleep(0.02)
        self.fail("the update neither asked nor ended")

    def test_answers_that_leave_out_a_plugin_others_need_are_asked_again_before_anything_is_copied(self):
        """MT86, the owner's report: an installer's choice built the mod without a plugin the older version gives and
        another plugin needs. The add was made, read back, put back; pressed again, the same answers failed again."""
        esp = (self.root / "mods" / "Quill" / "Quill.esp").read_bytes()
        path = fx.write(Path(self.tmp.name) / "given" / "Quill-2.0.zip", a_zip({"fomod/ModuleConfig.xml": self.PLUGINS.encode(), "Renamed/QuillRenamed.esp": esp, "Same/Quill.esp": esp}))
        pub = self.api.stage_where_it_lies(path, "Quill-2.0.zip", "Quill", "2.0", {"version": "2.0"})
        lists = {n: (self.root / "profiles" / instance.load(self.root).profile / n).read_bytes() for n in ("modlist.txt", "plugins.txt", "loadorder.txt")}
        got = self.api.post("/api/updater/start", {"mod": "Quill", "staged": pub["id"]})[1]
        run = self.asks(got["run"])
        self.assertEqual((run["asks"], run["installer"]), (True, True))
        self.api.post("/api/add/choose", {"id": pub["id"], "picks": {}})                         # the installer's own suggestion: the renamed plugin
        for _ in range(800):
            run = self.run_of(got["run"])
            if run["asks"] and run["asks_why"]:
                break
            time.sleep(0.02)
        self.assertEqual((run["state"], run["asks"]), ("yours", True))
        self.assertIn("does not bring Quill.esp, which 2 active plugins need (Collection - Quill.esp, Generated.esp); the older version has it", run["asks_why"])
        self.assertIn("Choose the option that installs it", run["summary"])
        self.assertFalse((self.root / "mods" / run["new"]).exists())                               # nothing was copied in
        self.assertEqual({n: (self.root / "profiles" / instance.load(self.root).profile / n).read_bytes() for n in lists}, lists)
        # Asked again, the questions begin with the answers just given; the other option lets the update through.
        v = self.api.post("/api/add/installer", {"id": pub["id"], "picks": {}})[1]
        self.assertEqual([(o["name"], o["chosen"]) for o in v["steps"][0]["groups"][0]["options"]], [("Renamed", True), ("As before", False)])
        code, said = self.api.post("/api/add/choose", {"id": pub["id"], "picks": {"0.0": [1]}})[:2]
        self.assertEqual((code, said.get("state")), (200, "ready"), said)
        run = self.ended(got["run"])
        self.assertEqual(run["state"], "done", run["summary"])
        self.assertIn("what the older version gave that other plugins need is in the newer one too", [t["text"] for t in run["stages"][3]["tasks"]])
        self.settle()
        self.assertEqual(model.build(instance.load(self.root)).issues, [])
        # Taken out again and begun once more with the file that is here: the questions are asked anew, as answered.
        self.api.post("/api/updater/revert", {"run": got["run"]})
        self.settle()
        again = self.api.post("/api/updater/start", {"mod": "Quill", "staged": pub["id"]})[1]
        run2 = self.asks(again["run"])
        self.assertEqual((run2["state"], run2["asks"], run2["stages"][0]["note"]), ("yours", True, "The file is here already."))
        v = self.api.post("/api/add/installer", {"id": pub["id"], "picks": {}})[1]
        self.assertEqual([(o["name"], o["chosen"]) for o in v["steps"][0]["groups"][0]["options"]], [("Renamed", False), ("As before", True)])
        self.api.post("/api/updater/stop", {"run": again["run"]})
        self.ended(again["run"])

    def test_an_options_picture_reaches_the_page(self):
        png = b"\x89PNG\r\n\x1a\n" + b"\0" * 20
        xml = self.INSTALLER.replace('<plugin name="Purple"><description/>', '<plugin name="Purple"><description/><image path="fomod\\purple.png"/>')
        esp = (self.root / "mods" / "Quill" / "Quill.esp").read_bytes()
        path = fx.write(Path(self.tmp.name) / "given" / "Quill-2.0.zip", a_zip({"fomod/ModuleConfig.xml": xml.encode(), "fomod/purple.png": png, "Core/Quill.esp": esp,
                                                                                "Purple/textures/quill/c.dds": b"purple", "White/textures/quill/c.dds": b"white"}))
        pub = self.api.stage_where_it_lies(path, "Quill-2.0.zip", "Quill", "2.0", {"version": "2.0"})
        got = self.api.post("/api/updater/start", {"mod": "Quill", "staged": pub["id"]})[1]
        self.asks(got["run"])
        v = self.api.post("/api/add/installer", {"id": pub["id"], "picks": {}})[1]
        self.assertEqual([o["image"] for o in v["steps"][0]["groups"][0]["options"]], [True, False])
        import base64
        self.assertEqual(self.api.post("/api/add/installer/image", {"id": pub["id"], "option": "0.0.0"})[1], {"type": "image/png", "data": base64.b64encode(png).decode()})
        self.assertIn("none", self.api.post("/api/add/installer/image", {"id": pub["id"], "option": "0.0.1"})[1])
        self.api.post("/api/updater/stop", {"run": got["run"]})
        self.ended(got["run"])

    def test_stopped_while_it_waits_for_answers_nothing_is_changed(self):
        pub, run = self.asking()
        before = (self.root / "profiles" / instance.load(self.root).profile / "modlist.txt").read_bytes()
        self.api.post("/api/updater/stop", {"run": run["id"]})
        run = self.ended(run["id"])
        self.assertEqual((run["state"], run["asks"]), ("stopped", False))
        self.assertEqual((self.root / "profiles" / instance.load(self.root).profile / "modlist.txt").read_bytes(), before)

    def test_an_update_finished_on_install_mods_is_taken_in_by_its_run(self):
        """MT83, the owner's report: the questions answered and "Update mod" pressed on Install mods; the run
        stood at "waits for you" for good."""
        pub, run = self.asking()
        rec = self.api._staged[pub["id"]]
        self.api.post("/api/add/choose", {"id": pub["id"], "picks": {"0.0": [0]}})
        run = self.ended(run["id"])
        self.assertEqual(run["state"], "done")
        # The same, for a run that was handed over: it is looked at again whenever the page asks.
        self.api.updater.runs[run["id"]].update(state="yours", handed=True, job="", summary="Waits for you.")
        self.api.updater._stage(self.api.updater.runs[run["id"]], "install")["state"] = "waiting"
        self.assertEqual(rec["state"], "installed")
        again = next(r for r in self.api.get("/api/updater", {})[1]["runs"] if r["id"] == run["id"])
        self.assertEqual((again["state"], again["handed"], again["job"], [s for s in self.stages(again) if s[1] not in ("done", "skipped")]), ("done", False, run["job"], []))
        self.assertIn("was installed from Install mods", again["summary"])
        self.assertIn("installed from Install mods: “%s” is in the modlist" % rec["name"], [t["text"] for st in again["stages"] for t in st["tasks"]])

    def test_the_sessions_adds_are_not_read_back_for_every_answer_and_a_revert_is_seen_at_once(self):
        """WHY§155: every job's plan was read for each of several answers; slower with each install."""
        from modtrap import addjob
        pub, run = self.asking()
        self.api.post("/api/add/choose", {"id": pub["id"], "picks": {"0.0": [0]}})
        run = self.ended(run["id"])
        self.settle()
        read, whole = [], addjob.AddJob.summary
        addjob.AddJob.summary = staticmethod(lambda p: read.append(p.name) or whole(p))
        try:
            first = self.api.changes.jobs()
            self.assertEqual(([j["state"] for j in first], self.api.changes.jobs(), self.api.changes.jobs()), (["added"], first, first))
            self.assertLessEqual(len(read), 1)
            self.api.post("/api/updater/revert", {"run": run["id"]})
            self.settle()
            self.assertEqual([j["state"] for j in self.api.changes.jobs()], ["reverted"])
        finally:
            addjob.AddJob.summary = whole

    def test_a_file_downloaded_before_is_used_and_no_page_is_opened(self):
        # In the browser's folder from an earlier day, under whatever name: of the file's size to the byte, and saved
        # from the mod's page, as the browser's own mark on it says.
        self.api.updating.mark_reader = lambda p: "[ZoneTransfer]\r\nZoneId=3\r\nReferrerUrl=https://www.nexusmods.com/skyrimspecialedition/mods/4321\r\n" if "last week" in Path(p).name else ""
        fx.write(self.browser / "something saved last week", self.data)
        fx.write(self.browser / "not it.zip", a_zip({"readme.txt": b"another file"}))
        got = self.api.post("/api/updater/start", {"mod": "Quill"})[1]
        self.assertEqual(got["open"], "")
        run = self.ended(got["run"])
        self.assertEqual(run["state"], "done", run["summary"])
        self.assertEqual(self.stages(run)[1], ("download", "skipped"))
        r = self.api.get("/api/downloads", {})[1]["rows"][0]
        self.assertEqual((r["file"], r["where"]), ("something saved last week.zip", "ModTrap's downloads folder"))
        self.assertTrue((self.browser / "not it.zip").is_file())

    def test_another_file_of_the_same_size_is_never_taken(self):
        """MT126: in a folder of thousands of archives, another mod's has the same number of bytes."""
        dl = self.root / "downloads"
        other = b"PK" + b"z" * (len(self.data) - 2)
        fx.write(dl / "Reed - Quill Patch-9876-1-0-1700000000.zip", other)
        fx.write(dl / "Reed - Quill Patch-9876-1-0-1700000000.zip.meta", meta(gameName="SkyrimSE", modID=9876, fileID=5, version="1.0"))
        fx.write(dl / "nameless.zip", other)
        fx.write(self.browser / "Quill 4321 1.3 2026-11-20T00-00Z Aa1OlderCode.zip", other)
        fx.write(self.browser / "nameless too.zip", other)
        when = updating._when                                                                       # they lie there since last week
        old = {(self.browser / "nameless too.zip").stat().st_ino, (dl / "nameless.zip").stat().st_ino}
        updating._when = lambda st: 0 if st.st_ino in old else when(st)
        self.addCleanup(setattr, updating, "_when", when)
        # A record left by an earlier ModTrap, which had taken such a file for this one.
        downloads.refer(dl / "Reed - Quill Patch-9876-1-0-1700000000.zip", {"host": "nexus", "game": "skyrimspecialedition", "mod_id": 4321, "file_id": 113, "version": "1.4"}, "found")
        got = self.api.post("/api/updater/start", {"mod": "Quill"})[1]
        self.assertIn("file_id=113", got["open"])                                                   # the page is opened: nothing here is the file
        fx.write(self.browser / "Quill 4321 1.4 2026-11-21T00-00Z Zx9InventedQ.zip", self.data)
        run = self.ended(got["run"])
        self.assertEqual(run["state"], "done", run["summary"])
        self.assertEqual((self.root / "mods" / "Quill 1.4" / "textures" / "quill" / "new.dds").read_bytes(), b"newer")

    def test_a_mod_made_from_a_wrong_file_is_named_on_home(self):
        fx.write(self.root / "mods" / "Quill" / "meta.ini", meta(gameName="SkyrimSE", modid=4321, version="1.4", installationFile="Reed - Quill Patch-9876-1-0-1700000000.7z", files=[(4321, 113)]))
        key = self.api._updates_for()[0]
        self.api._updates_for = lambda: (key, {"Quill"})
        self.api.open(str(self.root), wait=True)
        self.assertEqual({r["mod"]: r["state"] for r in self.api.get("/api/updates", {})[1]["rows"]}["Quill"], "maybe")
        self.api._home_newer = None
        for _ in range(200):
            got = self.api.get("/api/home", {})[1]["updates"]
            if got["wrong"]:
                break
            time.sleep(0.02)
        self.assertEqual(got["wrong"], ["Quill"])

    def test_a_newer_version_put_in_by_hand_keeps_where_the_mod_came_from(self):
        """MT126: whatever told ModTrap the older version's source, the newer one has it in a record of its own."""
        mods, key = self.root / "mods", self.api._updates_for()[0]
        fx.write(mods / "Bramble" / "meta.ini", meta(installationFile="Bramble-v1.7.0.zip"))
        fx.write(self.root / "downloads" / "Bramble-v1.7.0.zip", b"an archive")
        self.api.updating.mark_reader = lambda p: "[ZoneTransfer]\r\nZoneId=3\r\nReferrerUrl=https://github.com/invented-owner/bramble/releases/tag/v1.7.0\r\n" if Path(p).name == "Bramble-v1.7.0.zip" else ""
        self.api.open(str(self.root), wait=True)
        self.assertEqual(self.api._source_for("Bramble", "Bramble 1.8.0", {"mod_id": 0}), {"url": "https://github.com/invented-owner/bramble"})
        # Its own record, with the older release in the address: the repository is handed on, not the release.
        fx.write(mods / "Bramble" / "meta.ini", meta(url="https://github.com/invented-owner/bramble/releases/download/v1.7.0/Bramble.zip"))
        self.assertEqual(self.api._source_for("Bramble", "Bramble 1.8.0"), {"url": "https://github.com/invented-owner/bramble"})
        # Nexus: the mod's number, by MO2's own name of the game; an archive that says it is of another page is of that one.
        self.assertEqual(self.api._source_for("Quill", "Quill 1.4", {"mod_id": 4321}), {"game": "SkyrimSE", "mod_id": 4321})
        self.assertEqual(self.api._source_for("Quill", "Quill 2", {"mod_id": 5555}), {"game": "SkyrimSE", "mod_id": 5555})
        # The owner's own link goes with the mod too, without the older release.
        given = sources.given_load()
        given["links"][key] = {"bramble": "https://github.com/invented-owner/bramble/releases/tag/v1.7.0"}
        sources.given_save(given)
        self.api._source_for("Bramble", "Bramble 1.8.0")
        self.assertEqual(sources.given_load()["links"][key]["bramble 1.8.0"], "https://github.com/invented-owner/bramble")

    def test_a_file_in_mo2s_downloads_folder_is_used_from_there_and_stays(self):
        dl = self.root / "downloads"
        fx.write(dl / "renamed by mo2.zip", self.data)
        fx.write(dl / "renamed by mo2.zip.meta", meta(gameName="SkyrimSE", modID=4321, fileID=113, version="1.4"))
        got = self.api.post("/api/updater/start", {"mod": "Quill"})[1]
        self.assertEqual(got["open"], "")
        run = self.ended(got["run"])
        self.assertEqual(run["state"], "done", run["summary"])
        self.assertTrue((dl / "renamed by mo2.zip").is_file())                                      # MO2's file stays where it is
        r = self.api.get("/api/downloads", {})[1]["rows"][0]
        self.assertEqual((r["file"], r["where"], r["there"]), ("renamed by mo2.zip", "MO2's downloads folder", True))
        self.assertEqual(list(downloads.folder().glob("*.zip")), [])

    def test_with_the_key_of_a_paying_account_modtrap_fetches_the_file_itself(self):
        self.net.answers["users/validate"] = (200, {}, {"user_id": 1, "is_premium": True})
        self.net.answers["/mods/updated?period=1m"] = (200, {}, [])
        self.net.answers["/mods/4321/files"] = (200, {}, files_answer([(111, "Quill-4321-1-2.7z", "1.2", 4, 100), (113, "Quill-4321-1-4.zip", "1.4", 1, int(time.time()))],
                                                                       [(111, 113, "Quill-4321-1-2.7z", "Quill-4321-1-4.zip")]))
        self.assertEqual(self.api.post("/api/updates/key", {"key": "INVENTEDKEY0123456789abcdef"})[1], {"key": True, "premium": True})   # said at once
        self.api.post("/api/updates/scan", {})
        for _ in range(400):
            st = self.api.get("/api/updates", {})[1]
            if st["scan"]["state"] != "going" and st["premium"]:
                break
            time.sleep(0.02)
        got = self.api.post("/api/updater/start", {"mod": "Quill"})[1]
        self.assertEqual(got["open"], "")                                                            # no page at all
        run = self.ended(got["run"])
        self.assertEqual((run["state"], self.stages(run)[1]), ("done", ("download", "done")), run["summary"])
        r = self.api.get("/api/downloads", {})[1]["rows"][0]
        self.assertEqual((r["how"], r["where"], r["installed_as"]), ("fetched by ModTrap from Nexus, with your key", "ModTrap's downloads folder", "Quill 1.4"))

    def test_a_second_press_while_the_first_is_being_begun_starts_nothing_more(self):
        """WHY§118: the owner pressed twice while the first press was still looking for the file, and got two updates."""
        self.api.updater._starting.add("Quill")
        self.assertEqual(self.api.post("/api/updater/start", {"mod": "Quill"})[1], {"run": "", "open": "", "again": True})
        self.assertEqual(self.api.get("/api/updater", {})[1]["runs"], [])
        self.api.updater._starting.discard("Quill")

    def test_updates_of_a_queue_are_begun_one_after_another(self):
        """MT94: "Update all". The mods are begun in the order given, the next once none is going or waiting for
        its download; one that is in the queue or going already is passed over; a page no press of the owner's
        opened is offered on its row; one that cannot be begun gets a row with its reason; the queue can be emptied."""
        up = self.api.updater
        up.queue_poll = 0.02
        up._starting.add("held for the test")                           # nothing is begun for now
        got = self.api.post("/api/updater/queue", {"mods": ["Quill", "Quill", "No Such Mod", "Lantern"]})[1]
        self.assertEqual((got["queued"], got["passed"], got["queue"]), (["Quill", "Lantern"], ["Quill", "No Such Mod"], ["Quill", "Lantern"]))
        self.assertEqual(self.api.post("/api/updater/queue", {"mods": ["Lantern"]})[1]["queued"], [])           # in the queue already
        time.sleep(0.2)
        st = self.api.get("/api/updater", {})[1]
        self.assertEqual((st["queue"], st["runs"], st["going"]), (["Quill", "Lantern"], [], True))
        self.assertEqual(self.api.post("/api/updater/queue/clear", {})[1], {"left": ["Quill", "Lantern"]})
        self.assertEqual(self.api.get("/api/updater", {})[1]["queue"], [])
        # Begun one after another: the first waits for its download and holds the second back.
        up._starting.discard("held for the test")
        self.api.post("/api/updater/queue", {"mods": ["Quill", "Lantern"]})
        for _ in range(300):
            st = self.api.get("/api/updater", {})[1]
            if st["runs"]:
                break
            time.sleep(0.02)
        self.assertEqual(([r["mod"] for r in st["runs"]], st["queue"]), (["Quill"], ["Lantern"]))
        run = st["runs"][0]
        self.assertTrue(run["waits_page"] and run["needs_open"] and run["open"])          # its row offers the page
        self.assertTrue(self.api.post("/api/updater/queue", {"mods": ["Quill"]})[1]["passed"] == ["Quill"])    # going already
        time.sleep(0.3)
        self.assertEqual(self.api.get("/api/updater", {})[1]["queue"], ["Lantern"])        # still held back
        self.api.post("/api/updater/stop", {"run": run["id"]})
        for _ in range(300):
            st = self.api.get("/api/updater", {})[1]
            if not st["queue"] and len(st["runs"]) == 2 and all(r["state"] not in ("going",) for r in st["runs"]):
                break
            time.sleep(0.02)
        self.assertEqual(st["queue"], [])
        second = next(r for r in st["runs"] if r["mod"] == "Lantern")
        self.assertIn(second["state"], ("failed", "yours", "stopped"))                     # a mod with no source: told on its own row
        self.assertTrue(second["summary"])
        self.assertIn("put in the queue, to be begun one after another: Quill, Lantern", "\n".join(x["text"] for x in logbook.lines_after(0)[0]))
        self.api.changes = None
        with self.assertRaises(api.Bad):
            self.api.post("/api/updater/queue", {"mods": ["Quill"]})
        with self.assertRaises(api.Bad):
            self.api.post("/api/updater/queue", {"mods": []})

    def test_stopping_and_what_cannot_be_updated(self):
        got = self.api.post("/api/updater/start", {"mod": "Quill"})[1]
        self.assertTrue(self.api.post("/api/updater/start", {"mod": "Quill"})[1]["again"])           # one run for a mod
        self.assertEqual(self.api.post("/api/updater/reopen", {"run": got["run"]})[1]["open"], got["open"])
        self.api.post("/api/updater/stop", {"run": got["run"]})
        run = self.ended(got["run"])
        self.assertEqual((run["state"], run["summary"]), ("stopped", "Stopped. Nothing of the modlist was changed."))
        self.assertTrue(instance.load(self.root).mod("Quill").enabled)
        self.assertEqual(self.api.post("/api/updater/clear", {})[1], {"cleared": 1})
        with self.assertRaises(api.Bad):
            self.api.post("/api/updater/start", {"mod": "No Such Mod"})
        self.api.changes = None
        with self.assertRaises(api.Bad):
            self.api.post("/api/updater/start", {"mod": "Quill"})

    def test_a_separator_is_added_below_a_mod_and_registered_in_mo2(self):
        """MT55: a folder "<name>_separator" in MO2's mods folder and its line in the profile's list, right below the
        mod named; through the add job, so that it can be taken out again."""
        before = instance.load(self.root)
        quill = before.mod("Quill").priority
        got = self.api.post("/api/separator/add", {"name": "  My   Things ", "below": "Quill"})[1]
        self.assertEqual((got["name"], got["priority"]), ("My Things_separator", quill + 1))
        inst = instance.load(self.root)
        sep = inst.mod("My Things_separator")
        self.assertEqual((sep.kind, sep.priority, inst.mod("Quill").priority), ("separator", quill + 1, quill))
        self.assertTrue((self.root / "mods" / "My Things_separator").is_dir())
        self.assertIn(b"My Things_separator\r\n", (self.root / "profiles" / "Default" / "modlist.txt").read_bytes())
        self.assertEqual([n for n, _a in inst.load_order], [n for n, _a in before.load_order])            # the load order is untouched
        for _ in range(400):
            if not self.api.unsettled():
                break
            time.sleep(0.02)
        self.assertIn("My Things_separator", [x["mod"] for x in self.api.get("/api/installed", {})[1]["rows"]])
        for bad in ({"name": "", "below": "Quill"}, {"name": "a/b", "below": "Quill"}, {"name": "My Things", "below": "Quill"}, {"name": "Other", "below": "No Such Mod"}):
            with self.assertRaises(api.Bad):
                self.api.post("/api/separator/add", bad)
        self.api.post("/api/add/revert", {"job": got["job"]})
        self.assertIsNone(instance.load(self.root).mod("My Things_separator"))
        self.assertFalse((self.root / "mods" / "My Things_separator").exists())

    def test_modtraps_downloads_folder_can_be_named(self):
        other = Path(self.tmp.name) / "My ModTrap downloads"
        self.assertEqual(self.api.post("/api/downloads/folder", {"path": str(other)})[1]["folder"], str(other))
        self.assertTrue(other.is_dir())
        st = self.api.get("/api/downloads", {})[1]
        self.assertEqual((st["folder"], st["own"], st["rows"]), (str(other), False, []))
        self.api.post("/api/downloads/folder", {"path": ""})
        self.assertTrue(self.api.get("/api/downloads", {})[1]["own"])
        with self.assertRaises(api.Bad):
            self.api.post("/api/downloads/folder", {"path": "not a full path"})


if __name__ == "__main__":
    unittest.main()
