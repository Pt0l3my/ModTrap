"""Mods transferred from another modlist (MT89): the other modlist is only read; an enabled mod goes through the add
like any install, a disabled mod and a separator are placed as they are, and ModTrap's own notes go with each."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

from modtrap import api, changes, instance, logbook, model, plugin, sessions, sources
from modtrap.server import Bad

from . import _fixtures as fx
from .test_intake import snapshot

META = b"[General]\r\ngameName=SkyrimSE\r\nmodid=4242\r\nversion=1.2.0\r\nnotes=an invented note\r\n"
COLOUR = b"[General]\r\ncolor=@Variant(\\0\\0\\0\\x43\\x1\\xff\\xff\\xaa\\xaa\\0\\0\\xff\\xff\\0\\0)\r\n"


def other_list(root: Path) -> Path:
    """The modlist mods are transferred from. As MO2 lists it, lowest priority first: Fern, Quill (a name the open
    modlist has too), the separator Marsh, Reed, Moss (disabled, its master nowhere), Thorn (which needs Reed)."""
    b = plugin.build
    return fx.make_instance(root, [
        ("+", "Thorn", {"Thorn.esp": b(("Skyrim.esm", "Reed.esp")), "meta.ini": META, "notes.txt": b"thorn"}),
        ("-", "Moss", {"Moss.esp": b(("Skyrim.esm", "Nowhere.esp")), "readme.txt": b"moss"}),
        ("+", "Reed", {"Reed.esp": b(("Skyrim.esm",))}),
        ("-", "Marsh_separator", {"meta.ini": COLOUR}),
        ("+", "Quill", {"Quill.esp": b(("Skyrim.esm",))}),
        ("+", "Fern", {"Fern.esp": b(("Skyrim.esm",))}),
    ], load_order=["Fern.esp", "Quill.esp", "Reed.esp", "Thorn.esp"])


class Transfer(unittest.TestCase):
    def setUp(self) -> None:
        logbook.set_console(False)
        logbook.clear()
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["MODTRAP_HOME"] = str(Path(self.tmp.name) / "home")
        self.root = fx.small_list(Path(self.tmp.name) / "Example List")
        self.other = other_list(Path(self.tmp.name) / "Other List")
        fx.write(self.root / "ModOrganizer.exe", b"not a real program")
        self.api = api.Api()
        self.mo2_running: bool | None = False
        self.api.running = lambda image: self.mo2_running if image == "ModOrganizer.exe" else None
        self.api.changes = changes.Changes(self.api, require_probe=False)
        self.api.open(str(self.root), wait=True)
        self.there = snapshot(self.other)

    def tearDown(self) -> None:
        self.ready()
        os.environ.pop("MODTRAP_HOME", None)
        self.tmp.cleanup()
        logbook.set_console(True)

    def ready(self) -> None:
        for _ in range(500):
            if self.api.status == "ready" and not self.api.unsettled():
                return
            time.sleep(0.02)

    def opened(self) -> dict:
        self.api.post("/api/transfer/open", {"folder": str(self.other)})
        for _ in range(500):
            st = self.api.post("/api/transfer", {})[1]
            if st["state"] != "reading":
                return st
            time.sleep(0.02)
        self.fail("the other modlist was never read")

    def install(self, ids: list[str], before: str) -> dict:
        body = {"mods": [], "staged": ids, "before": before}
        for _ in range(500):
            self.ready()
            got = self.api.post("/api/add", body)[1]
            if not got["looking"] and not got["unpacking"]:
                break
            time.sleep(0.02)
        needs = next(s for s in got["steps"] if s["key"] == "needs")
        self.assertEqual(needs["state"], "done", needs["items"])
        out = self.api.post("/api/add/run", body)[1]
        self.ready()
        return out

    def listed(self) -> list[tuple[str, bool]]:
        return [(m.name, m.enabled) for m in instance.load(self.root).mods if m.kind in ("mod", "separator")]

    def test_the_other_modlist_is_read_and_never_the_open_one(self) -> None:
        st = self.api.post("/api/transfer", {})[1]
        self.assertEqual((st["state"], st["rows"], st["into"]), ("none", None, "Example List"))
        with self.assertRaises(Bad) as c:
            self.api.post("/api/transfer/open", {"folder": str(self.root)})
        self.assertIn("that is the modlist that is open", str(c.exception))
        with self.assertRaises(Bad):
            self.api.post("/api/transfer/take", {"mods": ["Reed"]})                # nothing is read yet
        self.api.post("/api/transfer/open", {"folder": str(Path(self.tmp.name) / "nowhere")})
        for _ in range(500):
            st = self.api.post("/api/transfer", {})[1]
            if st["state"] != "reading":
                break
            time.sleep(0.02)
        self.assertEqual((st["state"], bool(st["error"]), st["rows"]), ("error", True, None))
        st = self.opened()
        self.assertEqual((st["state"], st["name"], st["profile"], st["profiles"]), ("ready", "Other List", "Default", ["Default"]))
        self.assertEqual([(r["name"], r["kind"], r["enabled"], r["there"]) for r in st["rows"]],
                         [("Fern", "mod", True, False), ("Quill", "mod", True, True), ("Marsh_separator", "separator", False, False),
                          ("Reed", "mod", True, False), ("Moss", "mod", False, False), ("Thorn", "mod", True, False)])
        self.assertEqual(self.api.post("/api/transfer", {"rows": False})[1]["rows"], None)

    def test_already_there_is_what_the_open_modlists_mods_folder_holds_now(self) -> None:
        """MT93: a mod transferred and then taken out again is free again, with no word of the owner's needed. What
        is "there" is read in the open modlist's mods folder each time the rows are asked for, never in what
        ModTrap read a while ago or transferred once; and where the two differ, the page is told to read again."""
        import shutil
        st = self.opened()
        got = {r["name"]: r["there"] for r in st["rows"]}
        self.assertEqual((got["Quill"], got["Reed"], st["stale"]), (True, False, False))
        # Uninstalled through ModTrap (MT66): its folder left the mods folder, and the row says so at once.
        self.api.post("/api/list/uninstall", {"mods": ["Quill"], "sure": True})
        self.ready()
        st = self.api.post("/api/transfer", {})[1]
        self.assertEqual(({r["name"]: r["there"] for r in st["rows"]}["Quill"], st["stale"]), (False, False))
        # A folder that came outside ModTrap (MO2, Windows): the row follows the folder, and the page is told
        # that the open modlist is to be read again before anything goes over.
        shutil.copytree(self.other / "mods" / "Reed", self.root / "mods" / "Reed")
        st = self.api.post("/api/transfer", {})[1]
        self.assertEqual(({r["name"]: r["there"] for r in st["rows"]}["Reed"], st["stale"]), (True, True))
        self.api.post("/api/rescan", {})
        self.ready()
        st = self.api.post("/api/transfer", {})[1]
        self.assertEqual(({r["name"]: r["there"] for r in st["rows"]}["Reed"], st["stale"]), (True, False))
        # And one that went: free again, and the same word to the page.
        shutil.rmtree(self.root / "mods" / "Reed")
        st = self.api.post("/api/transfer", {})[1]
        self.assertEqual(({r["name"]: r["there"] for r in st["rows"]}["Reed"], st["stale"]), (False, True))

    def test_mods_and_a_separator_go_over_in_their_order_with_what_modtrap_knows_of_them(self) -> None:
        """MT89, the owner: "When a mod (or mods) get transferred, also transfer source and other information
        modtrap has." """
        before = snapshot(self.root)
        self.opened()
        src_key, dst_key = sessions.modlist_key(str(self.other)), sessions.modlist_key(str(self.root))
        given = sources.given_load()
        given["links"][src_key] = {"thorn": "https://example.org/thorn", "quill": "https://example.org/other-quill"}
        given["choices"][src_key] = {"thorn": {"mod": "Thorn", "archive": "Thorn-1.2.zip", "when": "2026-12-01T10:00:00", "groups": []}}
        given["favourites"][src_key] = ["reed"]
        given["links"][dst_key] = {"quill": "https://example.org/quill"}
        sources.given_save(given)
        # The separator and the disabled mod are placed as they are; the enabled one is not for this route.
        got = self.api.post("/api/transfer/place", {"items": ["Marsh_separator", "Reed", "Moss", "Quill_separator"], "before": "Lantern"})[1]
        self.ready()
        self.assertEqual((got["placed"], [(x["mod"], x["why"][:22]) for x in got["skipped"]]),
                         (["Marsh_separator", "Moss"], [("Reed", "it is enabled there: i"), ("Quill_separator", "it is not a mod or a s")]))
        # The enabled ones are taken in where they lie, and installed like any mod. A name the open modlist has is left out.
        took = self.api.post("/api/transfer/take", {"mods": ["Reed", "Quill", "Thorn"]})[1]["items"]
        self.assertEqual([(x["mod"], "id" in x) for x in took], [("Reed", True), ("Quill", False), ("Thorn", True)])
        self.assertIn("already has a mod of that name", took[1]["why"])
        ids = [x["id"] for x in took if "id" in x]
        self.assertEqual({self.api._staged[i]["root"] for i in ids}, {str(self.other / "mods" / "Reed"), str(self.other / "mods" / "Thorn")})
        out = self.install(ids, "Lantern")
        self.assertEqual([x["name"] for x in out["done"]["mods"]], ["Reed", "Thorn"])
        # In the open modlist: the block stands above "Lantern", in the other modlist's order, each as it was there.
        rows = self.listed()
        at = rows.index(("Lantern", True))
        self.assertEqual(rows[at - 4:at], [("Marsh_separator", False), ("Moss", False), ("Reed", True), ("Thorn", True)])
        lines = (self.root / "profiles" / "Default" / "modlist.txt").read_bytes().split(b"\r\n")
        self.assertIn(b"-Marsh_separator", lines)                                 # as MO2 itself writes a separator
        self.assertIn(b"-Moss", lines)
        inst = instance.load(self.root)
        self.assertEqual(inst.mod("Marsh_separator").kind, "separator")
        m = model.build(inst)
        self.assertEqual((m.issues, m.row("Reed.esp").active, m.row("Thorn.esp").active, m.row("Moss.esp")), ([], True, True, None))
        self.assertLess(m.row("Reed.esp").position, m.row("Thorn.esp").position)
        # MO2's own record of each goes over as it is, and every file with it.
        self.assertEqual((self.root / "mods" / "Thorn" / "meta.ini").read_bytes(), META)
        self.assertEqual((self.root / "mods" / "Marsh_separator" / "meta.ini").read_bytes(), COLOUR)
        moss = snapshot(self.root / "mods" / "Moss")
        self.assertEqual(sorted(moss), ["Moss.esp", "meta.ini", "readme.txt"])                # it had no record: ModTrap's own, as for any mod
        self.assertEqual({k: moss[k] for k in ("Moss.esp", "readme.txt")}, snapshot(self.other / "mods" / "Moss"))     # the files' own dates too
        self.assertTrue((self.root / "mods" / "Reed" / "meta.ini").is_file())                 # it had none: ModTrap's own, as for any mod
        # ModTrap's notes of each mod go with it; what the open modlist notes of a name stays.
        given = sources.given_load()
        self.assertEqual(given["links"][dst_key], {"quill": "https://example.org/quill", "thorn": "https://example.org/thorn"})
        self.assertEqual((given["choices"][dst_key]["thorn"]["archive"], given["favourites"][dst_key]), ("Thorn-1.2.zip", ["reed"]))
        # The other modlist is as it was, to the byte; the records of the transfer are gone from the work folder.
        self.assertEqual(snapshot(self.other), self.there)
        self.assertEqual([r for r in self.api._staged.values() if r.get("source") == "transfer"], [])
        self.assertEqual([p.name for p in self.api._incoming().iterdir() if p.name in ids], [])
        st = self.api.post("/api/transfer", {})[1]
        self.assertEqual([r["name"] for r in st["rows"] if not r["there"]], ["Fern"])
        # Each go has its Revert: the mods leave the open modlist again; the other one still has them.
        for j in self.api.changes.jobs():
            self.api.post("/api/add/revert", {"job": j["job"]})
            self.ready()
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(snapshot(self.other), self.there)

    def test_a_mod_that_needs_one_not_there_is_refused_and_mo2_must_be_closed(self) -> None:
        self.opened()
        took = self.api.post("/api/transfer/take", {"mods": ["Thorn"]})[1]["items"]
        body = {"mods": [], "staged": [took[0]["id"]], "before": "Lantern"}
        for _ in range(500):
            self.ready()
            got = self.api.post("/api/add", body)[1]
            if not got["looking"]:
                break
            time.sleep(0.02)
        self.assertNotEqual(next(s for s in got["steps"] if s["key"] == "needs")["state"], "done")       # Reed.esp is not there
        with self.assertRaises(Bad):
            self.api.post("/api/add/run", body)
        self.assertFalse((self.root / "mods" / "Thorn").exists())
        self.api.post("/api/add/forget", {"id": took[0]["id"]})
        self.assertTrue((self.other / "mods" / "Thorn" / "Thorn.esp").is_file())          # forgetting the record leaves the mod where it is
        self.mo2_running = True
        with self.assertRaises(Bad) as c:
            self.api.post("/api/transfer/place", {"items": ["Moss"], "before": ""})
        self.assertIn("MO2 must be closed", str(c.exception))
        self.assertEqual(snapshot(self.other), self.there)

    def test_a_mods_folder_is_opened_by_the_mods_name_and_nothing_else(self) -> None:
        """MT88: the page names a mod of the open modlist; ModTrap shows the folder it read for it."""
        shown: list[Path] = []
        self.api.opener = shown.append
        self.assertEqual(self.api.post("/api/mod/folder", {"mod": "lantern"})[1], {"opened": "Lantern"})
        self.assertEqual(shown, [self.root / "mods" / "Lantern"])
        for bad in ("Nobody", "DLC: Dawnguard", "..", str(self.other / "mods" / "Reed"), ""):
            with self.subTest(bad), self.assertRaises(Bad):
                self.api.post("/api/mod/folder", {"mod": bad})
        self.assertEqual(len(shown), 1)

        def fails(_p: Path) -> None:
            raise OSError("no file manager here")
        self.api.opener = fails
        with self.assertRaises(Bad) as c:
            self.api.post("/api/mod/folder", {"mod": "Lantern"})
        self.assertIn("could not be opened", str(c.exception))

    def test_what_the_page_tells_of_its_stalls_goes_to_the_log_in_numbers_and_modtraps_own_names(self) -> None:
        """WHY§159: a page that stands still cannot be seen from ModTrap's side; the browser can tell it."""
        logbook.clear()
        got = self.api.post("/api/page/slow", {"frames": 7, "total": 9400, "worst": 1900, "tab": "mods", "nodes": 1714782,
                                               "by": [["no script", 8200], ["renderJob", 900], ["C:\\Users\\someone\\x", 5], ["x" * 60, 1]],
                                               "big": [["/api/job", 93400], ["https://elsewhere.example/a", 9]]})[1]
        self.assertEqual(got, {"noted": True})
        text = " ".join(ln["text"] for ln in logbook.lines_after(0)[0])
        self.assertIn("its drawing stood still 7 time(s) in the last minute, 9.4 s in all, the longest 1.9 s; tab “mods”, 1,714,782 element(s)", text)
        self.assertIn("most of it in: no script (8200 ms), renderJob (900 ms)", text)
        self.assertIn("answers of more than half a megabyte: /api/job (93,400 KB)", text)
        self.assertNotIn("someone", text)
        self.assertNotIn("elsewhere", text)
        self.assertEqual(self.api.post("/api/page/slow", {"frames": 3})[1], {"noted": False})         # not again within half a minute
        # WHY§164: which browser, by family and main version, and how it tells a stall; said once even with no stall,
        # so that a log without a line of stalls says "none seen", not "could not tell".
        logbook.clear()
        self.api._slow_said = -60.0
        self.api.post("/api/page/slow", {"hello": True, "browser": "Firefox 140", "how": "beats"})
        self.api.post("/api/page/slow", {"hello": True, "browser": "Firefox 140", "how": "beats"})
        self.api.post("/api/page/slow", {"frames": 2, "total": 2600, "worst": 1400, "tab": "mods", "nodes": 150000, "browser": "Firefox 140", "how": "beats",
                                         "by": [["its round: state", 2600]], "big": []})
        self.api._slow_said = -60.0
        self.api.post("/api/page/slow", {"frames": 1, "total": 500, "worst": 500, "tab": "mods", "nodes": 5, "browser": "C:\\Users\\someone", "how": "x", "by": [], "big": []})
        lines = [ln["text"] for ln in logbook.lines_after(0)[0]]
        self.assertEqual(sum("shown in Firefox 140; it has told of no stall so far (told by the page's own heartbeat)" in x for x in lines), 1)
        self.assertTrue(any("150,000 element(s) on the page; Firefox 140, told by the page's own heartbeat; most of it in: its round: state (2600 ms)" in x for x in lines), lines)
        self.assertFalse(any("someone" in x for x in lines))

    def test_a_drive_without_room_refuses_before_the_first_file(self) -> None:
        from modtrap import addjob
        self.opened()
        spare, addjob.ROOM_SPARE = addjob.ROOM_SPARE, 1 << 60
        try:
            with self.assertRaises(Bad) as c:
                self.api.post("/api/transfer/place", {"items": ["Moss"], "before": ""})
        finally:
            addjob.ROOM_SPARE = spare
        self.assertIn("there is not room for 'Moss'", str(c.exception))
        self.assertFalse((self.root / "mods" / "Moss").exists())


if __name__ == "__main__":
    unittest.main()
