"""Pruebas de tools/false-positives.py, que mide el lector con proyectos populares. Sin red: lo que se baja es simulado. Los
proyectos son inofensivos, y los dominios, inventados."""
import base64
import contextlib
import gzip
import hashlib
import http.client
import importlib.util
import io
import json
import os
import re
import sys
import tarfile
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from repo_case import PIPE, ROOT, package, tasks  # noqa: E402

import domain_checks  # noqa: E402
from download import TooBig  # noqa: E402

spec = importlib.util.spec_from_file_location("false_positives", ROOT / "tools/false-positives.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

COMMIT = "4f2a91c0" * 5
CALM = {"README.md": "# Hola\n", "src/a.js": "export const a = 1;\n"}


def entry(name, content=b"", kind=tarfile.REGTYPE, link="", mode=0o755):
    one = tarfile.TarInfo(name)
    one.type, one.linkname, one.size, one.mode = kind, link, len(content), mode
    return one, content


def packed(*entries):
    """Un .tar.gz con esas entradas, en ese orden."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        for one, content in entries:
            tar.addfile(one, io.BytesIO(content))
    return raw.getvalue()


def project(files, top="a-1"):
    inside = (entry(f"{top}/{path}", text.encode()) for path, text in files.items())
    return packed(entry(top + "/", kind=tarfile.DIRTYPE), *inside)


class Answer(io.BytesIO):
    """Lo que devuelve urllib. `length` es lo que falta, si el servidor dijo cuánto era."""
    length = 0


class ToolCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.change(tool, "PAUSE", 0)

    def change(self, where, name, value):
        patch = mock.patch.object(where, name, value)
        patch.start()
        self.addCleanup(patch.stop)


class ListTest(ToolCase):
    def test_the_list(self):
        found = tool.wanted(tool.LIST)
        self.assertEqual(Counter(one.group for one in found), {"proyecto": 42, "paquete": 300, "seguridad": 8, "shell": 3})
        self.assertEqual(len({one.name for one in found}), len(found))
        for one in found:
            with self.subTest(name=one.name):
                is_package = one.group == "paquete"
                self.assertRegex(one.name, r"\A(?:@[\w.-]+/)?[\w.-]+\Z" if is_package else r"\A[\w.-]+/[\w.-]+\Z")
                self.assertRegex(one.version, r"\A\d+\.\d+\.\d+\Z" if is_package else r"\A[0-9a-f]{40}\Z")


class FetchTest(ToolCase):
    def fetch(self, answer, limit=100):
        asked = []

        def opened(_, request, timeout):
            asked.append(request)
            return answer

        file = io.BytesIO()
        with mock.patch("urllib.request.OpenerDirector.open", opened):
            tool.fetch("https://codeload.github.com/a/b/tar.gz/c", file, limit)
        return asked, file.getvalue()

    def test_what_it_asks(self):
        asked, content = self.fetch(Answer(b"x" * 100))
        self.assertEqual(content, b"x" * 100)
        self.assertEqual([one.full_url for one in asked], ["https://codeload.github.com/a/b/tar.gz/c"])
        self.assertEqual({name.lower(): value for name, value in asked[0].header_items()}, {"user-agent": "research-script"})

    def test_an_answer_that_is_too_big(self):
        with self.assertRaises(TooBig):
            self.fetch(Answer(b"x" * 101))

    def test_a_connection_that_is_cut(self):
        """Pasa en una corrida tan larga. Lo que llegó a medias no queda delante de lo que llega entero."""
        class Short(Answer):
            length = 5

        class Cut(Answer):
            def read(self, size=-1):
                piece = super().read(size)
                if not piece:
                    raise http.client.IncompleteRead(b"")
                return piece

        for kind, error in ((Short, EOFError), (Cut, http.client.IncompleteRead)):
            answers = [kind(b"mitad"), Answer(b"entero"), kind(b"a"), kind(b"a"), Answer(b"a")]
            with self.subTest(kind=kind.__name__), mock.patch(
                    "urllib.request.OpenerDirector.open", lambda *_, **__: answers.pop(0)):
                file = io.BytesIO()
                tool.fetch("https://codeload.github.com/a/b/tar.gz/c", file, 100)
                self.assertEqual(file.getvalue(), b"entero")
                with self.assertRaises(error):
                    tool.fetch("https://codeload.github.com/a/b/tar.gz/c", io.BytesIO(), 100)
                self.assertEqual(len(answers), 1)

    def test_a_server_that_says_no(self):
        """No se insiste: puede ser su límite."""
        said_no = mock.Mock(side_effect=tool.urllib.error.HTTPError("https://codeload.github.com/a", 429, "", {}, None))
        with mock.patch("urllib.request.OpenerDirector.open", said_no), self.assertRaises(OSError):
            tool.fetch("https://codeload.github.com/a", io.BytesIO(), 100)
        self.assertEqual(said_no.call_count, 1)

    def test_another_server(self):
        """Una redirección no lleva a un sitio que nadie eligió."""
        self.assertIsNone(tool.SameServer().redirect_request(
            tool.urllib.request.Request("https://codeload.github.com/a"), None, 302, "", {}, "https://otro.example/a"))


class UnpackTest(ToolCase):
    def unpack(self, content):
        folder = self.base / f"r{len(list(self.base.iterdir()))}"
        folder.mkdir()
        return folder, tool.unpack(io.BytesIO(content), str(folder))

    def test_the_first_folder_is_not_of_the_project(self):
        folder, skipped = self.unpack(project({"src/a.js": "a", ".envrc": "b"}))
        self.assertEqual(skipped, 0)
        self.assertEqual((folder / "src/a.js").read_text() + (folder / ".envrc").read_text(), "ab")
        for path in (folder / "src/a.js", folder / ".envrc"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)  # nada se puede correr

    def test_nothing_is_written_outside(self):
        for name in ("a/../../fuera", "../fuera", "/fuera/x", f"a/{'../' * 9}fuera", "a/.."):
            for kind in (tarfile.REGTYPE, tarfile.DIRTYPE, tarfile.SYMTYPE):
                with self.subTest(name=name, kind=kind), self.assertRaises(ValueError):
                    self.unpack(packed(entry(name, kind=kind, link="x")))
        self.assertEqual([path for path in self.base.rglob("*") if "fuera" in path.name], [])

    def test_a_link_is_like_in_a_clone(self):
        """Queda como lo escribió quien hizo el proyecto, y no se escribe nada a través de él, venga antes o después."""
        outside = self.base / "afuera"
        outside.mkdir()
        link, file = entry("a/b", kind=tarfile.SYMTYPE, link=str(outside)), entry("a/b/c", b"x")
        for entries, wanted in (((link, file), False), ((file, link), False), ((link,), True)):
            with self.subTest(entries=len(entries)):
                folder, skipped = self.unpack(packed(*entries))
                self.assertEqual((folder / "b").is_symlink(), wanted)
                self.assertEqual(skipped, 0 if wanted else 1)
        self.assertEqual(os.readlink(folder / "b"), str(outside))
        self.assertEqual(list(outside.iterdir()), [])

    def test_a_link_through_another(self):
        outside = self.base / "afuera"
        outside.mkdir()
        links = entry("a/b", kind=tarfile.SYMTYPE, link=str(outside)), entry("a/b/c", kind=tarfile.SYMTYPE, link="x")
        self.unpack(packed(*links))
        self.assertEqual(list(outside.iterdir()), [])

    def test_what_is_not_a_file(self):
        kinds = (tarfile.LNKTYPE, tarfile.FIFOTYPE, tarfile.CHRTYPE, tarfile.BLKTYPE)
        entries = (entry(f"a/{number}", kind=kind, link="a/x") for number, kind in enumerate(kinds))
        folder, skipped = self.unpack(packed(*entries))
        self.assertEqual((list(folder.iterdir()), skipped), ([], 4))

    def test_names_that_a_mac_does_not_have(self):
        """Dos que solo cambian en una mayúscula son el mismo, y uno que no es UTF-8 no se puede escribir."""
        folder, skipped = self.unpack(packed(
            entry("a/x", b"1"), entry("a/X", b"2"), entry("a/\udcff", b"3"), entry("a/" + "n" * 300, b"4"), entry("a/y", b"5")))
        self.assertEqual({path.name: path.read_text() for path in folder.iterdir()}, {"x": "1", "y": "5"})
        self.assertEqual(skipped, 3)

    def test_the_limits(self):
        content = project({"a": "x" * 5000, "b": "y"})
        self.change(tool, "MAX_ENTRIES", 3)
        self.unpack(content)
        self.change(tool, "MAX_ENTRIES", 2)
        with self.assertRaises(TooBig):
            self.unpack(content)
        self.change(tool, "MAX_ENTRIES", 3)
        self.change(tool, "MAX_UNPACKED", 5000)
        with self.assertRaises(TooBig):
            self.unpack(content)

    def test_an_archive_that_is_cut_or_damaged(self):
        """Python termina sin decir nada en la primera entrada que no entiende, y faltaría una parte del proyecto."""
        whole = gzip.decompress(project({"a": "x" * 3000, "b": "y" * 3000}))
        damaged = bytearray(whole)
        damaged[512 * 8 + 5] ^= 1  # el nombre de «b», y ya no coincide su suma
        for name, content in (("cortado", project({"a": "x" * 3000})[:-20]), ("dañado", gzip.compress(bytes(damaged))),
                              ("a medias", gzip.compress(whole[:2000])), ("otra cosa", b"<html>")):
            with self.subTest(name=name), self.assertRaises(Exception) as caught:
                self.unpack(content)
            self.assertNotIsInstance(caught.exception, AssertionError)


class MainTest(ToolCase):
    """Todo, con el lector de verdad en su propio proceso."""

    def setUp(self):
        super().setUp()
        self.temporary = self.base / "tmp"
        self.temporary.mkdir()
        self.change(tempfile, "tempdir", str(self.temporary))
        self.change(domain_checks, "own_names", lambda: frozenset({"sitio-raro.com"}))
        self.change(tool, "fetch", self.fetch)
        self.answers, self.asked, self.lines = {}, [], []

    def fetch(self, url, file, limit):
        self.asked.append(url)
        self.assertLessEqual(len(list(self.temporary.iterdir())), 2)  # lo anterior ya se borró
        if isinstance(self.answers[url], Exception):
            raise self.answers[url]
        file.write(self.answers[url])

    def add(self, group, name, files):
        """Un proyecto de GitHub de ese grupo."""
        self.lines.append(f"{group} {name} {COMMIT}")
        content = project(files) if isinstance(files, dict) else files
        self.answers[f"https://codeload.github.com/{name}/tar.gz/{COMMIT}"] = content

    def add_package(self, name, content, integrity=None, tarball=None):
        self.lines.append(f"paquete {name} 1.0.0")
        tarball = tarball or f"https://registry.npmjs.org/{name}/-/a-1.0.0.tgz"
        integrity = integrity or "sha512-" + base64.b64encode(hashlib.sha512(content).digest()).decode()
        self.answers[f"https://registry.npmjs.org/{name.replace('/', '%2F')}/1.0.0"] = json.dumps(
            {"dist": {"tarball": tarball, "integrity": integrity}}).encode()
        self.answers[tarball] = content

    def run_tool(self, *kept):
        file, said = self.base / "popular.txt", io.StringIO()
        file.write_text("# nada\n\n" + "\n".join(self.lines) + "\n")
        with contextlib.redirect_stdout(said):
            code = tool.main(file, *kept)
        self.assertEqual(list(self.temporary.iterdir()), [])
        return code, said.getvalue()

    def test_the_three_conclusions(self):
        self.add("proyecto", "a/tranquilo", CALM)
        self.add("proyecto", "a/con-tarea", {**CALM, ".vscode/tasks.json": tasks("npm run dev")})
        self.add("proyecto", "a/con-web", {**CALM, "src/b.js": 'fetch("https://webhook.site/x");\n'})
        self.add("seguridad", "a/peligroso", {
            "package.json": package(postinstall=PIPE), "b.js": 'fetch("https://sitio-raro.com/x");'})
        self.add_package("@a/b", project(CALM, "package"))
        code, said = self.run_tool()
        self.assertEqual(code, 0, said)  # en los de seguridad se cuenta, y no decide
        self.assertIn("a/con-tarea | aviso | autorun | .vscode/tasks.json, línea 9 | ", said)
        self.assertIn("a/con-web | aviso | domain_pass_through | src/b.js, línea 1 | webhook[.]site | ", said)
        self.assertIn("a/peligroso | alerta | autorun_malicious | package.json, línea 4 | ", said)
        self.assertIn("a/peligroso | alerta | domain_known | b.js, línea 1 | sitio-raro[.]com | ", said)
        self.assertNotIn("sitio-raro.com", said)
        groups = said.partition("== ")[2].split("\n== ")
        self.assertEqual([group.partition("\n")[0] for group in groups],
                         ["Proyectos populares: 3", "Paquetes populares de npm: 1", "Proyectos de seguridad: 1"])
        for group, counts in zip(groups, ((0, 2, 1), (0, 0, 1), (1, 0, 0))):
            for title, count in zip(("No lo clones (recomendación)", "Revisa antes", "No se encontró nada sospechoso"), counts):
                self.assertRegex(group, rf"(?m)^ *{count}  {re.escape(title)}")
        for group, count in zip(groups, (2, 0, 0)):
            self.assertRegex(group, rf"(?m)^ *{count}  «Revisa antes» por algo más que compiled, not_text, too_big, "
                                    r"submodule, limit$")
        self.assertRegex(groups[0], r"(?m)^ *1  aviso +autorun +Algo se ejecuta solo, sin que lo pidas$")
        self.assertRegex(said, r"(?m)^Lo que más tardó: (?:\S+ \(\d+\.\d s, [1-9]\d* MB\)(?:, |$)){3}")
        self.assertIn("No se preguntó la fecha de ningún dominio", said)

    def test_a_popular_one_that_nobody_should_clone(self):
        for group in ("proyecto", "paquete"):
            with self.subTest(group=group):
                self.lines = []
                files = {"package.json": package(postinstall=PIPE)}
                self.add(group, "a/b", files) if group == "proyecto" else self.add_package("a", project(files))
                code, said = self.run_tool()
                self.assertEqual(code, 1)
                self.assertIn("«No lo clones (recomendación)» para algo popular: ", said)

    def test_too_many_with_something_unusual(self):
        """Solo cuentan los proyectos, y no lo que no se pudo revisar."""
        self.change(tool, "MAX_ODD", 1)
        web = {**CALM, "src/b.js": 'fetch("https://webhook.site/x");\n'}
        self.add("proyecto", "a/web", web)
        self.add("proyecto", "a/raro", {**CALM, "a.bin": "\0\1"})
        self.add_package("web", project(web, "package"))
        self.add("shell", "b/web", web)
        self.assertEqual(self.run_tool()[0], 0)
        self.add("proyecto", "c/web", web)
        code, said = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("«Revisa antes» por algo más en 2 proyectos, y el máximo es 1: a/web, c/web", said)

    def test_what_could_not_be_measured(self):
        """No es lo mismo que no haber encontrado nada."""
        self.add("proyecto", "a/sin-red", OSError("HTTP 429\x1b[2J"))
        self.add("proyecto", "a/sale", packed(entry("a/../../x", b"x")))
        self.add("seguridad", "a/b", CALM)
        self.add_package("otro", project(CALM), integrity="sha512-AAAA")
        self.add_package("lejos", project(CALM), tarball="https://otro.example/a.tgz")
        code, said = self.run_tool()
        self.assertEqual(code, 1)
        for name in ("a/sin-red", "a/sale", "otro", "lejos"):
            self.assertIn(f"{name}: no se pudo medir", said)
        self.assertIn("HTTP 429", said)
        self.assertNotIn("\x1b", said)
        self.assertIn("No se pudieron medir 4: a/sin-red, a/sale, otro, lejos", said)
        self.assertNotIn("https://otro.example/a.tgz", self.asked)
        self.assertIn("== Proyectos populares: 0", said)

    def test_a_reading_that_uses_too_much_memory(self):
        slow = self.base / "lento.py"
        slow.write_text("import time\nprint('x', flush=True)\ntime.sleep(60)\n")
        self.change(tool, "READER", slow)
        self.change(tool, "MAX_MEMORY", 1_000_000)
        self.add("proyecto", "a/b", CALM)
        code, said = self.run_tool()
        self.assertEqual(code, 0)
        self.assertIn("a/b | sin completar | La lectura no terminó: falta una parte del repositorio.", said)
        self.assertRegex(said, r"(?m)^ *1  «Revisa antes» por algo más")

    def test_what_was_kept_is_not_asked_again(self):
        """En la carpeta que nombra la persona. Si no es lo mismo que se guardó, se baja otra vez."""
        kept = self.base / "guardados"
        kept.mkdir()
        self.add("proyecto", "a/b", {**CALM, ".vscode/tasks.json": tasks("npm run dev")})
        self.add_package("@a/b", project(CALM, "package"))
        first = self.run_tool(kept)
        self.assertEqual((first[0], len(self.asked), len(list(kept.iterdir()))), (0, 3, 2))
        self.asked.clear()
        times = re.compile(r"Lo que más tardó: .*")
        self.assertEqual(times.sub("", self.run_tool(kept)[1]), times.sub("", first[1]))
        self.assertEqual(self.asked, [])
        one = next(path for path in kept.iterdir() if "proyecto" in path.name)
        one.write_bytes(one.read_bytes()[:-1])
        self.assertEqual(self.run_tool(kept)[0], 0)
        self.assertEqual((len(self.asked), len(list(kept.iterdir()))), (1, 2))

    def test_a_link_where_something_was_kept(self):
        kept = self.base / "guardados"
        kept.mkdir()
        self.add("proyecto", "a/b", CALM)
        self.run_tool(kept)
        one = next(kept.iterdir())
        one.rename(self.base / "otro")
        one.symlink_to(self.base / "otro")
        self.asked.clear()
        self.assertEqual(self.run_tool(kept)[0], 0)
        self.assertEqual((len(self.asked), one.is_symlink()), (1, False))
        self.assertTrue((self.base / "otro").exists())

    def test_two_at_a_time(self):
        """Cada lectura espera a que empiece la otra."""
        spy = self.base / "espera.py"
        spy.write_text("import os, sys, time\nhere = os.path.dirname(__file__)\nopen(f'{here}/leyendo-{os.getpid()}', 'w')\n"
                       "until = time.monotonic() + 10\n"
                       "while sum(name.startswith('leyendo') for name in os.listdir(here)) < 2 and time.monotonic() < until:\n"
                       "    time.sleep(0.05)\n"
                       "print('{\"code\": \"end\", \"files\": 1}' if time.monotonic() < until else '')\n")
        self.change(tool, "READER", spy)
        self.add("proyecto", "a/b", CALM)
        self.add("proyecto", "a/c", CALM)
        self.assertNotIn("sin completar", self.run_tool()[1])

    def test_when_it_is_interrupted(self):
        """No espera a la otra lectura, y también borra su carpeta."""
        slow = self.base / "lento.py"
        slow.write_text("import os, sys, time\ntime.sleep(60 if os.path.exists(sys.argv[1] + '/lento') else 0)\n"
                        "print('{\"code\": \"end\", \"files\": 1}')\n")
        self.change(tool, "READER", slow)
        self.change(tool, "show", mock.Mock(side_effect=SystemExit(143)))
        self.add("proyecto", "a/b", CALM)
        for name in ("c", "d", "e"):
            self.add("proyecto", f"a/{name}", {"lento": ""})
        start = time.monotonic()
        with self.assertRaises(SystemExit):
            self.run_tool()
        self.assertLess(time.monotonic() - start, 20)
        self.assertEqual(list(self.temporary.iterdir()), [])

    def test_how_the_reader_runs(self):
        """Sin las variables de quien lo llama, y desde una carpeta que no es la del proyecto."""
        spy = self.base / "espia.py"
        spy.write_text("import json, os, sys\n"
                       "open(os.path.join(os.path.dirname(__file__), 'visto'), 'w').write(json.dumps("
                       "[os.getcwd(), sorted(os.environ), sys.flags.isolated, sys.dont_write_bytecode]))\n"
                       "print('{\"code\": \"end\", \"files\": 1}')\n")
        self.change(tool, "READER", spy)
        self.add("proyecto", "a/b", CALM)
        with mock.patch.dict(os.environ, {"SECRETO": "x"}):
            self.run_tool()
        folder, names, isolated, without_bytecode = json.loads((self.base / "visto").read_text())
        self.assertEqual((folder, isolated, without_bytecode), ("/", 1, True))
        self.assertNotIn("SECRETO", names)
        self.assertLessEqual({"C2_DOMAINS", "MALWARE_PROCESS", "FAMILY_HOME_FILES"}, set(names))

    def test_no_domain_is_asked(self):
        self.add("proyecto", "a/b", {"a.js": 'fetch("https://sitio-cualquiera.com/x");\n'})
        with mock.patch("urllib.request.OpenerDirector.open", side_effect=AssertionError) as opened:
            code, said = self.run_tool()
        self.assertEqual((code, opened.call_count), (0, 0))
        self.assertRegex(said, r"(?m)^ *1  No se encontró nada sospechoso$")
        self.assertTrue(all(re.match(r"https://(?:codeload\.github\.com|registry\.npmjs\.org)/", url) for url in self.asked))


if __name__ == "__main__":
    unittest.main()
