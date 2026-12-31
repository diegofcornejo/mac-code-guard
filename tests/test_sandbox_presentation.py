"""El modelo y el texto del informe de repositorio, con datos de un caso de referencia."""
import io
import json
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src/repos"))

import analyze  # noqa: E402
import presentation  # noqa: E402
from protocol import CoverageDetail, Report, Vulnerability  # noqa: E402

CASE = json.loads((HERE / "sandbox_case.json").read_text(encoding="utf-8"))


class Case(unittest.TestCase):
    def setUp(self):
        self.model = presentation.build(CASE)

    def test_vulnerability_counts_and_groups(self):
        expected = CASE["expected"]
        vuln = self.model["vulnerabilities"]
        self.assertEqual(vuln["unique_ids"], expected["unique_ids"])
        self.assertEqual(vuln["package_names"], expected["package_names"])
        self.assertEqual(vuln["package_versions"], expected["package_versions"])
        self.assertEqual(vuln["version_matches"], expected["version_matches"])
        for name, number in expected["severity_counts"].items():
            self.assertEqual(vuln["severity_counts"][name], number)
        tar = next(package for package in vuln["packages"] if package["name"] == "tar")
        self.assertEqual(len(tar["advisories"]), 30)
        semver = next(package for package in vuln["packages"] if package["name"] == "semver")
        self.assertEqual(semver["versions"], ["7.7.4", "7.8.5"])
        self.assertEqual(len(semver["advisories"]), 1)

    def test_review_groups_and_warnings(self):
        expected = CASE["expected"]
        review = self.model["review"]
        self.assertEqual(review["warnings"], expected["warnings"])
        self.assertEqual(len(review["groups"]), expected["groups"])
        rules = [one["rule"] for one in review["groups"]]
        self.assertEqual(rules, ["listed_domains", "git_hooks", "recent_versions"])

    def test_coverage(self):
        coverage = self.model["coverage"]
        self.assertEqual(coverage["osv"]["status"], "complete")
        self.assertEqual((coverage["osv"]["completed"], coverage["osv"]["total"]), (746, 746))
        self.assertEqual((coverage["publication"]["completed"], coverage["publication"]["total"]), (28, 45))
        self.assertEqual((coverage["domain_scan"]["completed"], coverage["domain_scan"]["total"]), (282, 746))
        self.assertEqual(coverage["installation"]["status"], "error")
        self.assertEqual(coverage["installation"]["reason"], "network_unavailable")
        self.assertEqual(coverage["network_capture"]["status"], "partial")

    def test_tables(self):
        for width in (48, 100):
            text = presentation.render_summary(self.model, width)
            colored = presentation.render_summary(self.model, width, colors=True)
            for part in ("Comprobación", "Estado", "Paquete", "GHSA-ghv9-86vm-4v8m",
                         "│ .husky/commit-msg", ".husky/pre-push", "2026-12-27", "husky || true"):
                self.assertIn(part, text)
            self.assertIn("\033[31;1mCrítica", colored)
            self.assertIn("\033[32m[OK]", colored)
            self.assertEqual(re.sub(r"\033\[[0-9;]*m", "", colored), text)
            self.assertNotIn("\033", text)
            if width == 100:
                self.assertIn("┌", text)

    def test_summary_text(self):
        text = presentation.render_summary(self.model, width=80)
        for part in ("mac-code-guard  ·  ejemplo/prueba-tecnica", "main @ 8f0adb6ec117",
                     "ANÁLISIS PARCIAL", "REVISAR ANTES DE CLONAR", "VULNERABILIDADES · OSV",
                     "64 avisos únicos en 15 paquetes · 65 coincidencias en 16 versiones",
                     "Crítica 2", "Alta 27", "Media 28", "Baja 7", "│ cross-spawn@7.0.6",
                     "GHSA-ghv9-86vm-4v8m", "INDICADORES PARA REVISIÓN · 8 avisos en 3 categorías",
                     "Dominios en listas de riesgo · 3 hosts en 5 paquetes", "Hooks de Git · 3 archivos y un script relacionado",
                     "Versiones recientes · 4 publicaciones con menos de 7 días", "COBERTURA",
                     "Consulta OSV", "746/746", "100,0 %", "Fechas de publicación", "28/45", "62,2 %",
                     "Búsqueda de dominios", "282/746", "37,8 %", "Instalación aislada", "Sin acceso a Internet",
                     "Captura de tráfico"):
            self.assertIn(part, text)
        self.assertNotIn("\u001b", text)
        self.assertIn("\u001b[", presentation.render_summary(self.model, width=80, colors=True))
        self.assertIn("Referencias en el código.\n", text)
        self.assertIn("No se confirmaron conexiones.", text)
        self.assertIn("Las líneas con │ contienen datos externos.\n", text)
        self.assertIn("Los dominios usan [.] para evitar enlaces activos.\n", text)

    def test_severity_filter(self):
        filtered = presentation.build(CASE, "high")
        self.assertEqual(filtered["filter"]["min_severity"], "high")
        self.assertEqual(filtered["filter"]["shown_unique_ids"], CASE["expected"]["high_or_higher"])
        self.assertEqual(filtered["vulnerabilities"]["unique_ids"], CASE["expected"]["unique_ids"])
        self.assertEqual(filtered["vulnerabilities"]["version_matches"], CASE["expected"]["version_matches"])
        for package in filtered["vulnerabilities"]["packages"]:
            for advisory in package["advisories"]:
                self.assertIn(advisory["severity"], ("critical", "high"))
        text = presentation.render_summary(filtered, width=80)
        self.assertIn("Mostrando 29 de 64 avisos únicos", text)

    def test_widths_and_json(self):
        json.dumps(self.model)
        for width in (40, 80, 120):
            text = presentation.render_verbose(self.model, width=width)
            self.assertTrue(text)
            self.assertNotIn("\u001b", text)
        full = presentation.render_full(self.model, width=80)
        self.assertIn("PAQUETES CON AVISOS · OSV", presentation.render_verbose(self.model, width=80))
        self.assertIn("tar · 30 avisos únicos", full)

    def test_verbose_preserves_long_package(self):
        label = "@ejemplo/paquete-de-nombre-largo@7.1.2"
        model = presentation.build({"matches": [{"id": "GHSA-aaaa-bbbb-cccc", "severity": "high",
            "package": "@ejemplo/paquete-de-nombre-largo", "version": "7.1.2", "ecosystem": "npm"}]})
        for width in (48, 100):
            table = presentation.render_verbose(model, width).split("PAQUETES CON AVISOS · OSV\n")[1].split("\n\n")[0]
            self.assertIn(label, table)
            self.assertTrue(all(len(row) <= width for row in table.splitlines()))


class Relations(unittest.TestCase):
    def test_duplicate_id_paths_and_missing_fields(self):
        source = {
            "repository": "https://github.com/ejemplo/repo.git", "branch": "main", "commit": "a" * 40,
            "coverage": {}, "review": [],
            "matches": [
                {"id": "GHSA-aaaa-bbbb-cccc", "package": "semver", "version": "7.7.4", "severity": "medium",
                 "path": "a", "ecosystem": "npm"},
                {"id": "GHSA-aaaa-bbbb-cccc", "package": "semver", "version": "7.8.5", "severity": "medium",
                 "path": "b", "ecosystem": "npm"},
                {"id": "GHSA-aaaa-bbbb-cccc", "package": "semver", "version": "7.8.5", "severity": "medium",
                 "path": "c", "ecosystem": "npm"},
            ],
        }
        model = presentation.build(source)
        vuln = model["vulnerabilities"]
        self.assertEqual((vuln["unique_ids"], vuln["package_names"], vuln["package_versions"],
                          vuln["version_matches"]), (1, 1, 2, 2))
        advisory = vuln["packages"][0]["advisories"][0]
        self.assertEqual(sorted(advisory["paths"]), ["a", "b", "c"])
        filtered = presentation.build(source, "high")
        self.assertEqual(filtered["filter"]["shown_unique_ids"], 0)
        self.assertEqual(filtered["vulnerabilities"]["packages"], [])
        self.assertEqual(filtered["vulnerabilities"]["unique_ids"], 1)

    def test_same_id_two_packages_counts_once(self):
        source = {
            "repository": "github.com/a/b", "branch": "main", "commit": "b" * 40,
            "coverage": {}, "review": [],
            "matches": [
                {"id": "GHSA-aaaa-bbbb-cccc", "package": "uno", "version": "1.0.0", "severity": "high",
                 "ecosystem": "npm"},
                {"id": "GHSA-aaaa-bbbb-cccc", "package": "dos", "version": "1.0.0", "severity": "high",
                 "ecosystem": "npm"},
            ],
        }
        vuln = presentation.build(source)["vulnerabilities"]
        self.assertEqual(vuln["unique_ids"], 1)
        self.assertEqual(len(vuln["packages"]), 2)
        self.assertEqual(vuln["severity_counts"]["high"], 1)
        text = presentation.render_summary(presentation.build(source))
        self.assertIn("1 aviso único en 2 paquetes", text)
        self.assertNotIn("avisos más", text)

    def test_unknown_severity_and_id_are_kept(self):
        source = {
            "repository": "github.com/a/b", "branch": "main", "commit": "c" * 40,
            "coverage": {}, "review": [],
            "matches": [
                {"id": "", "package": "uno", "version": "1.0.0", "severity": "extraña", "ecosystem": "npm"},
                {"id": "GHSA-aaaa-bbbb-cccc", "package": "dos", "version": "1.0.0", "severity": "",
                 "ecosystem": "npm"},
            ],
        }
        vuln = presentation.build(source)["vulnerabilities"]
        self.assertEqual(vuln["unique_ids"], 1)
        self.assertEqual(vuln["severity_counts"]["unknown"], 1)
        self.assertEqual(vuln["package_names"], 2)
        self.assertEqual(vuln["version_matches"], 2)


class FromReport(unittest.TestCase):
    def test_source_from_report(self):
        report = Report(
            "https://github.com/ejemplo/repo.git", "main", "a" * 40,
            {"fetch": True, "read": True, "packages": True}, (), (), (), False, (1, 1),
            (), (Vulnerability("npm", "uno", "1.0.0", "GHSA-aaaa-bbbb-cccc", "high", "2026-01-01", "t",
                               "https://osv.dev/vulnerability/GHSA-aaaa-bbbb-cccc"),),
            CoverageDetail(1, 2, 0, 1, True, "omitted", "", False))
        source = presentation.source_from_report(report, "review")
        model = presentation.build(source)
        self.assertEqual(model["repository"]["name"], "ejemplo/repo")
        self.assertEqual(model["vulnerabilities"]["unique_ids"], 1)
        self.assertEqual(model["coverage"]["osv"]["status"], "complete")
        self.assertEqual(model["coverage"]["publication"]["status"], "partial")
        self.assertEqual(model["coverage"]["domain_scan"]["status"], "omitted")
        self.assertEqual(model["coverage"]["installation"]["status"], "omitted")
        self.assertEqual(model["decision"]["recommendation"], "review")


class ProgressText(unittest.TestCase):
    class Stream(io.StringIO):
        encoding = "utf-8"

        def isatty(self):
            return True

    def run_progress(self, options, calls):
        stream = self.Stream()
        progress = analyze._Progress()
        progress.configure(options, False)
        with patch.object(analyze.sys, "stderr", stream):
            for action in calls:
                getattr(progress, action[0])(*action[1:])
        return stream.getvalue()

    def test_terminal_progress(self):
        options = analyze.Options("github.com/a/b")
        names = ("comprobación", "descarga", "lectura", "paquetes", "instalación", "limpieza")
        out = self.run_progress(options, [("phase", name) for name in names])
        self.assertIn("4 de 6", out)
        self.assertIn("━━━━──", out)
        self.assertIn("OSV", out)
        self.assertIn("\r", out)
        self.assertNotIn("\n", out)
        out = self.run_progress(options, [("phase", "lectura"), ("failed", "lectura", "falló")])
        self.assertIn("\n  [ERROR] falló\n", out)
        with patch.object(analyze.sys, "stderr", io.StringIO()) as stream:
            progress = analyze._Progress()
            progress.configure(options, True)
            progress.phase("descarga")
            self.assertNotIn("\r", stream.getvalue())
            self.assertNotIn("\033", stream.getvalue())

    def test_ascii_and_no_icons(self):
        options = analyze.Options("github.com/a/b", no_icons=True)
        out = self.run_progress(options, [("phase", "comprobación")])
        self.assertIn("1 de 6", out)
        self.assertNotIn("🔎", out)

        class Ascii(self.Stream):
            encoding = "ascii"

        stream = Ascii()
        progress = analyze._Progress()
        progress.configure(analyze.Options("github.com/a/b"), False)
        with patch.object(analyze.sys, "stderr", stream):
            progress.phase("comprobación")
        self.assertEqual(stream.getvalue(), "mac-code-guard: comprobacion... Verificando requisitos del entorno aislado\n")

    def test_progress_uses_stderr_width(self):
        with patch.object(self.Stream, "fileno", return_value=2), \
                patch.object(analyze.os, "get_terminal_size", return_value=analyze.os.terminal_size((23, 24))) as size:
            out = self.run_progress(analyze.Options("github.com/a/b"), [("phase", "descarga")])
        size.assert_called_with(2)
        self.assertNotIn("\r", out)
        self.assertTrue(out.endswith("\n"))

    def test_omitted_error_and_quiet(self):
        out = self.run_progress(analyze.Options("github.com/a/b"), [
            ("omitted", "instalación", "El usuario eligió no instalar dependencias")])
        self.assertEqual(out, "mac-code-guard: instalación…  ⚙️ [OMITIDA] El usuario eligió no instalar dependencias\n")
        out = self.run_progress(analyze.Options("github.com/a/b"), [
            ("failed", "instalación", "No se pudieron instalar las dependencias: el tráfico del sandbox ya se había cerrado.")])
        self.assertEqual(out, "  [ERROR] Sin acceso a Internet. No se instalaron las dependencias.\n")
        out = self.run_progress(analyze.Options("github.com/a/b", view="quiet", quiet=True), [
            ("phase", "descarga"), ("omitted", "instalación", "x"),
            ("failed", "instalación", "No se pudieron instalar las dependencias: el tráfico del sandbox ya se había cerrado.")])
        self.assertNotIn("descarga", out)
        self.assertNotIn("OMITIDA", out)
        self.assertIn("[ERROR]", out)

    def test_json_progress_is_plain(self):
        out = self.run_progress(analyze.Options("github.com/a/b", view="json"), [("phase", "descarga")])
        self.assertEqual(out, "mac-code-guard: descarga… Descargando el código para analizarlo\n")


if __name__ == "__main__":
    unittest.main()
