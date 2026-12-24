"""The readers behind Claude Code's tools (MT113, DESIGN§64): crash logs, the game's other logs, the script extender's
plugins, saves, the mods' files. Every log, plugin and save here is invented and written by this code."""

import json
import os
import struct
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

from modtrap import crashlogs, dllcheck, gamelogs, instance, knowncrashes, model, modfiles, paths, saves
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


def crash_text(at: str, calls: list[tuple[str, str]], game: str = "1.6.1170", code: str = "EXCEPTION_ACCESS_VIOLATION") -> str:
    """An invented crash log: the place, the call stack as (place, the function's number and offset or "")."""
    return "Skyrim SSE v%s\nCrashLoggerSSE v1-15-0-0\n\nUnhandled exception \"%s\" at 0x7FF6A1B2C3D4 %s\n\nPROBABLE CALL STACK:\n" % (game, code, at) + "".join(
        "\t[%d] 0x7FF6A1B2C3D4 %s%s\tmov rax, [rcx]\n" % (i, p, " -> " + n if n else "") for i, (p, n) in enumerate(calls)) + "\nREGISTERS:\n"


class KnownCrashes(Readers):
    """Every crash here is invented."""
    WAY = [("SkyrimSE.exe+0123ABC", "12345+0x1A"), ("SkyrimSE.exe+0200000", "20000+0x10"), ("SkyrimSE.exe+0300000", "30000+0x20"), ("LanternGlow.dll+00AA", ""), ("SkyrimSE.exe+0400000", "40000+0x5")]

    def setUp(self) -> None:
        super().setUp()
        patched = mock.patch.dict(os.environ, {"MODTRAP_HOME": str(Path(self.tmp.name) / "home")})
        patched.start()
        self.addCleanup(patched.stop)
        self.file = paths.home() / knowncrashes.FILE

    def read(self, at: str, calls: list[tuple[str, str]], **more) -> dict:
        return crashlogs.parse(crash_text(at, calls, **more))

    def learn(self, p: dict | None, **more) -> dict:
        return knowncrashes.learn(p, **{"title": "The lantern's glow", "cause": "Too many lights", "fix": "Lantern 2.0", **more})[0]

    def how(self, p: dict) -> list[tuple[str, str]]:
        return [(e["title"], x["level"]) for e, x in knowncrashes.matches(p, knowncrashes.entries())]

    def test_a_function_s_number_is_read_beside_the_place(self) -> None:
        p = self.read("SkyrimSE.exe+0123ABC", self.WAY)
        self.assertEqual(p["functions"], ["12345+1A", "20000+10", "30000+20", "", "40000+5"])
        self.assertEqual(crashlogs.anchor(p), ("SkyrimSE.exe+123ABC", "12345+1A"))
        p = self.read("ntdll.dll+0011", [("ntdll.dll+0011", ""), *self.WAY])                  # inside Windows: known by the first place outside it
        self.assertEqual(crashlogs.anchor(p), ("SkyrimSE.exe+123ABC", "12345+1A"))

    def test_the_same_crash_is_known_again(self) -> None:
        e = self.learn(self.read("SkyrimSE.exe+0123ABC", self.WAY))
        self.assertEqual(self.how(self.read("SkyrimSE.exe+0123ABC", self.WAY)), [(e["title"], knowncrashes.SAME)])
        self.assertEqual(self.how(self.read("SkyrimSE.exe+0123ABC", self.WAY, code="EXCEPTION_STACK_OVERFLOW")), [])
        self.assertEqual(self.how(self.read("SkyrimSE.exe+0999999", self.WAY[1:])), [])

    def test_the_same_function_in_another_build_is_alike_but_only_in_one_line_of_builds(self) -> None:
        self.learn(self.read("SkyrimSE.exe+0123ABC", self.WAY))
        moved = [("SkyrimSE.exe+0123F00", "12345+0x2B"), ("SkyrimSE.exe+0200F00", "20000+0x10"), ("SkyrimSE.exe+0300F00", "30000+0x20"), ("LanternGlow.dll+00AA", ""), ("SkyrimSE.exe+0400F00", "40000+0x5")]
        p = self.read("SkyrimSE.exe+0123F00", moved, game="1.6.640")
        self.assertEqual(self.how(p), [("The lantern's glow", knowncrashes.ALIKE)])
        self.assertIn("4 of the 4 steps", knowncrashes.matches(p, knowncrashes.entries())[0][1]["words"])
        self.assertEqual(self.how(self.read("SkyrimSE.exe+0123F00", moved, game="1.5.97")), [])      # its numbers mean other functions

    def test_a_place_in_the_game_reached_another_way_is_only_perhaps_the_same(self) -> None:
        """Many different faults end at the same place in the game."""
        self.learn(self.read("SkyrimSE.exe+0123ABC", self.WAY))
        other = [self.WAY[0], *(("SkyrimSE.exe+0%d00000" % i, "%d0000+0x1" % i) for i in range(5, 9))]
        got = knowncrashes.matches(self.read("SkyrimSE.exe+0123ABC", other), knowncrashes.entries())
        self.assertEqual(got[0][1]["level"], knowncrashes.MAYBE)
        self.assertIn("0 of the 4 steps", got[0][1]["words"])
        self.assertIn("another cause", got[0][1]["words"])

    def test_a_log_that_names_no_place_is_like_nothing(self) -> None:
        nowhere = self.read("SkyrimSE.exe+0123ABC", self.WAY)
        nowhere.update(at="", function="", calls=[], functions=[])
        with self.assertRaisesRegex(knowncrashes.Refused, "names no place"):
            self.learn(nowhere)
        self.assertIsNone(knowncrashes.like(knowncrashes.sign_of(nowhere), nowhere))

    def test_a_crash_with_nothing_but_windows_in_it_is_at_most_perhaps(self) -> None:
        only = [("KERNELBASE.dll+0042", ""), ("ntdll.dll+0011", ""), ("KERNEL32.DLL+0022", "")]
        self.learn(self.read("KERNELBASE.dll+0042", only))
        self.assertEqual(self.how(self.read("KERNELBASE.dll+0042", only)), [("The lantern's glow", knowncrashes.MAYBE)])

    LOOP = [("SkyrimSE.exe+0A00000", "90000+0x1"), ("SkyrimSE.exe+0B00000", "91000+0x1"), ("SkyrimSE.exe+0C00000", "92000+0x1"), ("KERNEL32.DLL+0022", ""), ("ntdll.dll+0011", "")]

    def test_the_game_s_main_loop_is_no_likeness(self) -> None:
        """What every crash has at the end of its call stack, and Windows' own steps, are not weighed."""
        for near in (1, 2, 3):
            for game, at in (("1.6.1170", self.WAY[0]), ("1.6.640", ("SkyrimSE.exe+0123F00", "12345+0x2B"))):
                one = [self.WAY[0], *(("SkyrimSE.exe+0%d11111" % i, "%d1000+0x1" % i) for i in range(2, 2 + near)), *self.LOOP]
                two = [at, *(("SkyrimSE.exe+0%d22222" % i, "%d2000+0x1" % i) for i in range(2, 2 + near)), *self.LOOP]
                sign = knowncrashes.sign_of(self.read(self.WAY[0][0], one))
                how = knowncrashes.like(sign, self.read(at[0], two, game=game))
                self.assertEqual(how["level"], knowncrashes.MAYBE, (near, game, how))

    def test_a_short_call_stack_is_weighed_too(self) -> None:
        self.learn(self.read("SkyrimSE.exe+0123ABC", self.WAY[:2]))
        self.assertEqual(self.how(self.read("SkyrimSE.exe+0123ABC", self.WAY[:2])), [("The lantern's glow", knowncrashes.SAME)])
        for calls in (self.WAY[:1], [self.WAY[0], self.WAY[2]], self.WAY[:1] + self.LOOP):          # nothing to weigh, another step, the loop alone
            self.assertEqual(self.how(self.read("SkyrimSE.exe+0123ABC", calls)), [("The lantern's glow", knowncrashes.MAYBE)])

    def test_a_mod_s_own_file_that_others_call_into_is_perhaps_where_the_way_differs(self) -> None:
        at = ("LanternShared.dll+00AA", "")
        self.learn(self.read(at[0], [at, *self.WAY[:4]]))
        self.assertEqual(self.how(self.read(at[0], [at, *self.WAY[:4]])), [("The lantern's glow", knowncrashes.SAME)])
        self.assertEqual(self.how(self.read(at[0], [at, *self.LOOP])), [("The lantern's glow", knowncrashes.MAYBE)])

    def test_one_crash_from_two_loggers_is_the_same(self) -> None:
        """One writes the functions' numbers, the other does not."""
        bare = [(place, "") for place, _ in self.WAY]
        for kept, new in ((self.WAY, bare), (bare, self.WAY)):
            how = knowncrashes.like(knowncrashes.sign_of(self.read("SkyrimSE.exe+0123ABC", kept)), self.read("SkyrimSE.exe+0123ABC", new))
            self.assertEqual((how["level"], how["alike"], how["of"]), (knowncrashes.SAME, 4, 4))

    def test_another_way_to_the_same_place_can_be_added_to_an_entry(self) -> None:
        other = self.read("SkyrimSE.exe+0123ABC", [self.WAY[0], *self.LOOP])
        e = self.learn(self.read("SkyrimSE.exe+0123ABC", self.WAY))
        for _ in range(2):
            self.assertEqual(len(knowncrashes.learn(other, ident=e["id"])[0]["signs"]), 2)
        self.assertEqual(self.how(other), [("The lantern's glow", knowncrashes.SAME)])

    def test_a_mod_s_own_file_is_known_and_another_place_in_it_is_perhaps(self) -> None:
        self.learn(self.read("LanternGlow.dll+00AA", [("LanternGlow.dll+00AA", ""), *self.WAY[:3]]))
        self.assertEqual(self.how(self.read("LanternGlow.dll+00AA", [("LanternGlow.dll+00AA", "")])), [("The lantern's glow", knowncrashes.SAME)])
        self.assertEqual(self.how(self.read("lanternglow.dll+00BB", [("lanternglow.dll+00BB", "")])), [("The lantern's glow", knowncrashes.MAYBE)])
        self.assertEqual(self.how(self.read("ntdll.dll+0011", [("ntdll.dll+0011", "")])), [])

    def test_the_likest_comes_first_and_the_confirmed_before_the_rest(self) -> None:
        p = self.read("SkyrimSE.exe+0123ABC", self.WAY)
        self.learn(self.read("SkyrimSE.exe+0123F00", [("SkyrimSE.exe+0123F00", "12345+0x2B"), *self.WAY[1:]]), title="Another build")
        first = self.learn(p, title="First thought")
        second = self.learn(p, title="The other cause", ident="new")
        knowncrashes.confirm(first["id"], True)
        self.assertEqual([t for t, _ in self.how(p)], ["First thought", "The other cause", "Another build"])
        knowncrashes.confirm(first["id"], False)
        knowncrashes.confirm(second["id"], True)
        self.assertEqual([t for t, _ in self.how(p)][0], "The other cause")

    def test_an_entry_grows_until_the_owner_confirms_it(self) -> None:
        a, b = self.read("SkyrimSE.exe+0123ABC", self.WAY), self.read("LanternGlow.dll+00BB", [("LanternGlow.dll+00BB", "")])
        e = self.learn(a)
        with self.assertRaisesRegex(knowncrashes.Refused, "on the list already"):
            self.learn(a, title="Again")
        got, fresh = knowncrashes.learn(b, fix="Lantern 2.1", ident=e["id"])
        self.assertEqual((fresh, got["title"], got["cause"], got["fix"], len(got["signs"])), (False, "The lantern's glow", "Too many lights", "Lantern 2.1", 2))
        self.assertEqual(self.how(b), [("The lantern's glow", knowncrashes.SAME)])
        knowncrashes.confirm(e["id"], True)
        with self.assertRaisesRegex(knowncrashes.Refused, "the owner confirmed"):
            knowncrashes.learn(None, cause="Something else", ident=e["id"])
        self.assertEqual(knowncrashes.entries()[0]["cause"], "Too many lights")
        knowncrashes.confirm(e["id"], False)
        knowncrashes.learn(None, cause="Something else", ident=e["id"])
        self.assertEqual(knowncrashes.entries()[0]["cause"], "Something else")
        knowncrashes.forget(e["id"])
        self.assertEqual(knowncrashes.entries(), [])

    def test_what_is_missing_or_too_long_is_said(self) -> None:
        p = self.read("SkyrimSE.exe+0123ABC", self.WAY)
        for given, word in (({"title": " "}, "title and the cause"), ({"cause": ""}, "title and the cause"), ({"cause": "x" * 2001}, "shorter"), ({"ident": "00000000"}, "no known crash")):
            with self.assertRaisesRegex(knowncrashes.Refused, word):
                self.learn(p, **given)
        with self.assertRaisesRegex(knowncrashes.Refused, "which crash"):
            self.learn(None)
        self.assertFalse(self.file.exists())

    def test_a_list_that_cannot_be_read_is_never_written_over(self) -> None:
        fx.write(self.file, "{ half a file")
        for act in (lambda: self.learn(self.read("SkyrimSE.exe+0123ABC", self.WAY)), lambda: knowncrashes.confirm("00000000", True), knowncrashes.entries):
            self.assertRaisesRegex(knowncrashes.Refused, "cannot be read", act)
        self.assertEqual(self.file.read_text(), "{ half a file")
        self.assertIn("cannot be read", knowncrashes.brief()["trouble"])
        fx.write(self.file, json.dumps({"format": "modtrap-known-crashes/2", "crashes": []}))          # of a later ModTrap
        self.assertRaises(knowncrashes.Refused, knowncrashes.entries)

    def test_what_is_no_entry_is_passed_over_and_kept(self) -> None:
        e = self.learn(self.read("SkyrimSE.exe+0123ABC", self.WAY))
        data = json.loads(self.file.read_text(encoding="utf-8"))
        data["crashes"] += [{"id": "mine", "title": "written by hand"}, 7]
        data["crashes"][0]["signs"] += [{"crash": 5}, None]
        fx.write(self.file, json.dumps(data))
        self.assertEqual([(x["id"], len(x["signs"])) for x in knowncrashes.entries()], [(e["id"], 1)])
        knowncrashes.confirm(e["id"], True)
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8"))["crashes"][1:], [{"id": "mine", "title": "written by hand"}, 7])

    def test_how_often_it_was_here_and_since(self) -> None:
        now = time.time()
        self.crash("crash-1.log", "", now - 500, crash_text("SkyrimSE.exe+0123ABC", self.WAY))
        self.crash("crash-2.log", "", now + 500, crash_text("SkyrimSE.exe+0123ABC", self.WAY))
        self.crash("crash-3.log", "", now + 900, crash_text("LanternGlow.dll+00BB", [("LanternGlow.dll+00BB", "")]))
        groups = crashlogs.groups(self.inst(), self.keep, self.docs)["crashes"]
        e = self.learn(self.read("SkyrimSE.exe+0123ABC", self.WAY))
        maybe = self.learn(self.read("LanternGlow.dll+00CC", [("LanternGlow.dll+00CC", "")]), title="In the file itself")
        got = knowncrashes.seen(knowncrashes.entries(), groups)
        self.assertEqual((got[e["id"]]["times"], got[e["id"]]["since"], round(got[e["id"]]["last"] - now)), (2, 1, 500))
        self.assertNotIn(maybe["id"], got)                                                    # perhaps the same: not counted

    def test_every_log_is_judged_by_itself_whichever_came_last(self) -> None:
        now = time.time()
        other = [self.WAY[0], *self.LOOP]
        moved = [("SkyrimSE.exe+0123F00", "12345+0x2B"), *self.WAY[1:]]
        for last in (self.WAY, other):
            for i, (calls, game) in enumerate(((self.WAY, "1.6.1170"), (other, "1.6.1170"), (self.WAY, "1.6.1170"), (moved, "1.6.640"), (last, "1.6.1170"))):
                self.crash("crash-%d.log" % i, "", now + 100 * i, crash_text(calls[0][0], calls, game=game))
            groups = crashlogs.groups(self.inst(), self.keep, self.docs)["crashes"]
            self.assertEqual(len(groups), 2)
            e = {"id": "x", "signs": [knowncrashes.sign_of(self.read("SkyrimSE.exe+0123ABC", self.WAY))], "when": now + 50, "confirmed": 0.0}
            got = knowncrashes.seen([e], groups)["x"]
            self.assertEqual((got["times"], got["since"], got["alike"]), (3, 2, 1) if last is self.WAY else (2, 1, 1))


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
