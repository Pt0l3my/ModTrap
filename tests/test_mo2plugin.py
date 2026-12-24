"""The MO2 plugin that raises "Failed to run" after every run, found in MO2's own log and switched off for ModTrap's
runs only (MT92). The plugin file here is invented, and only parsed, never run."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from modtrap import api, changes, history, logbook, mo2plugin
from tests import _fixtures as fx

LOG = ("[2026-12-11 21:23:22.429 I] starting Mod Organizer version 2.5.2\r\n"
       "[2026-12-11 21:26:38.807 E] Failed to run 'Invented Tool'. The logs might have more information. AttributeError: 'Labeler' object has no attribute 'finder'\r\n"
       "[2026-12-11 21:26:38.807 E] \r\n"
       "[2026-12-11 21:26:38.807 E] At:\r\n"
       "[2026-12-11 21:26:38.807 E]   C:/Modlists/Example/plugins\\invented_tools\\labeler.py(9): onFinishedRunCallback\r\n")

PLUGIN = '''import mobase

LABEL = "Invented Labeler"


class Labeler(mobase.IPlugin):
    def onFinishedRunCallback(self, path, code):
        return self.finder.find(path)

    def name(self):
        return LABEL

    def master(self):
        return self.__tr("Invented Tools")

    def __tr(self, text):
        return text


class Other(mobase.IPlugin):
    def name(self):
        return "Something Else"
'''

INI = (b"[General]\r\ngameName=Skyrim Special Edition\r\n\r\n"
       b"[PluginPersistance]\r\nOther%20Plugin\\enabled=true\r\n\r\n[Settings]\r\nlanguage=en\r\n")


class Reading(unittest.TestCase):
    def test_the_key_is_written_as_qt_writes_one(self) -> None:
        """MO01§19: letters, digits, "_", "-", "." as they are; "/" as "\\"; anything else as %XX or %UXXXX."""
        self.assertEqual(mo2plugin.qt_key("Crash Log Labeler"), "Crash%20Log%20Labeler\\enabled")
        self.assertEqual(mo2plugin.qt_key("A_b-c.d"), "A_b-c.d\\enabled")
        self.assertEqual(mo2plugin.qt_key("Café ✓"), "Caf%E9%20%U2713\\enabled")

    def test_the_failing_plugin_is_read_from_the_log_and_its_file(self) -> None:
        at = mo2plugin.failing(LOG)
        self.assertEqual(at, {"rel": "plugins/invented_tools/labeler.py", "line": 9, "function": "onFinishedRunCallback"})
        self.assertIsNone(mo2plugin.failing("[I] nothing failed\r\n"))
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "labeler.py"
            f.write_text(PLUGIN, encoding="utf-8")
            self.assertEqual(mo2plugin.plugin_of(f, 9), {"class": "Labeler", "name": "Invented Labeler", "master": "Invented Tools"})
            self.assertEqual(mo2plugin.plugin_of(f, 22)["name"], "Something Else")
            self.assertIsNone(mo2plugin.plugin_of(f, 1))                          # no class around that line
            f.write_text("def broken(:\n", encoding="utf-8")
            self.assertIsNone(mo2plugin.plugin_of(f, 1))
            self.assertIsNone(mo2plugin.plugin_of(Path(t) / "none.py", 3))

    def test_one_line_of_mo2s_settings_is_written_and_taken_back_every_other_byte_kept(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / "ModOrganizer.ini").write_bytes(INI)
            self.assertIsNone(mo2plugin.enabled(root, "Invented Tools"))
            kept = mo2plugin.set_enabled(root, "Invented Tools", "false", root / "kept")
            self.assertEqual((root / "kept" / kept).read_bytes(), INI)
            self.assertEqual((root / "ModOrganizer.ini").read_bytes(), INI.replace(b"Other%20Plugin\\enabled=true\r\n",
                                                                                   b"Other%20Plugin\\enabled=true\r\nInvented%20Tools\\enabled=false\r\n"))
            self.assertEqual(mo2plugin.enabled(root, "Invented Tools"), "false")
            mo2plugin.set_enabled(root, "Invented Tools", None, None)            # it named none before: the line goes
            self.assertEqual((root / "ModOrganizer.ini").read_bytes(), INI)
            mo2plugin.set_enabled(root, "Other Plugin", "false", None)
            mo2plugin.set_enabled(root, "Other Plugin", "true", None)
            self.assertEqual((root / "ModOrganizer.ini").read_bytes(), INI)
            (root / "ModOrganizer.ini").write_bytes(b"[General]\nx=1\n")            # no such section yet
            mo2plugin.set_enabled(root, "Invented Tools", "false", None)
            self.assertEqual((root / "ModOrganizer.ini").read_bytes(), b"[General]\nx=1\n[PluginPersistance]\nInvented%20Tools\\enabled=false\n")


class ForModTrapsRuns(unittest.TestCase):
    def setUp(self) -> None:
        logbook.set_console(False)
        logbook.clear()
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["MODTRAP_HOME"] = str(Path(self.tmp.name) / "home")
        self.root = fx.small_list(Path(self.tmp.name) / "Example List")
        fx.write(self.root / "ModOrganizer.exe", b"not a real program")
        fx.write(self.root / "plugins" / "invented_tools" / "labeler.py", PLUGIN.encode("utf-8"))
        ini = self.root / "ModOrganizer.ini"
        ini.write_bytes(ini.read_bytes() + b"\r\n[PluginPersistance]\r\nOther%20Plugin\\enabled=true\r\n")
        self.ini_before = ini.read_bytes()
        self.api = api.Api()
        self.mo2_running: bool | None = False
        self.api.running = lambda image: self.mo2_running if image == "ModOrganizer.exe" else None
        self.api.program_paths = lambda image: [str(self.root / "ModOrganizer.exe")] if self.mo2_running else []
        self.api.launcher = lambda cmd, cwd: None
        self.api.changes = changes.Changes(self.api, require_probe=False)
        self.api.open(str(self.root), wait=True)

    def tearDown(self) -> None:
        os.environ.pop("MODTRAP_HOME", None)
        self.tmp.cleanup()
        logbook.set_console(True)

    def test_learnt_from_the_log_switched_off_for_a_run_and_back_on_after(self) -> None:
        """MT92, the owner: "yes" to "should ModTrap turn off the MO2 plugin that raises "Failed to run"?"."""
        ini = self.root / "ModOrganizer.ini"
        sdir = self.api.store.dir(self.api.session.id)
        fx.write(self.root / "logs" / "mo_interface.log", LOG.encode("utf-8"))
        self.api.mo2_message_closed("ModOrganizer.exe")
        rec = self.api._json_of(sdir / api.Api.FAILING)
        self.assertEqual((rec["name"], rec["plugin"], rec["class"], rec["file"]), ("Invented Tools", "Invented Labeler", "Labeler", "plugins/invented_tools/labeler.py"))
        text = " ".join(ln["text"] for ln in logbook.lines_after(0)[0])
        self.assertIn("MO2's log names the plugin that fails after every run: “Invented Labeler”, which follows the switch of “Invented Tools”", text)
        self.assertEqual(ini.read_bytes(), self.ini_before)                          # learning it changes nothing
        # A run: switched off just before MO2 is started, the file as it was kept first.
        self.api._launch(["ModOrganizer.exe", "run", "x"], str(self.root))
        self.assertEqual(mo2plugin.enabled(self.root, "Invented Tools"), "false")
        kept = self.api._json_of(sdir / api.Api.SWITCHED)
        self.assertEqual((sdir / "tool-settings" / kept["kept"]).read_bytes(), self.ini_before)
        # While MO2 runs, or a job of ModTrap's is in hand, it is not put back.
        self.mo2_running = True
        self.api._mo2_plugin_back()
        self.assertEqual(mo2plugin.enabled(self.root, "Invented Tools"), "false")
        self.mo2_running = False
        self.api._mo2_plugin_back()
        self.assertEqual(ini.read_bytes(), self.ini_before)                           # as it was: the file named none
        self.assertFalse((sdir / api.Api.SWITCHED).exists())
        kinds = [(e["kind"], e.get("now", "")) for e in history.History(sdir).all() if e["kind"] == "mo2 settings changed"]
        self.assertEqual([k for k, _n in kinds], ["mo2 settings changed", "mo2 settings changed"])
        # The setting off: left as it is.
        self.api.post("/api/settings", {"name": "mo2_plugin_off", "value": False})
        self.api._launch(["ModOrganizer.exe", "run", "x"], str(self.root))
        self.assertEqual(ini.read_bytes(), self.ini_before)
        # Switched off by the owner already: nothing to do, and nothing put back.
        self.api.post("/api/settings", {"name": "mo2_plugin_off", "value": True})
        mo2plugin.set_enabled(self.root, "Invented Tools", "false", None)
        owners = ini.read_bytes()
        self.api._launch(["ModOrganizer.exe", "run", "x"], str(self.root))
        self.api._mo2_plugin_back()
        self.assertEqual(ini.read_bytes(), owners)

    def test_the_first_message_counts_also_when_the_pc_has_only_just_started(self) -> None:
        fx.write(self.root / "logs" / "mo_interface.log", LOG.encode("utf-8"))
        kept = self.api.store.dir(self.api.session.id) / api.Api.FAILING
        with mock.patch("time.monotonic", lambda: 3.0):
            self.api.mo2_message_closed("ModOrganizer.exe")
            self.assertTrue(kept.is_file())
            kept.unlink()
            self.api.mo2_message_closed("ModOrganizer.exe")                          # the same message, a moment later
            self.assertFalse(kept.exists())

    def test_a_modtrap_ended_in_between_puts_it_back_at_its_next_start(self) -> None:
        sdir = self.api.store.dir(self.api.session.id)
        fx.write(self.root / "logs" / "mo_interface.log", LOG.encode("utf-8"))
        self.api.mo2_message_closed("ModOrganizer.exe")
        self.api._launch(["ModOrganizer.exe", "run", "x"], str(self.root))
        self.assertEqual(mo2plugin.enabled(self.root, "Invented Tools"), "false")
        again = api.Api()                                                             # the next start of ModTrap
        again.running = lambda image: False
        again.program_paths = lambda image: []
        again.open(str(self.root), wait=True)
        again.state()
        self.assertEqual((self.root / "ModOrganizer.ini").read_bytes(), self.ini_before)
        self.assertFalse((sdir / api.Api.SWITCHED).exists())


if __name__ == "__main__":
    unittest.main()
