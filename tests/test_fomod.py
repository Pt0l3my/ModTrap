"""A mod's installer file (MO02, DESIGN§16.1): read, answered, and built into a mod's folder. The installer below
is invented."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from modtrap import fomod

from ._fixtures import write

XML = """<?xml version="1.0" encoding="utf-8"?>
<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <moduleName>Heather</moduleName>
  <requiredInstallFiles>
    <file source="Core\\Heather.esp" destination="Heather.esp"/>
    <folder source="Core\\textures" destination="textures"/>
  </requiredInstallFiles>
  <installSteps order="Explicit">
    <installStep name="Colour">
      <optionalFileGroups order="Explicit">
        <group name="Pick a colour" type="SelectExactlyOne">
          <plugins order="Explicit">
            <plugin name="Purple">
              <description>The purple set.</description>
              <files><folder source="Purple" destination="" priority="1"/></files>
              <conditionFlags><flag name="colour">purple</flag></conditionFlags>
              <typeDescriptor><type name="Recommended"/></typeDescriptor>
            </plugin>
            <plugin name="White">
              <description>The white set.</description>
              <files><folder source="White" destination=""/></files>
              <conditionFlags><flag name="colour">white</flag></conditionFlags>
              <typeDescriptor><type name="Optional"/></typeDescriptor>
            </plugin>
          </plugins>
        </group>
        <group name="Extras" type="SelectAny">
          <plugins order="Ascending">
            <plugin name="Zebra patch">
              <description/>
              <files><file source="Patches\\Zebra.esp" destination=""/></files>
              <typeDescriptor><dependencyType><defaultType name="NotUsable"/>
                <patterns><pattern><dependencies><fileDependency file="Zebra.esp" state="Active"/></dependencies>
                  <type name="Recommended"/></pattern></patterns></dependencyType></typeDescriptor>
            </plugin>
            <plugin name="Bright">
              <description>Brighter.</description>
              <files><file source="Extras\\bright.dds" destination="textures\\heather\\"/></files>
              <typeDescriptor><type name="Optional"/></typeDescriptor>
            </plugin>
          </plugins>
        </group>
      </optionalFileGroups>
    </installStep>
    <installStep name="For white only">
      <visible><flagDependency flag="colour" value="white"/></visible>
      <optionalFileGroups>
        <group name="Snow" type="SelectAtMostOne">
          <plugins><plugin name="Snowy"><description/><files><file source="Extras\\snow.dds"/></files>
            <typeDescriptor><type name="Optional"/></typeDescriptor></plugin></plugins>
        </group>
      </optionalFileGroups>
    </installStep>
  </installSteps>
  <conditionalFileInstalls><patterns>
    <pattern><dependencies operator="And"><flagDependency flag="colour" value="purple"/></dependencies>
      <files><file source="Extras\\purple-note.txt" destination="note.txt" priority="5"/></files></pattern>
  </patterns></conditionalFileInstalls>
</config>
"""


def archive(root: Path, xml: str | bytes = XML) -> Path:
    write(root / "fomod" / "ModuleConfig.xml", xml)
    for name, data in {"Core/Heather.esp": b"core", "Core/textures/heather/base.dds": b"base",
                       "Purple/textures/heather/base.dds": b"purple", "White/textures/heather/base.dds": b"white",
                       "Patches/Zebra.esp": b"zebra", "Extras/bright.dds": b"bright", "Extras/snow.dds": b"snow",
                       "Extras/purple-note.txt": b"note"}.items():
        write(root / name, data)
    return root


def nothing_active(name: str) -> str:
    return "Missing"


VERSIONS_XML = """<?xml version="1.0"?>
<config><moduleName>Invented Engine Fix</moduleName>
<installSteps order="Explicit"><installStep name="Game">
 <optionalFileGroups order="Explicit">
  <group name="Your game" type="SelectExactlyOne"><plugins order="Explicit">
   <plugin name="SE (1.5.97)"><description>For the older game.</description><files><folder source="Core" destination=""/></files>
    <typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
   <plugin name="AE (1.6.640+)"><description>For the newer game.</description><files><folder source="Purple" destination=""/></files>
    <typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
   <plugin name="AE 1.6.1130 and later"><description>The newest.</description><files><folder source="White" destination=""/></files>
    <typeDescriptor><dependencyType><defaultType name="Optional"/><patterns>
     <pattern><dependencies><gameDependency version="1.6.1130.0"/></dependencies><type name="Recommended"/></pattern>
    </patterns></dependencyType></typeDescriptor></plugin>
  </plugins></group>
  <group name="Extras" type="SelectAny"><plugins order="Explicit">
   <plugin name="Needs the newest game"><description>x</description><files><folder source="Extras" destination=""/></files>
    <typeDescriptor><dependencyType><defaultType name="NotUsable"/><patterns>
     <pattern><dependencies><gameDependency version="1.6.1130"/></dependencies><type name="Recommended"/></pattern>
    </patterns></dependencyType></typeDescriptor></plugin>
  </plugins></group>
 </optionalFileGroups></installStep></installSteps></config>"""


class TheGamesVersion(unittest.TestCase):
    """MT106, the owner: "it does not check what version executable is for the modpack. It should locate and check
    the executable and then recommend mod version that is matching (or falls into that category)"."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.inst = fomod.read(fomod.find(archive(Path(self.tmp.name) / "a", VERSIONS_XML)))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def pick(self, game):
        v = fomod.view(self.inst, {}, nothing_active, game)
        g = v["steps"][0]["groups"]
        return [o["name"] for o in g[0]["options"] if o["chosen"]], {o["name"]: o for o in g[0]["options"]}, g[1]["options"][0]

    def test_a_condition_on_the_games_version_is_tested_as_mo2_tests_it_and_the_fitting_option_is_suggested(self) -> None:
        for version, chosen, extra in (("1.6.1170.0", "AE 1.6.1130 and later", "Recommended"), ("1.6.640.0", "AE (1.6.640+)", "NotUsable"),
                                       ("1.5.97.0", "SE (1.5.97)", "NotUsable")):
            with self.subTest(version):
                names, opts, ext = self.pick({"version": version, "vr": False, "game": "SkyrimSE.exe", "extender_version": "0.2.2.6"})
                self.assertEqual(names, [chosen])
                self.assertEqual(ext["type"], extra)                     # MO02§8: met where the version asked for is at most the game's
                self.assertTrue(opts[chosen]["fits"])
        names, opts, _ext = self.pick({"version": "1.6.640.0", "vr": False})
        self.assertTrue(opts["AE (1.6.640+)"]["suggested"])
        self.assertEqual(opts["AE (1.6.640+)"]["fits_why"], "it is for version 1.6.640 of the game and later, and yours is 1.6.640")
        self.assertIs(opts["SE (1.5.97)"]["fits"], False)
        # Where the version could not be read, as before: a condition on it is taken as met, nothing is suggested.
        names, opts, ext = self.pick(None)
        self.assertEqual((names, ext["type"], opts["SE (1.5.97)"]["fits"]), (["AE 1.6.1130 and later"], "Recommended", None))

    def test_what_a_name_says_of_the_game(self) -> None:
        ae, se, vr = {"version": "1.6.1170.0", "vr": False}, {"version": "1.5.97.0", "vr": False}, {"version": "1.4.15.0", "vr": True}
        cases = {"SE (1.5.97)": (False, True, False), "1.6.640 or older": (False, True, None), "pre-1.6.1130": (False, True, None),
                 "Skyrim VR": (False, False, True), "CompatVR": (False, False, True), "1.6.629 - 1.6.1130": (False, False, None),
                 "Main file": (None, None, None), "Legendary Edition": (False, False, False)}
        for name, want in cases.items():
            with self.subTest(name):
                got = tuple(fomod.edition_fit(name, g, ae_beside=True)[0] for g in (ae, se, vr))
                self.assertEqual(got[:2], want[:2])
        self.assertIs(fomod.edition_fit("Special Edition", ae)[0], True)        # beside VR alone it is the game that is not VR
        self.assertIs(fomod.edition_fit("Special Edition", ae, ae_beside=True)[0], False)


class Reading(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = archive(Path(self.tmp.name) / "a")
        self.inst = fomod.read(fomod.find(self.root))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_the_questions_are_read_in_the_order_the_file_asks_for(self) -> None:
        self.assertEqual(self.inst.name, "Heather")
        self.assertEqual([s.name for s in self.inst.steps], ["Colour", "For white only"])
        self.assertEqual([g.name for g in self.inst.steps[0].groups], ["Pick a colour", "Extras"])
        self.assertEqual([o.name for o in self.inst.steps[0].groups[1].options], ["Bright", "Zebra patch"])   # by name
        self.assertEqual([(f.source, f.destination, f.folder) for f in self.inst.required],
                         [("Core\\Heather.esp", "Heather.esp", False), ("Core\\textures", "textures", True)])

    def test_the_file_is_found_whatever_its_case_and_encoding(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = write(Path(d) / "FOMod" / "moduleconfig.XML", XML.replace("utf-8", "utf-16").encode("utf-16"))
            self.assertEqual(fomod.find(Path(d)), p)
            self.assertEqual(fomod.read(p).name, "Heather")
            wrong = write(Path(d) / "x" / "fomod" / "ModuleConfig.xml", XML.replace("utf-8", "utf-16").encode("latin-1"))
            self.assertEqual(fomod.read(wrong).name, "Heather")          # a header that names the wrong encoding

    def test_a_file_with_its_own_document_rules_is_refused(self) -> None:
        bomb = '<?xml version="1.0"?><!DOCTYPE config [<!ENTITY a "aaaa">]><config><moduleName>&a;</moduleName></config>'
        with tempfile.TemporaryDirectory() as d:
            for data in (bomb.encode(), bomb.encode("utf-16")):
                with self.assertRaises(fomod.Unreadable):
                    fomod.read(write(Path(d) / "ModuleConfig.xml", data))
            with self.assertRaises(fomod.Unreadable):
                fomod.read(write(Path(d) / "ModuleConfig.xml", b"<notconfig/>"))
            with self.assertRaises(fomod.Unreadable):
                fomod.read(write(Path(d) / "ModuleConfig.xml", b"not xml at all"))

    # --- answering ------------------------------------------------------------------------------------------------

    def chosen(self, v: dict) -> dict:
        return {g["key"]: [o["name"] for o in g["options"] if o["chosen"]] for s in v["steps"] for g in s["groups"]}

    def test_with_no_answers_the_recommended_options_are_chosen(self) -> None:
        v = fomod.view(self.inst, {}, nothing_active)
        self.assertEqual(self.chosen(v), {"0.0": ["Purple"], "0.1": []})
        self.assertEqual([s["name"] for s in v["steps"]], ["Colour"])            # the white-only step does not show
        self.assertEqual(v["problems"], [])

    def test_an_answer_shows_the_step_that_depends_on_it(self) -> None:
        v = fomod.view(self.inst, {"0.0": [1]}, nothing_active)
        self.assertEqual([s["name"] for s in v["steps"]], ["Colour", "For white only"])
        self.assertEqual(self.chosen(v)["1.0"], [])
        self.assertTrue(v["steps"][1]["groups"][0]["none_allowed"])

    def test_one_of_a_kind_groups_take_one_answer(self) -> None:
        v = fomod.view(self.inst, {"0.0": [1, 0]}, nothing_active)
        self.assertEqual(self.chosen(v)["0.0"], ["White"])
        v = fomod.view(self.inst, {"0.0": []}, nothing_active)                   # none given: one is chosen for it
        self.assertEqual(self.chosen(v)["0.0"], ["White"])                       # the first that is merely optional
        v = fomod.view(self.inst, {"0.0": [7, "x", -1]}, nothing_active)
        self.assertEqual(len(self.chosen(v)["0.0"]), 1)

    def test_an_option_depends_on_the_load_order(self) -> None:
        v = fomod.view(self.inst, {"0.1": [1]}, nothing_active)                  # Zebra patch: not usable, not chosen
        zebra = v["steps"][0]["groups"][1]["options"][1]
        self.assertEqual((zebra["type"], zebra["chosen"], zebra["locked"]), ("NotUsable", False, True))
        v = fomod.view(self.inst, {}, lambda n: "Active" if n == "Zebra.esp" else "Missing")
        zebra = v["steps"][0]["groups"][1]["options"][1]
        self.assertEqual((zebra["type"], zebra["chosen"]), ("Recommended", True))

    # --- building -------------------------------------------------------------------------------------------------

    def built(self, picks: dict, state=nothing_active) -> tuple[dict, dict]:
        v = fomod.view(self.inst, picks, state)
        dest = Path(self.tmp.name) / ("built-%d" % len(list(Path(self.tmp.name).iterdir())))
        got = fomod.build(v["files"], self.root, dest)
        return got, {p.relative_to(dest).as_posix(): p.read_bytes() for p in dest.rglob("*") if p.is_file()}

    def test_the_answers_build_the_mod(self) -> None:
        got, files = self.built({})
        self.assertEqual(files, {"Heather.esp": b"core", "textures/heather/base.dds": b"purple", "note.txt": b"note"})
        self.assertEqual(got["missing"], [])
        got, files = self.built({"0.0": [1], "0.1": [0], "1.0": [0]})
        self.assertEqual(files, {"Heather.esp": b"core", "textures/heather/base.dds": b"white",
                                 "textures/heather/bright.dds": b"bright", "Extras/snow.dds": b"snow"})

    def test_what_the_archive_does_not_have_is_named(self) -> None:
        (self.root / "Extras" / "bright.dds").unlink()
        got, files = self.built({"0.1": [0]})
        self.assertEqual(got["missing"], ["Extras\\bright.dds"])
        self.assertNotIn("textures/heather/bright.dds", files)

    def test_a_path_that_leaves_the_archive_or_the_mod_is_refused(self) -> None:
        for src, dst in (("..\\outside.txt", "a.txt"), ("Core\\Heather.esp", "..\\..\\climbed.esp"), ("C:\\x", "a")):
            with tempfile.TemporaryDirectory() as d:
                root = archive(Path(d) / "a", '<config><requiredInstallFiles><file source="%s" destination="%s"/>'
                                              '</requiredInstallFiles></config>' % (src, dst))
                write(Path(d) / "outside.txt", b"x")
                v = fomod.view(fomod.read(fomod.find(root)), {}, nothing_active)
                with self.assertRaises(fomod.Unreadable):
                    fomod.build(v["files"], root, Path(d) / "built")
                self.assertFalse((Path(d) / "built").exists())
                self.assertFalse((Path(d) / "climbed.esp").exists())

    def test_what_an_older_version_was_installed_with_is_told_by_its_files(self) -> None:
        """MT84, MT86: options of one group that fill the same places are told apart; a group of which the older
        version has nothing says "none"; a newer version that added files to an option still counts."""
        xml = """<config><moduleName>Lamps</moduleName>
<requiredInstallFiles><file source="Core\\Lamps.esp" destination="Lamps.esp"/></requiredInstallFiles>
<installSteps order="Explicit"><installStep name="Lights"><optionalFileGroups order="Explicit">
<group name="Gems" type="SelectAtMostOne"><plugins order="Explicit">
<plugin name="Regular"><description/><files><folder source="GemsA" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
<plugin name="Rustic"><description/><files><folder source="GemsB" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
</plugins></group>
<group name="Potions" type="SelectAtMostOne"><plugins order="Explicit">
<plugin name="Dim"><description/><files><folder source="PotA" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
<plugin name="Bright"><description/><files><folder source="PotB" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
</plugins></group>
<group name="Candles" type="SelectExactlyOne"><plugins order="Explicit">
<plugin name="Tall"><description/><files><folder source="CanA" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
<plugin name="Short"><description/><files><folder source="CanB" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
</plugins></group>
<group name="Braziers" type="SelectExactlyOne"><plugins order="Explicit">
<plugin name="Lit"><description/><files><folder source="Bra" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
<plugin name="Leave as they are"><description/><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
</plugins></group>
<group name="Places" type="SelectAny"><plugins order="Explicit">
<plugin name="College"><description/><files><folder source="Col" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
<plugin name="Harbour"><description/><files><folder source="Har" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
</plugins></group>
</optionalFileGroups></installStep></installSteps></config>"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root, old = Path(tmp.name) / "new", Path(tmp.name) / "old"
        write(root / "fomod" / "ModuleConfig.xml", xml.encode())
        for name, data in {"Core/Lamps.esp": b"esp", "GemsA/lights/gems.json": b"regular 2", "GemsB/lights/gems.json": b"rustic 2",
                           "PotA/lights/potions.json": b"dim", "PotB/lights/potions.json": b"bright",
                           "CanA/lights/candles.json": b"tall", "CanA/lights/tall_only.json": b"t", "CanB/lights/candles.json": b"short 2",
                           "Bra/lights/braziers.json": b"lit", "Col/lights/college.json": b"c", "Col/lights/college_new.json": b"added in this version",
                           "Har/lights/harbour.json": b"h"}.items():
            write(root / name, data)
        # The older version: gems of a kind neither option's file is the same as now; potions of the brighter kind,
        # byte for byte; candles tall, known by the file only that option has; no brazier; the college, in its older state.
        for name, data in {"Lamps.esp": b"esp", "lights/gems.json": b"regular 1", "lights/potions.json": b"bright", "lights/candles.json": b"tall 1",
                           "lights/tall_only.json": b"t", "lights/college.json": b"c"}.items():
            write(old / name, data)
        inst = fomod.read(fomod.find(root))
        older = {p.relative_to(old).as_posix().lower(): p for p in old.rglob("*") if p.is_file()}
        names = {"%d.%d.%d" % (0, gi, oi): "%s/%s" % (g.name, o.name) for gi, g in enumerate(inst.steps[0].groups) for oi, o in enumerate(g.options)}
        got = fomod.in_older(inst, root, older)
        self.assertEqual({names.get(k, k) for k in got}, {"Potions/Bright", "Candles/Tall", "Places/College", "Braziers/Leave as they are"})
        # The gems cannot be told apart (both would fill the one place, and neither file is the same): nothing is said of them.
        # An older version with no gems and no potions at all: "none" for both groups that may go without a choice.
        for name in ("lights/gems.json", "lights/potions.json"):
            (old / name).unlink()
        older = {p.relative_to(old).as_posix().lower(): p for p in old.rglob("*") if p.is_file()}
        self.assertEqual({names.get(k, k) for k in fomod.in_older(inst, root, older)}, {"0.0.none", "0.1.none", "Candles/Tall", "Places/College", "Braziers/Leave as they are"})

    def test_an_options_picture_is_read_from_the_archive_and_nothing_else(self) -> None:
        png = b"\x89PNG\r\n\x1a\n" + b"\0" * 20
        xml = """<config><moduleName>Lamps</moduleName><installSteps order="Explicit"><installStep name="Lights"><optionalFileGroups><group name="Kind" type="SelectAny"><plugins order="Explicit">
<plugin name="Pictured"><description/><image path="fomod\\Images\\pictured.PNG"/><files><folder source="A" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
<plugin name="Bare"><description/><files><folder source="A" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
<plugin name="Texture"><description/><image path="fomod\\images\\surface.dds"/><files><folder source="A" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
<plugin name="Outside"><description/><image path="..\\..\\secret.png"/><files><folder source="A" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
<plugin name="Gone"><description/><image path="fomod\\images\\gone.png"/><files><folder source="A" destination=""/></files><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
</plugins></group></optionalFileGroups></installStep></installSteps></config>"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "in" / "archive"
        write(root / "fomod" / "ModuleConfig.xml", xml.encode())
        write(root / "fomod" / "images" / "pictured.png", png)
        write(root / "fomod" / "images" / "surface.dds", b"DDS " + b"\0" * 20)
        write(root / "A" / "a.txt", b"a")
        write(root.parent.parent / "secret.png", png)
        inst = fomod.read(fomod.find(root))
        self.assertEqual([o["image"] for o in fomod.view(inst, {}, lambda n: "Missing")["steps"][0]["groups"][0]["options"]], [True, False, True, True, True])
        self.assertEqual(fomod.image(inst, root, "0.0.0"), (png, "image/png"))
        for key, why in (("0.0.1", "names no picture"), ("0.0.2", "a kind a browser does not show"), ("0.0.3", "names no picture"), ("0.0.4", "names no picture"), ("0.0.9", "not an option"), ("x", "not an option")):
            with self.assertRaisesRegex(fomod.Unreadable, why):
                fomod.image(inst, root, key)

    def test_folders_to_choose_from_become_one_question(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "a"
            write(root / "00 Core" / "Heather.esp", b"core")
            write(root / "01 Extra" / "Heather.esp", b"extra")
            write(root / "01 Extra" / "meshes" / "a.nif", b"mesh")
            inst = fomod.from_folders(["00 Core", "01 Extra"])
            v = fomod.view(inst, {"0.0": [0, 1]}, nothing_active)
            fomod.build(v["files"], root, Path(d) / "built")
            self.assertEqual((Path(d) / "built" / "Heather.esp").read_bytes(), b"extra")      # the later folder wins
            self.assertTrue((Path(d) / "built" / "meshes" / "a.nif").is_file())


if __name__ == "__main__":
    unittest.main()
