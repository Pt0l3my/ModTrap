"""The game's version, read from its program file as MO2 reads it (MT106). The program file here is invented: a
few bytes with a version record in them, never run."""

import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from modtrap import gamever


def program(path: Path, version: tuple[int, int, int, int]) -> Path:
    """An invented program file whose only content is a version record, as Windows writes one in its resources."""
    ms, ls = (version[0] << 16) | version[1], (version[2] << 16) | version[3]
    record = gamever.NAME + b"\x00\x00\x00\x00" + gamever.MARK + struct.pack("<IIIII", 0x10000, ms, ls, ms, ls)
    path.write_bytes(b"MZ" + b"\x00" * 300 + record + b"\x00" * 64)
    return path


class Reading(unittest.TestCase):
    def test_the_version_is_read_from_the_program_file_and_its_script_extenders(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            folder = Path(t)
            program(folder / "SkyrimSE.exe", (1, 6, 1170, 0))
            program(folder / "skse64_loader.exe", (0, 2, 2, 6))
            got = gamever.of(SimpleNamespace(game_dir=folder, game_name="Skyrim Special Edition"))
            self.assertEqual((got["game"], got["version"], got["vr"], got["extender_version"]), ("SkyrimSE.exe", "1.6.1170.0", False, "0.2.2.6"))
            self.assertEqual(gamever.short(got["version"]), "1.6.1170")
            (folder / "skse64_loader.exe").unlink()
            self.assertEqual(gamever.of(SimpleNamespace(game_dir=folder, game_name="Skyrim Special Edition"))["extender_version"], "")
            (folder / "SkyrimSE.exe").write_bytes(b"MZ not a program with a version")
            self.assertEqual(gamever.of(SimpleNamespace(game_dir=folder, game_name="Skyrim Special Edition"))["version"], "")
            program(folder / "SkyrimVR.exe", (1, 4, 15, 0))
            got = gamever.of(SimpleNamespace(game_dir=folder, game_name="Skyrim VR"))
            self.assertEqual((got["game"], got["version"], got["vr"]), ("SkyrimVR.exe", "1.4.15.0", True))
        self.assertEqual(gamever.of(SimpleNamespace(game_dir=None, game_name=""))["version"], "")

    def test_a_version_is_four_numbers_as_mo2s_installer_reads_one(self) -> None:
        self.assertEqual(gamever.parts("1.6.1130"), (1, 6, 1130, 0))
        self.assertEqual(gamever.parts("1.5.97.0"), (1, 5, 97, 0))
        self.assertIsNone(gamever.parts("not known"))


if __name__ == "__main__":
    unittest.main()
