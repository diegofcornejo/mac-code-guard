"""Los días de espera que elige la persona: cómo se leen y cómo se cambian. Todo pasa en una carpeta temporal."""
import fcntl
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

LIB = Path(__file__).resolve().parent.parent / "src" / "lib"
sys.path.insert(0, str(LIB))

import own_list  # noqa: E402
import wait_days  # noqa: E402
from own_list import ListError, SaveError  # noqa: E402

LOCK = "own-list.lock"  # el mismo turno de la lista propia
REJECTED = (
    "0", "2", "7d", "-1", "", " ", "07", "+7", " 7", "7 ", "7\n", "7\n0", "7.0", "7,14", "٧", "７", "siete", "31", "true",
    "9" * 400, "7" * 1_000_000,
)
DAMAGED = {
    "vacío": b"", "sin salto de línea": b"7", "dos líneas": b"3\n7\n", "una línea de más": b"3\n\n", "cero": b"0\n",
    "otro número": b"2\n", "con unidad": b"7d\n", "negativo": b"-1\n", "con espacio": b" 7\n", "Windows": b"7\r\n",
    "no es texto": b"\xff\xfe7\n", "con un cero antes": b"07\n", "con un nulo": b"7\n\0", "400 cifras": b"9" * 400 + b"\n",
}


class WaitDaysTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.etc = Path(tmp.name) / "l'été dev/etc"
        self.etc.mkdir(parents=True)
        self.file = self.etc / "wait-days"
        signal.alarm(30)  # nada de aquí puede quedarse esperando
        self.addCleanup(signal.alarm, 0)

    def launch(self, *args):
        return subprocess.Popen(
            [sys.executable, "-I", "-B", str(LIB / "wait_days.py"), *args], env={}, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE)

    def command(self, *args, code=0):
        """wait_days.py en su propio proceso, con ese archivo. Devuelve lo que imprime."""
        process = self.launch(str(self.file), *args)
        output, errors = process.communicate(timeout=15)
        self.assertEqual((process.returncode, errors.decode()), (code, ""), output.decode())
        return output.decode()

    def photo(self):
        """Lo que hay en la carpeta, menos el archivo que da el turno. Cambia si alguien pone otro archivo igual."""
        return {
            path.name: (path.lstat().st_ino, path.lstat().st_mode, path.lstat().st_mtime_ns)
            for path in self.etc.iterdir() if path.name != LOCK}


class ReadTest(WaitDaysTest):
    def cannot_be_read(self, says):
        """Vale 7 y dice por qué, en una línea que se puede leer después de «los días de espera que elegiste»."""
        before = self.photo()
        days, reason = wait_days.read_days(str(self.file))
        self.assertEqual(days, 7)
        self.assertTrue(reason.startswith(f"«{self.file}» "), reason)
        self.assertIn(says, reason)
        self.assertEqual(len(reason.splitlines()), 1)
        self.assertEqual(self.command("show", code=3), reason + "\n")
        self.assertEqual(self.photo(), before)

    def test_choices(self):
        self.assertEqual(wait_days.CHOICES, (1, 3, 7, 14, 30))
        for days in wait_days.CHOICES:
            with self.subTest(days):
                self.file.write_text(f"{days}\n")
                self.assertEqual(wait_days.read_days(str(self.file)), (days, ""))
                self.assertEqual(self.command("show"), f"{days}\n")

    def test_missing_is_seven(self):
        """Así está quien actualiza desde la 1.1.0, y quien nunca eligió."""
        self.assertEqual(wait_days.read_days(str(self.file)), (7, ""))
        self.assertEqual(self.command("show"), "7\n")
        self.assertEqual(wait_days.read_days(str(self.etc / "no-existe" / "wait-days")), (7, ""))
        self.assertEqual(self.photo(), {})

    def test_what_is_not_a_choice_is_seven_and_is_said(self):
        for name, data in DAMAGED.items():
            with self.subTest(name):
                self.file.write_bytes(data)
                self.cannot_be_read("no tiene uno de estos números: 1, 3, 7, 14 o 30")

    def test_huge(self):
        self.file.write_bytes(b"7\n" * 100_000)
        self.cannot_be_read("pasa de 1 KB")

    def test_what_is_not_a_file(self):
        other = self.etc / "otro"
        other.write_text("1\n")
        for make, says in (
            (lambda: self.file.symlink_to(other), "es un enlace"), (lambda: self.file.symlink_to("no-existe"), "es un enlace"),
            (self.file.mkdir, "es una carpeta"), (lambda: os.mkfifo(self.file), "no es un archivo normal"),
        ):
            with self.subTest(says):
                make()
                self.cannot_be_read(says)
                self.file.rmdir() if self.file.is_dir() else self.file.unlink()

    def test_without_permission(self):
        self.file.write_text("30\n")
        self.file.chmod(0)
        self.cannot_be_read("no se puede abrir")


class SetTest(WaitDaysTest):
    def test_from_any_to_any(self):
        for days in (*wait_days.CHOICES, 30, 1, 7):
            with self.subTest(days):
                self.assertEqual(self.command("set", str(days)), "")
                self.assertEqual(self.file.read_bytes(), f"{days}\n".encode())
                self.assertEqual(self.file.stat().st_mode & 0o7777, 0o644)  # la vigilancia corre como la persona
                self.assertEqual({path.name for path in self.etc.iterdir()}, {"wait-days", LOCK})

    def test_rejects_the_others(self):
        for had in (None, "3\n"):
            if had:
                self.file.write_text(had)
            before = self.photo()
            for text in REJECTED:
                with self.subTest(text[:9], had=had):
                    started = time.monotonic()
                    with self.assertRaises(ListError) as caught:
                        wait_days.set_days(str(self.file), text)
                    self.assertLess(time.monotonic() - started, 1)
                    self.assertNotIsInstance(caught.exception, SaveError)
                    said = str(caught.exception)
                    self.assertIn("Puedes elegir 1, 3, 7, 14 o 30 días.", said)
                    self.assertEqual((len(said.splitlines()), len(said) < 200), (1, True), said)
                    self.assertEqual(self.photo(), before)
        for text in ("0", "2", "7d", "-1", "9" * 400):
            with self.subTest(text[:9]):
                self.assertIn("Puedes elegir", self.command("set", text, code=1))
        self.assertEqual(self.file.read_text(), "3\n")

    def test_repairs_a_damaged_file(self):
        """Elegir otra vez es lo que lo arregla. Un enlace se reemplaza, y lo de su otro lado no se toca."""
        other = self.etc / "otro"
        other.write_text("domain a.com\n")
        for name, make in {
            **{name: lambda data=data: self.file.write_bytes(data) for name, data in DAMAGED.items()},
            "enlace": lambda: self.file.symlink_to(other), "tubería": lambda: os.mkfifo(self.file),
        }.items():
            with self.subTest(name):
                make()
                self.command("set", "14")
                self.assertFalse(self.file.is_symlink())
                self.assertEqual(self.command("show"), "14\n")
                self.file.unlink()
        self.assertEqual(other.read_text(), "domain a.com\n")

    def test_cannot_be_saved(self):
        self.file.mkdir()
        before = self.photo()
        self.assertIn("Todo quedó como estaba.", self.command("set", "3", code=3))
        self.assertEqual(self.photo(), before)
        self.file.rmdir()
        self.file.write_text("30\n")
        self.etc.chmod(0o555)
        self.addCleanup(self.etc.chmod, 0o755)
        self.assertIn("Todo quedó como estaba.", self.command("set", "3", code=3))
        self.assertEqual(self.file.read_text(), "30\n")

    def test_waits_for_its_turn(self):
        """El turno es el de la lista propia, que también toma la instalación: así no copia un número viejo."""
        self.command("set", "3")
        self.assertEqual((self.etc / LOCK).stat().st_mode & 0o777, 0o600)
        with open(self.etc / LOCK) as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            with mock.patch.object(own_list, "LOCK_SECONDS", 0.1), self.assertRaises(SaveError) as caught:
                wait_days.set_days(str(self.file), "1")
            self.assertIn("otro cambio en marcha", str(caught.exception))
            waiting = self.launch(str(self.file), "set", "30")
            with self.assertRaises(subprocess.TimeoutExpired):
                waiting.wait(1)
            self.assertEqual(self.file.read_text(), "3\n")
            for name in ("SIGHUP", "SIGINT", "SIGTERM"):  # quien ya dio la contraseña no lo deja a medias
                waiting.send_signal(getattr(signal, name))
        output, errors = waiting.communicate(timeout=10)
        self.assertEqual((waiting.returncode, output, errors), (0, b"", b""))
        self.assertEqual(self.file.read_text(), "30\n")

    def test_wrong_usage(self):
        path = str(self.file)
        for args in ((), (path,), (path, "show", "7"), (path, "set"), (path, "set", "7", "7"), (path, "get"), ("show",)):
            with self.subTest(args):
                process = self.launch(*args)
                output, errors = process.communicate(timeout=15)
                self.assertEqual((process.returncode, output), (2, b""))
                self.assertTrue(errors.decode().startswith("Uso: wait_days.py ARCHIVO show"), errors)
        self.assertEqual(self.photo(), {})


if __name__ == "__main__":
    unittest.main()
