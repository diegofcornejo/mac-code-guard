"""La opción de vigilar tu navegador: cómo se lee, cómo se cambia y su orden de terminal. Todo pasa en una carpeta temporal."""
import os
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

LIB = Path(__file__).resolve().parent.parent / "src" / "lib"
sys.path.insert(0, str(LIB))

import browser_watch  # noqa: E402
import store as store_module  # noqa: E402

SCRIPT = LIB / "browser_watch.py"


class BrowserWatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.support = self.home / "Library" / "Application Support"
        self.support.mkdir(parents=True)
        self.data = self.support / "MacCodeGuard"
        self.file = self.data / browser_watch.FILE
        signal.alarm(30)  # nada de aquí puede quedarse esperando
        self.addCleanup(signal.alarm, 0)

    def command(self, *args, code=0):
        """browser_watch.py en su propio proceso, con este HOME. Devuelve lo que imprime."""
        process = subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT), *args], env={"HOME": str(self.home)},
            capture_output=True, timeout=15)
        self.assertEqual(process.returncode, code, process.stderr.decode())
        if code == 0:
            self.assertEqual(process.stderr.decode(), "")
        return process.stdout.decode(), process.stderr.decode()


class ReadTest(BrowserWatchTest):
    def test_name(self):
        self.assertEqual(browser_watch.FILE, "browser-watch")

    def test_missing_is_off(self):
        self.assertEqual(browser_watch.state(str(self.home)), "off")
        self.assertEqual(browser_watch.state(str(self.support / "no-existe" / "home")), "off")
        self.assertFalse(self.data.exists())  # leer no crea la carpeta
        self.assertEqual(self.command("state"), ("off\n", ""))
        self.assertFalse(self.data.exists())

    def test_default_home(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            self.assertEqual(browser_watch.state(), "off")
            browser_watch.set_enabled(True)
            self.assertEqual(browser_watch.state(), "on")

    def test_only_on_with_its_newline_is_on(self):
        self.data.mkdir(mode=0o700)
        self.file.write_bytes(b"on\n")
        self.assertEqual(browser_watch.state(str(self.home)), "on")
        self.assertEqual(self.command("state"), ("on\n", ""))
        self.file.write_bytes(b"off\n")
        self.assertEqual(browser_watch.state(str(self.home)), "off")
        self.assertEqual(self.command("state"), ("off\n", ""))

    def test_anything_else_is_off(self):
        damaged = {
            "vacío": b"", "sin salto de línea": b"on", "mayúsculas": b"ON\n", "mezcla": b"On\n",
            "Windows": b"on\r\n", "dos saltos": b"on\n\n", "espacio antes": b" on\n", "espacio después": b"on \n",
            "con un nulo": b"on\n\0", "no es texto": b"\xff\xfeon\n", "otro texto": b"true\n", "uno": b"1\n",
            "enorme": b"on\n" * 100_000,
        }
        self.data.mkdir(mode=0o700)
        for name, data in damaged.items():
            with self.subTest(name):
                self.file.write_bytes(data)
                self.assertEqual(browser_watch.state(str(self.home)), "off")
                self.assertEqual(self.command("state"), ("off\n", ""))

    def test_what_is_not_a_file_is_off(self):
        self.data.mkdir(mode=0o700)
        other = self.data / "otro"
        other.write_text("on\n")
        for name, make, undo in (
            ("enlace", lambda: self.file.symlink_to(other), self.file.unlink),
            ("enlace sin destino", lambda: self.file.symlink_to("no-existe"), self.file.unlink),
            ("carpeta", self.file.mkdir, self.file.rmdir),
        ):
            with self.subTest(name):
                make()
                self.assertEqual(browser_watch.state(str(self.home)), "off")
                self.assertEqual(self.command("state"), ("off\n", ""))
                undo()

    def test_a_linked_folder_is_off(self):
        other = self.support / "otra"
        other.mkdir(mode=0o700)
        (other / browser_watch.FILE).write_text("on\n")
        self.data.symlink_to(other)
        self.assertEqual(browser_watch.state(str(self.home)), "off")
        self.assertEqual(self.command("state"), ("off\n", ""))


class SetTest(BrowserWatchTest):
    def test_creates_and_updates_private(self):
        self.assertEqual(self.command("enable"), ("", ""))
        self.assertEqual(self.file.read_bytes(), b"on\n")
        self.assertEqual(stat.S_IMODE(self.data.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        self.assertEqual(os.listdir(self.data), [browser_watch.FILE])
        self.assertEqual(self.command("disable"), ("", ""))
        self.assertEqual(self.file.read_bytes(), b"off\n")
        self.assertEqual(stat.S_IMODE(self.data.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        self.assertEqual(os.listdir(self.data), [browser_watch.FILE])

    def test_repairs_a_damaged_file(self):
        self.data.mkdir(mode=0o700)
        self.file.write_bytes(b"cualquier cosa")
        browser_watch.set_enabled(True, str(self.home))
        self.assertEqual(self.file.read_bytes(), b"on\n")
        self.file.write_bytes(b"")
        browser_watch.set_enabled(False, str(self.home))
        self.assertEqual(self.file.read_bytes(), b"off\n")

    def test_without_the_support_folder_it_fails(self):
        self.support.rmdir()
        with self.assertRaises(OSError):
            browser_watch.set_enabled(True, str(self.home))
        _, errors = self.command("enable", code=3)
        self.assertIn("browser_watch.py: ", errors)
        self.assertFalse(self.data.exists())

    def test_does_not_follow_links(self):
        self.data.mkdir(mode=0o700)
        other = self.data / "otro"
        other.write_text("mío\n")
        self.file.symlink_to(other)
        with self.assertRaises(store_module.UnsafePath):
            browser_watch.set_enabled(True, str(self.home))
        self.assertEqual(other.read_text(), "mío\n")
        _, errors = self.command("disable", code=3)
        self.assertIn("browser_watch.py: ", errors)
        self.assertEqual(other.read_text(), "mío\n")

    def test_a_folder_in_its_place_is_an_error(self):
        self.data.mkdir(mode=0o700)
        self.file.mkdir()
        with self.assertRaises(store_module.UnsafePath):
            browser_watch.set_enabled(True, str(self.home))
        self.assertEqual(self.command("enable", code=3)[0], "")


class CommandTest(BrowserWatchTest):
    def test_state_enable_disable(self):
        self.assertEqual(self.command("enable")[0], "")
        self.assertEqual(self.command("state")[0], "on\n")
        self.assertEqual(self.command("disable")[0], "")
        self.assertEqual(self.command("state")[0], "off\n")
        self.assertEqual(self.file.read_bytes(), b"off\n")

    def test_wrong_use(self):
        for args in ((), ("state", "extra"), ("on",), ("enable", "disable"), ("--help",)):
            with self.subTest(args):
                output, errors = self.command(*args, code=2)
                self.assertEqual(output, "")
                self.assertIn("Uso: browser_watch.py state|enable|disable", errors)
        self.assertFalse(self.data.exists())
