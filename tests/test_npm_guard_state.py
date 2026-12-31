"""El apagado requiere una decisión explícita en la carpeta de la persona."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "src/lib/npm_guard_state.py"


class PreferenceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.folder = self.home / "Library/Application Support/MacCodeGuard"
        self.folder.mkdir(parents=True, mode=0o700)
        self.file = self.folder / "npm-guard-state"

    def command(self, *args, code=0):
        result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), *args],
                                env={"HOME": str(self.home)}, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout

    def test_only_explicit_off_disables(self):
        self.assertEqual(self.command("state"), b"on\n")
        for text in (b"off", b"off\n\n", b"off\n\0", b"off\n" + b"x" * 1024):
            self.file.write_bytes(text)
            self.assertEqual(self.command("state"), b"on\n")
        target = self.home / "other"
        target.write_bytes(b"off\n")
        self.file.unlink()
        self.file.symlink_to(target)
        self.assertEqual(self.command("state"), b"on\n")

    def test_round_trip(self):
        self.command("disable")
        self.assertEqual(self.command("state"), b"off\n")
        self.command("enable")
        self.assertEqual(self.command("state"), b"on\n")
        self.command("disable", "extra", code=2)
        self.file.unlink()
        self.file.mkdir()
        self.command("disable", code=3)
        self.assertEqual(self.command("state"), b"on\n")
