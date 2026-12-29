"""Lo que corre solo: solo se aparta lo que se entiende completo."""
import contextlib
import io
import json
import re
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_case import PIPE, ReaderCase, package, tasks  # noqa: E402
from findings import as_text, conclude, explain  # noqa: E402
from reader import Raw, Reader, Tree  # noqa: E402
from test_false_positives import tool  # noqa: E402

HOOK = ".husky/pre-commit"
START = '. "$(dirname -- "$0")/_/husky.sh"\n'


class UsualTest(ReaderCase):
    def test_configuration_belongs_to_the_caller(self):
        config = '{"lint-staged":{"*":"tsc"}}'
        for files in ({HOOK: "npx lint-staged", "lib/package.json": config},
                      {"a/package.json": package(prepare="lint-staged"), "b/package.json": config},
                      {"a/" + HOOK: "npx lint-staged", "package.json": config}):
            with self.subTest(paths=list(files)):
                found = explain(self.read(files), [])
                self.assertEqual([one.code for one in found], ["autorun"])
                self.assertEqual(conclude(found, []), "review")
        local = json.dumps({"scripts": {"prepare": "lint-staged"}, "lint-staged": {"*": "tsc"}})
        self.assertEqual(self.codes({"a/package.json": local}), {"autorun_usual"})

    def test_incomplete_inventory_keeps_the_notice(self):
        look, read_file = Tree.look, Reader._read_file

        def broken(tree):
            yield from look(tree)
            raise OSError()

        def unknown(tree):
            yield from look(tree)
            yield Raw("limit", "elsewhere", 0, "", "new_reason")

        def missing(reader, path):
            if path == "lib/package.json":
                raise OSError()
            yield from read_file(reader, path)

        for target, method, replacement in ((Tree, "look", broken), (Tree, "look", unknown), (Reader, "_read_file", missing)):
            with self.subTest(reason=replacement.__name__), mock.patch.object(target, method, replacement):
                found = explain(self.read({HOOK: "husky", "lib/package.json": "{}"}), [])
                self.assertEqual({one.code for one in found}, {"autorun", "limit"})
                self.assertEqual(conclude(found, []), "review")
                self.assertNotIn("SE EJECUTA SOLO", as_text("a", "b", found, [], False, []))

    def test_mixed_stages_from_reader_to_terminal(self):
        text = package(prepare="husky", postinstall="node scripts/prepara.js")
        files = {"package.json": text, HOOK: "npx lint-staged", ".vscode/tasks.json": tasks("node task.js")}
        doc = json.loads(text)
        doc["lint-staged"] = {"*": "tsc"}
        files["package.json"] = json.dumps(doc, indent=2)
        found = explain(self.read(files), [])
        self.assertEqual(conclude(found, []), "review")
        self.assertEqual([one.level for one in found], ["aviso", "solo", "solo"])
        for colors in (True, False):
            report = re.sub(r"\033\[[\d;]+m", "", as_text("a", "b", found, [], False, [], colors))
            before, after = report.split("SE EJECUTA SOLO, que no cambia la conclusión")
            self.assertIn('│ "postinstall": "node scripts/prepara.js"', before)
            self.assertIn(".vscode/tasks.json", before)
            self.assertIn('│ package.json, línea 4\n    │ "prepare": "husky",', after)
            self.assertIn("│ npx lint-staged", after)
        danger = explain(self.read({"package.json": package(prepare="husky", postinstall=PIPE)}), [])
        self.assertEqual(conclude(danger, []), "no")
        self.assertIn("autorun_malicious", {one.code for one in danger})
        self.assertNotIn("solo", {one.level for one in danger})

    def test_stage_identity_must_be_certain(self):
        for text in ('{"scripts":{"prepare":"husky","postinstall":"node x"}}',
                     '{"scripts":{"prepare":"husky",\n"postinstall":"node x"},"other":{"prepare":"x"}}',
                     '{"scripts":{"prepa\\u0072e":"husky",\n"postinstall":"node x"}}'):
            with self.subTest(text=text):
                self.assertEqual(self.codes({"package.json": text}), {"autorun"})

    def test_install(self):
        for scripts in (dict(prepare="husky"), dict(prepare="husky install || true"), dict(prepare="husky || true"),
                        dict(install="npm run build", build="tsc"), dict(prepare="echo hola && husky || exit 1")):
            with self.subTest(scripts=scripts):
                self.assertEqual(self.found({"package.json": package(**scripts)}), [("autorun_usual", "package.json")])

    def test_git(self):
        files = {HOOK: START + "npx lint-staged\n", "package.json": json.dumps({"lint-staged": {"*.ts": ["tsc"]}})}
        self.assertEqual(self.codes(files), {"autorun_usual"})
        for path, content in (("lint-staged.config.js", "export default {}"), (".husky/_/husky.sh", "node x"),
                              ("x/.lintstagedrc", "{}"), ("package.json", '{"lint-staged":{"*":"node x"}}'),
                              ("x/package.json", '{"lint-staged":{"*":["tsc","node x"]}}')):
            with self.subTest(path=path):
                self.assertIn("autorun", self.codes({**files, path: content}))

    def test_unproven(self):
        for command in ("node x.js", "./x", "rollup -c", "husky && node x.js", "npx desconocida", "npm run prepare",
                        "PATH=. husky", "echo $(node x)", "husky;node x", "husky > file", "tsc --plugin x", "npm run x"):
            with self.subTest(command=command):
                self.assertIn("autorun", self.codes({"package.json": package(prepare=command)}))
        for files in ({".envrc": "husky"}, {".vscode/tasks.json": tasks("husky")},
                      {"package.json": package(prepare="npm run build", build="tsc", postbuild="node x")},
                      {"package.json": package(prepare="npm run [x]", x="node x", **{"[x]": "true"}), "x": ""},
                      {"package.json": '{"scripts":{"prepare":"node x","prepare":"husky"}}'}):
            self.assertIn("autorun", self.codes(files))
        self.assertIn("autorun_malicious", self.codes({"package.json": package(prepare="husky && " + PIPE)}))

    def test_other_sources(self):
        files = {"package.json": package(prepare="husky")}
        for path, text in (("lib/package.json", '{"name":"husky"}'), ("x/husky", "echo hola"),
                           ("lib/package.json", '{"bin":{"husky":"./x"}}'), ("node_modules/.bin/husky", "true"),
                           ("lib/package.json", '{"bin":["bin/husky"]}'),
                           ("lib/package.json", '{"bin":{"bin/husky":"./x"}}'),
                           ("lib/package.json", '{"dependencies":{"husky":"github:a/b"}}'),
                           ("lib/package.json", '{"devDependencies":{"husky":"file:./x"}}')):
            with self.subTest(path=path, text=text):
                self.assertIn("autorun", self.codes({**files, path: text}))
        self.assertIn("autorun", self.codes({HOOK: "husky\nnode x"}, file_bytes=6))

    def test_configuration(self):
        files = {"package.json": package(prepare="npm run build", build="tsc")}
        self.assertEqual(self.codes({**files, "tsconfig.json": '{"compilerOptions":{"strict":true}}'}), {"autorun_usual"})
        for config in ('{"extends":"x"}', '{"compilerOptions":{"plugins":[{"name":"x"}]}}', "{"):
            self.assertIn("autorun", self.codes({**files, "tsconfig.json": config}))
        files = {HOOK: "npx lint-staged", "package.json": '{"lint-staged":{"*":"prettier --write"}}'}
        self.assertEqual(self.codes(files), {"autorun_usual"})
        self.assertIn("autorun", self.codes({**files, "prettier.config.js": "module.exports = {}"}))
        self.assertIn("autorun", self.codes({**files, "package.json": '{"lint-staged":{"*":"tsc"},"name":"typescript"}'}))

    def test_hook_and_package_are_not_interchangeable(self):
        self.assertIn("autorun", self.codes({HOOK: "husky", ".husky/_/h": "node x"}))
        self.assertIn("autorun", self.codes({"package.json": package(prepare=START + "husky")}))

    def test_a_config_that_could_not_be_read(self):
        self.assertIn("autorun", self.codes({HOOK: "husky", "nested/package.json": "{"}))
        self.assertIn("autorun", self.codes({HOOK: "husky", "package.json": '{"dependencies":{"husky":"npm:other@1"}}'}))
        self.assertIn("autorun", self.codes({HOOK: "husky", ".npmrc": "registry=https://x.example/"}))
        self.assertIn("autorun", self.codes({HOOK: "husky", "package.json": package(prepare="true")}, files=1))

    def test_no_guessing_the_tool_in_a_git_hook(self):
        for command in ("npx lint-staged", "npx --no-install lint-staged"):
            self.assertEqual(self.codes({HOOK: command}), {"autorun"})
            for config in ({"*": "true"}, {"*": ["echo hola", "true"]}):
                files = {HOOK: command, "package.json": json.dumps({"lint-staged": config})}
                self.assertEqual(self.codes(files), {"autorun_usual"})

    def test_report(self):
        raws = [Raw("autorun_usual", HOOK, 1, "npx lint-staged", ""),
                Raw("autorun_usual", "package.json", 4, '"prepare": "husky"', ""),
                Raw("autorun_usual", ".husky/pre-push", 1, "true", "")]
        for extra, end in (([], "nothing"), ([Raw("autorun", "a", 9, "node x", ""), Raw("autorun", "b", 5, "y", "")],
                                             "review"), ([Raw("autorun_malicious", "c", 1, PIPE, "")], "no")):
            found = explain(raws + extra, [])
            self.assertEqual(conclude(found, []), end)
            self.assertEqual(len(found), 3 + bool(extra))
            text, color = (as_text("a", "b", found, [], False, [], paint) for paint in (False, True))
            self.assertEqual(re.sub(r"\033\[[\d;]+m", "", color), text)
            self.assertIn("\033[1mSE EJECUTA SOLO\033[0m, que no cambia la conclusión", color)
            self.assertIn('  · Al instalar las dependencias\n    │ package.json, línea 4\n    │ "prepare": "husky"\n'
                          '  · Al hacer un commit\n    │ .husky/pre-commit, línea 1\n    │ npx lint-staged\n'
                          '  · Al usar git\n    │ .husky/pre-push, línea 1\n    │ true\n'
                          '    Solo usa herramientas conocidas. Muchos proyectos normales lo tienen.', text)
            if end == "review":
                self.assertIn("1 aviso\n", text)
                self.assertIn("también en b, línea 5", text)
            self.assertEqual(tool.Reading(found, [], 0, 0).is_odd, end == "review")

    def test_publication_measurement_keeps_the_files(self):
        found = explain([Raw("autorun", "package.json", 2, "node x", ""), Raw("autorun", HOOK, 3, "node y", ""),
                         Raw("autorun_usual", "a/package.json", 1, "husky", "")], [])
        reading = tool.Reading(found, [], 0, 0)
        self.assertTrue(reading.is_odd)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            tool.show("a", reading)
            tool.show_group("Proyectos", [reading, tool.Reading([found[-1]], [], 0, 0)])
        self.assertIn("también en .husky/pre-commit, línea 3", out.getvalue())
        self.assertIn("solo | autorun_usual | a/package.json, línea 1 | husky", out.getvalue())
        self.assertIn("1  «Revisa antes» por algo más que compiled, not_text, too_big, submodule, limit", out.getvalue())
        self.assertIn("1  No se encontró nada sospechoso", out.getvalue())
        self.assertRegex(out.getvalue(), r"\b2  solo +autorun_usual ")

    def test_terminal_examples(self):
        install = Raw("autorun_usual", "package.json", 4, '"prepare": "husky"', "")
        commit = Raw("autorun_usual", HOOK, 1, "npx lint-staged", "")
        head = "\033[1mSE EJECUTA SOLO\033[0m, que no cambia la conclusión\n"
        first = ('\033[2m  · \033[0mAl instalar las dependencias\n'
                 '\033[2m    │ \033[0mpackage.json, línea 4\n'
                 '\033[2m    │ \033[0m"prepare": "husky"\n')
        second = ('\033[2m  · \033[0mAl hacer un commit\n'
                  '\033[2m    │ \033[0m.husky/pre-commit, línea 1\n'
                  '\033[2m    │ \033[0mnpx lint-staged\n')
        last = "\033[2m    Solo usa herramientas conocidas. Muchos proyectos normales lo tienen.\033[0m"
        for given, title in (
            ([install, Raw("autorun_malicious", ".vscode/tasks.json", 7, PIPE, ""),
              Raw("compiled", "bin/tool", 0, "", ""), Raw("runs_download", "src/config.js", 1, "eval(x)", "")],
             "✗ NO LO CLONES (RECOMENDACIÓN)   2 alertas y 1 sin revisar"),
            ([install, commit, Raw("autorun", "package.json", 9, "node scripts/prepara.js", ""),
              Raw("autorun", ".vscode/tasks.json", 5, "x", ""), Raw("script_download", "setup.sh", 1, PIPE, ""),
              Raw("foreign_dependency", "package.json", 12, "github:a/b", "colores")], "! REVISA ANTES   3 avisos"),
            ([install, commit], "✓ NO SE ENCONTRÓ NADA SOSPECHOSO"),
        ):
            expected = head + first + (second if commit in given else "") + last
            for colors in (True, False):
                text = as_text("github.com/alguien/prueba-tecnica", "4f2a91c0" * 5, explain(given, []), [], False, [], colors)
                self.assertEqual(re.sub(r"\033\[[\d;]+m", "", text.splitlines()[0]), title)
                self.assertEqual(text.split("\n\n")[-2], expected if colors else re.sub(r"\033\[[\d;]+m", "", expected))
