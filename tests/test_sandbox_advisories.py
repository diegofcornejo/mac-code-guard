"""Evidencias inventadas. Ninguna consulta sale del proceso."""
import sys
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))

import advisories
import domain_checks as dc
import findings
import protocol
import reader
from guest.packages import Entry, Inventory
from advisories import Advisory, Publication, Reply, assess, collect
from guest.packages import Archive, Code, Source

TODAY = date(2026, 11, 20)
ONE = Entry("npm", "ficticio-uno", "1.0.0", True, "registry", "yarn.lock", ())
TWO = ONE._replace(name="ficticio-dos", direct=False)
MAL = Advisory("MAL-2099-919191", TODAY, "Sample text", True, "unknown")
BAD = "servidor-ficticio-malo.com"
GOOD = Source("package/z.js", b'"https://ficticio-nube-123.com"', "")
TIRING = b'${url="}' * 300  # leerlo entero es demasiado trabajo
EVIL = Source("package/z.js", b'fetch("https://%s/x")' % BAD.encode(), "")


class Fake:
    verified = True
    days = 7
    integrity = True
    path = "dato.js"
    data = b'"https://ficticio-nube-123.com"'
    stage = ""
    files = None  # los de cada paquete, si no es uno solo

    def pinned(self, program, version, run):
        return self.verified and program == "osv-scanner" and version == ""

    def osv(self, entries, run):
        for entry in entries:
            yield Reply(entry, (), True)

    def official_date(self, entry, run):
        if self.days is not None:
            return Publication(entry, TODAY - timedelta(days=self.days))

    def archive(self, entry, run):
        files = (Source(self.path, self.data, self.stage),) if self.files is None else self.files(entry)
        return Archive(entry, self.integrity, files)


def evaluate(entries=(ONE,), tools=None, reports=None, missing=(), budgets=None):
    inventory = Inventory(entries, missing)
    run = protocol.Run("simulado", time.monotonic() + 10, {} if budgets is None else budgets, lambda: False)
    batch = collect(inventory, tools or Fake(), run)
    if reports is not None:
        batch = batch._replace(replies=reports)
    return assess(inventory, batch, TODAY)


def judge(files, entries=(ONE,), **how):
    """El resultado y la conclusión, con BAD entre los dominios de malware conocido."""
    tools = Fake()
    tools.files = files
    with patch.object(dc, "own_names", return_value={BAD}):
        result = evaluate(entries, tools, **how)
        notes, _ = dc.check(result.domains, TODAY, None, None, candidates=())
    return result, findings.conclude([*result.found, *findings.explain(result.raws, notes)], result.missing)


class Evidence(unittest.TestCase):
    def test_partial_osv(self):
        for reports, verdict in (((), "review"), ((MAL,), "no")):
            result = evaluate((ONE, TWO), reports=(Reply(ONE, reports, True),))
            self.assertEqual(result.coverage, (1, 2))
            self.assertTrue(result.missing)
            self.assertEqual(findings.conclude(result.found, result.missing), verdict)

    def test_identity(self):
        for other in (ONE, TWO._replace(version="2"), TWO._replace(ecosystem="Go"),
                      TWO._replace(manifest="sub/yarn.lock")):
            result = evaluate((ONE, TWO), reports=(Reply(ONE, (), True), Reply(other, (), True)))
            self.assertLess(result.coverage[0], 2)
            self.assertTrue(result.missing)
        self.assertTrue(evaluate(reports=()).missing)
        self.assertTrue(evaluate(reports=(Reply(ONE, (), 1),)).missing)
        self.assertIn("Falta una lista.", evaluate(missing=("Falta una lista.",)).missing)
        channel = protocol.Batch("packages", [protocol.Package(ONE.name, ONE.version)], [], [])
        self.assertTrue(assess(Inventory((ONE,), ()), channel, TODAY).missing)

    def test_age(self):
        tools = Fake()
        for entry, tools.days, verdict in ((ONE, 6, "review"), (ONE, 7, "nothing"), (TWO, 6, "nothing")):
            result = evaluate((entry,), tools)
            self.assertFalse(result.missing)
            self.assertEqual(findings.conclude(result.found, result.missing), verdict)
        for tools.days in (None, -2):
            self.assertTrue(evaluate(tools=tools).missing)
        tools.days = -1  # la de Londres, vista en América de noche
        result = evaluate(tools=tools)
        self.assertFalse(result.missing)
        self.assertEqual([(one.code, one.place) for one in result.found[1:]], [("package_new", "2026-11-20")])

    def test_the_date_is_only_of_the_registry(self):
        """Una carpeta del propio proyecto no tiene registro, y una de git o de una dirección ya tiene su aviso del lector."""
        for origin in ("local", "git", "url"):
            other = ONE._replace(name="@mio/partes", origin=origin)
            result = evaluate((ONE, other))
            self.assertEqual((result.missing, findings.conclude(result.found, result.missing)), ((), "nothing"))
            result = assess(Inventory((other,), ()), advisories.Batch(
                (Reply(other, (), True),), (Publication(other, TODAY),), (Code(other, (), True),), True), TODAY)
            self.assertEqual((len(result.found), result.missing), (1, (advisories.ODD,)))

    def test_unknown_evidence(self):
        for reply in (Reply(ONE._replace(direct=1), (), True), Reply(ONE, (None,), True)):
            result = evaluate(reports=(reply,))
            self.assertEqual(result.coverage, (0, 1))
            self.assertTrue(result.missing)
        result = evaluate(reports=(Reply(ONE, (MAL,), True), Reply(ONE, (), True)))
        self.assertTrue(result.missing)
        self.assertEqual(findings.conclude(result.found, result.missing), "no")

    def test_sources_match_identity(self):
        class Swapped(Fake):
            def official_date(self, entry, run):
                return Publication(TWO, TODAY)

            def archive(self, entry, run):
                return super().archive(entry._replace(direct=1), run)

        result = evaluate(tools=Swapped())
        self.assertFalse(result.domains)
        self.assertTrue(any("publicación" in reason for reason in result.missing))
        self.assertTrue(any("código" in reason for reason in result.missing))

    def test_what_was_not_reviewed_and_what_to_do(self):
        entries = tuple(ONE._replace(name=f"ficticio-{number}") for number in range(8))
        batch = advisories.Batch(tuple(Reply(one, (), one != entries[1]) for one in entries), (Publication(ONE, TODAY),),
                                 tuple(Code(one, (), True) for one in entries[:2] + entries[1:]), True)
        result = assess(Inventory(entries, ()), batch, TODAY)
        self.assertEqual(result.missing, (
            "Paquetes sin una respuesta completa de OSV: 1 de 8.", advisories.ODD,
            "Versiones directas sin fecha de publicación comprobada en su registro oficial: 8 de 8.",
            "Paquetes en los que no se pudieron buscar dominios en todo el código: 1 de 8."))
        self.assertEqual([(one.level, one.what) for one in result.found[1:]], [
            ("no_revisado", "ficticio-1 1.0.0"),
            ("no_revisado", "ficticio-0 1.0.0, ficticio-1 1.0.0, ficticio-2 1.0.0, ficticio-3 1.0.0, ficticio-4 1.0.0 y 3 más"),
            ("no_revisado", "ficticio-1 1.0.0")])
        tools = Fake()
        tools.days = 1
        new = evaluate(tools=tools, reports=(Reply(ONE, (MAL,), True),))
        for one in (*result.found[1:], *new.found[1:]):
            self.assertTrue(one.action, one.code)
        text = findings.as_text("simulado", "0", result.found, result.missing, False, ())
        self.assertIn("\nSIN REVISAR\n", text)
        self.assertIn("    │ ficticio-1 1.0.0\n    → ", text)

    def test_the_place_is_the_package(self):
        """La línea era la de uno de sus archivos, sin decir cuál."""
        result, verdict = judge(lambda _: (EVIL,))
        self.assertEqual(verdict, "no")
        self.assertEqual([(one.where, one.line) for one in result.domains], [("ficticio-uno 1.0.0", 0)])

    def test_cancelled(self):
        class Stopped(Fake):
            calls = []

            def pinned(self, *args):
                self.calls.append("pin")

            def archive(self, *args):
                self.calls.append("archive")

        tools = Stopped()
        inventory = Inventory((ONE,), ())
        run = protocol.Run("simulado", time.monotonic() + 10, {}, lambda: True)
        result = assess(inventory, collect(inventory, tools, run), TODAY)
        self.assertTrue(result.missing)
        self.assertFalse(tools.calls)

    def test_aside(self):
        tools = Fake()
        tools.path = "tests/dato.js"
        result = evaluate(tools=tools)
        seen, = result.domains
        self.assertFalse(seen.counts)
        with patch.object(dc, "own_names", return_value={seen.name}):
            notes, unchecked = dc.check(result.domains, TODAY, None, None, candidates=result.candidates)
        self.assertFalse(unchecked)
        self.assertEqual(findings.explain(result.raws, notes)[0].level, "aviso")

    def test_limits(self):
        inventory = Inventory((ONE, TWO), ())
        run = protocol.Run("simulado", time.monotonic() + 10, {"files": 1}, lambda: False)
        result = assess(inventory, collect(inventory, Fake(), run), TODAY)
        self.assertEqual(len(result.domains), 1)
        self.assertTrue(result.missing)
        self.assertEqual(result.coverage, (2, 2))

    def test_links(self):
        other = MAL._replace(identifier="GHSA-aaaa-bbbb-cccc",
                             summary="Sample\n\x1b https://oculto.invalid/otro")
        bad = MAL._replace(identifier="../otro")
        result = evaluate(reports=(Reply(ONE, (MAL, other, bad), True),))
        self.assertEqual(result.malicious, 1)
        text = findings.as_text("simulado", "0", result.found, result.missing, False, ())
        self.assertEqual(text.count("https://osv.dev/vulnerability/"), 2)
        for report in (MAL, other):
            self.assertIn("https://osv.dev/vulnerability/" + report.identifier, text)
        self.assertIn("2026-11-20", text)
        self.assertIn("Sample text", text)
        for value in ("oculto", "../otro", "\x1b"):
            self.assertNotIn(value, text)

    def test_severity(self):
        low = Advisory("GHSA-aaaa-aaaa-aaaa", TODAY, "Low risk", False, "low")
        high = low._replace(identifier="GHSA-bbbb-bbbb-bbbb", severity="high", summary="High risk")
        result = evaluate(reports=(Reply(ONE, (low, high), True),))
        self.assertEqual(findings.conclude(result.found, result.missing), "nothing")
        text = findings.as_text("simulado", "0", result.found, (), False, ())
        self.assertLess(text.index("High risk"), text.index("Low risk"))
        self.assertEqual(text.count("Vulnerabilidades"), 1)
        self.assertEqual(text.count("https://osv.dev/vulnerability/"), 2)

    def test_common_faults_of_other_languages(self):
        """Son información, y OSV sí contestó: lo que le falte a un reporte no cambia la conclusión."""
        for number, has_link in (("GO-2024-0001", True), ("PYSEC-2024-1", True), ("RUSTSEC-2024-0001", True),
                                 ("CVE-2024-0001", True), ("OSV-2024-1", False), ("https://oculto.invalid", False)):
            for summary in ("A common fault", "", "word " * 2000):
                with self.subTest(number=number, summary=summary[:9]):
                    result = evaluate(reports=(Reply(ONE, (Advisory(number, TODAY, summary, False, "low"),), True),))
                    self.assertEqual((result.coverage, result.missing), ((1, 1), ()))
                    self.assertEqual(findings.conclude(result.found, result.missing), "nothing")
                    text = findings.as_text("simulado", "0", result.found, (), False, ())
                    self.assertEqual("https://osv.dev/vulnerability/" + number in text, has_link)
                    self.assertNotIn("oculto", text)
                    self.assertEqual("Identificador sin verificar" in text, "oculto" in number)

    def test_day_of_a_report(self):
        """En América, de noche, la fecha de hoy en Londres es la de mañana."""
        for days, shown in ((0, "2026-11-20"), (1, "2026-11-20"), (2, "Sin fecha")):
            report = MAL._replace(published=TODAY + timedelta(days=days))
            result = evaluate(reports=(Reply(ONE, (report,), True),))
            self.assertEqual(result.found[1].place, f"MAL-2099-919191 · {shown}")
            self.assertEqual(result.coverage, (int(days < 2), 1))

    def test_only_the_most_serious_are_cleaned(self):
        reports = tuple(Advisory("GHSA-aaaa-bbbb-cccc", TODAY, "Text", False, level) for level in ("low", "high") * 9)
        with patch.object(advisories, "MAX_QUOTED", 4), patch.object(
                advisories, "report_summary", side_effect=findings.report_summary) as clean:
            result = evaluate(reports=(Reply(ONE, (*reports, MAL), True),))
        self.assertEqual(clean.call_count, 4)
        faults = result.found[1:]
        self.assertEqual([one.level for one in faults], ["alerta"] + ["info"] * 18)
        self.assertEqual([bool(one.fragment) for one in faults], [True] * 4 + [False] * 15)

    def test_interrupted(self):
        class Cut(Fake):
            def osv(self, entries, run):
                yield Reply(ONE, (MAL,), True)
                raise OSError

        result = evaluate(tools=Cut())
        self.assertTrue(result.missing)
        self.assertEqual(findings.conclude(result.found, result.missing), "no")
        tools = Fake()
        tools.verified = False
        self.assertEqual(evaluate(tools=tools).coverage, (0, 1))

    def test_code(self):
        tools = Fake()
        for stage in ("prepare", "preinstall", "install", "postinstall"):
            entry = TWO._replace(scripts=(stage,))
            tools.path, tools.stage = "tests/dato.js", stage
            result = evaluate((entry,), tools)
            self.assertFalse(result.missing)
            self.assertEqual(result.domains[0].counts, stage != "prepare")
            self.assertEqual(bool(result.candidates), stage != "prepare")
        tools = Fake()
        result = evaluate((TWO,), tools)
        self.assertTrue(result.domains[0].counts)
        self.assertFalse(result.candidates)
        self.assertTrue(evaluate().candidates)
        tools.integrity = False
        result = evaluate(tools=tools)
        self.assertTrue(result.missing)
        self.assertFalse(result.domains)
        tools.integrity, tools.data = True, b"." * 2_000_001
        self.assertTrue(evaluate(tools=tools).missing)


class Noise(unittest.TestCase):
    """Nada de lo que va antes, ni su cantidad, quita una ALERTA. Y lo que no se miró queda dicho."""

    def test_a_file_never_hides_the_next(self):
        for name, first, is_whole in (
            ("imagen", Source("package/a.png", b"\x89PNG\r\n\x1a\n" + bytes(200), ""), True),
            ("imagen blanca", Source("package/a.bmp", b"BM" + bytes(20) + b"\xff" * 40_000, ""), True),
            ("sin UTF-8", Source("package/a.js", b"// caf\xe9 \xff" + b" " * 100, ""), True),
            ("vacío", Source("package/a.js", b"", ""), True),
            ("programa", Source("package/a.node", b"\x7fELF" + bytes(200), ""), False),
            ("dice ser una imagen", Source("package/a.png", bytes(200), ""), False),
            ("muy grande", Source("package/a.js", b" " * 2_000_001, ""), False),
            ("hecho para cansar", Source("package/a.js", TIRING, ""), False),
            ("ruta larga", Source("package/" + "a/" * 700 + "a.js", b"", ""), True),
            ("etapa que la lista no dice", Source("package/a.js", b"", "postinstall"), False),
            ("no es un archivo", None, False),
        ):
            with self.subTest(name):
                self.assertEqual(judge(lambda _: (first, EVIL))[1], "no")
                result, verdict = judge(lambda _: (first, GOOD))
                self.assertEqual(len(result.domains), 1)
                self.assertEqual((bool(result.missing), verdict), (False, "nothing") if is_whole else (True, "review"))

    def test_a_compiled_program_is_never_reviewed(self):
        """Tampoco con el relleno que lo hace pasar por un texto, ni si es lo que corre al instalar."""
        entry = ONE._replace(scripts=("postinstall",))
        for name, start in (("a.node", b"\x7fELF\2\1\1"), ("a", b"\xcf\xfa\xed\xfe\x0c\0\0\1"), ("a.wasm", b"\0asm\1\0\0\0"),
                            ("a.js", b"\x7fELF\2\1\1"), ("a.exe", b"MZ\x90\0\3")):
            for padding, is_text in ((0, False), (40_000, True)):
                data = start + bytes(200) + b" " * padding
                self.assertEqual(reader._text_of(data) is not None, is_text)
                for stage in ("", "postinstall"):
                    with self.subTest(name, padding=padding, stage=stage):
                        first = Source("package/" + name, data, stage)
                        result, verdict = judge(lambda _: (first, GOOD), (entry,))
                        self.assertEqual((len(result.missing), verdict), (1, "review"))
                        self.assertEqual(judge(lambda _: (first, EVIL), (entry,))[1], "no")

    def test_two_bytes_do_not_hide_a_program(self):
        """Con la marca de UTF-16 parece un texto con otras letras, y la Terminal corre igual lo que sigue."""
        lines = b"\n" + EVIL.data + b"\n" + b"# nada\n" * 100
        for name, data in (("no es UTF-16", b"\xff\xfe" + lines), ("al revés", b"\xfe\xff" + lines),
                           ("UTF-16", lines.decode().encode("utf-16"))):
            with self.subTest(name):
                self.assertIsNotNone(reader._text_of(data))
                self.assertEqual(judge(lambda _: (Source("package/a.sh", data, ""),))[1], "no")

    def test_only_an_image_or_the_like_may_go_unread(self):
        """Lo que en reader.py se dice por su contenido o por quien lo usa, aquí no pasa por texto ni por imagen."""
        entry = ONE._replace(scripts=("prepare",))
        for name, path, data, stage in (
            ("programa con otro nombre", "a.eot", b"\x7fELF" + bytes(30) + b"LP" + bytes(200), ""),
            ("documento que es un archivo comprimido", "a.docx", b"PK\3\4" + bytes(200), ""),
            ("archivo comprimido con relleno", "a.zip", b"PK\3\4" + bytes(range(256)) * 4 + b" " * 40_000, ""),
            ("base de datos", "a.db", b"SQLite format 3\0" + bytes(200), ""),
            ("imagen que corre", "a.png", b"\x89PNG\r\n\x1a\n" + bytes(200), "prepare"),
            ("referencia de Git LFS", "a.node",
             b"version https://git-lfs.github.com/spec/v1\noid sha256:" + b"0" * 64 + b"\nsize 12345\n", ""),
        ):
            with self.subTest(name):
                result, verdict = judge(lambda _: (Source("package/" + path, data, stage), GOOD), (entry,))
                self.assertEqual((len(result.missing), verdict), (1, "review"))

    def test_what_a_strange_file_names_is_still_seen(self):
        for name, path, data in (
            ("muy grande", "a.js", EVIL.data + b" " * 2_000_000),
            ("hecho para cansar", "a.js", EVIL.data + b"\n" + TIRING),
            ("programa", "a.node", b"\x7fELF" + bytes(200) + EVIL.data),
            ("programa que empieza como una imagen", "a.gif", b"GIF89a=1;/*" + bytes(200) + b"*/" + EVIL.data),
        ):
            with self.subTest(name):
                self.assertEqual(judge(lambda _: (Source(path, data, ""),))[1], "no")

    def test_what_an_image_says_of_itself_does_not_count(self):
        image = Source("package/a.png", b"\x89PNG\r\n\x1a\n" + bytes(200) + GOOD.data, "")
        result, verdict = judge(lambda _: (image,))
        self.assertEqual(([one.counts for one in result.domains], result.candidates, verdict), ([False], (), "nothing"))

    def test_a_package_that_is_cut_keeps_what_was_seen(self):
        def cut(_):
            yield EVIL
            raise OSError

        for files, budgets in ((cut, {}), (lambda _: (EVIL, GOOD), {"files": 1}),
                               (lambda _: (EVIL, GOOD), {"source_bytes": len(EVIL.data)})):
            result, verdict = judge(files, budgets=budgets)
            self.assertEqual((len(result.domains), bool(result.missing), verdict), (1, True, "no"))

    def test_repeated_names_leave_room(self):
        """Se cuentan los nombres diferentes de todo el análisis, no cada paquete que los nombra."""
        entries = tuple(TWO._replace(name=f"ficticio-{number}") for number in range(30))
        readme = Source("package/README.md", b'"https://ficticio-a.com" "https://ficticio-b.com" "https://ficticio-c.com"', "")
        for budgets, limit in (({"domains": 4}, 5000), ({}, 4)):
            with patch.object(advisories, "MAX_DOMAINS", limit):
                result, verdict = judge(
                    lambda one: (readme, EVIL) if one == entries[-1] else (readme,), entries, budgets=budgets)
            self.assertEqual((result.missing, verdict), ((), "no"))
            self.assertEqual({one.name for one in result.domains}, {"ficticio-a.com", "ficticio-b.com", "ficticio-c.com", BAD})
            self.assertEqual(len(result.domains), 3 * reader.MAX_PLACES + 1)

    def test_other_names_never_hide_a_known_one(self):
        many = " ".join(f'"https://ficticio-{number}.com"' for number in range(9)).encode()
        under = " ".join(f'"https://a{number}.{BAD}"' for number in range(9)).encode()
        entries = tuple(TWO._replace(name=f"ficticio-{number}") for number in range(30))
        for name, noise, missing in (  # si falta algo, con cada uno de los tres límites
            ("cuentan", Source("package/a.js", many, ""), (True, True, True)),
            ("no cuentan", Source("package/README.md", many, ""), (True, True, True)),
            ("conocidos que no cuentan", Source("package/README.md", under, ""), (False, False, True)),
            ("el mismo, y no cuenta", Source("package/README.md", EVIL.data, ""), (False, False, False)),
        ):
            for room, limit, is_missing in zip((2, 0, 5000), (5000, 5000, 2), missing):
                with self.subTest(name, room=room), patch.object(advisories, "MAX_DOMAINS", limit):
                    result, verdict = judge(
                        lambda one: (EVIL,) if one == entries[-1] else (noise,), entries, budgets={"domains": room})
                    self.assertEqual((bool(result.missing), verdict), (is_missing, "no"))

    def test_the_ones_that_count_go_first(self):
        aside = Source("package/README.md", b'"https://ficticio-aparte.com"', "")
        with patch.object(advisories, "MAX_DOMAINS", 1):
            result, verdict = judge(lambda one: (aside,) if one == TWO else (GOOD,), (TWO, ONE))
        self.assertEqual([one.name for one in result.domains], ["ficticio-nube-123.com"])
        self.assertEqual((bool(result.missing), verdict), (True, "review"))

    def test_many_packages_do_not_hide_a_direct_one(self):
        """De un sitio que nombran muchos se guardan pocos lugares, y siempre alguno por el que se pregunta su fecha."""
        entries = tuple(TWO._replace(name=f"ficticio-{number}") for number in range(30)) + (ONE,)
        result, _ = judge(lambda _: (GOOD,), entries)
        self.assertEqual([one.where for one in result.candidates], ["ficticio-uno 1.0.0"])
        self.assertEqual((len(result.domains), result.missing), (reader.MAX_PLACES + 1, ()))

    def test_common_faults_never_hide_malware(self):
        common = Advisory("GHSA-aaaa-bbbb-cccc", TODAY, "Common", False, "low")
        for first, second, checked, malicious in (
                ((common,) * 9, (MAL,), 1, 1), ((*(common,) * 9, MAL), (), 1, 1), ((MAL,) * 9, (MAL,), 0, 2)):
            with patch.object(advisories, "MAX_MESSAGES", 3):
                result = evaluate((ONE, TWO), reports=(Reply(ONE, first, True), Reply(TWO, second, True)))
            self.assertEqual((result.coverage, result.malicious), ((checked, 2), malicious))
            self.assertTrue(result.missing)
            self.assertEqual(findings.conclude(result.found, result.missing), "no")

    def test_a_package_without_files_was_not_reviewed(self):
        result, verdict = judge(lambda _: ())
        self.assertTrue(result.missing)
        self.assertEqual(verdict, "review")


class Dates(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.server = patch.object(dc, "rdap_server", return_value="https://registro.invalid/")
        self.server.start()
        self.addCleanup(self.server.stop)

    def get(self, url, seconds, limit):
        self.calls.append(url)
        if self.days is None:
            return b"{}"
        day = TODAY - timedelta(days=self.days)
        return ('{"events":[{"eventAction":"registration","eventDate":"%s"}]}' % day).encode()

    def test_days(self):
        for package, self.days, codes in ((False, 179, ["domain_new"]), (False, 180, ["domain_young"]),
                                          (True, 364, ["domain_new"]), (True, 365, []), (True, None, [])):
            seen = dc.Seen("a.ficticio-fecha-123.com", "dato", 1, True, package)
            notes, unchecked = dc.check([seen], TODAY, self.get, None)
            self.assertEqual([n.code for n in notes], codes)
            self.assertIn(dc.NO_LIST, unchecked)
            self.assertEqual(len(unchecked), 2 if self.days is None else 1)

    def test_shared_budget(self):
        self.days = 10
        budget = dc.DateBudget(install=True)
        project = dc.Seen("a.ficticio-principal-123.com", "dato", 1, True, False)
        packages = [dc.Seen(f"ficticio-123-{i}.com", "dato", 1, True, True) for i in range(210)]
        dc.check(packages + [project], TODAY, self.get, None, candidates=packages[1:], budget=budget)
        self.assertIn("https://registro.invalid/domain/ficticio-principal-123.com", self.calls)
        self.assertNotIn("https://registro.invalid/domain/ficticio-123-0.com", self.calls)
        self.assertEqual(len(self.calls), 180)  # los otros 20 son para las conexiones
        connections = [p._replace(name="c-" + p.name) for p in packages]
        dc.check(connections, TODAY, self.get, None, budget=budget, connections=True)
        self.assertEqual(len(self.calls), 200)
        dc.check([project], TODAY, self.get, None, budget=budget)
        self.assertEqual(len(self.calls), 200)

    def test_connection_year(self):
        self.days = 364
        seen = dc.Seen("a.ficticio-conexion-123.com", "dato", 1, True, False)
        notes, _ = dc.check([seen], TODAY, self.get, None, connections=True)
        self.assertEqual([n.code for n in notes], ["domain_new"])


class Counting(Fake):
    def __init__(self):
        self.archives = 0

    def archive(self, entry, run):
        self.archives += 1
        return super().archive(entry, run)


class StructuredResults(unittest.TestCase):
    def test_match_and_coverage_counts(self):
        report = Advisory("GHSA-abcd-efgh-ijkl", TODAY, "Resumen", False, "high")
        result = evaluate((ONE,), reports=(Reply(ONE, (report,), True),))
        self.assertEqual(len(result.advisories), 1)
        match = result.advisories[0]
        self.assertEqual((match.ecosystem, match.package, match.version, match.identifier, match.severity,
                          match.published, match.title, match.link, match.malware, match.source),
                         ("npm", ONE.name, ONE.version, "GHSA-abcd-efgh-ijkl", "high", TODAY.isoformat(),
                          "Resumen", "https://osv.dev/vulnerability/GHSA-abcd-efgh-ijkl", False, "OSV"))
        self.assertEqual((result.dates, result.code_scanned, result.code_omitted), ((1, 1), (1, 1), False))

    def test_code_omitted_reports_zero_and_flag(self):
        tools = Counting()
        inventory = Inventory((ONE,), ())
        run = protocol.Run("simulado", time.monotonic() + 10, {}, lambda: False)
        batch = collect(inventory, tools, run, False)
        result = assess(inventory, batch, TODAY, False)
        self.assertEqual((result.code_scanned, result.code_omitted), ((0, 1), True))


class OptionalCode(unittest.TestCase):
    def evaluate(self, code):
        tools = Counting()
        inventory = Inventory((ONE,), ())
        run = protocol.Run("simulado", time.monotonic() + 10, {}, lambda: False)
        batch = collect(inventory, tools, run, code)
        return tools, batch, assess(inventory, batch, TODAY, code)

    def test_code_off_skips_archives(self):
        tools, batch, result = self.evaluate(False)
        self.assertEqual(tools.archives, 0)
        self.assertFalse(batch.code)
        self.assertFalse(any("buscar dominios" in m for m in result.missing))
        self.assertFalse(any(f.code == "package_unread" for f in result.found))
        self.assertEqual(findings.conclude(result.found, result.missing), "nothing")

    def test_code_on_still_scans(self):
        tools, batch, result = self.evaluate(True)
        self.assertEqual(tools.archives, 1)
        self.assertTrue(batch.code)
        self.assertFalse(any(f.code == "package_code_omitted" for f in result.found))
