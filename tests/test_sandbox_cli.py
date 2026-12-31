"""La entrada de Terminal: conclusiones, errores, cancelación y las listas de instalación.

Todo con dobles en memoria (`sandbox_fake.py`), sin red, sin motores ni ejecutar nada: se comprueba
el código de salida de `main`, que el informe vaya por la salida normal y los avisos por la de
errores, el contrato con y sin color y con `NO_COLOR`, y que los módulos, datos y receta del
análisis figuren en las dos listas protegidas de la instalación, leídas como texto sin correrlas.
"""
import io
import os
import re
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import analyze
import sandbox_fake as fake
from engine import Unusable
from protocol import Report
from reader import Raw

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"

ALERT = Raw("runs_download", "setup.sh", 3, "", "")
NOT_REVIEWED = Raw("not_text", "a.bin", 1, "", "")


def run_main(argv, services):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = analyze.main(argv, services)
    return code, out.getvalue(), err.getvalue()


_UNSET = object()


def services(session=None, engine=_UNSET, consent=None):
    # `engine=None` pide un Services sin motor (distinto del doble por defecto de sandbox_fake).
    if engine is _UNSET:
        return fake.services(session=session, consent=consent)[2]
    svc = fake.services(session=session, engine=engine, consent=consent)[2]
    return svc._replace(engine=None) if engine is None else svc


class CliMatrix(unittest.TestCase):
    def test_nothing_suspicious(self):
        code, out, err = run_main(["github.com/a/b"], services())
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("NO SE ENCONTRÓ NADA SOSPECHOSO", out)

    def test_review_before_cloning(self):
        code, out, _ = run_main(["github.com/a/b"], services(session=fake.FakeSession(raws=(NOT_REVIEWED,))))
        self.assertEqual(code, 1)
        self.assertIn("REVISAR ANTES DE CLONAR", out)

    def test_do_not_clone(self):
        code, out, _ = run_main(["github.com/a/b"], services(session=fake.FakeSession(raws=(ALERT,))))
        self.assertEqual(code, 2)
        self.assertIn("NO LO CLONES (RECOMENDACIÓN)", out)

    def test_invalid_address(self):
        code, out, err = run_main(["esto-no-es-una-dirección"], services())
        self.assertEqual(code, 3)
        self.assertEqual(out, "")
        self.assertIn("copia la de la página principal del repositorio", err)

    def test_no_motor(self):
        code, out, err = run_main(["github.com/a/b"], services(engine=None))
        self.assertEqual(code, 3)
        self.assertEqual(out, "")
        self.assertIn("No hay un motor", err)

    def test_cancellation_without_report(self):
        session = fake.FakeSession()
        session.cancelled_flag = True
        code, out, err = run_main(["github.com/a/b"], services(session=session))
        self.assertEqual(code, 130)
        self.assertEqual(out, "")
        self.assertEqual(err, "")

    def test_interrupted_returns_cancelled_without_report(self):
        with patch("analyze.analyze", side_effect=KeyboardInterrupt):
            code, out, err = run_main(["github.com/a/b"], services())
        self.assertEqual(code, 130)
        self.assertEqual(out, "")
        self.assertEqual(err, "")

    def test_interrupted_closes_active_progress(self):
        progress = analyze._Progress()

        def interrupt(request, services):
            services.progress.phase("lectura")
            raise KeyboardInterrupt

        with patch("analyze.analyze", interrupt), patch.object(progress, "_unicode", return_value=True):
            code, out, err = run_main(["github.com/a/b"], services()._replace(progress=progress))
        self.assertEqual((code, out), (130, ""))
        self.assertTrue(err.endswith("\n"))

    def test_malformed_commit_is_review_not_clean(self):
        # El transporte entregó un commit sin forma hexadecimal y nada de `missing`: el informe
        # dice «Revisa antes», y el código de salida tiene que coincidir con lo que se muestra.
        report = Report(
            address="https://github.com/a/b.git",
            branch="main",
            commit="no-es-un-commit",
            phases={"fetch": True, "read": True, "packages": True},
        )
        with patch("analyze.analyze", return_value=report):
            code, out, _ = run_main(["github.com/a/b"], services())
        self.assertEqual(code, 1)
        self.assertIn("REVISAR ANTES DE CLONAR", out)
        self.assertIn("No se pudo identificar la versión del repositorio", out)


class PrivateConsent(unittest.TestCase):
    def test_refused(self):
        with patch("analyze._has_terminal", return_value=True):
            code, out, err = run_main(["git@repo.example:a/b"], services(consent=lambda url: False))
        self.assertEqual(code, 3)
        self.assertEqual(out, "")
        self.assertIn("No se analizó el repositorio privado", err)

    def test_no_terminal(self):
        with patch("analyze._has_terminal", return_value=False):
            code, out, err = run_main(["git@repo.example:a/b"], services())
        self.assertEqual(code, 3)
        self.assertEqual(out, "")
        self.assertIn("No hay una Terminal", err)

    def test_consent_true_proceeds_to_analysis(self):
        # Con consentimiento no se niega: entra al análisis. El transporte simulado no completa la
        # transferencia privada por ssh, así que el informe dice que no se pudo descargar («Revisa
        # antes»), en vez de rechazar con el error de un privado.
        with patch("analyze._has_terminal", return_value=True):
            code, out, _ = run_main(["git@repo.example:a/b"], services(consent=lambda url: True))
        self.assertEqual(code, 1)
        self.assertIn("No se pudo descargar el repositorio", out)


class ColorContract(unittest.TestCase):
    def test_colors_follow_terminal_and_no_color(self):
        with patch.dict(os.environ, {"NO_COLOR": "1"}):
            self.assertFalse(analyze._colors())
        with patch.dict(os.environ, {}, clear=True):
            with patch("sys.stdout.isatty", return_value=True):
                self.assertTrue(analyze._colors())
            with patch("sys.stdout.isatty", return_value=False):
                self.assertFalse(analyze._colors())

    def test_report_with_and_without_color(self):
        with patch("analyze._colors", return_value=True):
            code, out, _ = run_main(["github.com/a/b"], services())
        self.assertEqual(code, 0)
        self.assertIn("\033[", out)
        with patch("analyze._colors", return_value=False):
            code, out, _ = run_main(["github.com/a/b"], services())
        self.assertEqual(code, 0)
        self.assertNotIn("\033[", out)


class EngineProgress(unittest.TestCase):
    def test_names_the_engine_and_shows_the_preparation_steps(self):
        class Engine(fake.FakeEngine):
            NAME = "Colima"

            def prepare(self, say):
                say("No se encontró la imagen del sandbox; se genera ahora. Puede tardar unos minutos.")
                say("Imagen del sandbox lista.")
                return True

        code, out, err = run_main(["github.com/a/b"], services(engine=Engine()))
        self.assertEqual(code, 0)
        self.assertEqual(err.splitlines()[0], "Usando Colima.")
        self.assertLess(err.index("Usando Colima"), err.index("No se encontró la imagen del sandbox"))
        self.assertIn("Imagen del sandbox lista.", err)
        self.assertNotIn("Usando", out)

    def test_json_keeps_the_progress_out_of_stdout(self):
        import json
        import tempfile

        class Engine(fake.FakeEngine):
            NAME = "Apple container"

            def prepare(self, say):
                say("No se encontró la imagen del sandbox; se genera ahora. Puede tardar unos minutos.")
                say("Imagen del sandbox lista.")
                return True

        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"HOME": folder}):
            code, out, err = run_main(["github.com/a/b", "--json"], services(engine=Engine()))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["conclusion"], "nothing")
        self.assertIn("Usando Apple container.", err)
        self.assertIn("No se encontró la imagen del sandbox", err)
        self.assertIn("Imagen del sandbox lista.", err)

    def test_failed_image_stops_with_a_visible_error(self):
        class Engine(fake.FakeEngine):
            NAME = "Colima"

            def prepare(self, say):
                say("No se pudo generar la imagen del sandbox.")
                return False

        code, out, err = run_main(["github.com/a/b"], services(engine=Engine()))
        self.assertEqual(code, 3)
        self.assertEqual(out, "")
        self.assertIn("No se pudo preparar la imagen del sandbox", err)
        self.assertIn("No se pudo generar la imagen del sandbox", err)

    def test_cancelled_while_preparing_returns_cancelled_without_report(self):
        class Engine(fake.FakeEngine):
            def prepare(self, say):
                raise KeyboardInterrupt

        code, out, err = run_main(["github.com/a/b"], services(engine=Engine()))
        self.assertEqual(code, 130)
        self.assertEqual(out, "")


class PreviousTasks(unittest.TestCase):
    def test_install_reserves_memory_before_create(self):
        engine = fake.FakeEngine()
        seen = {}
        original = engine.create

        def create(run, image):
            seen["budgets"] = dict(run.budgets)
            return original(run, image)

        engine.create = create
        run_main(["github.com/a/b", "--install"], services(engine=engine))
        self.assertIn("install_bytes", seen["budgets"])

    def test_unusable_motor_shows_its_motive(self):
        engine = fake.FakeEngine()

        def probe():
            raise Unusable("Colima no está disponible en una versión suficiente.")

        engine.probe = probe
        code, out, _ = run_main(["github.com/a/b"], services(engine=engine))
        self.assertEqual(code, 1)
        self.assertIn("Colima no está disponible", out)


def _repos_files():
    files = []
    for path in sorted((SRC / "repos").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and not path.name.endswith(".pyc"):
            files.append(path.relative_to(SRC).as_posix())
    return files


_BRACE = re.compile(r"\{([^{}]*)\}")


def _expand(text):
    """Todas las palabras de `text` tras expandir sus llaves {a,b,c}, una aparición por vez."""
    match = _BRACE.search(text)
    if not match:
        return {text}
    words = set()
    for option in match.group(1).split(","):
        words |= _expand(text[:match.start()] + option + text[match.end():])
    return words


class JsonOutput(unittest.TestCase):
    def test_saved_text_does_not_inherit_terminal_style(self):
        with patch.dict(os.environ, {"MACGUARD_SAVE_REPORT": "1"}), patch("analyze._colors", return_value=True), \
                patch("analyze._save_history") as save:
            _, out, _ = run_main(["github.com/a/b"], services())
        self.assertIn("\033[", out)
        text = save.call_args.args[0]["text"]
        self.assertNotIn("\033", text)
        self.assertIn("COBERTURA\n  [NO APLICA]", text)

    def test_json_report_and_history(self):
        import json
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.dict(os.environ, {"HOME": folder}):
                for _ in range(2):
                    code, out, _ = run_main(["github.com/a/b", "--json"], services())
                    self.assertEqual(code, 0)
                    report = json.loads(out)
                    self.assertEqual(report["schema_version"], 1)
                    self.assertEqual(report["v"], 1)
                    self.assertEqual(report["decision"]["recommendation"], "nothing")
                    self.assertEqual(report["repository"]["name"], "a/b")
                    self.assertEqual(report["vulnerabilities"]["unique_ids"], 0)
                    self.assertEqual(report["coverage"]["osv"]["status"], "not_applicable")
                    self.assertEqual(report["coverage"]["osv"]["completed"], 0)
                    self.assertEqual(report["coverage"]["domain_scan"]["status"], "omitted")
                    self.assertNotIn("\u001b", report["text"])
                    self.assertIn("COBERTURA\n  [NO APLICA]", report["text"])
                    self.assertIn("NO SE ENCONTRÓ NADA SOSPECHOSO", report["text"])
                    self.assertEqual(report["filter"], {"min_severity": None, "shown_unique_ids": 0})
                    self.assertEqual(report["missing"], [])
                    self.assertIs(report["package_code"], False)
                path = os.path.join(folder, "Library/Application Support/MacCodeGuard/repositories.json")
                with open(path, encoding="utf-8") as stream:
                    history = json.load(stream)
                self.assertEqual(history["v"], 1)
                self.assertEqual(len(history["reports"]), 2)
                self.assertNotEqual(history["reports"][0]["id"], history["reports"][1]["id"])
                self.assertIn("checked", history["reports"][0])

    def test_urlvoid_domain_only_for_public_domains(self):
        from findings import Finding
        domain = Finding("aviso", "domain_known", "t", "d", "a", "malo[.]example", "x.js", "")
        self.assertEqual(analyze._public_domain(domain), "malo.example")
        self.assertEqual(analyze._public_domain(domain._replace(what="1.2.3.4")), "")
        self.assertEqual(analyze._public_domain(domain._replace(code="autorun")), "")
        self.assertEqual(analyze._public_domain(domain._replace(what="no es dominio")), "")
        self.assertEqual(analyze._public_domain(domain._replace(what="MALO[.]EXAMPLE")), "malo.example")

    def test_json_flag_alone_is_usage(self):
        code, out, err = run_main(["--json"], services())
        self.assertEqual(code, 3)
        self.assertIn("Uso:", err)
        self.assertEqual(out, "")


class InstalledFiles(unittest.TestCase):
    def test_every_module_data_and_recipe_is_in_both_lists(self):
        root_zsh = (REPO / "install/install-root.zsh").read_text()
        verify_zsh = (REPO / "install/verify.zsh").read_text()
        listed = set()
        for line in root_zsh.splitlines():
            listed |= _expand(line.rstrip("\\").strip())
        files = _repos_files()
        for key in ("repos/analyze.py", "repos/analysis.py", "repos/sandbox/Containerfile",
                    "repos/sandbox/image.lock", "repos/data/known.txt", "repos/guest/checkout.py"):
            self.assertIn(key, files)
        for path in files:
            self.assertIn(path, listed, f"falta en install-root.zsh: {path}")
        # verify.zsh compara cada carpeta de src/ con lo instalado, repos/ entre ellas.
        self.assertIn('"$CLONE/src/"', verify_zsh)
        self.assertIn("diff -rq", verify_zsh)


class Options(unittest.TestCase):
    def test_modes_and_other_flags(self):
        parsed = analyze._parse(["github.com/a/b", "--verbose", "--severity", "high", "--no-color", "--no-icons"])
        self.assertEqual((parsed.view, parsed.severity, parsed.no_color, parsed.no_icons),
                         ("verbose", "high", True, True))
        parsed = analyze._parse(["github.com/a/b", "--json", "--quiet"])
        self.assertEqual((parsed.view, parsed.quiet), ("json", True))
        self.assertEqual(analyze._parse(["github.com/a/b", "--summary"]).view, "summary")
        for argv in (["github.com/a/b", "--json", "--verbose"],
                     ["github.com/a/b", "--summary", "--verbose"],
                     ["github.com/a/b", "--severity", "otra"],
                     ["github.com/a/b", "--severity"],
                     ["github.com/a/b", "--no-color", "--no-color"]):
            self.assertIsNone(analyze._parse(argv), argv)

    def test_severity_filters_details_but_keeps_totals(self):
        from protocol import CoverageDetail, Report, Vulnerability
        from findings import conclude
        from protocol import effective_missing
        report = Report(
            "https://github.com/a/b.git", "main", "a" * 40, {"fetch": True, "read": True, "packages": True},
            (), (), (), False, (2, 2), (),
            (Vulnerability("npm", "uno", "1.0.0", "GHSA-aaaa-bbbb-cccc", "critical", "2026-01-01", "crítica",
                           "https://osv.dev/vulnerability/GHSA-aaaa-bbbb-cccc"),
             Vulnerability("npm", "dos", "1.0.0", "GHSA-dddd-eeee-ffff", "medium", "2026-01-02", "media",
                           "https://osv.dev/vulnerability/GHSA-dddd-eeee-ffff")),
            CoverageDetail(0, 0, 1, 1, False, "omitted", "", False))
        with patch("analyze.analyze", return_value=report):
            code, out, _ = run_main(["github.com/a/b", "--severity", "high"], services())
        self.assertEqual(code, 0)
        self.assertIn("GHSA-aaaa-bbbb-cccc", out)
        self.assertNotIn("GHSA-dddd-eeee-ffff", out)
        self.assertIn("Mostrando 1 de 2 avisos únicos", out)

    def test_flags_in_any_order(self):
        self.assertEqual(analyze._options(["github.com/a/b"]), ("github.com/a/b", False, False))
        self.assertEqual(analyze._options(["github.com/a/b", "--install"]), ("github.com/a/b", True, False))
        self.assertEqual(analyze._options(["github.com/a/b", "--review-package-code"]),
                         ("github.com/a/b", False, True))
        self.assertEqual(analyze._options(["github.com/a/b", "--review-package-code", "--install"]),
                         ("github.com/a/b", True, True))
        self.assertEqual(analyze._options(["github.com/a/b", "--install", "--review-package-code"]),
                         ("github.com/a/b", True, True))

    def test_duplicate_or_unknown_flag_is_usage(self):
        for argv in (["github.com/a/b", "--review-package-code", "--review-package-code"],
                     ["github.com/a/b", "--install", "--install"],
                     ["github.com/a/b", "--force"], ["--install"], []):
            self.assertEqual(analyze._options(argv), (None, False, False))


if __name__ == "__main__":
    unittest.main()
