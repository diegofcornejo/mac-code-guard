"""El canal de control no decide la conclusión, ni siquiera si se corta."""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))

import findings
from protocol import receive, Report, Run, control_lines, report_text
from reader import Raw, as_line

COMMIT = "ab" * 20
ALERT = as_line(Raw("hidden_code", "a", 1, "hola", ""))
END = b'{"code":"end","files":1}\n'


def message(phase="packages", **fields):
    return json.dumps({"v": 1, "phase": phase, **fields}).encode() + b"\n"


PACKAGE = message(kind="package", name="demo", version="1.0.0")
DONE = message(kind="end", total=1)


class Protocol(unittest.TestCase):
    def test_cut_after_alert(self):
        def broken():
            yield ALERT
            raise OSError("privado")

        for lines in ([ALERT], broken(), [ALERT, None], [ALERT, b"x" * 32769, END]):
            batch = receive("read", lines, 0)
            self.assertTrue(batch.missing)
            self.assertNotIn("privado", str(batch.missing))
            self.assertEqual(findings.conclude(batch.found, batch.missing), "no")
            self.assertEqual(len(batch.data), 1)

    def test_forged_end(self):
        for phase, good, end, bad in (
            ("read", ALERT, END, [END.replace(b"{", b'{"files":1,'), END.replace(b"{", b'{"level":"x",'),
                                  b"x" * 32769, END.replace(b"1", b"true")]),
            ("packages", PACKAGE, DONE, [
                DONE.replace(b"{", b'{"v":1,'), message(kind="end", total=True), message(kind="end", total=2),
                message(kind="end", total=1, v=True), message(kind="end", total=1, v=2),
                message("install", kind="end", total=1), message(kind="unknown"), b"x" * 65537,
                *(PACKAGE.replace(b"{", b'{"' + field + b'":"x",') for field in (b"title", b"link", b"level"))])):
            for lines, status in [([], 0), ([good, end], 1), ([good, end], False), ([good, end, end], 0),
                                  ([good, end, good], 0), *[([good, item, end], 0) for item in bad]]:
                with self.subTest(phase=phase, status=status):
                    batch = receive(phase, lines, status)
                    self.assertTrue(batch.missing)
                    self.assertNotEqual(findings.conclude(batch.found, batch.missing), "nothing")
                    if lines:
                        self.assertEqual(len(batch.data), 1)

    def test_closed_phases(self):
        self.assertEqual(receive("read", [END], 0).missing, [])
        for phase, record in (("fetch", message("fetch", kind="revision", commit=COMMIT)),
                              ("packages", PACKAGE), ("install", message("install", kind="process", pid=3))):
            end = message(phase, kind="end", total=1)
            batch = receive(phase, [record, end], 0)
            self.assertFalse(batch.missing)
            self.assertEqual(batch.coverage, 1)
            self.assertEqual(len(batch.data), 1)
            self.assertTrue(receive(phase, [record], 0).missing)
            self.assertTrue(receive(phase, [record, end, b""], 0).missing)
        for phase, record in (("fetch", message("fetch", kind="revision", commit="abc")),
                              ("packages", message(kind="package", name=[], version="1")),
                              ("install", message("install", kind="process", pid=True))):
            self.assertTrue(receive(phase, [record, message(phase, kind="end", total=1)], 0).missing)

    def test_stop_at_limits(self):
        excess = []

        def bounded(line, count):
            for _ in range(count):
                yield line
            excess.append(True)

        padded = PACKAGE[:-1].ljust(65535) + b"\n"
        for line, count, kept in ((padded, 256, 256), (PACKAGE, 50000, 50000), (b"", 1, 0),
                                  (padded + b" ", 1, 0)):
            batch = receive("packages", bounded(line, count), 0)
            self.assertTrue(batch.missing)
            self.assertEqual(len(batch.data), kept)
        self.assertTrue(receive("read", bounded(b"x" * 32769, 1), 0).missing)
        self.assertFalse(excess)

    def test_control_descriptor(self):
        sizes = []

        class Stream:
            def readline(self, size):
                sizes.append(size)
                return b"x" * size

        for phase in ("read", "fetch"):
            self.assertTrue(receive(phase, control_lines(phase, Stream()), 0).missing)
        self.assertEqual(sizes, [32769, 65537])

    def measured(self, lines):
        sizes = []
        source = iter(lines)

        class Stream:
            def readline(self, size):
                sizes.append(size)
                return next(source, b"")[:size]

        return receive("packages", control_lines("packages", Stream()), 0), sizes

    def test_byte_balance(self):
        end = b'{"v":1,"phase":"packages","kind":"end","total":256}\n'
        full = PACKAGE[:-1].ljust(65535) + b"\n"
        for balance in (0, len(end) - 1):
            lines = [full] * 255 + [full[:-1 - balance] + b"\n"]
            batch, sizes = self.measured(lines)
            self.assertTrue(batch.missing)
            self.assertEqual(batch.coverage, 256)
            self.assertEqual(sizes, [65537] * 256)
        prefix = [full] * 255 + [full[:-1 - len(end)] + b"\n"]
        for last, expected, probes in (([end], False, [1]), ([end, b"x"], True, [1]),
                                        ([end[:-1] + b" \n"], True, [])):
            batch, sizes = self.measured(prefix + last)
            self.assertEqual(bool(batch.missing), expected)
            self.assertEqual(batch.coverage, 256)
            self.assertEqual(sizes, [65537] * 256 + [len(end) + 1] + probes)

    def test_message_balance(self):
        end = message(kind="end", total=49999)
        for last, expected, probes in (([PACKAGE], True, []), ([end], False, [1]), ([end, b"x"], True, [1])):
            batch, sizes = self.measured([PACKAGE] * 49999 + last)
            self.assertEqual(bool(batch.missing), expected)
            self.assertEqual(batch.coverage, 50000 if last == [PACKAGE] else 49999)
            self.assertEqual(len(sizes), 50000 + len(probes))
            self.assertEqual(sizes[49999:], [65537] + probes)

    def test_incomplete_coverage(self):
        report = Report("sitio/proyecto", "rama", COMMIT, {"fetch": True, "read": True, "packages": True})
        for partial in (report._replace(coverage=(1, 2)), report._replace(commit="corto"),
                        report._replace(phases={**report.phases, "install": False})):
            self.assertIn("REVISA ANTES", report_text(partial, False))

    def test_report(self):
        report = Report("sitio/proyecto", "rama/\x1b\u202e" + "a" * 400, COMMIT,
                        {"fetch": True, "read": True, "packages": True}, unchecked=["Sin fecha."])
        alert = receive("read", [ALERT], 0).found
        info = alert[0]._replace(level="info", title="Otro")
        for case, result in ((report, "nothing"), (report._replace(phases={"read": False}), "review"),
                             (report._replace(found=[info] * 201 + alert, missing=["Falta algo."]), "no")):
            plain = report_text(case, False)
            painted = report_text(case, True)
            self.assertIn("\x1b", painted)
            self.assertEqual(plain, re.sub(r"\x1b\[[0-9;]+m", "", painted))
            self.assertIn(findings.CONCLUSIONS[result].title.upper(), plain)
            self.assertIn("│ rama/", plain)
            self.assertIn("Sin fecha.", plain)
            self.assertIn("No se instalaron", plain)
            for hidden in ("\x1b", "\u202e", "a" * 200):
                self.assertNotIn(hidden, plain)
        self.assertEqual(plain.count("Otro"), 199)
        self.assertIn("Quedaron fuera: 2", plain)
        self.assertLess(plain.index("ALERTAS"), plain.index("Otro"))

    def test_run(self):
        one, two = (Run("simulado", 300, {"bytes": 10}, lambda: False) for _ in range(2))
        self.assertNotEqual(one.id, two.id)
        self.assertFalse(one.cancelled())
        self.assertEqual(one.deadline, 300)
