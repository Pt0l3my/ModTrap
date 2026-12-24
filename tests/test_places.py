"""The places in the load order of the plugins a demaster touched (MT104)."""

import unittest
from types import SimpleNamespace

from modtrap import places


def lists(order):
    """A stand-in for a modlist that was read: its load order, and nothing known of the mods."""
    return SimpleNamespace(instance=SimpleNamespace(load_order=[(n, True) for n in order]), row=lambda name: None)


BEFORE = ["Core.esm", "A.esp", "Trap.esp", "B.esp", "TrapPatch.esp", "C.esp", "Late.esp", "D.esp", "Made.esp"]
KEPT = places.note(BEFORE, [("Late.esp", "Patches", places.DEMASTERED), ("Made.esp", "Tool Output", places.DEMASTERED),
                            ("TrapPatch.esp", "Patches", places.OFF), ("Trap.esp", "Trap", places.OUT), ("late.ESP", "Twice", places.OUT)])


def rows(got):
    return {p["plugin"]: p for g in got["mods"] for p in g["plugins"]}


class Places(unittest.TestCase):
    def test_what_is_noted_is_the_order_and_each_plugin_once_with_its_place_and_its_mod(self) -> None:
        self.assertEqual(KEPT["order"], BEFORE)
        self.assertEqual([(x["plugin"], x["mod"], x["role"], x["position"]) for x in KEPT["places"]],
                         [("Late.esp", "Patches", "demastered", 6), ("Made.esp", "Tool Output", "demastered", 8),
                          ("TrapPatch.esp", "Patches", "switched off", 4), ("Trap.esp", "Trap", "taken out", 2)])

    def test_a_plugin_whose_number_changed_because_others_left_has_not_moved(self) -> None:
        """The owner: "notes plugin priority order number for each plugin … and ensures they are placed into the
        same priority". The number is said; the place is told by the plugins around it."""
        now = [n for n in BEFORE if n != "Trap.esp"]              # MO2 took the disabled mod's plugin off its lists
        got = places.read(KEPT, lists(now))
        r = rows(got)
        self.assertEqual((got["moved"], got["moves"]), ([], []))
        self.assertEqual((r["Late.esp"]["was"], r["Late.esp"]["now"], r["Late.esp"]["state"], r["Late.esp"]["left_above"]), (6, 5, "at its place", 1))
        self.assertEqual(r["Late.esp"]["words"], "at its place: its number changed because 1 plugin(s) that stood above it left the list")
        self.assertEqual((r["Trap.esp"]["state"], r["Trap.esp"]["now"]), ("gone", None))
        self.assertIn("a Revert of the demaster puts it back at its place", r["Trap.esp"]["words"])
        self.assertEqual(r["TrapPatch.esp"]["state"], "at its place")
        self.assertEqual([g["mod"] for g in got["mods"]], ["Trap", "Patches", "Tool Output"])          # by where their plugins stood
        # New plugins put in above it, or right beside it, do not move it either.
        got = places.read(KEPT, lists(["Core.esm", "New1.esp", "A.esp", "B.esp", "TrapPatch.esp", "C.esp", "New2.esp", "Late.esp", "New3.esp", "D.esp", "Made.esp"]))
        self.assertEqual((got["moved"], rows(got)["Late.esp"]["new_above"], rows(got)["Late.esp"]["state"]), ([], 2, "at its place"))

    def test_a_plugin_that_was_put_last_is_told_and_what_puts_it_back(self) -> None:
        """The owner: "I always end up with plugin files just showed into the bottom which won't work." """
        now = ["Core.esm", "A.esp", "B.esp", "TrapPatch.esp", "C.esp", "D.esp", "New.esp", "Late.esp", "Made.esp"]
        got = places.read(KEPT, lists(now))
        r = rows(got)
        self.assertEqual(got["moved"], ["Late.esp"])
        self.assertEqual((r["Late.esp"]["state"], r["Late.esp"]["words"]), ("moved", "moved: it stood between C.esp and D.esp, and now stands after New.esp"))
        self.assertEqual(got["moves"], [("Late.esp", "D.esp")])                 # directly after C.esp: before what follows it
        self.assertEqual(r["Made.esp"]["state"], "at its place")
        # Two that were moved keep their order among themselves when put back; one that stood last goes last.
        now = ["Core.esm", "Made.esp", "A.esp", "Late.esp", "B.esp", "TrapPatch.esp", "C.esp", "D.esp"]
        got = places.read(KEPT, lists(now))
        self.assertEqual((got["moved"], got["moves"]), (["Late.esp", "Made.esp"], [("Late.esp", "D.esp"), ("Made.esp", "")]))
        # A plugin the demaster did not touch that someone moved is not ModTrap's to move back, and moves nobody else.
        now = ["Core.esm", "B.esp", "TrapPatch.esp", "C.esp", "Late.esp", "D.esp", "A.esp", "Made.esp"]
        got = places.read(KEPT, lists(now))
        self.assertEqual((got["moved"], got["moves"]), ([], []))
        # A switched-off patch that was moved is put back too; a plugin of the disabled mod is not moved by ModTrap.
        now = ["Core.esm", "A.esp", "B.esp", "C.esp", "Late.esp", "D.esp", "Made.esp", "TrapPatch.esp", "Trap.esp"]
        got = places.read(KEPT, lists(now))
        self.assertEqual((got["moved"], got["moves"]), (["TrapPatch.esp"], [("TrapPatch.esp", "C.esp")]))
        self.assertEqual(rows(got)["Trap.esp"]["state"], "moved")

    def test_a_demaster_of_an_earlier_modtrap_kept_no_places_and_says_nothing(self) -> None:
        for kept in (None, {}, {"mod": "x", "plugins": ["Late.esp"]}, {"order": "x", "places": []}):
            self.assertIsNone(places.read(kept, lists(BEFORE)))
        got = places.read(dict(KEPT, places=KEPT["places"] + [{"plugin": "Unlisted.esp", "mod": "Other", "role": "demastered", "position": None}]), lists(BEFORE))
        self.assertEqual(rows(got)["Unlisted.esp"]["state"], "unknown")

    def test_the_line_said_of_a_plugin(self) -> None:
        got = places.read(KEPT, lists([n for n in BEFORE if n != "Trap.esp"]))
        self.assertEqual(places.line(rows(got)["Late.esp"]),
                         "Late.esp (demastered): place 6 before, place 5 now; at its place: its number changed because 1 plugin(s) that stood above it left the list")


if __name__ == "__main__":
    unittest.main()
