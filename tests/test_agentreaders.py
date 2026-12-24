"""The readers behind Claude Code's tools (MT113, DESIGN§64): crash logs, the game's other logs, the script extender's
plugins, saves, the mods' files. Every log, plugin and save here is invented and written by this code."""

import os
import struct
import tempfile
import time
import unittest
import zlib
from pathlib import Path

from modtrap import crashlogs, dllcheck, gamelogs, instance, model, modfiles, saves
from tests import _fixtures as fx

CRASH = """Skyrim SSE v1.6.1170
CrashLoggerSSE v1-15-0-0 Jan  1 2026 10:00:00

Unhandled exception "EXCEPTION_ACCESS_VIOLATION" at 0x7FF6A1B2C3D4 %(at)s\tmov rax, [rcx]

SYSTEM SPECS:
\tOS: Invented System 11
\tCPU: Invented Processor 9000

PROBABLE CALL STACK:
\t[0] 0x7FF6A1B2C3D4 %(at)s\tmov rax, [rcx]
\t[1] 0x7FF6A1B2C3D5     SkyrimSE.exe+0123ABC -> 12345+0x1A\tmov rbx, rax

REGISTERS:
\tRCX 0x1F2E3D4C5B6A     (TESNPC*)
\t\tFile: "Lantern.esp"
\t\tFormID: 0x06000801
STACK:
\t[RSP+0  ] 0x1F2E3D4C5B6A     (Character*)
\t\tFile: "Bramble.esp"
\t\tFile: "Lantern.esp"

PLUGINS:
\t[00]     Skyrim.esm
"""
TRAINWRECK = """Trainwreck v1.4.0
Unhandled native exception EXCEPTION_ACCESS_VIOLATION at SkyrimSE.exe+0ABCDEF

PROBABLE CALL STACK:
\tSkyrimSE.exe+0ABCDEF
\tLanternGlow.dll+00012
"""


def words(s: str) -> bytes:
    return struct.pack("<H", len(s)) + s.encode()


def dll(record: bytes | None, query: bool = False) -> bytes:
    """A 64-bit program library with one section and, where given, a SKSEPlugin_Version export."""
    va, raw = 0x1000, 0x400
    name = b"SKSEPlugin_Version\0"
    data = bytearray(b"\0" * 40)
    funcs, names, ords, text, rec = 40, 44, 48, 52, 52 + len(name)
    struct.pack_into("<IIIII", data, 20, 1, 1, va + funcs, va + names, va + ords)
    data += struct.pack("<IIHH", va + rec, va + text, 0, 0) + name + (record or b"") + (b"SKSEPlugin_Query\0" if query else b"")
    pe, opt = 0x80, 240
    out = bytearray(b"\0" * raw)
    out[0:2] = b"MZ"
    struct.pack_into("<I", out, 0x3C, pe)
    out[pe:pe + 4] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", out, pe + 4, 0x8664, 1, 0, 0, 0, opt, 0x2022)
    struct.pack_into("<H", out, pe + 24, 0x20B)
    struct.pack_into("<II", out, pe + 24 + 112, va if record is not None else 0, 40)
    struct.pack_into("<IIII", out, pe + 24 + opt + 8, len(data), va, len(data), raw)
    return bytes(out + data)


def versions_record(*fits: tuple[int, int, int], independent: int = 0, ex: int = 0) -> bytes:
    b = bytearray(848)
    struct.pack_into("<II", b, 0, 1, 1)
    b[8:15] = b"Lantern"
    struct.pack_into("<II", b, 772, ex, independent)
    for i, (a, m, c) in enumerate(fits):
        struct.pack_into("<I", b, 780 + 4 * i, a << 24 | m << 16 | c << 4)
    return bytes(b)


def lz4_plain(data: bytes) -> bytes:
    """An LZ4 block of literals only."""
    n = len(data)
    if n < 15:
        return bytes([n << 4]) + data
    more, rest = b"", n - 15
    while rest >= 255:
        more, rest = more + b"\xff", rest - 255
    return b"\xf0" + more + bytes([rest]) + data


def save(plugins: list[str], light: list[str], packed: int, name: str = "Invented Person") -> bytes:
    body = bytes([78]) + struct.pack("<I", 0) + bytes([len(plugins)]) + b"".join(map(words, plugins)) + struct.pack("<H", len(light)) + b"".join(map(words, light)) + b"\0" * 50
    head = struct.pack("<II", 12, 7) + words(name) + struct.pack("<I", 21) + words("Invented Place") + words("012.03.04") + words("InventedRace") + struct.pack("<HffQ", 0, 1.0, 2.0, 0) + struct.pack("<IIH", 2, 2, packed)
    data = lz4_plain(body) if packed == 2 else zlib.compress(body) if packed == 1 else body
    return b"TESV_SAVEGAME" + struct.pack("<I", len(head)) + head + b"\0" * 16 + (struct.pack("<II", len(body), len(data)) if packed else b"") + data


class Readers(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = fx.small_list(Path(self.tmp.name) / "Example List")
        self.docs = Path(self.tmp.name) / "Docs"
        self.game = self.docs / "My Games" / "Skyrim Special Edition"
        self.keep = Path(self.tmp.name) / "keep"
        self.keep.mkdir()

    def inst(self) -> instance.Instance:
        return instance.load(self.root)

    def crash(self, name: str, at: str, when: float, text: str = CRASH) -> None:
        p = fx.write(self.game / "SKSE" / name, text % {"at": at} if "%(at)s" in text else text)
        os.utime(p, (when, when))


class CrashLogs(Readers):
    def test_the_same_fault_is_one_crash_however_the_program_was_loaded(self) -> None:
        self.crash("crash-1.log", "LanternGlow.dll+01A2B3", 1000)
        self.crash("crash-2.log", "LanternGlow.dll+001A2B3", 2000)
        self.crash("crash-3.log", "LanternGlow.dll+0FFFF0", 3000)
        fx.write(self.game / "SKSE" / "skse64.log", "not a crash")
        fx.write(self.game / "SKSE" / "crash-4.log", "a file that says nothing of a fault")
        got = crashlogs.groups(self.inst(), self.keep, self.docs)
        self.assertEqual([c["times"] for c in got["crashes"]], [1, 2])           # the latest first
        self.assertEqual((got["logs"], got["not_understood"]), (4, ["crash/crash-4.log"]))
        c = got["crashes"][1]
        self.assertEqual((c["at"], c["exception"], c["game"]), ("LanternGlow.dll+1A2B3", "EXCEPTION_ACCESS_VIOLATION", "1.6.1170"))
        self.assertEqual(c["extender_plugins"], ["LanternGlow.dll"])             # the game's own program is no suspect
        self.assertEqual(c["plugins_named"], ["Lantern.esp", "Bramble.esp"])     # the most named first
        self.assertEqual(c["forms"], ["06000801"])

    def test_a_crash_called_fixed_that_comes_again_is_told(self) -> None:
        self.crash("crash-1.log", "LanternGlow.dll+01A2B3", 1000)
        key = crashlogs.groups(self.inst(), self.keep, self.docs)["crashes"][0]["crash"]
        crashlogs.set_mark(self.keep, key, True, "a newer version")
        got = crashlogs.groups(self.inst(), self.keep, self.docs)["crashes"][0]
        self.assertEqual((got["state"], got["note"]), ("marked fixed", "a newer version"))
        self.crash("crash-2.log", "LanternGlow.dll+01A2B3", time.time() + 60)
        self.assertEqual(crashlogs.groups(self.inst(), self.keep, self.docs)["crashes"][0]["state"], "came back")
        crashlogs.set_mark(self.keep, key, False)
        self.assertEqual(crashlogs.groups(self.inst(), self.keep, self.docs)["crashes"][0]["state"], "")

    def test_another_logger_s_form_is_read_too(self) -> None:
        p = crashlogs.parse(TRAINWRECK)
        self.assertEqual((p["code"], p["at"]), ("EXCEPTION_ACCESS_VIOLATION", "SkyrimSE.exe+ABCDEF"))
        self.assertEqual(crashlogs.suspects(p), ["LanternGlow.dll"])
        self.assertIsNone(crashlogs.parse("nothing here"))

    def test_the_pc_s_own_description_is_left_out(self) -> None:
        got = crashlogs.without_machine(CRASH % {"at": "LanternGlow.dll+01"})
        self.assertNotIn("Invented Processor", got)
        self.assertNotIn("Invented System", got)
        self.assertIn("PROBABLE CALL STACK", got)
        self.assertIn("Lantern.esp", got)


class GameLogs(Readers):
    def test_logs_are_found_by_id_and_no_path_is_taken(self) -> None:
        fx.write(self.game / "SKSE" / "skse64.log", "one\ntwo\nthree\n")
        fx.write(self.root / "logs" / "mo_interface.log", "x\n")
        fx.write(self.root / "secret.log", "not to be read")
        inst = self.inst()
        self.assertEqual({r["id"] for r in gamelogs.listing(inst, docs=self.docs)}, {"skse/skse64.log", "mo2/mo_interface.log"})
        self.assertIsNotNone(gamelogs.find(inst, "SKSE/skse64.log", self.docs))
        for bad in ("mo2/../secret.log", "mo2/", "", "../x", "skse/" + str(self.root / "secret.log"), "mo2/..\\secret.log"):
            self.assertIsNone(gamelogs.find(inst, bad, self.docs), bad)
        path = self.game / "SKSE" / "skse64.log"
        self.assertEqual(gamelogs.lines(path, limit=2)["lines"], ["2: two", "3: three"])
        self.assertEqual(gamelogs.lines(path, start=1, limit=2)["lines"], ["1: one", "2: two"])
        got = gamelogs.lines(path, "TW")
        self.assertEqual((got["lines"], got["total"], got["matching"]), (["2: two"], 3, 1))

    def test_of_a_very_large_log_the_end_is_read(self) -> None:
        p = fx.write(Path(self.tmp.name) / "big.log", "".join("line %d\n" % i for i in range(1000)))
        text, cut = gamelogs.text(p, 100)
        self.assertTrue(cut)
        self.assertTrue(text.startswith("line ") and text.endswith("line 999\n"))

    def test_papyrus_errors_are_grouped_by_script(self) -> None:
        one = ("[12/20/2026 - 10:00:01AM] Error: Cannot call GetName() on a None object, aborting function call\nstack:\n"
               "\t[BrambleQuest (0500%04X)].BrambleQuestScript.OnInit() - \"BrambleQuestScript.psc\" Line 12\n")
        p = fx.write(self.game / "Logs" / "Script" / "Papyrus.0.log", "[12/20/2026 - 10:00:00AM] Papyrus log opened\n" + "".join(one % i for i in range(3))
                     + "[12/20/2026 - 10:00:02AM] warning: Property Quill on script QuillScript attached to  (05000D62) cannot be bound\n")
        got = gamelogs.papyrus(p)
        self.assertEqual((got["different"], got["lines_with_errors"]), (2, 4))
        g = got["groups"][0]
        self.assertEqual((g["times"], g["level"], g["script"], g["function"]), (3, "error", "BrambleQuestScript", "OnInit"))

    def test_with_two_editions_the_one_last_played_is_taken(self) -> None:
        old, new = self.docs / "My Games" / "Skyrim Special Edition", self.docs / "My Games" / "Skyrim Special Edition GOG"
        for folder, when in ((old, 1000), (new, 2000)):
            p = fx.write(folder / "SKSE" / "skse64.log", "x")
            os.utime(p, (when, when))
            os.utime(p.parent, (when, when))
        self.assertEqual(gamelogs.game_folder(self.inst(), self.docs), new)
        self.assertIsNone(gamelogs.game_folder(self.inst(), self.docs / "nowhere"))


class ExtenderPlugins(Readers):
    def test_the_file_s_own_record_says_what_fits(self) -> None:
        now = (1, 6, 1170)
        for data, want in ((dll(versions_record(now)), "loads"), (dll(versions_record((1, 6, 640))), "does not load"),
                           (dll(versions_record(independent=1 | 4)), "loads"), (dll(versions_record(independent=1)), "does not load"),
                           (dll(versions_record(independent=1, ex=1)), "loads"), (dll(None), "cannot tell"), (b"MZ", "cannot tell"), (b"", "cannot tell")):
            self.assertEqual(dllcheck.expected(now, data)[0], want)
        self.assertEqual(dllcheck.record(dll(versions_record((1, 6, 640))))["versions"], ["1.6.640"])
        self.assertEqual(dllcheck.expected(None, b"")[0], "cannot tell")

    def test_a_damaged_file_is_no_fault(self) -> None:
        whole = dll(versions_record((1, 6, 1170)))
        for i in range(0, len(whole), 37):
            dllcheck.record(whole[:i])
            broken = bytearray(whole)
            broken[i] ^= 0xFF
            dllcheck.record(bytes(broken))

    def test_the_log_is_the_proof_and_stands_beside_it(self) -> None:
        fx.write(self.root / "mods" / "Lantern" / "SKSE" / "Plugins" / "LanternGlow.dll", dll(versions_record((1, 6, 1170))))
        fx.write(self.root / "mods" / "Quill" / "SKSE" / "Plugins" / "Quill.dll", dll(versions_record((1, 6, 640))))
        exe = bytearray(400)
        exe[100:104] = b"\xbd\x04\xef\xfe"
        struct.pack_into("<II", exe, 108, (1 << 16) | 6, (1170 << 16))
        fx.write(self.root / "Game" / "SkyrimSE.exe", bytes(exe))
        fx.write(self.game / "SKSE" / "skse64.log", "plugin LanternGlow.dll (00000001 Lantern 00000001) loaded correctly (handle 1)\nplugin Quill.dll (00000001 Quill 00000001) disabled, incompatible with current runtime version\n")
        got = dllcheck.check(self.inst(), self.docs, {})
        self.assertEqual([(r["file"], r["mod"], r["expected"], r["log"]) for r in got["plugins"]], [("Quill.dll", "Quill", "does not load", "failed"), ("LanternGlow.dll", "Lantern", "loads", "loaded")])
        self.assertEqual(got["address_library"], {"wanted": "versionlib-1-6-1170-0.bin", "there": False})


class Saves(Readers):
    def test_a_save_s_plugins_are_read_in_each_packing(self) -> None:
        for packed in (0, 1, 2):
            p = fx.write(Path(self.tmp.name) / ("a%d.ess" % packed), save(["Skyrim.esm", "Bramble.esp"], ["Small.esl"], packed))
            got = saves.read(p)
            self.assertEqual((got["number"], got["level"], got["plugins"]), (7, 21, ["Skyrim.esm", "Bramble.esp", "Small.esl"]))
            self.assertNotIn("Invented Person", str(got))

    def test_lz4_copies(self) -> None:
        self.assertEqual(saves.lz4(bytes([0x35]) + b"abc" + b"\x03\x00" + bytes([0x10]) + b"!", 100), b"abcabcabcabc!")
        with self.assertRaises(saves.Unreadable):
            saves.lz4(bytes([0x10]) + b"a" + b"\x09\x00", 100)

    def test_what_a_save_needs_and_the_list_lacks_and_no_name_given(self) -> None:
        fx.write(self.game / "Saves" / "Save7_00000000_0_496E76656E746564_Place_000100_20261220100000_21_1.ess", save(["Skyrim.esm", "Bramble.esp", "LongGone.esp"], [], 2))
        fx.write(self.game / "Saves" / "Save8.ess", b"not a save at all")
        got = saves.check(model.build(self.inst()), 10, self.docs)
        self.assertEqual(got["saves"], 2)
        good = next(r for r in got["rows"] if "save" in r)
        self.assertEqual((good["no_longer_active"], good["save"]), (["LongGone.esp"], 7))
        self.assertTrue(any("unreadable" in r for r in got["rows"]))
        for private in ("Invented Person", "496E76656E746564", ".ess"):
            self.assertNotIn(private, str(got))

    def test_a_damaged_save_is_said_to_be_one(self) -> None:
        whole = save(["Skyrim.esm", "Bramble.esp"], [], 2)
        p = Path(self.tmp.name) / "x.ess"
        for i in range(0, len(whole), 11):
            broken = bytearray(whole)
            broken[i] ^= 0xFF
            for data in (whole[:i], bytes(broken)):
                p.write_bytes(data)
                try:
                    saves.read(p)
                except saves.Unreadable:
                    pass


class ModFiles(Readers):
    def setUp(self) -> None:
        super().setUp()
        fx.write(self.root / "mods" / "Bramble" / "SKSE" / "Plugins" / "Shared.ini", "of=Bramble\n")
        fx.write(self.root / "mods" / "Quill" / "skse" / "plugins" / "shared.ini", "of=Quill\n")
        fx.write(self.root / "mods" / "Old Lantern" / "SKSE" / "Plugins" / "Shared.ini", "of=a disabled mod\n")

    def test_who_holds_a_file_and_whose_wins(self) -> None:
        got = modfiles.find(self.inst(), "SKSE/Plugins/*.ini")
        self.assertEqual([(f["file"].lower(), f["mods"]) for f in got["files"]], [("skse/plugins/shared.ini", ["Quill", "Bramble"])])
        self.assertEqual(modfiles.read(self.inst(), "", "SKSE/Plugins/Shared.ini"), ("of=Quill\n", "Quill"))
        self.assertEqual(modfiles.read(self.inst(), "bramble", "data/SKSE/Plugins/Shared.ini"), ("of=Bramble\n", "Bramble"))

    def test_nothing_outside_a_mod_and_no_program_is_read(self) -> None:
        for bad in ("../../ModOrganizer.ini", "C:/x.ini", "", "SKSE/Plugins/nothing.ini", "SKSE/Plugins/a.dll", "a/../../../ModOrganizer.ini"):
            with self.assertRaises(ValueError):
                modfiles.read(self.inst(), "", bad)

    @unittest.skipIf(os.name == "nt", "links need rights there")
    def test_a_link_out_of_the_mod_is_not_followed(self) -> None:
        (self.root / "mods" / "Quill" / "out.ini").symlink_to(self.root / "ModOrganizer.ini")
        with self.assertRaises(ValueError):
            modfiles.read(self.inst(), "Quill", "out.ini")


if __name__ == "__main__":
    unittest.main()
