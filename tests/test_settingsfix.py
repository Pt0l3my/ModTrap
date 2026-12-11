"""What ModTrap can take out of a settings file that names a plugin of a mod that was taken out (MT91)."""

import json
import unittest

from modtrap import settingsfix as fix

LOWS = ["bramble.esp"]


def outfits(*rows, indent=2) -> str:
    """Tailor's saved outfits as Tailor writes them (TL01§27): rows of (id, name, [(formId, name, plugin), ...])."""
    return json.dumps({"nextId": 9, "outfits": [{"id": i, "items": [{"formId": f, "name": n, "plugin": p} for f, n, p in items], "name": name, "sex": 0}
                                                 for i, name, items in rows], "version": 1}, indent=indent, ensure_ascii=False)


class Planning(unittest.TestCase):
    def test_a_section_headed_by_the_plugin_goes_with_what_is_under_it_and_nothing_else(self) -> None:
        text = "[Lantern.esp]\r\n;a\r\n00000903 = 5\r\n\r\n[ Bramble.esp ] ; the mod\r\n;BrambleRace\r\n0041F941 = 1\r\n\r\n[Quill.esp]\r\n0037D981 = 2\r\n"
        edits = fix.plan(text, LOWS, "", {5: ""})
        self.assertEqual([(e["kind"], e["n"], e["to"], e["sure"]) for e in edits], [("section", 5, 8, True)])
        self.assertEqual(fix.apply(text, edits), "[Lantern.esp]\r\n;a\r\n00000903 = 5\r\n\r\n[Quill.esp]\r\n0037D981 = 2\r\n")
        # The last section of a file, and one with nothing under it.
        last = "[Quill.esp]\n1 = 2\n[Bramble.esp]\n3 = 4\n"
        self.assertEqual(fix.apply(last, fix.plan(last, LOWS, "", {3: ""})), "[Quill.esp]\n1 = 2\n")
        bare = "[Bramble.esp]\n[Quill.esp]\n1 = 2\n"
        self.assertEqual(fix.apply(bare, fix.plan(bare, LOWS, "", {1: ""})), "[Quill.esp]\n1 = 2\n")
        # A section that only holds the plugin's name in its heading among other words is not the plugin's section.
        other = "[Patches for Bramble.esp]\n1 = 2\n"
        self.assertEqual([(e["kind"], e["sure"]) for e in fix.plan(other, LOWS, "", {1: ""})], [("line", False)])

    def test_the_part_of_a_filter_that_leaves_the_mod_out_goes_and_the_rest_of_the_line_stays(self) -> None:
        for line, want in (("Spell = 0x123~Other.esp|ActorTypeNPC,-Bramble.esp|NONE|NONE", "Spell = 0x123~Other.esp|ActorTypeNPC|NONE|NONE"),
                           ("Keyword = Kw|Armor|-0x801~Bramble.esp|NONE", "Keyword = Kw|Armor|NONE|NONE"),
                           ("Keyword = Kw|Armor|Other.esp+-Bramble.esp,X|NONE", "Keyword = Kw|Armor|Other.esp,X|NONE"),
                           ("Keyword = Kw|Armor| -Bramble.esp |NONE||", "Keyword = Kw|Armor| NONE |NONE||")):
            with self.subTest(line):
                self.assertEqual(fix.without_exclusion(line, LOWS), want)
        # Nothing where the line only gives or reaches the mod's things: its framework deals with that by itself.
        self.assertIsNone(fix.without_exclusion("Keyword = Kw|Armor|Bramble.esp|NONE", LOWS))
        self.assertIsNone(fix.without_exclusion("Keyword = 0x801~Bramble.esp|Armor|-Other.esp|NONE", LOWS))
        text = "; x\r\nKeyword = Kw|Armor|-0x801~Bramble.esp,ArmorHeavy|NONE\r\nKeyword = Other|Armor|0x802~Bramble.esp\r\n"
        edits = fix.plan(text, LOWS, "pipes", {2: "leaves out", 3: "reaches"})
        self.assertEqual([(e["kind"], e["n"], e["sure"]) for e in edits], [("exclusion", 2, True)])
        self.assertEqual(fix.apply(text, edits), text.replace("|-0x801~Bramble.esp,ArmorHeavy|", "|ArmorHeavy|"))

    def test_a_line_modtrap_cannot_judge_is_never_sure_and_a_condition_is_never_taken_out(self) -> None:
        text = "Watch = Bramble.esp\nOther = 1\n"
        edits = fix.plan(text, LOWS, "", {1: ""})
        self.assertEqual([(e["kind"], e["sure"]) for e in edits], [("line", False)])
        self.assertEqual(fix.apply(text, edits), "Other = 1\n")
        self.assertEqual(fix.plan('{"watch": "Bramble.esp"}', LOWS, "", {1: ""}, is_json=True), [])
        self.assertEqual(fix.plan("IsInFaction(\"Bramble.esp\" | 0x1)\n", LOWS, "conditions", {1: "may hold"}), [])
        self.assertEqual(fix.plan("Keyword = Kw|Armor|Bramble.esp\n", LOWS, "pipes", {1: "reaches"}), [])

    def test_a_file_is_edited_only_where_its_text_can_be_written_back_as_it_was(self) -> None:
        for raw, codec in ((b"\xef\xbb\xbf[Bramble.esp]\r\n", "utf-8-sig"), ("[Café.esp]\n".encode("utf-8"), "utf-8"), (b"[Caf\xe9.esp]\n", "cp1252")):
            with self.subTest(codec):
                text, got = fix.decode(raw)
                self.assertEqual((got, text.encode(got)), (codec, raw))
        self.assertIsNone(fix.decode(b"[Bramble.esp]\n\x81\x8d\n"))                     # bytes no text of these kinds has

    def test_the_mods_pieces_go_out_of_a_saved_outfit_that_keeps_others_and_an_outfit_of_the_mods_alone_stays(self) -> None:
        """MT103, TL01§27: Tailor passes over a piece whose plugin is not loaded. Taking such a piece out changes
        nothing in the game; an outfit made only of the mod's pieces is left, since its number is named elsewhere."""
        text = outfits((1, "Bramble day", [(2049, "Gown", "Bramble.esp"), (2050, "Shoes", "bramble.ESP")]),
                       (2, "Mixed é", [(77, "Hat", "Other.esp"), (2051, "Cloak", "Bramble.esp"), (78, "Boots", "Other.esp"), (2052, "Belt", "Bramble.esp")]),
                       (3, "Plain", [(79, "Ring", "Other.esp")]))
        for ends in ("\n", "\r\n"):
            with self.subTest(ends=ends):
                src = text.replace("\n", ends) + ends
                got = fix.tailor_plan(src, LOWS)
                self.assertEqual([(e["kind"], e["outfit"], e["sure"]) for e in got], [("pieces", 2, True)])
                self.assertIn("the saved outfit “Mixed é”: 2 piece(s) that come from the mod are taken out of it; its 2 other piece(s) stay", got[0]["what"])
                new = fix.apply(src, got)
                want = outfits((1, "Bramble day", [(2049, "Gown", "Bramble.esp"), (2050, "Shoes", "bramble.ESP")]),
                               (2, "Mixed é", [(77, "Hat", "Other.esp"), (78, "Boots", "Other.esp")]), (3, "Plain", [(79, "Ring", "Other.esp")]))
                self.assertEqual(new, want.replace("\n", ends) + ends)
                self.assertEqual(fix.tailor_plan(new, LOWS), [])                  # nothing more to take out
        # A file that is not laid out exactly as Tailor writes it is read, never written.
        for other in (outfits((2, "Mixed", [(77, "Hat", "Other.esp"), (2051, "Cloak", "Bramble.esp")]), indent=4),
                      json.dumps(json.loads(text)), text.replace("\n", "\r\n", 3), "{not json", '{"outfits": 3}', "[]"):
            with self.subTest(other=other[:30]):
                self.assertEqual(fix.tailor_plan(other, LOWS), [])
        # Two outfits of one number: only the first is ModTrap's to touch.
        twice = outfits((2, "A", [(1, "x", "Other.esp"), (2, "y", "Bramble.esp")]), (2, "B", [(3, "x", "Other.esp"), (4, "y", "Bramble.esp")]))
        new = json.loads(fix.apply(twice, fix.tailor_plan(twice, LOWS)))
        self.assertEqual([len(o["items"]) for o in new["outfits"]], [1, 2])


if __name__ == "__main__":
    unittest.main()
