import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "src" / "lib"


def finding(level="aviso", section=6, code="blocked", subject="un navegador",
            title="No se pudo leer un navegador", detail="macOS no lo permite", action=""):
    return (level, str(section), code, subject, title, detail, action)


def encode(findings):
    return "".join(field + "\0" for item in findings for field in item).encode()


class ReportCase(unittest.TestCase):
    def report(self, *args, findings=(), code=0):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(LIB / "report.py"), *args],
            input=encode(findings), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
        )
        self.assertEqual(result.returncode, code, result.stderr.decode())
        return result.stdout.decode()


class BrowserWatchOffTest(ReportCase):
    """La revisión a mano no pide Acceso total al disco ni sale con 5 por los navegadores apagados."""

    def test_browser_blocked_sections_are_ignored_when_watch_is_off(self):
        for section in (5, 6, 7, 12):
            with self.subTest(section):
                blocked = finding(section=section)
                said = self.report(str(section), "--browser-watch", "off", findings=[blocked])
                self.assertNotIn("NO SE PUDO REVISAR", said)
                self.assertNotIn("Acceso total al disco", said)
                self.assertNotIn("incompleta", said)
                self.assertIn("Todo limpio.", said)

    def test_browser_blocked_sections_still_count_when_watch_is_on(self):
        for section in (5, 6, 7, 12):
            with self.subTest(section):
                blocked = finding(section=section)
                said = self.report(str(section), "--browser-watch", "on", findings=[blocked], code=5)
                self.assertIn("NO SE PUDO REVISAR", said)
                self.assertIn("Acceso total al disco", said)
                self.assertIn("la revisión quedó incompleta", said)

    def test_section_2_browser_blocked_is_ignored_when_watch_is_off(self):
        blocked = finding(section=2, subject="los navegadores abiertos", title="No se pudieron revisar los navegadores")
        said = self.report("", "--browser-watch", "off", findings=[blocked])
        self.assertNotIn("NO SE PUDO REVISAR", said)
        self.assertIn("Todo limpio.", said)

    def test_other_blocked_sections_keep_the_permission_advice_when_watch_is_off(self):
        blocked = finding(section=10, subject="~/.npmrc", title="No se pudo leer ~/.npmrc")
        said = self.report("10", "--browser-watch", "off", findings=[blocked], code=5)
        self.assertIn("NO SE PUDO REVISAR", said)
        self.assertIn("Acceso total al disco", said)
        self.assertIn("la revisión quedó incompleta", said)

    def test_real_findings_still_show_and_alert_when_watch_is_off(self):
        alert = finding("alerta", 1, "c2_connection", "node", "node está conectado",
                        "node (pid 1) tiene una conexión abierta.", "Haz esto ahora")
        said = self.report("", "--browser-watch", "off", findings=[alert], code=1)
        self.assertIn("ALERTA · 1. Red", said)
        self.assertNotIn("Acceso total al disco", said)
        self.assertNotIn("incompleta", said)

    def test_without_the_option_browser_sections_count_as_before(self):
        blocked = finding(section=6)
        said = self.report("6", findings=[blocked], code=5)
        self.assertIn("NO SE PUDO REVISAR", said)
        self.assertIn("Acceso total al disco", said)

    def test_a_watch_value_that_is_not_on_or_off_is_a_usage_error(self):
        self.report("6", "--browser-watch", "quizá", code=2)
        self.report("6", "--browser-watch", code=2)
