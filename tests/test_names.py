"""Pruebas de src/npm-guard/names.py y de tools/update-names.py, que lo escribe. Sin red: `download` es simulado."""
import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src/npm-guard"), str(ROOT / "install")]

from names import NAMES, asked_by  # noqa: E402
from user_config import BASE_LIST  # noqa: E402

spec = importlib.util.spec_from_file_location("update_names", ROOT / "tools/update-names.py")
update_names = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update_names)
FILE = ROOT / "src/npm-guard/names.py"
KNOWN = json.loads((ROOT / "tests/npm_names.json").read_text())  # lo que dijo el registro el 2026-12-24, uno por uno


class NamesTest(unittest.TestCase):
    def test_table_has_every_name(self):
        """Los de las versiones viejas no se van: una tabla nueva solo puede tener más."""
        self.assertEqual(sorted(NAMES), sorted(BASE_LIST))
        self.assertEqual(sorted(KNOWN), sorted(BASE_LIST))
        for name, names in KNOWN.items():
            self.assertEqual(sorted(set(names) - set(asked_by(name))), [])
            self.assertEqual(len(asked_by(name)), len(set(asked_by(name))))
        self.assertEqual(asked_by("zod"), [])

    def test_table_is_the_one_that_the_program_writes(self):
        table = {name: asked_by(name) for name in NAMES}
        self.assertEqual(update_names.with_table(FILE.read_text(), table), FILE.read_text())
        self.assertLess(max(map(len, FILE.read_text().splitlines())), 134)


class UpdateTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "names.py"
        self.file.write_text(FILE.read_text())
        self.registry = {name: {"versions": {"1.0.0": {"dependencies": dict.fromkeys(names, "1")}}} for name, names in KNOWN.items()}
        self.sent = []

    def download(self, url, body, timeout, limit, accept="*/*"):
        name = url.partition("https://registry.npmjs.org/")[2].replace("%2F", "/")
        self.sent.append((name, accept))
        if isinstance(self.registry[name], Exception):
            raise self.registry[name]
        return json.dumps(self.registry[name]).encode()

    def update(self):
        said = io.StringIO()
        with mock.patch.object(update_names.npm_guard, "download", self.download), contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = update_names.main(self.file)
        return code, said.getvalue()

    def table(self):
        found = {}
        exec(compile(self.file.read_text(), "names.py", "exec"), found)  # la escribió esta prueba
        return {name: found["asked_by"](name) for name in found["NAMES"]}

    def test_writes_the_names_of_every_version(self):
        self.registry["bcrypt"] = {"name": "bcrypt", "versions": {
            "1.0.0": {"dependencies": {"nan": "1"}, "devDependencies": {"no-cuenta": "1"}},
            "2.0.0": {"optionalDependencies": {"@bcrypt/linux-x64": "1"}, "peerDependencies": {"node-gyp-build": "1"}}}}
        code, said = self.update()
        self.assertEqual(code, 0, said)
        self.assertEqual({name: sorted(names) for name, names in self.table().items()}, {**KNOWN, "bcrypt": ["@bcrypt/linux-x64", "nan", "node-gyp-build"]})
        self.assertIn("bcrypt: 3 nombres", said)
        self.assertEqual(sorted(self.sent), sorted((name, update_names.npm_guard.SHORT) for name in BASE_LIST))

    def test_changes_nothing_if_something_is_missing_or_odd(self):
        before = self.file.read_text()
        for answer in (OSError(), {}, {"versions": {}}, *({"versions": {"1.0.0": {"dependencies": {name: "1"}}}} for name in ('x"', "x{y}", "x y", "../x", "x\\", ""))):
            with self.subTest(answer=answer):
                self.registry["sharp"] = answer
                code, said = self.update()
                self.assertEqual(code, 1)
                self.assertIn("no cambié nada: no entendí lo que dice el registro de sharp", said)
                self.assertEqual(self.file.read_text(), before)

    def test_short_way_of_writing_the_names(self):
        for names, wanted in ((["b", "a"], "a b"), (["@x/linux-x64", "@x/linux-arm64", "y"], "@x/linux-arm64 @x/linux-x64 y"),
                              ([f"@esbuild/linux-{one}" for one in ("a", "b", "c", "d", "e")] + ["z"], "@esbuild/linux-{a b c d e} z")):
            self.assertEqual(" ".join(update_names.shorten(names)), wanted)


if __name__ == "__main__":
    unittest.main()
