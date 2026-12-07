"""What ModTrap can take out of a settings file that names a plugin of a mod that was taken out (MT91)."""

import unittest

from modtrap import settingsfix as fix

LOWS = ["bramble.esp"]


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


if __name__ == "__main__":
    unittest.main()
