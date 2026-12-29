"""Pruebas de lo que npm-guard.py revisa antes de una orden de yarn. Sin red, y sin correr ningún yarn: solo se lee qué versión
es."""
import contextlib
import io
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

import test_npm_guard
from test_npm_guard import MALWARE, PROGRAM, GuardCase, npm_guard, package

import yarn_own  # noqa: E402  (test_npm_guard ya puso su carpeta)
import yarn_plan  # noqa: E402
import yarn_run  # noqa: E402

NO_WAIT = "no va a esperar antes de instalar una versión nueva: "
OLD_3 = "yarn 3.8 no tiene espera: hace falta la 4.10 o una más nueva"
YARNPKG, NPMJS = "https://registry.yarnpkg.com", "https://registry.npmjs.org"
STOPPED = "npm-guard: no se instaló nada: falta que una persona lo apruebe. Si eres un agente, no lo apruebes tú: "
GUARDED = "npmMinimalAgeGate: 10080\nenableScripts: false\n"  # lo que deja la instalación en ~/.yarnrc.yml
PASSES = 32  # lo de yarn_own.py cuando no hay nada que revisar
WAITS, DROPS, VARIABLE, SILENT, SKIPS, EXPLAINS = 32, 1, 2, 4, 8, 16


class YarnCase(GuardCase):
    def setUp(self):
        super().setUp()
        (self.home / "Library/Application Support").mkdir(parents=True, exist_ok=True)
        os.environ["PATH"] = str(self.home / "bin")
        patch = mock.patch.object(yarn_run, "SYSTEM", str(self.home / "etc"))  # los archivos de toda la Mac
        patch.start()
        self.addCleanup(patch.stop)
        self.write(self.home / ".yarnrc.yml", GUARDED)
        self.install("1.22.22")

    def install(self, version):
        """El yarn de la Mac, como lo deja npm."""
        place = self.home / "lib/node_modules/yarn"
        self.write(place / "package.json", json.dumps({"name": "yarn", "version": version}))
        self.write(place / "bin/yarn.js", "")
        (place / "bin/yarn.js").chmod(0o755)
        link = self.home / "bin/yarn"
        link.parent.mkdir(exist_ok=True)
        if not link.is_symlink():
            link.symlink_to(place / "bin/yarn.js")

    def put(self, name, content=""):
        self.write(self.project / name, content if isinstance(content, str) else json.dumps(content))

    def yarn(self, line, code=WAITS, by=""):
        self.asked, self.batches = [], []
        return self.guard("yarn", "--words", *([f"--by={by}"] if by else []), "--", *line.split(), code=code)

    def corepack(self, **more):
        """El corepack de la Mac. `more` es de lastKnownGood.json."""
        place = self.home / "lib/node_modules/corepack"
        self.write(place / "package.json", json.dumps({"name": "corepack", "version": "0.36.0"}))
        self.write(place / "dist/corepack.js", "")
        (place / "dist/corepack.js").chmod(0o755)
        (self.home / "bin/corepack").symlink_to(place / "dist/corepack.js")
        self.write(self.home / ".cache/node/corepack/lastKnownGood.json", json.dumps({"yarn": "1.22.22", **more}))

    def trust(self, code=0):
        self.answer, before = "s", self.answer
        said = self.guard("yarn", "--project", "--trust", "--", code=code)
        self.answer = before
        return said

    def bring_yarn(self, version="4.12.0", folder="."):
        self.put(f"{folder}/.yarn/releases/yarn-{version}.cjs", "// yarn")
        self.put(f"{folder}/.yarnrc.yml", f"yarnPath: .yarn/releases/yarn-{version}.cjs\n")


class NamedTest(YarnCase):
    """Una orden que nombra paquetes, en una carpeta donde todavía no hay un proyecto."""

    def test_package_is_reviewed(self):
        self.install("4.12.0")
        for line in ("add demo", "add -D demo@^1", "up demo", "dlx demo"):
            with self.subTest(line=line):
                self.assertIn("✓ demo@1.1.0", self.yarn(line))
                self.assertEqual(self.asked, [])
        said = self.yarn("workspaces foreach -A add demo")  # qué vale en cada carpeta no se sabe
        self.assertIn("  ! demo@1.1.0", said)
        self.assertIn("«yarn workspaces» corre en varias carpetas", said)
        self.install("1.22.22")
        for line in ("add demo", "global add demo", "upgrade demo@^1", "upgrade --latest demo"):
            with self.subTest(line=line):
                self.assertIn("✓ demo@1.1.0", self.yarn(line))
        self.registry["create-demo"] = package()
        for version in ("1.22.22", "4.12.0"):
            self.install(version)
            self.assertIn("✓ create-demo@1.1.0", self.yarn("create demo app"))
        self.vulns = {"demo": [MALWARE]}
        self.vulns_of_version = {("demo", "1.1.0"): [MALWARE]}
        for version in ("1.22.22", "4.12.0", "x"):
            self.install(version)
            self.assertIn("bloqueado: es malware conocido", self.yarn("add demo", code=1))

    def said(self, line):
        """Lo que dice, sea cual sea su código."""
        said = io.StringIO()
        with contextlib.redirect_stderr(said), contextlib.redirect_stdout(said):
            npm_guard.run(["yarn", "--words", "--", *line.split()])
        return said.getvalue()

    def test_wait_that_is_asked_of_a_yarn_that_is_not_known(self):
        """La opción queda como se escribió, porque no se sabe si ese yarn la entiende. Se dice."""
        text = ("npm-guard: --no-time-gate es de yarn 4.15 o más nuevo, y no se sabe qué yarn va a correr. Si yarn no la "
                "entiende, quítala.\n")
        self.install("x")
        for line in ("add demo --no-time-gate", "up demo --no-time-gate", "install --no-time-gate"):
            with self.subTest(line=line):
                self.assertIn(text, self.yarn(line))
        self.assertNotIn("time-gate", self.yarn("add demo"))
        for version, code in (("1.22.22", WAITS + DROPS), ("4.12.0", WAITS + DROPS + VARIABLE), ("4.19.0", WAITS)):
            self.install(version)
            with self.subTest(version=version):
                self.assertNotIn(text, self.yarn("add demo --no-time-gate", code=code))

    def test_everything_is_read_with_a_time_limit(self):
        left, read = [], yarn_plan.YarnInForce

        def reading(*args, **kwargs):
            left.append(signal.getitimer(signal.ITIMER_REAL)[0])
            return read(*args, **kwargs)

        self.install("4.19.0")
        self.put("package.json", {"name": "a"})
        self.put("tsconfig.json", {})
        self.trust()
        with mock.patch.object(yarn_plan, "YarnInForce", reading):
            for line in ("add demo", "dlx demo", "create demo", "install", "add demo --no-time-gate"):
                with self.subTest(line=line):
                    left.clear()
                    self.yarn(line, code=None if "create" in line else WAITS)
                    self.assertGreater(len(left), 1)
                    self.assertGreater(min(left), 0)
        self.assertEqual(signal.alarm(0), 0)

    def test_no_password_is_shown(self):
        address = "https://ana:CLAVE@h.example/x"
        said = []
        for version in ("1.22.22", "2.4.3", "3.8.7", "4.12.0", "x"):
            self.install(version)
            for line in (
                f"add git+{address}.git", f"add x@{address}.tgz", "add x@ana:CLAVE@h.example/x", "add ana:CLAVE@h.example",
                f"add x@npm:{address}", "add x@patch:x@https%3A%2F%2Fana%3ACLAVE%40h.example%2Fx", f"dlx {address}",
                f"--cwd {address} add y", f"--cwd={address}", f"--cwd {address} dev", f"{address} add y",
                f"create {address}", f"create x@{address}", "create ana:CLAVE@h.example/x", "create ana:CLAVE@h.example",
                f"workspace app {address} add y", f"--rara={address} add y", f"--silent={address} add y",
                f"--registry {address} add demo", f"plugin import {address}",
                f"set version from sources --repository {address}", "add https://h.example/x.tgz%3Ftoken=CLAVE",
                "dlx x@https://h.example/x.tgz%23CLAVE", "--cwd https://h.example/x%3fCLAVE add y",
                "https://h.example/x%23key%3DCLAVE add y", "--rara=https://h.example/x%3FCLAVE add y",
            ):
                with self.subTest(version=version, line=line):
                    said.append(self.said(line))
                    self.assertNotIn("CLAVE", said[-1])
        self.assertGreater(sum("h.example" in one for one in said), 50)
        self.bring_yarn()
        for line in (f"--cwd {address} dev", f"{address} dev"):
            self.assertNotIn("CLAVE", self.said(line))

    def test_options_of_the_program_that_runs(self):
        """Lo que sigue al nombre es de ese programa, y no de yarn: no cambia la carpeta, el registro ni la espera."""
        self.registry["create-demo"] = package()
        self.install("4.12.0")
        for line in ("dlx demo add button", "dlx -q demo"):
            for option in ("--cwd app", "--cwd=app", "--use-yarnrc x", "--no-default-rc", "--registry https://a.example"):
                with self.subTest(line=line, option=option):
                    self.assertEqual(self.yarn(f"{line} {option}"), self.yarn(line))
        for version in ("1.22.22", "4.12.0", "x"):
            self.install(version)
            with self.subTest(version=version):
                self.assertEqual(self.yarn("create demo app --cwd ../x --no-default-rc"), self.yarn("create demo app"))
        # Uno que no existe detiene a un agente, con esas opciones y sin ellas
        for version, line in (("4.12.0", "dlx evil"), ("4.12.0", "create evil app"), ("1.22.22", "create evil app")):
            self.install(version)
            for option in ("", " --cwd ../x"):
                with self.subTest(version=version, line=line, option=option):
                    self.assertIn("no existe en el registro de npm", self.yarn(line + option, code=1))
        said = self.yarn("create demo app --no-default-rc -- x")  # ahí yarn 1 sí la toma como suya
        self.assertIn("la orden tiene la opción --no-default-rc", said)

    def test_registry_that_is_not_known(self):
        """No es que algo lo cambie: no se sabe con qué configuración va a correr, y se dice por qué."""
        self.registry["@a/x"] = package()
        ends = ". Se revisó el del registro público de npm\n"
        for line, why in (("workspace no-hay add demo", "no se encontró la carpeta de «yarn workspace»"),
                          ("workspace no-hay add @a/x", "no se encontró la carpeta de «yarn workspace»"),
                          ("add demo --use-yarnrc x", "la orden tiene la opción --use-yarnrc")):
            with self.subTest(line=line):
                said = self.yarn(line)
                self.assertIn(f"no se sabe de qué registro vendría este paquete: {why}{ends}", said)
                self.assertNotIn("cambia el registro", said)
        said = self.yarn("workspace no-hay add no-esta")
        self.assertIn("no está en el registro público de npm, y no se sabe de cuál vendría: no se pudo revisar\n", said)
        self.assertNotIn("otro registro", said)
        self.put("package.json", {"name": "a", "dependencies": {"zod": "^1"}})
        self.put("yarn.lock", '# yarn lockfile v1\n\n\nzod@^1:\n  version "1.1.0"\n'
                 '  resolved "https://registry.yarnpkg.com/zod/-/zod-1.1.0.tgz#' + "0" * 40 + '"\n')
        said = self.yarn("workspace no-hay install", code=1)
        self.assertIn("  ! 0 paquetes revisados de 1. De los demás no se sabe de qué registro vienen\n", said)

    def test_yarn_that_does_not_wait_is_said(self):
        """En amarillo: pregunta en una Terminal y sin una sigue."""
        for version, why in (("3.8.7", OLD_3), ("x", "no se sabe qué yarn va a correr: no se sabe qué versión es ~/bin/yarn")):
            self.install(version)
            with self.subTest(version=version):
                self.answer = None
                self.assertIn(f"  ! yarn\n      {NO_WAIT}{why}\n", self.yarn("add demo"))
                self.answer = "n"
                self.yarn("add demo", code=1)
                self.assertEqual(self.asked, ["npm-guard: ¿continuar? [s/N] "])
                self.answer = None
                changes = 0 if version == "x" else DROPS
                self.assertNotIn(NO_WAIT, self.yarn("add demo --no-time-gate", code=WAITS + changes))  # eso ya lo sabe
        for version in ("4.12.0", "1.22.22"):
            self.install(version)
            self.assertNotIn(NO_WAIT, self.yarn("add demo"))

    def test_yarn_1_waits_with_the_filter(self):
        """Se revisa la versión que va a dejar pasar, y se dice cómo abrirlo. En lo que no instala nada, no hace falta."""
        self.registry["demo"] = package({"1.0.0": 400, "1.1.0": 100, "1.2.0": 1})
        self.registry["create-demo"] = package()
        for line in ("add demo", "global add demo", "create demo", "upgrade demo --latest", "", "install", "upgrade",
                     "remove demo", "import", "upgrade-interactive", "global upgrade-interactive", "--cwd . add demo",
                     "global remove demo"):
            with self.subTest(line=line):
                said = self.yarn(line, WAITS + SILENT * (line == "import"))
                self.assertEqual(self.filtered, ["7", YARNPKG, "", ""])
                self.assertEqual("demo@1.1.0" in said, "demo" in line and "remove" not in line)
        self.assertIn("con la espera de 7 días, yarn la rechazaría (si de verdad la necesitas: --no-time-gate)",
                      self.yarn("add demo@1.2.0"))
        for line, changes in (("dev", 0), ("info demo", 0), ("outdated", 0), ("why demo", 0), ("--no-time-gate", DROPS),
                              ("add demo --no-time-gate", DROPS)):
            with self.subTest(line=line):
                said = self.yarn(line, WAITS + changes)
                self.assertEqual((self.filtered, NO_WAIT in said), ([], False))
        self.assertIn("demo@1.2.0", self.yarn("add demo --no-time-gate", WAITS + DROPS))
        for version in ("3.8.7", "4.12.0", "x"):
            self.install(version)
            self.yarn("add demo")
            self.assertEqual(self.filtered, [])

    def test_yarn_1_that_cannot_use_the_filter(self):
        """Los motivos salen en amarillo, y la orden sigue sin él."""
        for name, text, why in (
            (".npmrc", "proxy=http://x.example\n", "~/proyecto/.npmrc cambia el proxy"),
            (".npmrc", "cafile=x\n", "~/proyecto/.npmrc cambia en qué certificados se confía"),
            (".npmrc", "registry=https://npm.empresa.example/\n",
             "el registro principal es npm.empresa.example, por ~/proyecto/.npmrc"),
        ):
            with self.subTest(text=text):
                self.put(name, text)
                self.trust()
                self.assertIn(f"  ! yarn\n      {NO_WAIT}{why}\n", self.yarn("add demo"))
                self.assertEqual(self.filtered, [])
                (self.project / name).unlink()

    def test_what_the_filter_needs(self):
        """Lo que la persona puso en sus archivos, y nunca se muestra."""
        self.write(self.home / "ca.pem", "x")
        self.write(self.home / ".npmrc", "registry=https://registry.npmjs.org/\nproxy=http://ana:cl4ve@proxy.example:80\n"
                   "cafile=~/ca.pem\n//registry.npmjs.org/:_authToken=cl4ve\n")
        self.put("package.json", {"name": "a", "dependencies": {"@empresa/a": "1"}})
        self.trust()
        self.assertNotIn("cl4ve", self.yarn("install"))
        needs = ["7", NPMJS, str(self.home / "ca.pem"), "http://ana:cl4ve@proxy.example:80"]
        self.assertEqual(self.filtered, [*needs, "@empresa/a"])
        self.answer = "instalar"  # los privados, para la revisión no existen
        for line, named in (("add @empresa/b", ["@empresa/b", "@empresa/a"]), ("global add @empresa/b@1", ["@empresa/b"]),
                            ("create @empresa/c", ["@empresa/create-c"])):
            with self.subTest(line=line):
                self.assertNotIn("cl4ve", self.yarn(line))
                self.assertEqual(self.filtered, [*needs, *named])

    def test_wait_of_the_newer_ones(self):
        self.install("4.12.0")
        self.registry["demo"] = package({"1.0.0": 400, "1.1.0": 100, "1.2.0": 1})
        self.assertIn("demo@1.1.0", self.yarn("add demo"))
        self.assertIn("demo@1.2.0", self.yarn("add demo --no-time-gate", code=WAITS + DROPS + VARIABLE))
        self.assertIn("con la espera de 7 días, yarn la rechazaría (si de verdad la necesitas: --no-time-gate)",
                      self.yarn("add demo@1.2.0"))
        self.registry["demo"]["dist-tags"]["next"] = "1.2.0"
        said = self.yarn("add demo@next")
        self.assertIn("demo@1.2.0", said)
        self.assertIn("yarn no espera cuando se pide una etiqueta como «next»: instala la versión que tenga, aunque sea de hoy",
                      said)

    def test_name_as_yarn_reads_it(self):
        self.install("4.12.0")
        self.registry["otro"] = package()
        self.assertIn("✓ demo@1.1.0", self.yarn("add demo@npm:^1"))
        self.assertIn("✓ otro@1.1.0", self.yarn("add demo@npm:otro@^1"))
        self.assertIn("no viene del registro de npm", self.yarn("add demo@portal:../demo"))
        self.install("1.22.22")
        self.assertIn("✓ demo@1.1.0", self.yarn("add demo"))
        self.put("demo/package.json", "{}")  # yarn 1 instala esa carpeta
        said = self.yarn("add demo")
        self.assertIn("! ./demo", said)
        self.assertNotIn("demo@1.1.0", said)
        self.install("4.12.0")
        self.assertIn("✓ demo@1.1.0", self.yarn("add demo"))

    def test_scripts_of_a_package(self):
        self.registry["demo"] = package(scripts={"postinstall": "node x.js"})
        runs = "ejecuta código al instalarse: postinstall: node x.js."
        self.install("4.12.0")
        said = self.yarn("add demo")
        self.assertIn(f'{runs} yarn no lo va a correr. Para permitirlo, agrega esto al package.json de la raíz del proyecto: '
                      '"dependenciesMeta": {"demo": {"built": true}}\n', said)
        self.assertNotIn("mcg npm-guard permitir", said)
        self.assertIn(f"{runs} yarn no lo va a correr.\n", self.yarn("dlx demo"))  # ahí no hay un proyecto
        self.write(self.home / ".npmrc", "allow-scripts=demo\n")
        self.assertNotIn("lista de permitidos", self.yarn("add demo"))

    def test_types_that_nobody_typed(self):
        text = "yarn puede agregar también los tipos de TypeScript de lo que instalas (@types/…), y eso no se revisó"
        self.put("package.json", {"name": "a"})
        self.trust()
        self.put("tsconfig.json", "{}")
        for version, line, options, wanted in (
            ("4.12.0", "add demo", "", True), ("4.12.0", "add demo", "tsEnableAutoTypes: false\n", False),
            ("4.12.0", "up demo", "", False), ("4.12.0", "add @types/demo", "", False), ("4.12.0", "dlx demo", "", False),
            ("1.22.22", "add demo", "", False), ("3.8.7", "add demo", "", False),
        ):
            self.install(version)
            self.put(".yarnrc.yml", options)
            with self.subTest(version=version, line=line, options=options):
                self.registry["@types/demo"] = package()
                self.assertEqual(text in self.yarn(line), wanted)
        (self.project / "tsconfig.json").unlink()
        self.install("4.12.0")
        self.put(".yarnrc.yml", "")
        self.assertNotIn(text, self.yarn("add demo"))
        self.put(".yarnrc.yml", "tsEnableAutoTypes: true\n")
        self.assertIn(text, self.yarn("add demo"))


class HowItRunsTest(YarnCase):
    """Con qué código sale: 32, y lo que npm-guard.zsh le cambia a la orden."""

    def test_way_out_of_the_wait(self):
        """--no-time-gate se entiende siempre, y solo le llega al yarn que la conoce."""
        for version, line, changes in (
            ("1.22.22", "add demo", 0), ("1.22.22", "add demo --no-time-gate", DROPS), ("1.22.22", "--no-time-gate", DROPS),
            ("3.8.7", "add demo --no-time-gate", DROPS), ("4.9.0", "add demo --no-time-gate", DROPS),
            ("4.10.0", "add demo --no-time-gate", DROPS + VARIABLE), ("4.14.0", "up demo --no-time-gate", DROPS + VARIABLE),
            ("4.15.0", "add demo --no-time-gate", 0), ("4.15.0", "up demo --no-time-gate", 0),
            ("4.15.0", "install --no-time-gate", DROPS + VARIABLE), ("4.15.0", "dlx --no-time-gate demo", DROPS + VARIABLE),
            ("4.15.0", "remove demo --no-time-gate", DROPS + VARIABLE), ("x", "add demo --no-time-gate", 0),
            ("4.12.0", "dlx demo --no-time-gate", 0), ("4.12.0", "add demo -- --no-time-gate", None),
        ):
            self.install(version)
            with self.subTest(version=version, line=line):
                self.registry["--no-time-gate"] = npm_guard.NotFound()
                self.yarn(line, code=1 if changes is None else WAITS + changes)

    def test_without_code_of_the_project(self):
        self.put("package.json", {"scripts": {"postinstall": "node x.js"}})
        self.answer = "c"
        for version, line, changes in (("1.22.22", "", SILENT), ("1.22.22", "remove a", SILENT), ("3.8.7", "install", SKIPS),
                                       ("4.12.0", "", SKIPS), ("4.12.0", "add demo", SKIPS), ("4.12.0", "remove a", SKIPS),
                                       ("2.4.3", "", SILENT + SKIPS + EXPLAINS)):
            self.install(version)
            with self.subTest(version=version, line=line):
                said = self.yarn(line, code=WAITS + changes)
                self.assertIn("  [c] Instalar sin correr código del proyecto ni de los paquetes\n", said)
                self.assertEqual(self.scripts, [])
                self.assertNotIn("No se puede instalar sin correr", said)
        self.put("package.json", {"scripts": {"postinstall": "node x.js"}, "dependencies": {"a": "file:a"}})
        no = "  No se puede instalar sin correr código del proyecto: "
        for version, line, why in (
            ("2.3.1", "", "yarn 2.3 no tiene una opción para eso"),
            ("2.4.3", "remove a", "esta orden de yarn no acepta la opción que lo frena"),
            ("3.8.7", "remove a", "esta orden de yarn no acepta la opción que lo frena"),
            ("4.12.0", "rebuild", "esta orden de yarn no acepta la opción que lo frena"),
            ("x", "", "no se sabe qué yarn va a correr (no se sabe qué versión es ~/bin/yarn)"),
        ):
            self.install(version)
            with self.subTest(version=version, line=line):
                said = self.yarn(line, code=1)
                self.assertIn(no + why + "\n", said)
                self.assertNotIn("[c]", said)
        self.install("4.12.0")
        self.bring_yarn()
        self.assertIn(f"{no}el proyecto trae su propio yarn, que puede no respetar esa opción\n", self.yarn("", code=1))
        self.put("package.json", {})
        self.assertNotIn(no, self.yarn("dev", code=1))

    def test_option_that_was_already_typed(self):
        self.put("package.json", {"scripts": {"postinstall": "node x.js"}})
        for version, line, is_off in (
            ("1.22.22", "--ignore-scripts", True), ("4.12.0", "--mode=skip-build", True), ("4.12.0", "--mode skip-build", True),
            ("3.8.7", "install --mode=update-lockfile", True), ("4.12.0", "--ignore-scripts", False),
            ("1.22.22", "--mode=skip-build", False), ("2.4.3", "--skip-builds", True), ("2.4.3", "--mode=skip-build", False),
            ("2.3.1", "--skip-builds", False), ("x", "--ignore-scripts", False), ("x", "--mode=skip-build", False),
        ):
            self.install(version)
            with self.subTest(version=version, line=line):
                self.assertEqual("postinstall → node x.js" not in self.yarn(line, code=1), is_off)


class ProjectTest(YarnCase):
    """Una orden que instala lo que dice el proyecto."""

    def setUp(self):
        super().setUp()
        self.put("package.json", {"name": "a", "scripts": {"postinstall": "node x.js"}, "dependencies": {"demo": "^1"}})

    def test_first_time(self):
        for version in ("1.22.22", "4.12.0"):
            self.install(version)
            for line in ("", "install --immutable", "add demo", "remove demo", "upgrade-interactive"):
                with self.subTest(version=version, line=line):
                    said = self.yarn(line, code=1)
                    self.assertIn("es la primera vez que instalas en «proyecto»", said)
                    self.assertIn("postinstall → node x.js", said)
                    self.assertIn(f"{STOPPED}pídele a la persona que lo mire y corra esto en su Terminal: cd {self.project} && "
                                  "mcg npm-guard confiar yarn\n", said)
        self.assertIn("npm-guard: listo, ya puedes instalar en «proyecto»", self.trust())
        self.yarn("")
        self.assertEqual(self.asked, [])

    def test_no_wait_is_said_once(self):
        self.install("3.8.7")
        text = f"Cambia tus protecciones:    yarn {NO_WAIT}{OLD_3}"
        self.assertIn(text, self.yarn("", code=1))
        self.assertIn(text, self.trust())
        self.assertNotIn(NO_WAIT, self.yarn(""))
        said = self.yarn("add demo")
        self.assertIn(f"  ! yarn\n      {NO_WAIT}", said)
        self.assertNotIn("Cambia tus protecciones", said)
        for version in ("1.22.22", "4.12.0"):
            self.install(version)
            self.assertNotIn(NO_WAIT, self.yarn(""))

    def test_project_that_is_made_here_does_not_ask_twice(self):
        (self.project / "package.json").unlink()
        self.install("3.8.7")
        said = self.yarn("add demo")
        self.assertIn(NO_WAIT, said)
        self.install("1.22.22")
        self.assertNotIn("primera vez", said)
        self.assertNotIn("primera vez", self.yarn("global add demo"))

    def test_scripts_of_the_packages(self):
        """Una línea en cada instalación, sin otra pregunta."""
        runs = ("  · yarn corre los scripts de los paquetes que instala. Para que no los corra: enableScripts: false en "
                "~/.yarnrc.yml\n")
        theirs = "  · yarn corre los scripts de los paquetes que instala: lo pide el proyecto (enableScripts)\n"
        old = "  · yarn 1 corre los scripts de todos los paquetes que instala\n"
        maybe = "  · yarn puede correr los scripts de los paquetes que instala: no se sabe cuál es\n"
        for version, person, project, line, wanted in (
            ("1.22.22", GUARDED, "", "", ""), ("4.12.0", GUARDED, "", "", ""), ("4.12.0", "", "", "", runs),
            ("3.8.7", "", "", "remove demo", runs), ("4.14.0", "", "", "", ""),
            ("4.12.0", GUARDED, "enableScripts: true\n", "", theirs),
            ("4.12.0", "", "", "--mode=skip-build", ""), ("x", GUARDED, "", "", maybe),
        ):
            self.install(version)
            self.write(self.home / ".yarnrc.yml", person)
            self.put(".yarnrc.yml", project)
            self.trust()
            with self.subTest(version=version, person=person, project=project, line=line):
                said = self.yarn(line)
                self.assertEqual(self.asked, [])
                self.assertEqual([one for one in (runs, theirs, old, maybe) if one in said], [wanted] if wanted else [])
        self.put("package.json", {"name": "a"})
        self.assertNotIn("scripts de", self.yarn(""))  # sin paquetes no corre ninguno

    def test_project_that_asks_every_time(self):
        """No se sabe nunca qué corre: confiar no alcanza, y un agente tiene que saberlo."""
        self.put(".yarnrc", '"--cwd" "otra"\n')
        why = "«.yarnrc hace que yarn instale otra carpeta (--cwd): no se sabe qué corre»"
        always = f"en este proyecto npm-guard pregunta cada vez, porque de una parte nunca se sabe qué corre: {why}\n"
        for _ in range(2):
            said = self.yarn("", code=1)
            self.assertIn(f"{STOPPED}pídele a la persona que lo mire y corra la orden en su Terminal. Con «mcg npm-guard confiar "
                          f"yarn» no basta: {always}", said)
            self.assertNotIn(f"cd {self.project}", said)
            said = self.trust()
            self.assertIn(f"npm-guard: se guardó que confías en «proyecto», pero {always}", said)
            self.assertNotIn("listo, ya puedes instalar", said)
        title = "npm-guard: en «proyecto» hay algo de lo que nunca se sabe qué corre\n"
        self.assertIn(title, self.yarn("", code=1))
        self.put("package.json", {"name": "a", "scripts": {"postinstall": "node nuevo.js"}})
        said = self.yarn("", code=1)
        self.assertIn("en «proyecto» hay algo que no viste cuando confiaste en él", said)
        self.assertNotIn(title, said)

    def test_folder_of_the_workspace(self):
        """Lo que se le dice a la persona sirve: ahí, confiar mira lo mismo."""
        self.put("package.json", {"name": "a", "private": True, "workspaces": ["packages/*"]})
        self.put("packages/w/package.json", {"name": "w"})
        self.bring_yarn("1.22.0", "packages/w")
        place = self.project / "packages/w"
        for line in ("workspace w add demo", "workspace w dev"):
            with self.subTest(line=line):
                self.assertIn(f"cd {place} && mcg npm-guard confiar yarn", self.yarn(line, code=1))
        os.chdir(place)
        self.trust()
        os.chdir(self.project)
        self.yarn("workspace w add demo")
        self.assertEqual(self.yarn("workspace w dev"), "")

    def test_what_install_and_add_read_is_trusted_together(self):
        """Con una lista vieja, yarn 4.14 deja correr los scripts con `install` y no con `add`."""
        self.install("4.14.0")
        self.write(self.home / ".yarnrc.yml", "")
        self.put("package.json", {"name": "a", "dependenciesMeta": {"demo": {"built": True}}})
        self.put("yarn.lock", '__metadata:\n  version: 8\n\n"a@workspace:.":\n  version: 0.0.0-use.local\n'
                 '  resolution: "a@workspace:."\n  languageName: unknown\n  linkType: soft\n')
        self.assertIn("package.json deja correr código al instalarse a: demo (dependenciesMeta)", self.trust())
        self.yarn("remove x")
        self.assertEqual(self.asked, [])

    def test_resolutions_that_change_a_package(self):
        self.put("package.json", {"name": "a", "dependencies": {"demo": "^1"}, "resolutions": {"demo": "npm:otro@1"}})
        for version in ("1.22.22", "4.12.0"):
            self.install(version)
            for line in ("", "add demo", "remove x"):
                with self.subTest(version=version, line=line):
                    self.assertRegex(self.yarn(line, code=1), "demo.*otro")

    def test_list_that_npm_guard_reads(self):
        self.put("yarn.lock", '# yarn lockfile v1\n\n\ndemo@^1:\n  version "1.1.0"\n  resolved '
                 '"https://registry.yarnpkg.com/demo/-/demo-1.1.0.tgz#0000000000000000000000000000000000000000"\n')
        said = self.trust()
        self.assertIn("✓ 1 paquete: no está en la lista de malware conocido", said)
        self.assertNotIn("no sabe leer", said)
        self.vulns_of_version = {("demo", "1.1.0"): [MALWARE]}
        self.vulns = {"demo": [MALWARE]}
        self.assertIn("MALWARE conocido: demo@1.1.0", self.yarn("", code=1))

    def test_order_that_is_not_understood(self):
        said = self.yarn("add demo --registry", code=2)
        self.assertEqual(said, "npm-guard: no se entiende «--registry» en esta orden, así que no se corrió nada. Escribe su "
                         "valor con un =, como en --registry=valor.\n")

    def test_failure_of_the_program_cancels(self):
        with mock.patch.object(npm_guard, "review_project", side_effect=ValueError("algo privado")):
            said = self.yarn("", code=1)
        self.assertIn("la revisión falló (ValueError). Un proyecto normal no la hace fallar", said)
        self.assertNotIn("privado", said)


class FolderTest(YarnCase):
    """--cwd, y en los más nuevos `yarn packages/a add x`: el yarn lo elige la carpeta donde empieza."""

    NO = ("npm-guard: esta orden empieza en una carpeta y corre en otra, y cada una elige su propio yarn: no se sabe cuál "
          "corre, así que no se corrió nada. Entra a esa carpeta con cd, y repite la orden.\n")

    def setUp(self):
        super().setUp()
        self.put("package.json", {"name": "a", "private": True, "workspaces": ["packages/*"]})
        self.put("packages/w/package.json", {"name": "w", "scripts": {"postinstall": "node w.js"}})
        self.put("otro/package.json", {"name": "otro", "scripts": {"postinstall": "node otro.js"}})
        self.put("otro/yarn.lock")

    def test_the_other_folder_is_reviewed(self):
        for version, lines in (("1.22.22", ("--cwd otro", "--cwd=otro install", "install --cwd otro")),
                               ("4.12.0", ("--cwd otro", "./otro", "otro/ add demo"))):
            self.install(version)
            for line in lines:
                with self.subTest(version=version, line=line):
                    said = self.yarn(line, code=1)
                    self.assertIn("es la primera vez que instalas en «otro»", said)
                    self.assertIn("node otro.js", said)
                    self.assertIn(f"cd {self.project / 'otro'} && mcg npm-guard confiar yarn", said)

    def test_folders_that_do_not_choose_the_same(self):
        self.bring_yarn("4.12.0", "otro")
        self.install("1.22.22")
        said = self.yarn("--cwd otro", code=1)
        self.assertIn("el proyecto trae su propio yarn", said)  # lo más cuidadoso es creer que corre ese
        os.chdir(self.project / "otro")
        self.assertEqual(self.yarn("--cwd ../packages/w add demo", code=2), self.NO)
        self.assertEqual(self.yarn("--cwd ..", code=2), self.NO)
        self.assertEqual(self.yarn("--cwd .. plugin import ./x.js", code=2), self.NO)  # esa no instala nada
        self.yarn("--cwd .", code=1)

    def test_order_that_another_yarn_reads_in_another_way(self):
        """Los dos leen lo mismo que se escribió: para yarn 4, --silent=add x corre el script x, y para yarn 1 agrega x."""
        self.install("4.12.0")
        self.put("otro/.yarnrc.yml", "yarnPath: y.cjs\n")
        self.put("otro/y.cjs", "x")  # puede ser cualquiera
        os.chdir(self.project / "otro")
        self.trust()
        os.chdir(self.project)
        self.assertEqual(self.yarn("--cwd otro x"), "")
        self.assertEqual(self.yarn("--cwd otro --silent=add x", code=2), "npm-guard: no se entiende «--silent» en esta orden, "
                         "así que no se corrió nada. Va sola, sin un valor.\n")
        self.assertIn("✓ demo@1.1.0", self.yarn("--cwd otro upgrade demo@1"))
        (self.project / "otro/.yarnrc.yml").unlink()
        self.bring_yarn("4.12.0", "otro")
        self.install("1.22.22")
        os.chdir(self.project / "otro")
        self.trust()
        self.assertEqual(self.yarn("--cwd .. upgrade demo@1", code=2), self.NO)

    def test_other_orders_look_at_both(self):
        self.bring_yarn("4.12.0", "otro")
        said = self.yarn("--cwd otro dev", code=1)
        self.assertIn(f"cd {self.project / 'otro'} && mcg npm-guard confiar yarn", said)
        os.chdir(self.project / "otro")
        self.assertIn(f"cd {self.project / 'otro'} && mcg npm-guard confiar yarn", self.yarn("--cwd .. dev", code=1))
        self.trust()
        self.assertEqual(self.yarn("--cwd .. dev"), "")
        os.chdir(self.project)
        self.assertEqual(self.yarn("--cwd otro dev"), "")

    def test_folder_after_a_link(self):
        """yarn quita los «..» de lo que se escribió, sin seguir los enlaces: enlace/../x es x, y no la que está junto a adonde
        lleva el enlace."""
        self.put("x/package.json", {"name": "x", "scripts": {"postinstall": "node x.js"}})
        for name in ("otro/x", "lejos/x"):
            self.put(f"{name}/package.json", {"name": "vacio"})
        (self.project / "otro/hondo").mkdir()
        (self.project / "lejos/a/hondo").mkdir(parents=True)
        (self.project / "enlace").symlink_to("otro/hondo")
        (self.project / "otro/hondo/mas").symlink_to(self.project / "lejos/a/hondo")
        for version, lines in (("1.22.22", ("--cwd enlace/../x", "install --cwd=enlace/mas/../../x")),
                               ("4.12.0", ("--cwd enlace/../x", "--cwd enlace ../x add demo", "enlace/mas/../../x",
                                           "--cwd enlace/mas ../../x add demo"))):
            self.install(version)
            for line in lines:
                with self.subTest(version=version, line=line):
                    said = self.yarn(line, code=1)
                    self.assertIn("es la primera vez que instalas en «x»", said)
                    self.assertIn("node x.js", said)
        self.bring_yarn("4.12.0", "x")
        self.assertEqual(yarn_own.run("yarn --cwd enlace/../x dev".split()), 3)
        self.assertIn(f"cd {self.project / 'x'} && mcg npm-guard confiar yarn", self.yarn("--cwd enlace/../x dev", code=1))
        self.assertEqual(yarn_own.run("yarn --cwd enlace/../otro/x dev".split()), PASSES)

    def test_folder_that_a_file_chooses(self):
        """No se sigue: siempre se pregunta."""
        (self.project / "enlace").symlink_to("otro/hondo")
        self.put(".yarnrc", '"--cwd" "enlace/../x"\n')
        for line in ("", "add demo"):
            self.assertIn("hace que yarn instale otra carpeta (--cwd): no se sabe qué corre", self.yarn(line, code=1))

    def test_folder_that_is_not_there(self):
        self.assertIn("no se encontró la carpeta «no-hay»", self.yarn("--cwd no-hay", code=1))


class OtherOrderTest(YarnCase):
    """Las que no instalan nada, como `yarn dev`. Solo se pregunta por el yarn que trae el proyecto y por sus complementos."""

    def setUp(self):
        super().setUp()
        self.install("4.12.0")
        self.put("package.json", {"name": "a", "scripts": {"postinstall": "node x.js", "dev": "vite"}})

    def quick(self, line, by="yarn"):
        """El programa que corre antes, y si hace falta la revisión."""
        env = {"HOME": str(self.home), "PATH": os.environ["PATH"]}
        done = subprocess.run([sys.executable, "-I", "-B", str(PROGRAM.parent / "yarn_own.py"), by, *line.split()], env=env,
                              capture_output=True, timeout=20, check=False)
        self.assertEqual((done.stdout, done.stderr), (b"", b""))
        return done.returncode

    def test_ordinary_project(self):
        self.put(".yarnrc.yml", "nodeLinker: node-modules\n")
        for version in ("4.12.0", "1.22.22", "x"):
            self.install(version)
            for line in ("dev", "run dev --cwd x --rara", "node x.js", "workspace no-hay dev",
                         "init -y" if version[0] == "1" else "dev"):
                with self.subTest(version=version, line=line):
                    self.assertEqual((self.quick(line), self.yarn(line)), (PASSES, ""))
        self.assertEqual((self.asked, self.batches), ([], []))

    def test_check_of_yarn_1(self):
        """Compara también si se instaló sin scripts, que es como lo hace instalar npm-guard."""
        for version, line, wanted in (("1.22.22", "check --integrity", 5), ("1.22.22", "--cwd x check", 5),
                                      ("1.22.22", "run check", PASSES), ("4.12.0", "check", PASSES), ("x", "check", PASSES)):
            self.install(version)
            with self.subTest(version=version, line=line):
                self.assertEqual(self.quick(line), wanted)

    def test_own_yarn(self):
        self.bring_yarn()
        for line in ("dev", "run dev --rara", "--version", "why demo"):
            with self.subTest(line=line):
                self.assertEqual(self.quick(line), 3)
                said = self.yarn(line, code=1)
                self.assertIn("el proyecto trae su propio yarn: ese programa corre con cada orden", said)
                self.assertIn(f"cd {self.project} && mcg npm-guard confiar yarn", said)
        self.answer = "s"
        said = self.yarn("dev")
        self.assertIn("  [s] Confío, seguir\n", said)
        self.assertNotIn("[c]", said)
        self.answer = None
        self.assertEqual((self.quick("dev"), self.yarn("dev")), (PASSES, ""))
        self.put("package.json", {"name": "a", "scripts": {"postinstall": "node otro.js"}})
        self.assertEqual((self.quick("dev"), self.yarn("dev")), (PASSES, ""))  # eso solo corre al instalar
        self.assertIn("hay algo que no viste", self.yarn("", code=1))
        self.put(".yarn/releases/yarn-4.12.0.cjs", "// otro")
        self.assertEqual(self.quick("dev"), 3)
        self.assertIn("hay algo que no viste", self.yarn("dev", code=1))

    def test_order_that_installs_nothing_does_not_speak_of_installing(self):
        for version in ("1.22.22", "4.12.0"):
            self.install(version)
            self.bring_yarn(version)
            for line in ("dev", "--cwd . run dev", "node x.js"):
                with self.subTest(version=version, line=line):
                    said = self.guard("yarn", "--words", "--", *line.split(), code=1)
                    self.assertIn("npm-guard: es la primera vez que usas yarn en «proyecto»\n", said)
                    self.assertIn("npm-guard: no se corrió nada: falta que una persona lo apruebe. Si eres un agente, no lo "
                                  "apruebes tú: pídele a la persona que lo mire y corra esto en su Terminal: "
                                  f"cd {self.project} && mcg npm-guard confiar yarn\nnpm-guard: orden cancelada.\n", said)
                    for text in ("instalas", "no se instaló nada", "instalación cancelada"):
                        self.assertNotIn(text, said)
            self.answer = "n"
            self.assertTrue(self.yarn("dev", code=1).endswith("npm-guard: orden cancelada.\n"))
            self.answer = KeyboardInterrupt
            self.assertTrue(self.yarn("dev", code=1).endswith("npm-guard: orden cancelada.\n"))
            self.answer = None
            for line in ("", "add demo", "remove x"):
                with self.subTest(version=version, line=line):
                    said = self.yarn(line, code=1)
                    self.assertIn("es la primera vez que instalas en «proyecto»", said)
                    self.assertIn("no se instaló nada: falta", said)
                    self.assertTrue(said.endswith("npm-guard: instalación cancelada.\n"))
        with mock.patch.object(yarn_own, "Runs", side_effect=ValueError):
            said = self.yarn("dev", code=1)
        self.assertEqual(said, "npm-guard: la revisión falló (ValueError). Un proyecto normal no la hace fallar: pide ayuda "
                               "antes de seguir.\nnpm-guard: orden cancelada.\n")

    def test_plugins(self):
        self.put(".yarnrc.yml", "plugins:\n  - .yarn/plugins/x.cjs\n")
        self.put(".yarn/plugins/x.cjs", "// x")
        self.assertEqual(self.quick("dev"), 3)
        self.assertIn("complementos de yarn, que corren con cada orden", self.yarn("dev", code=1))
        self.assertIn("complementos de yarn", self.yarn("dlx demo", code=1))
        self.trust()
        self.assertEqual((self.quick("dev"), self.yarn("dev")), (PASSES, ""))
        self.assertIn("✓ demo@1.1.0", self.yarn("dlx demo"))

    def test_project_without_a_package(self):
        """Basta con el archivo de yarn: elige qué corre."""
        (self.project / "package.json").unlink()
        self.bring_yarn()
        self.assertEqual(self.quick("dev"), 3)
        self.assertIn(f"cd {self.project} && mcg npm-guard confiar yarn", self.yarn("dev", code=1))
        self.trust()
        self.assertEqual((self.quick("dev"), self.yarn("dev")), (PASSES, ""))

    def test_program_that_runs_as_soon_as_it_arrives(self):
        """En rojo, cada vez, y un agente no puede seguir: no se puede revisar antes."""
        does = "yarn descarga ese {} y lo corre en el acto, y no se puede revisar antes"
        for version in ("2.4.3", "3.8.7", "4.12.0", "x"):
            self.install(version)
            for line, shown, text in (
                ("plugin import https://a.example/x.js", "https://a.example/x.js", does.format("complemento")),
                ("plugin import https://ana:CLAVE@a.example/x.js", "https://@a.example/x.js", does.format("complemento")),
                ("plugin import --checksum ./x.js", "./x.js",
                 "yarn corre ese complemento en el acto, y no se puede revisar antes"),
                ("plugin import from sources --repository https://a.example/y x", "https://a.example/y",
                 does.format("complemento")),
                ("set version from sources --repository=https://a.example/y", "https://a.example/y", does.format("programa")),
                ("set version from sources --repository /tmp/y", "/tmp/y",
                 "yarn corre ese programa en el acto, y no se puede revisar antes"),
                # Esa carpeta puede tener ya una copia de otro origen, y yarn usa la que haya
                ("plugin import from sources --path ../y x", "../y",
                 "yarn corre ese complemento en el acto, y no se puede revisar antes"),
                ("set version from sources --path=y", "./y",
                 "yarn corre ese programa en el acto, y no se puede revisar antes"),
                # Un número es un cambio que cualquiera le propone a yarn
                ("set version from sources --branch 1234", "--branch 1234", does.format("programa")),
                ("plugin import from sources x --branch=1234", "--branch 1234", does.format("complemento")),
                ("set version from sources --plugin ../y", "--plugin ../y", does.format("programa")),
            ):
                with self.subTest(version=version, line=line):
                    self.assertEqual(self.quick(line), 3)
                    block = f"npm-guard: esta orden le cambia el código a yarn\n  ✗ {shown}\n      {text}\n"
                    for _ in range(2):
                        self.answer = None
                        self.assertEqual(self.yarn(line, code=1), (
                            f"{block}npm-guard: bloqueado: corre un programa que no se puede revisar. Si eres un agente, no "
                            "sigas: muéstrale esto a la persona.\nnpm-guard: orden cancelada.\n"))
                        self.assertEqual(len(self.asked), 1)
                        for answer, code in (("s", 1), ("", 1), ("instalar", WAITS + EXPLAINS * (version == "2.4.3"))):
                            self.answer = answer
                            self.assertEqual(self.yarn(line, code=code), block + "npm-guard: orden cancelada.\n" * (code == 1))
            self.answer = None
            said = self.yarn("set version from sources --path /tmp/y --repository https://a.example/y", code=1)
            self.assertIn("  ✗ /tmp/y\n", said)
            self.assertIn("  ✗ https://a.example/y\n", said)
            for line in ("plugin import typescript", "plugin import @yarnpkg/plugin-exec", "plugin list",
                         "plugin import from sources x", "set version from sources", "set version ./x.js"):
                with self.subTest(version=version, line=line):
                    self.assertEqual(self.guard("yarn", "--words", "--", *line.split(),
                                                code=WAITS + EXPLAINS * (version == "2.4.3")), "")
        self.install("1.22.22")  # ahí es un script
        self.assertEqual(self.yarn("plugin import ./x.js"), "")

    def test_yarn_of_a_member(self):
        """yarn 1 abre otro en cada carpeta del área de trabajo."""
        self.install("1.22.22")
        self.put("package.json", {"name": "a", "private": True, "workspaces": ["packages/*"]})
        self.put("packages/w/package.json", {"name": "w"})
        self.bring_yarn("1.22.0", "packages/w")
        for line in ("workspace w dev", "workspaces run dev"):
            with self.subTest(line=line):
                self.assertEqual(self.quick(line), 3)
                self.assertIn(f"cd {self.project / 'packages/w'} && mcg npm-guard confiar yarn", self.yarn(line, code=1))
        self.assertEqual(self.quick("dev"), PASSES)

    def test_yarn_1_that_makes_a_project_with_the_newest(self):
        self.install("1.22.22")
        (self.project / "package.json").unlink()
        self.assertEqual(self.yarn("init -y"), "")
        self.assertNotIn("primera vez", self.yarn("init -2"))
        self.put(".yarnrc.yml", "initFields:\n  scripts:\n    postinstall: node x.js\n")
        self.assertEqual(self.yarn("init -y"), "")
        text = "agrega scripts o paquetes al proyecto que hace «yarn init»"
        self.assertIn(text, self.yarn("init -2", code=1))
        self.put(".yarnrc.yml", "plugins:\n  - .yarn/plugins/x.cjs\n")
        self.put(".yarn/plugins/x.cjs", "// x")
        self.assertIn("complementos de yarn", self.yarn("init -2", code=1))
        self.put(".yarnrc.yml", "initFields:\n  scripts:\n    postinstall: node x.js\n")
        self.install("4.12.0")
        self.assertIn(text, self.yarn("init", code=1))
        self.install("3.8.7")
        self.assertEqual(self.yarn("init"), "")

    def test_order_that_installs_is_not_for_the_quick_one(self):
        for version, line, code in (("4.12.0", "--cwd . add demo", 3), ("4.12.0", "version", 3), ("1.22.22", "version", PASSES),
                                    ("1.22.22", "global add demo", 3), ("1.22.22", "global list", PASSES),
                                    ("4.12.0", "init", 3),
                                    ("4.12.0", "workspaces foreach -A add demo", 3), ("1.22.22", "--mutex file dev", PASSES),
                                    ("4.12.0", "workspaces foreach -A run dev", PASSES), ("1.22.22", "--registry", 3)):
            self.install(version)
            with self.subTest(version=version, line=line):
                self.assertEqual(self.quick(line), code)

    def test_yarn_2_that_does_not_know_the_wait(self):
        """Se detiene con cualquier orden. La Terminal lo explica después de su error, y para eso hay que saber cuál es."""
        self.install("2.4.3")
        self.assertEqual(self.quick("dev"), 4)
        self.yarn("dev", code=WAITS + EXPLAINS)
        self.put("package.json", {"name": "a"})
        self.trust()
        for line in ("remove demo", "add demo"):
            self.yarn(line, code=WAITS + EXPLAINS)
        self.yarn("remove demo --no-time-gate", code=WAITS + EXPLAINS + DROPS)
        self.write(self.home / ".yarnrc.yml", "enableScripts: false\n")
        self.assertEqual(self.quick("dev"), PASSES)
        self.yarn("dev")
        self.write(self.home / ".yarnrc.yml", GUARDED)
        self.install("3.8.7")
        self.assertEqual(self.quick("dev"), PASSES)
        self.bring_yarn("2.4.3")
        self.trust()
        self.assertEqual(self.quick("dev"), 4)

    def test_failure_asks_for_the_whole_review(self):
        for error in (ValueError, RecursionError, OSError):
            with mock.patch.object(yarn_own, "Runs", side_effect=error):
                self.assertEqual(yarn_own.run(["yarn", "dev"]), 3)


class StateTest(YarnCase):
    """Lo que usa «mcg npm-guard estado»."""

    def state(self):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            self.assertEqual(npm_guard.run(["--setup", "yarn"]), 0)
        return said.getvalue().splitlines()

    def test_yarn_of_the_mac(self):
        everything = "corre los scripts de todos los paquetes"
        for version, person, wanted in (
            ("1.22.22", GUARDED, "yarn 1.22: edad mínima: 7 días (scripts de dependencias bloqueados)"),
            ("3.8.7", GUARDED, f"yarn 3.8: edad mínima: ninguna, porque {OLD_3} (scripts de dependencias bloqueados)"),
            ("4.12.0", GUARDED, "yarn 4.12: edad mínima: 7 días (scripts de dependencias bloqueados)"),
            ("4.12.0", "", f"yarn 4.12: edad mínima: ninguna ({everything})"),
            ("4.14.0", "", "yarn 4.14: edad mínima: ninguna (scripts de dependencias bloqueados)"),
            ("x", GUARDED, "yarn: no se sabe qué yarn va a correr: no se sabe qué versión es ~/bin/yarn"),
        ):
            self.install(version)
            self.write(self.home / ".yarnrc.yml", person)
            with self.subTest(version=version, person=person):
                self.assertEqual(self.state(), [wanted])
        self.install("1.22.22")
        self.write(self.home / ".npmrc", "allow-scripts=esbuild\n")
        self.assertEqual(self.state(), ["yarn 1.22: edad mínima: 7 días (scripts de dependencias bloqueados por defecto)"])

    def test_what_changes_here(self):
        self.install("4.12.0")
        first = "yarn 4.12: edad mínima: 7 días (scripts de dependencias bloqueados)"
        self.put(".yarnrc.yml", "npmMinimalAgeGate: 0\n")
        said = self.state()
        self.assertEqual(said[0], first)
        self.assertIn("cambia la espera antes de instalar una versión nueva: de 7 días a ninguna", said[1])
        self.bring_yarn("4.9.0")
        said = self.state()
        self.assertEqual(said[:2], [first, "corre el yarn que trae el proyecto"])
        self.assertTrue(said[2].startswith("yarn no va a esperar antes de instalar una versión nueva: "), said)
        (self.project / ".yarnrc.yml").unlink()
        self.assertEqual(self.state(), [first])

    def test_manager_of_the_folder(self):
        self.put("package.json", {"name": "a", "scripts": {"postinstall": "node x.js"}})
        self.put("yarn.lock")
        self.assertIn("mcg npm-guard confiar yarn", self.guard("auto", "--project", "--trust", code=1))


class WholeYarnTest(unittest.TestCase):
    """Desde lo que se escribe en la Terminal hasta lo que corre yarn, que es simulado, como la red."""

    whole = test_npm_guard.WholeOrderTest  # sin heredarla: correría otra vez sus pruebas
    write, script, vulns, order, package = whole.write, whole.script, whole.vulns, whole.order, whole.package

    def setUp(self):
        self.whole.setUp(self)
        (self.project / "package-lock.json").unlink()
        self.write(self.home / ".yarnrc.yml", GUARDED)
        self.install("4.12.0")
        text = (self.home / "bin/python").read_text()
        # El filtro y lo que corre los scripts son los de verdad: sin paquetes, no usan la red
        self.script("python", 'case $3 in */filter.py|*/yarn_scripts.py) exec /usr/bin/python3 "$@" ;; esac\n' + text)
        # Con un node que es un script, como el de asdf, no hay filtro. Lo hay si no se encuentra ninguno
        self.script("node", '[ "$1" != -p ] || { echo "$0"; exit; }\necho "corre node $*"')

    def install(self, version):
        place = self.home / "lib/node_modules/yarn"
        self.write(place / "package.json", json.dumps({"name": "yarn", "version": version}))
        self.write(place / "bin/yarn.js", '#!/bin/sh\neval "${DOES-}"\nend=\n'
                   '[ "$1 $2" != "--registry ${YARN_REGISTRY-}" ] || { shift 2; end=" con el filtro"; }\n'
                   '[ "$1" != --non-interactive ] || { shift; end="$end, sin preguntar"; }\n'
                   'echo "corre yarn $*${YARN_IGNORE_SCRIPTS+ sin scripts}${YARN_NPM_MINIMAL_AGE_GATE+ sin espera}$end"\n'
                   'exit ${EXIT:-0}\n')
        (place / "bin/yarn.js").chmod(0o755)
        for name in ("yarn", "yarnpkg"):
            if not (self.home / "bin" / name).is_symlink():
                (self.home / "bin" / name).symlink_to("../lib/node_modules/yarn/bin/yarn.js")

    def test_yes_installs_and_is_remembered(self):
        self.write(self.project / "node_modules/.yarn-integrity", "{}")  # yarn 1 lo deja siempre, salvo con Plug'n'Play
        runs = "npm-guard: corre el script «preinstall» del proyecto: node 1.22.22.js\ncorre node 1.22.22.js\n"
        for version, end, runs in (("1.22.22", " sin scripts", runs), ("4.12.0", "", "")):
            self.install(version)
            self.package(f"node {version}.js")
            said, code = self.order("yarn", b"s\n")
            self.assertIn(f"preinstall → node {version}.js", said)
            self.assertIn(f"corre yarn {end}\r\n", said)
            self.assertEqual(code, 0)
            self.assertEqual(self.order("yarn; EXIT=3 yarnpkg install"), (
                f"  ✓ no pide paquetes\n{runs}corre yarn {end}\n  ✓ no pide paquetes\n{runs}corre yarn install{end}\n", 3))

    def test_scripts_of_yarn_1(self):
        self.install("1.22.22")
        self.write(self.project / "node_modules/.yarn-integrity", "{}")  # yarn 1 lo deja siempre, salvo con Plug'n'Play
        scripts = {name: f"node {name}.js" for name in ("preinstall", "postinstall", "prepare")}
        self.write(self.project / "package.json", json.dumps({"scripts": {**scripts, "install": "sh x.sh"}}))
        self.write(self.project / "x.sh", "echo corre x\nexit ${FALLA:-0}\n")
        self.order("mcg npm-guard confiar yarn", b"s\n")
        end = " sin scripts"
        ran = {name: f"npm-guard: corre el script «{name}» del proyecto: node {name}.js\ncorre node {name}.js\n"
               for name in scripts}
        ran["install"] = "npm-guard: corre el script «install» del proyecto: sh x.sh\ncorre x\n"
        start = f"  ✓ no pide paquetes\n{ran['preinstall']}corre yarn "
        self.assertEqual(self.order("yarn"), (
            f"{start}{end}\n{ran['install']}{ran['postinstall']}{ran['prepare']}", 0))
        self.assertEqual(self.order("yarn --production"), (
            f"{start}--production{end}\n{ran['install']}{ran['postinstall']}", 0))
        self.assertEqual(self.order("FALLA=6 yarn"), (
            f"{start}{end}\n{ran['install']}npm-guard: el script «install» del proyecto terminó con el código 6. No corrieron "
            "los que siguen: postinstall, prepare.\n", 6))
        self.assertEqual(self.order("yarn --ignore-scripts"), (
            f"  ✓ no pide paquetes\ncorre yarn --ignore-scripts{end}\n", 0))
        self.assertEqual(self.order("NPM_GUARD=off yarn"), ("corre yarn \n", 0))
        self.write(self.project / "x.sh", "echo corre x\necho : >> x.sh\n")
        self.assertIn("cuando confiaste en él", self.order("yarn", b"s\n")[0])
        self.assertIn("cuando confiaste en él", self.order("yarn")[0])  # se cambió después de yarn: no fue él

    def test_without_the_code_of_the_project(self):
        (self.home / "bin/node").unlink()
        self.assertIn("corre yarn install --mode=skip-build\r\n", self.order("yarn install", b"c\n")[0])
        self.install("1.22.22")
        self.assertIn("corre yarn install sin scripts con el filtro, sin preguntar\r\n", self.order("yarn install", b"c\n")[0])
        self.install("2.4.3")
        self.assertIn("corre yarn install --skip-builds\r\n", self.order("yarn install", b"c\n")[0])
        self.install("2.3.1")
        self.assertNotIn("[c]", self.order("yarn install", b"c\n")[0])

    def test_enter_cancels(self):
        self.assertNotIn("corre yarn", self.order("yarn", b"\n")[0])

    def test_an_agent_cannot_approve_and_a_person_can(self):
        self.write(self.project / ".yarnrc.yml", "yarnPath: .yarn/releases/yarn-4.9.0.cjs\n")
        self.write(self.project / ".yarn/releases/yarn-4.9.0.cjs", "")
        for order in ("yarn", "yarn dev", "yarn --version", "yarnpkg run dev"):
            said, code = self.order(order)
            self.assertIn(f"cd {self.project} && mcg npm-guard confiar yarn\n", said)
            self.assertEqual(("corre yarn" in said, code), (False, 1))
        said, code = self.order("mcg npm-guard confiar", b"s\n")
        self.assertIn("npm-guard: listo, ya puedes instalar en «prueba-tecnica»", said)
        self.assertEqual(self.order("yarn; EXIT=5 yarn dev --cwd x"), (
            "  ✓ no pide paquetes\ncorre yarn \ncorre yarn dev --cwd x\n", 5))

    def test_yarn_1_behind_the_filter(self):
        """Las dos piezas de verdad: la revisión dice cómo abrirlo, yarn 1 le pregunta a él, y al final no queda nada."""
        self.install("1.22.22")
        (self.home / "bin/node").unlink()
        self.write(self.project / "package.json", "{}")
        self.write(self.home / "ca.pem", "esto no es un certificado")
        self.order("mcg npm-guard confiar yarn", b"s\n")
        asks = "/usr/bin/curl -s --noproxy '' $YARN_REGISTRY/-/ping; echo; echo ${YARN_REGISTRY##*:} > ~/puerto"
        for line, wanted in (("yarn", "corre yarn  sin scripts con el filtro, sin preguntar\n"),
                             ("NO_PROXY=x yarnpkg install", "corre yarn install sin scripts con el filtro, sin preguntar\n")):
            with self.subTest(line=line):
                said, code = self.order(f"DOES={shlex.quote(asks)} {line}")
                self.assertIn('{"error": "npm-guard: este registro solo contesta por un paquete"}\n' + wanted, said)
                self.assertEqual(code, 0)
                port = (self.home / "puerto").read_text().strip()
                self.assertEqual(self.order(f"/usr/bin/curl -s 127.0.0.1:{port}")[1], 7)  # ya nadie contesta
        self.assertEqual(self.order("EXIT=3 yarn")[1], 3)
        self.write(self.home / ".npmrc", "cafile=~/ca.pem\n")
        said, code = self.order("yarn")
        self.assertTrue(said.endswith("npm-guard: el filtro de yarn no pudo leer los certificados\n"
                                      "npm-guard: sin ese filtro no hay espera, así que yarn no se corre.\n"), said)
        self.assertEqual(code, 1)

    def test_order_that_installs_nothing_says_nothing(self):
        for version in ("1.22.22", "4.12.0"):
            self.install(version)
            for files in ({}, {".yarnrc.yml": "nodeLinker: node-modules\n"}, {".yarnrc": "save-prefix \"\"\n"}):
                for name, text in files.items():
                    self.write(self.project / name, text)
                self.assertEqual(self.order("EXIT=4 yarn dev"), ("corre yarn dev\n", 4))
        self.assertFalse((self.home / "pedidos").exists())

    def test_way_out_of_the_wait(self):
        self.order("mcg npm-guard confiar yarn", b"s\n")
        for version, wanted in (("4.12.0", "corre yarn remove x sin espera\n"), ("4.9.0", "corre yarn remove x\n")):
            self.install(version)
            self.assertTrue(self.order("yarn remove x --no-time-gate")[0].endswith(wanted))

    def test_what_yarn_keeps_in_the_project(self):
        """yarn 3 guarda ahí lo que descarga, y eso no vuelve a preguntar. Lo que cambia otro mientras corre, sí."""
        # Si las pruebas corren en segundo plano, Ctrl-C llega ignorado, y tampoco terminaría a yarn
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))
        self.install("3.8.7")
        self.package("node x.js")
        self.write(self.project / "x.js", "uno")
        self.write(self.project / ".yarn/cache/a.zip", "uno")
        self.assertIn("corre yarn \r\n", self.order("yarn", b"s\n")[0])
        said, code = self.order("DOES='echo 1 > .yarn/cache/b.zip' yarn remove x; yarn; "
                                "DOES='echo 2 > .yarn/cache/c.zip' yarnpkg; "
                                "DOES='echo 3 > .yarn/cache/d.zip; exit 7' yarn remove x")
        self.assertEqual((said.count("corre yarn"), "instalación cancelada" in said, code), (3, False, 7), said)
        said, code = self.order("yarn")  # la última falló, y lo que dejó no se guardó
        self.assertIn("hay algo que no viste cuando confiaste en él", said)
        self.assertEqual(("corre yarn" in said, code), (False, 1))
        for does in ("echo x > .yarn/cache/e.zip; echo dos > x.js", "echo x > .yarn/cache/f.zip; kill -INT $$",
                     "mkdir .yarn/plugins; echo x > .yarn/plugins/p.cjs; echo plugins: [.yarn/plugins/p.cjs] > .yarnrc.yml"):
            with self.subTest(does=does):
                self.assertIn("corre yarn", self.order("yarn", b"s\n")[0])
                self.order(f"DOES={shlex.quote(does)} yarn")
                said, code = self.order("yarn")
                self.assertEqual(("no viste" in said, "corre yarn" in said, code), (True, False, 1), said)

    def test_two_orders_of_yarn_at_the_same_time(self):
        self.install("3.8.7")
        self.write(self.project / ".yarn/cache/a.zip", "uno")
        self.order("yarn", b"s\n")
        said, _ = self.order("DOES='sleep 1; echo 1 > .yarn/cache/b.zip' yarn & "
                             "DOES='sleep 1; echo 2 > .yarn/cache/c.zip' yarn; wait")
        self.assertEqual(said.count("corre yarn"), 2)
        self.assertEqual(self.order("yarn")[1], 0)
        self.assertEqual(list((self.home / "Library/Application Support/MacCodeGuard").glob("*.tmp")), [])

    def test_coming_back_that_takes_too_long(self):
        """La orden ya terminó: sale igual, y la próxima pregunta."""
        self.install("3.8.7")
        self.write(self.project / ".yarn/cache/a.zip", "uno")
        self.order("yarn", b"s\n")
        program = self.guard / "npm-guard/yarn_after.py"
        text = program.read_text()
        self.assertIn("MAX_LOOKING = 5 ", text)
        program.write_text(text.replace("MAX_LOOKING = 5 ", "MAX_LOOKING = 1 ").replace(
            "\nif __name__", "\ncome_back = lambda *_: __import__('time').sleep(30)\n\nif __name__"))
        self.write(self.guard / "etc/python", "/usr/bin/python3")
        before = time.monotonic()
        said, code = self.order("DOES='echo 1 > .yarn/cache/b.zip' yarn remove x")
        self.assertEqual((said.endswith("corre yarn remove x\n"), code), (True, 0), said)
        self.assertLess(time.monotonic() - before, 15)
        self.assertEqual(self.order("yarn")[1], 1)

    def test_yarn_2_that_stops(self):
        self.install("2.4.3")
        self.write(self.project / ".yarnrc.yml", "nodeLinker: node-modules\n")
        said, code = self.order("EXIT=1 yarn dev")
        self.assertTrue(said.startswith(
            "corre yarn dev\nnpm-guard: yarn 2 se detiene si encuentra una opción que no conoce"), said)
        self.assertEqual(code, 1)

    def test_files_that_take_too_long(self):
        self.write(self.guard / "etc/python", "/usr/bin/python3")
        for name, limit in (("npm-guard", 60), ("yarn_own", 20)):
            program = self.guard / f"npm-guard/{name}.py"
            text = program.read_text()
            self.assertIn(f"MAX_LOOKING = {limit} ", text)
            program.write_text(text.replace(f"MAX_LOOKING = {limit} ", "MAX_LOOKING = 1 "))
        file = self.guard / "npm-guard/yarn_run.py"
        text = file.read_text()
        self.assertIn("def run_of(where: Where) -> Run:\n", text)
        file.write_text(text + "\nrun_of = lambda *_, **__: __import__('time').sleep(30)\n")
        self.write(self.project / ".yarnrc", "")
        for order in ("yarn", "yarn dev"):
            said, code = self.order(order)
            self.assertIn("tarda demasiado", said)
            self.assertEqual(("corre yarn" in said, code), (False, 1))


class Screen(io.StringIO):
    def isatty(self):
        return True


class ScriptsOfYarn1Test(YarnCase):
    """yarn 1 no corre ninguno: los corre npm-guard, con lo que se le dice a npm-guard.zsh."""

    def setUp(self):
        super().setUp()
        self.put("package.json", {"name": "a", "workspaces": ["packages/*"]})
        self.put("packages/w/package.json", {"name": "w", "scripts": {"preinstall": "node w.js"}})
        self.trust()

    def told(self, folder, order, *options, by="", linked=""):
        return ["--folder", json.dumps(str(folder)), "--order", order, "--linked", linked, "--yarn", "1.22", "--by", by,
                *options]

    def test_what_has_to_run(self):
        globals_ = self.home / ".config/yarn/global"
        member = self.project / "packages/w"
        for line, wanted in (
            ("", self.told(self.project, "install")), ("add demo -W", self.told(self.project, "add")),
            ("remove demo", self.told(self.project, "remove")), ("upgrade", self.told(self.project, "upgrade")),
            ("install --frozen-lockfile", self.told(self.project, "install")),
            ("install --production", self.told(self.project, "install", "--production")),
            ("install --prod=false", self.told(self.project, "install")),
            ("--cwd packages/w", self.told(member, "install", "--preinstall")),
            ("workspace w add demo", self.told(member, "add", "--preinstall")),
            ("workspace w remove demo", self.told(member, "remove")),
            ("install --modules-folder x", self.told(self.project, "install", "--moved")),
            ("global add demo", self.told(globals_, "global", "--without-project")),
            ("global remove demo", self.told(globals_, "global", "--without-project", "--removed")),
        ):
            with self.subTest(line=line):
                self.yarn(line)
                self.assertEqual(self.scripts, wanted)
        self.registry["create-demo"] = package()
        self.yarn("create demo app")
        self.assertEqual(self.scripts, self.told(globals_, "create", "--without-project"))
        for line in ("dev", "why demo", "--version", "init", "global list"):
            with self.subTest(line=line):
                self.yarn(line)
                self.assertEqual(self.scripts, [])

    def test_what_was_there(self):
        """Con qué se sabe después si yarn volvió a enlazar todo."""
        self.put("node_modules/.yarn-integrity", "{}")
        self.yarn("--cwd packages/w")
        self.assertEqual(self.scripts, self.told(self.project / "packages/w", "install", "--preinstall",
                                                 linked=yarn_run.linked_at(str(self.project))))
        self.assertRegex(yarn_run.linked_at(str(self.project)), r"\A\d+-\d+\Z")

    def test_production(self):
        for name, text, more, wanted in (
            (".yarnrc", "production true\n", {}, True), (".npmrc", "production=true\n", {}, True),
            (".npmrc", "production=false\n", {}, False), (".yarnrc", '"--install.production" true\n', {}, True),
            (".npmrc", "", {"NODE_ENV": "production"}, True), (".npmrc", "", {"NODE_ENV": "test"}, False),
            (".npmrc", "", {"NODE_ENV": "production", "YARN_PRODUCTION": "false"}, False),
            (".npmrc", "", {"NODE_ENV": "production", "NPM_CONFIG_PRODUCTION": "false"}, False),
        ):
            with self.subTest(text=text, more=more), mock.patch.dict(os.environ, more):
                self.put(name, text)
                self.trust()
                self.yarn("install")
                self.assertEqual("--production" in self.scripts, wanted)
                (self.project / name).unlink()

    def test_force(self):
        """yarn corre entonces otra vez los de todos."""
        self.trust()
        for line, wanted in (("install", False), ("install --force", True), ("--force", True), ("add demo --force", True),
                             ("install --no-force", False), ("global add demo --force", True)):
            with self.subTest(line=line):
                self.yarn(line)
                self.assertEqual("--force" in self.scripts, wanted)
        for name, text, wanted in ((".yarnrc", "force true\n", True), (".npmrc", "force=true\n", True),
                                   (".npmrc", "force=false\n", False), (".yarnrc", '"--install.force" true\n', True)):
            with self.subTest(text=text):
                self.put(name, text)
                self.trust()
                self.yarn("install")
                self.assertEqual("--force" in self.scripts, wanted)
                (self.project / name).unlink()

    def test_folder_that_is_not_known(self):
        """yarn tampoco corre ahí ninguno, y al final se dice."""
        self.write(self.home / ".yarnrc", '"--cwd" "/otra"\n')
        self.trust()
        self.answer = "s"
        self.yarn("install")
        self.assertEqual(self.scripts, self.told(self.project, "install", "--lost"))
        self.write(self.home / ".yarnrc", 'global-folder "/otra"\n')
        self.yarn("global add demo")
        self.assertEqual(self.scripts[-2:], ["--without-project", "--lost"])

    def test_without_any(self):
        """La persona no quiere ninguno, y npm-guard tampoco corre los que ella permitió."""
        self.write(self.home / ".npmrc", "allow-scripts=demo\n")
        for text in ("ignore-scripts true\n", '"--install.ignore-scripts" true\n'):
            self.write(self.home / ".yarnrc", text)
            self.yarn("", WAITS + SILENT)
            self.assertEqual(self.scripts, [])
        (self.home / ".yarnrc").unlink()
        for line in ("install --ignore-scripts", "global add demo --ignore-scripts"):  # yarn 1 pierde la del segundo
            self.yarn(line, WAITS + SILENT)
            self.assertEqual(self.scripts, [])

    def test_yarn_of_the_project(self):
        """No es seguro que sea el 1, y uno más nuevo se detiene con esa variable: corre los de todos, y se dice."""
        self.put("package.json", {"name": "a", "dependencies": {"demo": "^1"}})
        self.put(".yarnrc", 'yarn-path "./yarn-1.22.22.js"\n')
        self.put("yarn-1.22.22.js")
        self.trust()
        self.assertIn("  · yarn 1 corre los scripts de todos los paquetes que instala\n", self.yarn(""))
        self.assertEqual(self.scripts, [])

    def test_package_with_scripts(self):
        self.registry["demo"] = package(scripts={"postinstall": "node x.js"})
        hint = " yarn no lo va a correr. Para permitirlo: mcg npm-guard permitir demo"
        for line in ("add demo", "global add demo"):
            self.assertIn(f"ejecuta código al instalarse: postinstall: node x.js.{hint}\n", self.yarn(line))
        self.assertIn("node x.js. yarn no lo va a correr.\n", self.yarn("add demo --ignore-scripts", WAITS + SILENT))
        self.registry["create-demo"] = self.registry["demo"]
        said = self.yarn("create demo")
        self.assertIn("node x.js. yarn no lo va a correr.\n", said)
        self.assertNotIn("permitir", said)
        self.write(self.home / ".npmrc", "allow-scripts=demo\n")
        self.assertIn("tiene scripts de instalación y está en tu lista de permitidos (postinstall: node x.js)",
                      self.yarn("add demo"))

    def test_without_the_code_of_a_package(self):
        """«c» sirve también si el proyecto no trae código y sí hay un paquete permitido."""
        self.put("package.json", {"name": "a", "dependencies": {"demo": "^1"}})
        self.put("packages/w/package.json", {"name": "w"})
        self.put("yarn.lock", '# yarn lockfile v1\n\n\ndemo@^1:\n  version "1.1.0"\n  resolved '
                 '"https://registry.yarnpkg.com/demo/-/demo-1.1.0.tgz#0000000000000000000000000000000000000000"\n')
        shutil.rmtree(self.home / "Library/Application Support/MacCodeGuard")  # pregunta porque es la primera vez
        self.answer = "c"
        choice = "  [c] Instalar sin correr código del proyecto ni de los paquetes\n"
        self.assertNotIn(choice, self.yarn("", 1))
        self.write(self.home / ".npmrc", "allow-scripts=demo\n")
        self.assertIn(choice, self.yarn("", WAITS + SILENT))
        self.assertEqual(self.scripts, [])
        (self.home / ".npmrc").unlink()
        self.registry["otro"] = package(scripts={"postinstall": "x"})
        self.write(self.home / ".npmrc", "allow-scripts=otro\n")
        self.assertIn(choice, self.yarn("add otro", WAITS + SILENT))
        self.assertNotIn(choice, self.yarn("add otro --ignore-scripts", 1))
        self.assertNotIn(choice, self.yarn("remove otro", 1))
        self.install("3.8.7")
        self.write(self.home / ".yarnrc.yml", "")
        self.assertIn(choice, self.yarn("", WAITS + SKIPS))

    def test_question_of_yarn(self):
        """`global` y `create` pierden la opción de no preguntar, y la pregunta de yarn no dice que es por la espera."""
        text = "npm-guard: si yarn pregunta por otra versión, puede ser porque la que busca tiene menos de 7 días.\n"
        self.registry["create-demo"] = package()
        for line, wanted in (("global add demo", True), ("create demo", True), ("add demo -W", False), ("", False),
                             ("global add demo --no-time-gate", False), ("global remove demo", False)):
            for is_terminal in (True, False):
                with self.subTest(line=line, is_terminal=is_terminal), \
                        mock.patch.object(io, "StringIO", Screen if is_terminal else io.StringIO):
                    self.assertEqual(text in self.yarn(line, WAITS + DROPS * ("gate" in line)), wanted and is_terminal)


class CorepackTest(YarnCase):
    """`corepack yarn`, `corepack use` y `corepack up`. En la Mac hay otro yarn, el 1."""

    def setUp(self):
        super().setUp()
        self.corepack()

    def test_version_of_the_order(self):
        """Se revisa con la que se escribió, y no con la del proyecto ni la de la Mac."""
        self.put("package.json", {"name": "a", "packageManager": "yarn@3.8.7"})
        self.trust()
        self.answer = None
        for by, why in (("", ""), ("corepack", "yarn 3.8 no tiene espera"), ("corepack@4.12.0", ""), ("corepack@^4.12", ""),
                        ("corepack@1.22.22", ""), ("corepack@^1", ""),
                        ("corepack@^4", "no se sabe qué yarn va a correr: yarn@^4 no dice cuál"),
                        ("corepack@stable", "no se sabe qué yarn va a correr: yarn@stable no dice cuál")):
            with self.subTest(by=by):
                said = self.yarn("add demo", by=by)
                self.assertIn(NO_WAIT + why if why else "✓ demo@1.1.0", said)
                self.assertEqual(NO_WAIT in said, bool(why))
                self.assertEqual(bool(self.filtered), by in ("", "corepack@1.22.22", "corepack@^1"))

    def test_option_of_the_wait(self):
        """Con un rango no se sabe si la entiende: queda, y se dice."""
        text = "--no-time-gate es de yarn 4.15 o más nuevo, y no se sabe qué yarn va a correr."
        for by, code, is_told in (("^4", WAITS, True), ("^4.12", WAITS, True), ("*", WAITS, True), ("^4.15", WAITS, False),
                                  ("4.19.0", WAITS, False), ("4.12.0", WAITS + DROPS + VARIABLE, False),
                                  ("^3", WAITS + DROPS, False),
                                  ("1", WAITS + DROPS, False)):
            with self.subTest(by=by):
                self.assertEqual(text in self.yarn("add demo --no-time-gate", code, f"corepack@{by}"), is_told)

    def test_project(self):
        """El consejo de `mcg npm-guard confiar yarn` no serviría: miraría el yarn de la Mac."""
        self.put("package.json", {"name": "a", "scripts": {"postinstall": "node x.js"}})
        for by, line in (("corepack@4.12.0", "install"), ("corepack@4.12.0", "install --"), ("corepack", "add demo")):
            with self.subTest(by=by, line=line):
                said = self.yarn(line, 1, by)
                self.assertIn("es la primera vez que instalas en «proyecto»", said)
                self.assertIn("node x.js", said)
                self.assertIn(STOPPED + "pídele a la persona que lo mire y corra la orden en su Terminal.\n", said)
                self.assertNotIn("mcg npm-guard confiar", said)
        self.answer = "c"
        self.assertIn("[c]", self.yarn("install", WAITS + SKIPS, "corepack@4.12.0"))
        self.answer = "s"
        self.assertNotIn("[c]", self.yarn("install --", by="corepack@4.12.0"))  # `corepack use` no acepta más opciones
        self.answer = None
        self.assertNotIn("primera vez", self.yarn("install", by="corepack@4.12.0"))

    def test_yarn_of_the_project(self):
        """También lo abre el de corepack."""
        self.put("package.json", {"name": "a"})
        self.assertEqual(yarn_own.run(["corepack@4.12.0", "dev"]), PASSES)
        self.bring_yarn()
        for by in ("corepack", "corepack@4.12.0"):
            with self.subTest(by=by):
                self.assertEqual(yarn_own.run([by, "dev"]), 3)
        said = self.yarn("dev", 1, "corepack@4.12.0")
        self.assertIn("es la primera vez que usas yarn en «proyecto»", said)
        self.assertIn("pídele a la persona que lo mire y corra la orden en su Terminal.\nnpm-guard: orden cancelada.\n", said)
        self.answer = "s"
        self.yarn("dev", by="corepack@4.12.0")
        self.assertEqual(yarn_own.run(["corepack@4.12.0", "dev"]), PASSES)
        self.write(self.home / ".yarnrc.yml", GUARDED)
        (self.project / ".yarnrc.yml").unlink()
        self.assertEqual(yarn_own.run(["corepack@2.4.3", "dev"]), 4)
        self.assertEqual(self.yarn("dev", WAITS + EXPLAINS, "corepack@2.4.3"), "")

    def up(self, code=WAITS):
        self.asked, self.batches = [], []
        return self.guard("corepack", "--project", "--as-is", "--go-on-32", "--", code=code)

    def test_up(self):
        """Instala el proyecto con el gestor que pide, en la más nueva de las suyas."""
        script = {"scripts": {"postinstall": "node x.js"}}

        def engine(value, asked):
            return {"packageManager": asked, "devEngines": {"packageManager": value}}

        for manifest, text in (
            ({"packageManager": "yarn@4.12.0"}, "node x.js"), ({"packageManager": "yarn@4.5.0"}, "yarn@^4.5 no dice cuál"),
            ({"packageManager": "yarn@1.22.19"}, "node x.js"), ({"packageManager": "yarn@stable"}, "yarn@stable no dice cuál"),
            ({"packageManager": "npm@11.19.0"}, "node x.js"), ({"packageManager": "pnpm@11.0.0+sha512.a"}, "node x.js"),
            ({"packageManager": "pnpm@9.1.0"}, "pnpm@^9.1"),
            ({"devEngines": {"packageManager": {"name": "npm", "version": "^10"}}}, "npm@^10.0"),
            (engine({"name": "npm", "version": ">=11"}, "npm@11.19.0"), "npm@>=11"),
            (engine({"name": "npm"}, "npm@11.19.0"), "node x.js"),
            # Lo que no tiene esa forma, corepack no lo mira
            (engine([{"name": "npm", "version": "11"}], "yarn@4.5.0"), "yarn@^4.5"),
            # Una vieja usa packageManager, y una nueva, el otro: en las dos es la más nueva de la 4
            (engine({"name": "yarn", "version": "^4.12"}, "yarn@4.5.0"), "node x.js"),
        ):
            self.put("package.json", {"name": "a", **script, "dependencies": {"zod": "1"}, **manifest})
            with self.subTest(manifest=manifest):
                said = self.up(1)
                self.assertIn("es la primera vez que instalas en «proyecto»", said)
                self.assertIn("node x.js", said)
                self.assertIn(text, said)
                self.assertIn("corra la orden en su Terminal.\nnpm-guard: instalación cancelada.\n", said)
        self.answer = "s"
        self.assertNotIn("[c]", self.up())
        self.answer = None
        self.assertNotIn("primera vez", self.up())

    def test_up_that_installs_nothing(self):
        """corepack dice qué falta."""
        for manifest in (None, {"name": "a"}, {"devEngines": {"packageManager": {"name": "npm"}}}, {"devEngines": 3}):
            if manifest is not None:
                self.put("package.json", manifest)
            with self.subTest(manifest=manifest):
                self.assertEqual(self.up(), "")

    def test_up_that_is_not_understood(self):
        text = "npm-guard: package.json {}, así que no se instaló nada. Corrígelo, o escribe el gestor en la orden, como en "
        text += "corepack use yarn@4.\n"

        def engine(name, version):
            return {"packageManager": "yarn@3.8.7", "devEngines": {"packageManager": {"name": name, "version": version}}}

        for manifest in ({"packageManager": "bun@1.3.0"}, {"packageManager": "foo@https://ana:CLAVE@h.example/x.js"},
                         {"packageManager": 3}, {"packageManager": ["yarn@4.12.0"]}, engine("npm", "11"), engine("npm", 11),
                         engine("yarn", "^4.12"), engine(None, "4")):
            self.put("package.json", manifest)
            with self.subTest(manifest=manifest):
                self.assertEqual(self.up(2), text.format("pide un gestor que no se entiende"))
        self.put("package.json", "{")
        self.assertEqual(self.up(2), text.format("no se entiende cómo está escrito"))

    def test_up_looks_where_corepack_does(self):
        self.put("package.json", {"name": "a", "packageManager": "yarn@4.12.0"})
        self.put("b/package.json", {"name": "b", "scripts": {"postinstall": "node b.js"}})
        os.chdir(self.project / "b")
        self.assertIn("es la primera vez que instalas en «b»", self.up(1))
        self.put("b/package.json", {"name": "b", "packageManager": "npm@11.19.0", "scripts": {"postinstall": "node b.js"}})
        self.assertNotIn("yarn", self.up(1))


if __name__ == "__main__":
    unittest.main()
