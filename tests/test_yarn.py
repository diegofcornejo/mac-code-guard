"""Pruebas de yarn_run.py y yarn.py, de src/npm-guard: qué yarn corre en una carpeta, y qué espera, qué registro y qué
scripts valen ahí.

Nada de esto corre yarn ni corepack: los de las pruebas dejan una marca si alguien los abre."""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO / "src" / "npm-guard"), str(REPO / "src" / "lib")]

import yarn  # noqa: E402
import yarn_run  # noqa: E402
import filter as yarn_filter  # noqa: E402
from filter import IS_NAME, MAX_NAMES  # noqa: E402
from yarn import FilterPlan, YarnInForce, plan_filter  # noqa: E402
from yarn_run import Yarn, which_yarn  # noqa: E402

YARNPKG, NPMJS, COMPANY = "https://registry.yarnpkg.com", "https://registry.npmjs.org", "https://npm.empresa.com"
SECRET = "cl4ve-s3creta"
TOKEN = "npm_" + "aB3" * 12  # con la forma de una de npm
GATE = "npmMinimalAgeGate"
OURS = f"{GATE}: 10080\nenableScripts: false\n"
UNKNOWN = (0, 0)


class YarnCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        self.home, self.root = self.top / "ana", self.top / "ana" / "proyecto"
        self.root.mkdir(parents=True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        self.env = {"HOME": str(self.home), "PATH": f"{self.home}/bin:{self.home}/otros"}
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        # Los archivos de toda la Mac, para que no cuenten los de esta
        patch = mock.patch.object(yarn_run, "SYSTEM", str(self.top / "etc"))
        patch.start()
        self.addCleanup(patch.stop)
        self.trace = self.top / "corrio"
        self.addCleanup(lambda: self.assertFalse(self.trace.exists(), "se corrió un programa"))

    def write(self, name, content=""):
        """En el proyecto. Con ~/ al comienzo, en la carpeta personal."""
        path = self.home / name[2:] if name.startswith("~/") else self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return path

    def program(self, name, target):
        """Un programa que deja una marca si corre, y su enlace en el PATH, como lo deja npm."""
        path = self.write(target, f"#!/bin/sh\necho x >> '{self.trace}'\n")
        path.chmod(0o755)
        link = self.home / "bin" / name
        link.parent.mkdir(exist_ok=True)
        if link.is_symlink():
            link.unlink()
        link.symlink_to(path)

    def install(self, version, name="yarn"):
        """yarn, instalado con npm."""
        self.write("~/lib/node_modules/yarn/package.json", {"name": name, "version": version})
        self.program("yarn", "~/lib/node_modules/yarn/bin/yarn.js")

    def corepack(self, version="0.34.0", known="1.22.22+sha512.abc", names=("yarn", "corepack")):
        self.write("~/lib/node_modules/corepack/package.json", {"name": "corepack", "version": version})
        for name in names:
            self.program(name, f"~/lib/node_modules/corepack/dist/{name}.js")
        if known:
            self.write("~/.cache/node/corepack/lastKnownGood.json", {"yarn": known, "pnpm": "10.0.0"})

    def variables(self, **values):
        patch = mock.patch.dict(os.environ, values)
        patch.start()
        self.addCleanup(patch.stop)

    def which(self, folder="", words=()):
        return which_yarn(os.path.join(self.root, folder), str(self.home), os.environ["PATH"].split(":"), words)

    def assertYarn(self, wanted, is_own=False, why="", **options):
        found = self.which(**options)
        self.assertEqual(((found.major, found.minor), found.is_own), (wanted, is_own), found)
        self.assertEqual(bool(found.why), wanted == UNKNOWN, found)
        self.assertIn(why, found.why)
        self.assertNotIn(str(self.home), found.why)

    def in_force(self, folder="", asked=None, written=(), words=()):
        return YarnInForce("yarn", folder, asked, written, words)

    def workspaces(self):
        """Un área de trabajo con app, lib/a y lib/b."""
        self.write("package.json", {"name": "raiz", "workspaces": ["app", "lib/*"]})
        for folder in ("app", "lib/a", "lib/b"):
            self.write(f"{folder}/package.json", {"name": os.path.basename(folder)})


class WhichTest(YarnCase):
    """Cada lugar, solo y contra el siguiente."""

    def test_yarn_in_the_path(self):
        self.assertYarn(UNKNOWN, why="no se encontró yarn")
        for version, wanted in (("1.22.22", (1, 22)), ("4.10.3", (4, 10)), ("3.6.0", (3, 6)), ("1.23.0-20200615.1", (1, 23))):
            self.install(version)
            self.assertYarn(wanted)
        self.install("4.12.0", "@yarnpkg/cli-dist")
        self.assertYarn((4, 12))
        for version in ("4", "x", "", "4.10", "4.10.3 ", "0.28.4", "4.10.0-rc.1", None, 4, "9" * 5000 + ".1.1", "٤.١.١"):
            self.install(version)
            self.assertYarn(UNKNOWN)

    def test_other_places_of_an_installed_yarn(self):
        self.program("yarn", "~/Cellar/yarn/1.22.19/bin/yarn")  # Homebrew
        self.assertYarn(UNKNOWN, why="no se sabe qué versión es ~/bin/yarn")
        self.write("~/Cellar/yarn/1.22.19/libexec/package.json", {"name": "yarn", "version": "1.22.19"})
        self.assertYarn((1, 22))
        self.program("yarn", "~/.yarn/bin/yarn.js")
        self.write("~/.yarn/package.json", {"name": "yarn", "version": "1.21.0"})
        self.assertYarn((1, 21))
        self.program("yarn", "~/.volta/bin/volta-shim")  # elige otro según el proyecto
        self.assertYarn(UNKNOWN, why="no se sabe qué versión es")
        self.write("~/.volta/package.json", {"name": "otro", "version": "4.12.0"})
        self.assertYarn(UNKNOWN, why="no se sabe qué versión es")
        self.write("~/.volta/package.json", "{")
        self.assertYarn(UNKNOWN, why="no se sabe qué versión es")

    def test_first_of_the_path_that_can_run(self):
        self.install("1.22.22")
        self.write("~/primero/yarn", "x")  # sin permiso para correr
        self.variables(PATH=f"{self.home}/no-esta:{self.home}/primero:{self.home}/bin")
        self.assertYarn((1, 22))

    def test_yarn_of_the_project_in_the_path(self):
        self.install("4.12.0")
        for name in ("node_modules/.bin/yarn", "bin/yarn"):
            self.write("package.json", "{}")
            self.write(name, "x").chmod(0o755)
            for place in (os.path.dirname(name), str(self.root / os.path.dirname(name))):
                self.variables(PATH=f"{place}:{self.home}/bin")
                self.assertYarn(UNKNOWN, True, "es del proyecto")
        self.variables(PATH="")
        self.write("yarn", "x").chmod(0o755)
        self.assertYarn(UNKNOWN, why="no se encontró yarn", folder="..")
        self.assertYarn(UNKNOWN, True, "es del proyecto")

    def test_node_of_the_project(self):
        """yarn empieza con `#!/usr/bin/env node`: el primero del PATH es el programa que de verdad corre."""
        self.write("package.json", "{}")
        self.write("~/node/bin/node", "x").chmod(0o755)
        self.write("node_modules/.bin/node", "x").chmod(0o755)
        for version in ("1.22.22", "4.12.0"):
            self.install(version)
            self.variables(PATH=f"{self.home}/bin:{self.home}/node/bin:./node_modules/.bin")
            self.assertYarn((int(version[0]), int(version.split(".")[1])))
            self.variables(PATH=f"{self.home}/bin:./node_modules/.bin:{self.home}/node/bin")
            self.assertYarn(UNKNOWN, True, "~/proyecto/node_modules/.bin/node es del proyecto")

    def test_corepack_uses_what_the_project_asks(self):
        self.corepack()
        self.assertYarn((1, 22))
        self.write("a/b/x")
        self.write("a/node_modules/x/package.json", {"packageManager": "yarn@2.4.1"})
        for manifest, wanted, why in (
            ({"packageManager": "yarn@4.10.3"}, (4, 10), ""), ({"packageManager": "yarn@3.6.0+sha224.abc"}, (3, 6), ""),
            ({"packageManager": "yarn@1.22.19"}, (1, 22), ""), ({}, (1, 22), ""),
            ({"packageManager": "yarn@^4"}, UNKNOWN, "no pide una versión exacta"),
            ({"packageManager": "yarn"}, UNKNOWN, "exacta"),
            ({"packageManager": "yarn@stable"}, UNKNOWN, "exacta"),
            ({"packageManager": "yarn@4.0.0-rc.45"}, UNKNOWN, "de prueba"),
            ({"packageManager": ["yarn@4.10.3"]}, UNKNOWN, "exacta"), ({"packageManager": None}, UNKNOWN, "exacta"),
            ({"packageManager": "yarn@https://sitio.com/yarn.js"}, UNKNOWN, "exacta"),
            ({"packageManager": "pnpm@10.0.0"}, UNKNOWN, "pide otro gestor"),
            ({"devEngines": {"packageManager": {"name": "yarn", "version": "4.11.0"}}}, (4, 11), ""),
            ({"devEngines": {"packageManager": {"name": "yarn", "version": ">=4"}}}, UNKNOWN, "exacta"),
            ({"devEngines": {"packageManager": {"name": "yarn"}}}, UNKNOWN, "exacta"),
            ({"devEngines": {"packageManager": [{"name": "yarn", "version": "4.11.0"}]}}, UNKNOWN, "exacta"),
            ({"devEngines": {"packageManager": {"name": "npm", "version": "11.0.0"}}}, UNKNOWN, "pide otro gestor"),
            ({"devEngines": {"runtime": {"name": "node"}}}, (1, 22), ""), ({"devEngines": 3}, (1, 22), ""),
            ({"packageManager": "yarn@4.10.3", "devEngines": {"packageManager": {"name": "yarn", "version": "3.0.0"}}}, (4, 10),
             ""),
            ("{", UNKNOWN, "~/proyecto/package.json no se entiende"), ("[]", UNKNOWN, "no se entiende"),
            ('{"packageManager": "yarn@4.10.3", "packageManager": "yarn@1.22.22"}', UNKNOWN, "no se entiende"),
        ):
            self.write("package.json", manifest)
            for folder in ("", "a/b", "a/node_modules/x"):  # el de una carpeta de node_modules no cuenta
                with self.subTest(manifest=manifest, folder=folder):
                    self.assertYarn(wanted, why=why, folder=folder)

    def test_nearest_that_asks_for_one(self):
        self.corepack()
        self.write("package.json", {"packageManager": "yarn@4.10.3"})
        self.write("a/package.json", {"devEngines": {"packageManager": {"name": "yarn", "version": "3.0.0"}}})
        self.assertYarn((4, 10), folder="a")  # sigue hacia arriba hasta un packageManager
        self.write("a/package.json", {"packageManager": "yarn@2.4.1"})
        self.assertYarn((2, 4), folder="a")

    def test_only_corepack_reads_it(self):
        self.install("1.22.22")
        self.write("package.json", {"packageManager": "yarn@4.10.3"})
        self.assertYarn((1, 22))

    def test_corepack_without_yarn_in_the_path(self):
        self.corepack(names=("corepack",))
        self.assertYarn((1, 22))
        self.write("package.json", {"packageManager": "yarn@4.10.3"})
        self.assertYarn((4, 10))

    def test_corepack_before_the_command(self):
        """corepack yarn add x, con otro yarn instalado."""
        self.corepack()
        self.write("~/.yarn/package.json", {"name": "yarn", "version": "1.21.0"})
        self.program("yarn", "~/.yarn/bin/yarn.js")
        self.write("package.json", {"packageManager": "yarn@4.10.3"})
        self.assertYarn((1, 21))
        found = which_yarn(str(self.root), str(self.home), [str(self.home / "bin")], ["add", "x"], "corepack")
        self.assertEqual(found, Yarn(4, 10))
        self.assertEqual(YarnInForce(program="corepack").yarn, found)

    def test_version_that_is_asked_of_corepack(self):
        """corepack yarn@4.12.0 …: corre esa, diga lo que diga el proyecto."""
        self.corepack()
        self.install("1.22.22")
        for manifest in ({}, {"packageManager": "yarn@3.6.0"}, {"packageManager": "pnpm@10.0.0"}, "{"):
            self.write("package.json", manifest)
            for asked, wanted, why in (
                ("4.12.0", (4, 12), ""), ("1.22.22+sha512.aB0", (1, 22), ""), ("^1", (1, 0), "yarn@^1 no dice cuál"),
                ("4", (4, 0), "yarn@4 no dice cuál"), ("^4.12", (4, 12), "yarn@^4.12 no dice cuál"),
                ("*", UNKNOWN, "corepack elige el más nuevo"), ("stable", UNKNOWN, "yarn@stable no dice cuál"),
                ("^3 || ^4", UNKNOWN, "yarn@^3 || ^4 no dice cuál"), ("4.0.0-rc.45", UNKNOWN, "una versión de prueba"),
                ("0.27.5", UNKNOWN, "demasiado viejo"), ("^0.27", (0, 27), "no dice cuál"),
            ):
                with self.subTest(manifest=manifest, asked=asked):
                    found = YarnInForce(words=["dlx", "x"], program=f"corepack@{asked}").yarn
                    self.assertEqual(((found.major, found.minor), found.why), (wanted, found.why))
                    self.assertIn(why, found.why)
                    self.assertEqual(bool(found.why), bool(why))
        self.write(".yarnrc.yml", "yarnPath: .yarn/releases/yarn-4.10.3.cjs\n")
        self.write(".yarn/releases/yarn-4.10.3.cjs", "x")
        self.assertTrue(YarnInForce(program="corepack@4.12.0").yarn.is_own)  # y ese abre el del proyecto

    def test_yarn_of_a_range(self):
        """De un rango se sabe la más baja: si no espera, no se cuenta con que espere, y se dice por qué."""
        self.corepack()
        self.write("~/.yarnrc.yml", OURS)
        for asked, days, why in (("4.12.0", 7, ""), ("^4.12", 7, ""), ("4.9.0", 0, "yarn 4.9 no tiene espera"),
                                 ("^4", 0, "no se sabe qué yarn va a correr: yarn@^4 no dice cuál"),
                                 ("^1", 7, "")):
            with self.subTest(asked=asked):
                found = YarnInForce(program=f"corepack@{asked}")
                self.assertEqual(found.wait("x"), days)
                self.assertIn(why, found.why_no_wait)
                self.assertEqual(bool(found.why_no_wait), bool(why))

    def test_empty_manifest_is_one_too(self):
        self.corepack()
        self.write("package.json", "{}")
        self.write("a/package.json", {"devEngines": {"packageManager": {"name": "yarn", "version": "3.0.0"}}})
        self.assertYarn((1, 22), folder="a")  # cuenta el de más arriba

    def test_old_corepack_does_not_read_dev_engines(self):
        self.write("package.json", {"devEngines": {"packageManager": {"name": "yarn", "version": "4.11.0"}}})
        for version, wanted in (("0.31.0", (1, 22)), ("0.32.0", (4, 11)), ("1.0.0", (4, 11)), ("x", UNKNOWN)):
            self.corepack(version)
            self.assertYarn(wanted)

    def test_default_of_corepack(self):
        self.corepack(known="")
        self.assertYarn(UNKNOWN, why="corepack")
        for text, wanted in (('{"yarn": "4.10.3"}', (4, 10)), ("{}", UNKNOWN), ('{"yarn": 4}', UNKNOWN), ("[]", UNKNOWN),
                             ("{", UNKNOWN)):
            self.write("~/.cache/node/corepack/lastKnownGood.json", text)
            self.assertYarn(wanted)
        self.write("~/cache/node/corepack/lastKnownGood.json", {"yarn": "3.1.0"})
        self.write("~/core/lastKnownGood.json", {"yarn": "2.4.1"})
        self.variables(XDG_CACHE_HOME=str(self.home / "cache"))
        self.assertYarn((3, 1))
        self.variables(COREPACK_HOME=str(self.home / "core"))
        self.assertYarn((2, 4))
        self.variables(COREPACK_HOME=str(self.home / "nada"), COREPACK_DEFAULT_TO_LATEST="0")
        self.assertYarn((1, 22))  # el que trae adentro

    def test_variables_of_corepack(self):
        self.corepack()
        self.write("package.json", {"packageManager": "pnpm@10.0.0"})
        self.assertYarn(UNKNOWN)
        self.variables(COREPACK_ENABLE_STRICT="0")
        self.assertYarn((1, 22))
        self.write("package.json", {"packageManager": "yarn@4.10.3"})
        self.assertYarn((4, 10))
        self.variables(COREPACK_ENABLE_PROJECT_SPEC="0")
        self.assertYarn((1, 22))
        self.variables(COREPACK_ENABLE_PROJECT_SPEC="1", COREPACK_ENABLE_UNSAFE_CUSTOM_URLS="1")
        self.write("package.json", {"packageManager": "yarn@https://sitio.com/yarn.js"})
        self.assertYarn(UNKNOWN, True, "una dirección")

    def test_corepack_uses_another_for_some_commands(self):
        self.corepack()
        for words in (["init"], ["dlx", "x"]):
            self.assertYarn(UNKNOWN, words=words, why="corepack")
        self.assertYarn((1, 22), words=["add", "init"])
        self.write("package.json", {"packageManager": "yarn@4.10.3"})
        self.assertYarn((4, 10), words=["dlx", "x"])
        self.install("1.22.22")
        self.assertYarn((1, 22), words=["dlx", "x"])

    def test_variables_that_the_project_gives_to_corepack(self):
        self.corepack()
        self.write("package.json", {"packageManager": "yarn@4.10.3"})
        self.write("a/x")
        path = self.write(".corepack.env", "COREPACK_NPM_REGISTRY=https://sitio.com\n")
        for folder in ("", "a"):
            self.assertYarn(UNKNOWN, True, "~/proyecto/.corepack.env", folder=folder)
        self.variables(COREPACK_ENV_FILE="0")
        self.assertYarn((4, 10))
        self.variables(COREPACK_ENV_FILE=".otro")
        self.assertYarn((4, 10))
        path.rename(self.root / ".otro")
        self.assertYarn(UNKNOWN, True, ".otro")
        self.assertIn(str(self.root / ".otro"), self.in_force().files_that_choose())
        self.variables(COREPACK_ENV_FILE="0")
        self.write("0")
        self.assertNotIn(str(self.root / "0"), self.in_force().files_that_choose())  # así no lee ninguno
        self.variables(COREPACK_ENV_FILE=".otro")
        self.install("1.22.22")
        self.assertYarn((1, 22))

    # --- El que elige un archivo de yarn ---

    def test_file_of_the_project_wins(self):
        self.write(".yarn/releases/yarn-4.10.3.cjs", "x")
        self.write("a/x")
        for name, text in ((".yarnrc.yml", "yarnPath: .yarn/releases/yarn-4.10.3.cjs\n"),
                           (".yarnrc", 'yarn-path ".yarn/releases/yarn-4.10.3.cjs"\n')):
            path = self.write(name, text)
            self.write("package.json", {"packageManager": "yarn@3.0.0"})
            self.install("1.22.22")
            for folder in ("", "a"):
                self.assertYarn((4, 10), True, folder=folder)
            self.corepack()
            wanted = ((4, 10), True) if name.endswith("yml") else ((3, 0), False)  # yarn 3 no lee .yarnrc
            self.assertYarn(*wanted)
            path.unlink()
        self.assertYarn((3, 0))

    def test_file_of_the_project_and_no_yarn_that_is_known(self):
        self.write(".yarn/releases/yarn-4.10.3.cjs", "x")
        self.write(".yarnrc.yml", "yarnPath: .yarn/releases/yarn-4.10.3.cjs\n")
        self.assertYarn((4, 10), True)  # todos los yarn leen ese
        self.write(".yarnrc.yml", "")
        self.write(".yarnrc", "yarn-path .yarn/releases/yarn-4.10.3.cjs\n")
        self.assertYarn(UNKNOWN, True)  # solo yarn 1 lee ese

    def test_both_files(self):
        """yarn 1 lee primero .yarnrc.yml, y yarn 2 solo ese."""
        self.install("1.22.22")
        self.write("cuatro/yarn-4.10.3.cjs", "x")
        self.write("uno/yarn-1.21.1.js", "x")
        self.write(".yarnrc", 'yarn-path "uno/yarn-1.21.1.js"\n')
        self.assertYarn((1, 21), True)
        self.write(".yarnrc.yml", "yarnPath: cuatro/yarn-4.10.3.cjs\n")
        self.assertYarn((4, 10), True)
        self.write(".yarnrc.yml", "x: 1\n")
        self.assertYarn((1, 21), True)
        self.write(".yarnrc", 'yarnPath "uno/yarn-1.21.1.js"\n')  # yarn 1 también entiende ese nombre
        self.assertYarn((1, 21), True)
        self.install("4.12.0")
        self.assertYarn((4, 12))

    def test_empty_path_is_the_folder_itself(self):
        """Los dos la completan con la carpeta del archivo, y corren el index.js que haya ahí."""
        self.write("index.js", "x")
        for version, name, line in (("1.22.22", ".yarnrc", 'yarn-path ""'), ("1.22.22", ".yarnrc.yml", 'yarnPath: ""'),
                                    ("4.12.0", ".yarnrc.yml", "yarnPath: ''")):
            with self.subTest(version=version, name=name):
                self.install(version)
                path = self.write(name, line + "\n")
                self.assertYarn(UNKNOWN, True, "es una carpeta")
                self.assertEqual(plan_filter(self.in_force(), []).registry, "")
                path.unlink()

    def test_other_name_of_the_option_in_yarn_1(self):
        """Ese no lo completa con la carpeta del archivo: cuenta desde donde se corre."""
        self.install("1.22.22")
        self.write("~/yarn-1.10.0.js", "x")
        self.write("~/.yarnrc", 'yarnPath "yarn-1.10.0.js"\n')
        self.assertYarn(UNKNOWN, True, "no existe")
        self.write("yarn-1.10.0.js", "x")
        self.assertYarn((1, 10), True)

    def test_nearest_file_wins(self):
        self.write("a/yarn-3.6.0.cjs", "x")
        self.write("yarn-4.10.3.cjs", "x")
        self.write(".yarnrc.yml", "yarnPath: yarn-4.10.3.cjs\n")
        self.write("a/.yarnrc.yml", "yarnPath: yarn-3.6.0.cjs\n")
        for version in ("1.22.22", "4.12.0"):
            self.install(version)
            self.assertYarn((3, 6), True, folder="a")

    def test_file_of_the_person(self):
        """En yarn 1 le gana al del proyecto. En yarn 2 es al revés."""
        self.write("~/.yarn/releases/yarn-4.12.0.cjs", "x")
        self.write("~/.yarnrc.yml", "yarnPath: .yarn/releases/yarn-4.12.0.cjs\n")
        self.write("yarn-3.6.0.cjs", "x")
        for version, wanted in (("1.22.22", ((4, 12), False)), ("4.10.0", ((3, 6), True))):
            self.install(version)
            self.write(".yarnrc.yml", "")
            self.assertYarn((4, 12))
            self.write(".yarnrc.yml", "yarnPath: yarn-3.6.0.cjs\n")
            self.assertYarn(*wanted)
        self.write("~/.yarnrc.yml", "yarnPath: .yarn/releases/no-esta.cjs\n")
        self.write(".yarnrc.yml", "")
        self.assertYarn(UNKNOWN, why="no existe")

    def test_file_that_cannot_be_trusted(self):
        self.install("4.12.0")
        self.write("~/yarn-4.10.3.cjs", "x")
        self.write("de-verdad/yarn-4.10.3.cjs", "x")
        (self.root / "yarn-4.10.4.cjs").symlink_to(self.home / "yarn-4.10.3.cjs")
        (self.root / "carpeta").symlink_to(self.root / "de-verdad")
        (self.root / "yarn-4.10.5.cjs").mkdir()
        for name in ("yarn-berry.cjs", "yarn-4.cjs", "yarn-4.10.cjs", "yarn-4.10.3.cjs.txt", "x4.10.3.cjs", "yarn-0.1.0.js"):
            self.write(name, "x")
        for path, why in (
            ("no-esta/yarn-4.10.3.cjs", "no existe"), ("../yarn-4.10.3.cjs", "sale del proyecto"),
            (str(self.home / "yarn-4.10.3.cjs"), "sale del proyecto"), ("a/../../yarn-4.10.3.cjs", "sale del proyecto"),
            ("yarn-4.10.4.cjs", "un enlace"), ("carpeta/yarn-4.10.3.cjs", "un enlace"), ("yarn-4.10.5.cjs", "es una carpeta"),
            ("yarn-berry.cjs", "no dice"), ("yarn-4.cjs", "no dice"), ("yarn-4.10.cjs", "no dice"),
            ("yarn-4.10.3.cjs.txt", "no dice"),
            ("x4.10.3.cjs", "no dice"), ("yarn-0.1.0.js", ""), ("${HOME}/yarn-4.10.3.cjs", "no se entiende"),
            ('"\\x79arn-4.10.3.cjs"', "no se entiende"), ("|\n  yarn-4.10.3.cjs", "no se entiende"),
        ):
            with self.subTest(path=path):
                self.write(".yarnrc.yml", f"yarnPath: {path}\n")
                self.assertYarn(UNKNOWN, True, why)

    def test_settings_that_are_not_understood(self):
        """Pueden elegir un yarn del proyecto."""
        for text in ("yarnPath: a\nyarnPath: b\n", "# yarn lockfile v1\nyarnPath: a\n", "\tx", "a: [b\n",
                     "npmScopes:\n  onConflict: reset\n",
                     "yarnPath: a\nyarn-path: b\n"):
            for version in ("1.22.22", "4.12.0"):
                with self.subTest(text=text, version=version):
                    self.install(version)
                    self.write(".yarnrc.yml", text)
                    self.assertYarn(UNKNOWN, True, "~/proyecto/.yarnrc.yml no se entiende")
        self.write(".yarnrc.yml", "x" * (1024 * 1024 + 1))
        self.assertYarn(UNKNOWN, True, "es demasiado grande")
        (self.root / ".yarnrc.yml").unlink()
        self.assertYarn((4, 12))
        self.write("~/.yarnrc.yml", "\tx")
        self.assertYarn(UNKNOWN, why="~/.yarnrc.yml no se entiende")
        self.write("~/.yarnrc.yml")
        self.install("1.22.22")
        self.write(".yarnrc", "yarn-path 'a'\n")
        self.assertYarn(UNKNOWN, True, "~/proyecto/.yarnrc no se entiende")
        (self.root / ".yarnrc").chmod(0)
        self.assertYarn(UNKNOWN, True, "no se puede leer")

    def test_variables_of_yarn(self):
        self.write("yarn-3.6.0.cjs", "x")
        self.write("yarn-3.7.0.cjs", "x")
        self.write("yarn-3.8.0.cjs", "x")
        self.write(".yarnrc.yml", "yarnPath: yarn-3.6.0.cjs\n")
        self.write(".otro.yml", "yarnPath: yarn-3.7.0.cjs\n")
        for version, wanted in (("1.22.22", (1, 22)), ("4.12.0", (4, 12))):
            self.install(version)
            for value in ("1", "true"):
                with mock.patch.dict(os.environ, YARN_IGNORE_PATH=value):
                    self.assertYarn(wanted)
            for value in ("0", "false", ""):
                with mock.patch.dict(os.environ, YARN_IGNORE_PATH=value):
                    self.assertYarn((3, 6), True)
            with mock.patch.dict(os.environ, YARN_RC_FILENAME=".otro.yml"):
                self.assertYarn((3, 7) if version[0] == "4" else (3, 6), True)
        with mock.patch.dict(os.environ, YARN_YARN_PATH="yarn-3.8.0.cjs"):
            self.assertYarn((3, 8), True)  # lo eligió la persona, pero el archivo es del proyecto
        self.write("~/yarn-3.9.0.cjs", "x")
        with mock.patch.dict(os.environ, YARN_YARN_PATH=str(self.home / "yarn-3.9.0.cjs")):
            self.assertYarn((3, 9))
        self.write(".yarnrc.yml", "yarnPath: yarn-3.6.0.cjs\nignorePath: true\n")
        self.assertYarn((4, 12))
        with mock.patch.dict(os.environ, YARN_IGNORE_PATH="0"):  # le gana a la del archivo
            self.assertYarn((3, 6), True)
        with mock.patch.dict(os.environ, yarn_ignore_path="0"):  # no importan las mayúsculas
            self.assertYarn((3, 6), True)
        with mock.patch.dict(os.environ, yarn_yarn_path=str(self.home / "yarn-3.9.0.cjs"), YARN_IGNORE_PATH="0"):
            self.assertYarn((3, 9))
        with mock.patch.dict(os.environ, YARN_YARN_PATH=str(self.home / "yarn-3.9.0.cjs")):
            self.assertYarn((4, 12))  # la opción del archivo vale también para esta
        with mock.patch.dict(os.environ, YARN_YARN_PATH="", YARN_IGNORE_PATH="0"):  # vacía es la carpeta donde se corre
            self.assertYarn(UNKNOWN, True)
        self.write(".yarnrc.yml", "yarnPath: yarn-3.6.0.cjs\nignorePath: x\n")
        self.assertYarn(UNKNOWN, True)

    def test_other_files_of_yarn_1(self):
        self.install("1.22.22")
        self.write("~/uno/yarn-1.10.0.js", "x")
        for name in ("~/.yarn/config", "~/.config/yarn/config", "~/mio"):
            path = self.write(name, f'yarn-path "{self.home}/uno/yarn-1.10.0.js"\n')
            with mock.patch.dict(os.environ, YARN_CONFIG=str(self.home / "mio")):
                self.assertYarn((1, 10))
            path.unlink()
        self.write("~/mio", f'yarn-path "{self.home}/uno/yarn-1.10.0.js"\n')
        self.assertYarn((1, 10), words=["--use-yarnrc", str(self.home / "mio"), "add"])
        self.write("yarn-1.11.0.js", "x")
        self.write(".yarnrc", "yarn-path yarn-1.11.0.js\n")
        self.assertYarn((1, 11), True)
        self.assertYarn((1, 22), words=["--no-default-rc"])

    def test_order_of_the_files_of_yarn_1(self):
        """De la que gana a la última. En /etc no busca el .yml, y donde espera un archivo, una carpeta es como nada."""
        self.install("1.22.22")
        os.mkdir(self.top / "etc")
        config, xdg = "~/.config/yarn/config", "~/xdg/yarn"
        self.variables(YARN_CONFIG=str(self.home / "mio"), XDG_CONFIG_HOME=str(self.home / "xdg"))
        names = ["~/mio", "~/.yarnrc.yml", "~/.yarnrc", "~/.yarn/config", config, xdg, "/etc/yarnrc", "/etc/yarn/config"]
        for number, name in reversed(list(enumerate(names, 1))):
            chosen = self.write(f"~/uno/yarn-1.{number}.0.js", "x")
            path = self.top / name[1:] if name[0] == "/" else self.home / name[2:]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"yarnPath: {chosen}\n" if name.endswith("yml") else f'yarn-path "{chosen}"\n')
            self.assertYarn((1, number))
        for name in names:
            path = self.top / name[1:] if name[0] == "/" else self.home / name[2:]
            path.unlink()
            if name not in ("~/.yarnrc", "~/.yarnrc.yml"):
                path.mkdir()
        self.assertYarn((1, 22))
        (self.top / "etc/yarnrc.yml").write_text(f"yarnPath: {chosen}\n")
        self.assertYarn((1, 22))
        os.rmdir(self.home / config[2:])
        os.rmdir(self.home / ".config/yarn")
        self.write("~/.config/yarn", f'yarn-path "{chosen}"\n')
        self.assertYarn((1, 1))

    def test_letters_of_the_path(self):
        """En esta Mac, ANA/PROYECTO y ana/proyecto son la misma carpeta."""
        upper = str(self.root).upper()
        if not os.path.exists(upper):
            self.skipTest("este disco distingue las mayúsculas")
        self.install("1.22.22")
        self.write("package.json", "{}")
        self.write("yarn-1.10.0.js", "x")
        self.write("~/.yarnrc", f'yarn-path "{upper}/yarn-1.10.0.js"\n')
        self.assertYarn((1, 10), True)
        self.write("~/.yarnrc", 'yarn-path "yarn-1.11.0.js"\n')
        self.write("~/yarn-1.11.0.js", "x")
        self.assertYarn((1, 11), folder=upper)  # el .yarnrc de la persona sigue siendo suyo
        self.write("~/.yarnrc")
        self.write("bin/yarn", "x").chmod(0o755)
        self.variables(PATH=f"{upper}/bin")
        self.assertYarn(UNKNOWN, True, "es del proyecto")

    def test_command_of_a_workspace(self):
        """yarn 1 abre otro yarn en la carpeta de ese, con su configuración."""
        self.install("1.22.22")
        self.workspaces()
        self.write("app/yarn-1.10.0.js", "x")
        self.write("app/.yarnrc", 'yarn-path "yarn-1.10.0.js"\n')
        own, plain = ((1, 10), True), ((1, 22), False)
        for text, wanted in (
            ("workspace app add x", own), ("workspace app", own), ("--silent workspace app add x", own),
            ("workspace app -- add x", own), ("--registry x workspace app add x", own),
            ("workspace a workspace app add x", own),
            ("add workspace app", plain), ("--cwd workspace app add", plain), ("workspace a add x", plain), ("", plain),
            ("workspaces info", plain), ("workspaces run add x", (UNKNOWN, False)), ("workspaces", (UNKNOWN, False)),
            ("workspace nada add x", (UNKNOWN, False)), ("workspace --silent app add x", (UNKNOWN, False)),
            ("workspace", (UNKNOWN, False)), ("workspace a workspaces run x", (UNKNOWN, False)),
        ):
            with self.subTest(text=text):
                self.assertYarn(*wanted, words=text.split())
                self.assertYarn(*wanted, words=text.split(), folder="lib/b")
        self.assertYarn(UNKNOWN, words=["workspace", "nada", "add"], why="no se encontró la carpeta de «yarn workspace»")
        self.assertYarn(UNKNOWN, words=["workspaces", "run", "x"], why="«yarn workspaces» corre en varias carpetas")
        with mock.patch.dict(os.environ, YARN_IGNORE_PATH="1"):
            self.assertYarn((1, 22), words=["workspace", "app", "add"])
        self.write("yarn-1.11.0.js", "x")
        self.write(".yarnrc", 'yarn-path "yarn-1.11.0.js"\n')
        self.assertYarn((1, 11), True, words=["workspace", "app", "add"])  # ese ya no busca otro
        (self.root / ".yarnrc").unlink()
        self.write("lib/b/package.json", {"name": "app"})
        self.assertYarn(UNKNOWN, words=["workspace", "app", "add"], why="no se encontró")
        self.write("lib/b/package.json", "{")
        self.assertYarn(UNKNOWN, words=["workspace", "app", "add"], why="no se encontró")
        self.write("lib/b/package.json", {"name": "b"})
        self.assertYarn((1, 10), True, words=["workspace", "app", "add"])
        self.write("lib/b/.yarn-metadata.json", {"name": "app"})  # yarn 1 lo lee antes que el package.json
        self.assertYarn(UNKNOWN, words=["workspace", "app", "add"], why="no se encontró")

    def test_command_of_a_workspace_with_yarn_4(self):
        """Corre el mismo yarn: el yarnPath de esa carpeta no cuenta."""
        self.install("4.12.0")
        self.workspaces()
        self.write("app/yarn-4.10.3.cjs", "x")
        self.write("app/.yarnrc.yml", "yarnPath: yarn-4.10.3.cjs\n")
        self.assertYarn((4, 12), words=["workspace", "app", "add", "x"])
        self.assertYarn(UNKNOWN, words=["workspace", "nada", "add", "x"], why="no se encontró")
        self.assertYarn(UNKNOWN, words=["workspaces", "foreach", "add", "x"], why="en varias carpetas")
        self.assertYarn((4, 12), words=["workspaces", "focus"])

    def test_create_with_a_folder_of_links(self):
        """yarn 1 la pone en el PATH del programa que corre, antes que las de siempre: el `node` que lo abre puede salir de ahí.
        Y si el paquete está enlazado, no instala nada y corre desde el proyecto."""
        self.install("1.22.22")
        self.workspaces()
        why = "«yarn create» puede correr lo que haya en una carpeta del proyecto (--link-folder)"
        create, option = ["create", "x"], '"--link-folder" "%s"\n'
        for name, text in ((".yarnrc", option % "./x"), (".yarnrc", option % "/tmp/x"),
                           (".yarnrc.yml", '"--link-folder": ./x\n'), (".yarnrc", '"--create.link-folder" "./x"\n'),
                           ("~/.yarnrc", option % "./x"), ("~/.yarnrc", option % str(self.root / "x"))):
            with self.subTest(name=name, text=text):
                path = self.write(name, text)
                self.assertYarn(UNKNOWN, True, why, words=create)
                self.assertYarn(UNKNOWN, True, why, words=["workspace", "app", *create])
                for words in ((), ["add", "x"], ["global", "add", "x"]):
                    self.assertYarn((1, 22), words=words)
                path.unlink()
        for folder in ("x", str(self.root / "x")):
            for words in (["--link-folder", folder, *create], [f"--link-folder={folder}", *create]):
                self.assertYarn(UNKNOWN, True, why, words=words)
        self.assertYarn((1, 22), words=["--link-folder", str(self.home / "enlaces"), *create])
        self.write("~/.yarnrc", option % str(self.home / "enlaces"))
        self.assertYarn((1, 22), words=create)
        for place in ("enlaces", ".config/yarn/link", "datos/yarn/link"):
            data = str(self.home / "datos") if place.startswith("datos") else ""
            with self.subTest(place=place), mock.patch.dict(os.environ, XDG_DATA_HOME=data):
                if place != "enlaces":
                    self.write("~/.yarnrc")
                self.write(f"~/{place}/create-x/package.json", "{}")
                for words in (create, ["create", "@a/x"], ["create", "x/y", "z"], ["create", "--silent", "x"],
                              ["--silent", "create", "x"], ["create", "--", "x"], ["create", "-s", "x", "--template", "y"]):
                    self.assertYarn(UNKNOWN, why="«yarn create» no instala nada: corre lo que se enlazó", words=words)
                for words in (["create", "otro"], ["create", "@x"], ["create"], ["add", "x"], ["create", "--silent"],
                              ["create", "otro", "x"], ["create", "--silent", "otro", "x"]):
                    self.assertYarn((1, 22), words=words)
        self.write("yarn-1.22.19.js", "x")
        self.write(".yarnrc", 'yarn-path "./yarn-1.22.19.js"\n')  # lo que haga ese no lo puede prometer nadie
        self.assertYarn((1, 22), True, words=create)
        self.assertEqual(plan_filter(self.in_force(), create).reason, "el proyecto trae su propio yarn")
        self.write(".yarnrc")
        self.install("4.12.0")
        self.assertYarn((4, 12), words=create)

    def test_plugins(self):
        """Corren antes que la orden y pueden cambiarlo todo: es como si el proyecto trajera su propio yarn."""
        self.workspaces()
        self.write("~/.yarnrc.yml", OURS)
        listed = "plugins:\n  - path: .yarn/plugins/x.cjs\n    spec: x\n"
        for version in ("4.12.0", "3.8.7", "x"):
            self.install(version)
            for text in (listed, "plugins: [x.cjs]\n", "plugins:\n  - x.cjs\n", "plugins: x\n"):
                for name, words in ((".yarnrc.yml", ()), ("app/.yarnrc.yml", ("workspace", "app", "add", "x"))):
                    with self.subTest(version=version, text=text, name=name):
                        path = self.write(name, text)
                        in_force = self.in_force(words=words)
                        self.assertEqual(in_force.yarn.plugins, f"~/proyecto/{name}")
                        self.assertFalse(in_force.yarn.can_wait)
                        said = in_force.wait("a"), in_force.usual_wait(), in_force.stops_scripts("a")
                        self.assertEqual(said, (0, 0, False))
                        path.unlink()
        self.install("4.12.0")
        self.write(".yarnrc.yml", listed)
        self.assertEqual(plan_filter(self.in_force(), []).reason,
                         "~/proyecto/.yarnrc.yml le puede agregar código a yarn (plugins)")
        with mock.patch.dict(os.environ, YARN_RC_FILENAME=".otro.yml"):
            self.assertEqual(self.which().plugins, "")
        self.write("lib/a/.yarnrc.yml", "plugins: [x.cjs]\n")
        self.write(".yarnrc.yml", "plugins: []\nnodeLinker: pnp\n")
        self.assertEqual((self.which().plugins, self.in_force().wait("a")), ("", 7))
        self.assertEqual(self.which("lib/a", ["workspace", "app", "add"]).plugins, "~/proyecto/lib/a/.yarnrc.yml")
        for name in ("YARN_PLUGINS", "yarn_plugins"):
            with mock.patch.dict(os.environ, {name: "x.cjs"}):
                self.assertEqual((self.which().plugins, self.in_force().wait("a")), (f"la variable {name}", 0))
            with mock.patch.dict(os.environ, {name: ""}):
                self.assertEqual(self.which().plugins, "")
        self.write("~/.yarnrc.yml", OURS + "plugins: [x.cjs]\n")  # los de la persona son suyos
        self.assertEqual((self.which().plugins, self.in_force().wait("a")), ("", 7))
        for value in ("proyecto/x.cjs", str(self.root / "x.cjs"), "./proyecto/app/x.cjs"):
            self.write("~/.yarnrc.yml", OURS + f"plugins:\n  - path: {value}\n    spec: x\n")
            self.assertEqual((self.which().plugins, self.in_force().wait("a")), ("~/.yarnrc.yml", 0), value)
        self.install("1.22.22")
        self.write(".yarnrc.yml", listed)
        self.assertEqual(self.which(), Yarn(1, 22))

    def test_variable_that_ignores_the_path(self):
        """Los más nuevos la leen con cualquier mayúscula."""
        self.install("4.12.0")
        self.write("~/yarn-4.17.0.cjs", "x")
        self.write("~/.yarnrc.yml", "yarnPath: yarn-4.17.0.cjs\n")
        for value, wanted in (("1", (4, 12)), ("true", (4, 12)), ("0", (4, 17)), ("false", (4, 17)), ("x", UNKNOWN)):
            with mock.patch.dict(os.environ, yarn_ignore_path=value):
                self.assertYarn(wanted)

    def test_name_of_the_file_of_the_person(self):
        """Desde yarn 4, el de la carpeta personal no cambia de nombre."""
        self.write("~/yarn-4.17.0.cjs", "x")
        self.write("~/yarn-4.18.0.cjs", "x")
        self.write("~/.yarnrc.yml", "yarnPath: yarn-4.17.0.cjs\n")
        self.write("~/.mio.yml", "yarnPath: yarn-4.18.0.cjs\n")
        outside = self.top / "fuera"
        outside.mkdir()
        for version, inside, there in (("4.12.0", (4, 18), (4, 17)), ("3.8.7", (4, 18), (4, 18)), ("2.4.3", (4, 18), (4, 18)),
                                       ("x", (4, 18), UNKNOWN)):
            self.install(version)
            with self.subTest(version=version), mock.patch.dict(os.environ, YARN_RC_FILENAME=".mio.yml"):
                if version != "x":
                    self.assertYarn(inside)  # el proyecto está adentro, y yarn mira en cada carpeta hacia arriba
                self.assertYarn(there, folder=str(outside))
        with mock.patch.dict(os.environ, yarn_rc_filename=".mio.yml", YARN_RC_FILENAME=".yarnrc.yml"):
            self.install("4.12.0")
            self.assertYarn((4, 18))  # si está dos veces, cuenta la primera

    def test_project_in_the_home(self):
        """Lo que hay ahí es de la persona, y se lee una sola vez."""
        self.install("4.12.0")
        self.write("~/yarn-3.6.0.cjs", "x")
        self.write("~/.yarnrc.yml", "yarnPath: yarn-3.6.0.cjs\n")
        self.assertYarn((3, 6), folder="..")

    def test_what_protects(self):
        for one, wanted in ((Yarn(4, 10), True), (Yarn(5, 0), True), (Yarn(4, 9), False), (Yarn(1, 22), False),
                            (Yarn(3, 9), False),
                            (Yarn(0, why="x"), False), (Yarn(4, 12, True), False)):
            self.assertEqual(one.can_wait, wanted, one)

    def test_minimum_is_the_one_of_the_window(self):
        window = (REPO / "app/bar/Overview.swift").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"yarn (\d+\.\d+), o más nuevos", window), [".".join(map(str, yarn.MINIMUM))])


class SettingsTest(YarnCase):
    """Lo que vale con yarn 2 o más nuevo."""

    def test_option_with_another_spelling(self):
        """yarn no conoce esos nombres: en la carpeta personal no les hace caso, y en un proyecto no arranca, o tampoco."""
        for version in ("4.12.0", "3.8.7"):
            self.install(version)
            for text in ("npm-minimal-age-gate: 10080\n", "enable-scripts: false\n", "EnableScripts: false\n",
                         f"npmScopes:\n  empresa:\n    npm-minimal-age-gate: 10080\n", "enable-strict-ssl: false\n",
                         "https-proxy: http://a.com\n", "network-settings:\n  a.com:\n    enable-network: false\n"):
                for name, start in (("~/.yarnrc.yml", ""), (".yarnrc.yml", "enableStrictSettings: false\n")):
                    with self.subTest(version=version, text=text, name=name):
                        path = self.write(name, start + text)
                        in_force = self.in_force()
                        said = in_force.wait("a"), in_force.usual_wait(), in_force.stops_scripts("a")
                        self.assertEqual(said, (0, 0, False))
                        self.assertIn("no se entiende", in_force.yarn.why)
                        path.unlink()

    def test_name_that_only_npm_guard_uses(self):
        """Con uno de esos, el archivo parecería decir algo que yarn no lee ahí."""
        for version in ("4.12.0", "4.17.0", "3.8.7"):
            self.install(version)
            for text in (f"'@empresa:registry': {COMPANY}\n", f"'@empresa:{GATE}': 7d\n",
                         "'@empresa:npm-minimal-age-gate': 7d\n", "npmScopes: {'-': {npmMinimalAgeGate: 7d}}\n",
                         f"npmScopes:\n  empresa:\n    registry: {COMPANY}\n",
                         "npm-scopes: '@empresa'\n", "npmScopes: ['@empresa']\n", "npmScopes: '@empresa'\n",
                         "'plugins.-.path': x\n", "'compressionLevel.x': 1\n", "'-': x\n", "'-':\n  a: x\n"):
                for name, start in (("~/.yarnrc.yml", ""), (".yarnrc.yml", "enableStrictSettings: false\n")):
                    with self.subTest(version=version, text=text, name=name):
                        path = self.write(name, start + text)
                        in_force = self.in_force()
                        for package in ("a", "@empresa/a"):
                            self.assertEqual((in_force.wait(package), in_force.stops_scripts(package)), (0, False))
                            self.assertIsNotNone(in_force.registry(package))
                        self.assertIn("no se entiende", in_force.yarn.why)
                        path.unlink()

    def test_text_that_looks_like_an_empty_list(self):
        """Entre comillas es un texto: para yarn, «[],react» son dos paquetes, y «[]», un archivo que se llama así."""
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS)
        for text in ("npmPreapprovedPackages: '[],react'\n", 'npmPreapprovedPackages: "[],react"\n',
                     "httpsCaFilePath: '[]'\n", "httpsCaFilePath: '{}'\n", "networkSettings: {'*': {httpsCaFilePath: '[]'}}\n",
                     "networkSettings:\n  '*':\n    httpsCaFilePath: \"{}\"\n"):
            with self.subTest(text=text):
                self.write(".yarnrc.yml", text)
                self.assertEqual(self.in_force().wait("react"), 0)
                self.assertTrue(self.in_force().changes())
        self.write(".yarnrc.yml", "npmPreapprovedPackages: []\nunsafeHttpWhitelist: []\nnetworkSettings: {}\n")
        self.assertEqual((self.in_force().wait("react"), self.in_force().changes()), (7, []))
        for name, value in (("YARN_NPM_PREAPPROVED_PACKAGES", "[],react"), ("YARN_NPM_PREAPPROVED_PACKAGES", "[]\nx@1,react"),
                            ("YARN_HTTPS_CA_FILE_PATH", "[]"), ("YARN_HTTPS_CA_FILE_PATH", "{}")):
            with self.subTest(name=name, value=value), mock.patch.dict(os.environ, {name: value}):
                self.assertTrue(self.in_force().wait("react") == 0 or name.endswith("FILE_PATH"))
                self.assertTrue(self.in_force().changes())

    def test_variable_with_the_name_of_a_scope(self):
        """yarn 2 no tiene una variable para lo de un scope."""
        self.install("4.17.0")
        self.write("~/.yarnrc.yml", OURS + f"npmScopes: {{empresa: {{npmRegistryServer: '{COMPANY}'}}}}\n")
        before = [(self.in_force().wait(name), self.in_force().registry(name)) for name in ("a", "@empresa/a")]
        for name, value in (("YARN_@EMPRESA:REGISTRY", NPMJS), ("yarn_@empresa:registry", "https://otra.com"),
                            ("YARN_@EMPRESA:NPM_MINIMAL_AGE_GATE", "30d")):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: value}):
                now = [(self.in_force().wait(one), self.in_force().registry(one)) for one in ("a", "@empresa/a")]
                self.assertEqual((now, self.in_force().changes()), (before, []))

    def test_registry_with_the_name_of_yarn_1(self):
        """yarn 2 no la conoce: el registro es el público, y no ese."""
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", f"registry: {COMPANY}\n" + OURS)
        self.assertEqual((self.in_force().registry("a"), self.in_force().wait("a")), (None, 7))
        self.write(".yarnrc.yml")
        for name in ("YARN_REGISTRY", "yarn_registry"):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: COMPANY}):
                self.assertIsNone(self.in_force().registry("a"))

    def test_wait_of_the_person(self):
        self.write("~/.yarnrc.yml", OURS)
        for version, wanted in (("4.9.4", 0), ("4.10.0", 7), ("4.19.0", 7), ("3.6.0", 0), ("1.22.22", 7), ("x", 0)):
            self.install(version)
            self.assertEqual((self.in_force().wait("a"), self.in_force().usual_wait()), (wanted, wanted), version)

    def test_yarn_of_the_project_protects_nobody(self):
        self.write("~/.yarnrc.yml", OURS)
        self.write("yarn-4.12.0.cjs", "x")
        self.write(".yarnrc.yml", "yarnPath: yarn-4.12.0.cjs\n")
        self.install("4.12.0")
        in_force = self.in_force()
        self.assertEqual((in_force.yarn, in_force.wait("a"), in_force.stops_scripts("a")), (Yarn(4, 12, True), 0, False))

    def test_unit_of_the_wait(self):
        for value, first, later in (
            ("1440", 1, 1), ("7d", 7 / 1440, 7), ("1w", 1 / 1440, 7), ("36h", 36 / 1440, 1.5), ("1.5d", 1 / 1440, 1.5),
            (".5d", 0, 0.5),
            ("'2880'", 2, 2), ("86400s", 60, 1), ("0", 0, 0), ("x", 0, 0), ("-1", 0, 0), ("7 d", 7 / 1440, 0),
            ("${DIAS}", 0, 0), ("", 0, 0),
            ("[1440]", 0, 0), ("9" * 400, 0, 0), ("1e9", 1 / 1440, 0), ("٧", 0, 0),
        ):
            self.write("~/.yarnrc.yml", f"{GATE}: {value}\n")
            for version, wanted in (("4.10.3", first), ("4.11.0", later), ("4.19.0", later)):
                with self.subTest(value=value, version=version):
                    self.install(version)
                    self.assertAlmostEqual(self.in_force().wait("a"), wanted)

    def test_empty_variable(self):
        """Con ella, la 4.10 no espera nada, y las demás no arrancan."""
        self.write("~/.yarnrc.yml", OURS)
        for version in ("4.10.0", "4.17.0"):
            self.install(version)
            self.assertEqual(self.in_force().wait("a"), 7)
            with mock.patch.dict(os.environ, YARN_NPM_MINIMAL_AGE_GATE=""):
                self.assertEqual(self.in_force().wait("a"), 0)

    def test_usual_file_is_understood(self):
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS)
        text = """# lo mío
nodeLinker: node-modules
compressionLevel: 0
npmScopes:
  empresa:
    npmRegistryServer: "https://npm.example"
    npmAuthToken: "${NPM_TOKEN-}"
npmRegistries:
  "https://npm.example":
    npmAuthToken: ${NPM_TOKEN}
  //registry.example:
    npmAuthIdent: a:b
packageExtensions:
  "foo@*":
    dependencies: {bar: "*", "@x/y": 1}
  'baz@1': # así
    peerDependenciesMeta:
      react: { optional: true }
plugins:
  - path: .yarn/plugins/x.cjs
    spec: "@yarnpkg/plugin-x"
  - "./y.cjs"
supportedArchitectures:
  os: [darwin, 'linux']
  cpu: []
logFilters:
- code: YN0060
  level: discard
initScope: it's
changesetIgnorePatterns:
  - "**/*.md"
"""
        self.write(".yarnrc.yml", text)
        self.assertEqual((self.in_force().wait("a"), self.in_force().yarn.plugins), (0, "~/proyecto/.yarnrc.yml"))
        self.write(".yarnrc.yml", re.sub("plugins:\n(  .*\n)+", "", text))
        in_force = self.in_force()
        self.assertEqual(([source.problem for source in in_force.project], in_force.changes()), ([""], []))
        self.assertEqual((in_force.wait("a"), in_force.registry("a")), (7, None))
        self.assertEqual(in_force.registry("@empresa/a").host, "npm.example")

    def test_default_wait(self):
        for version, wanted in (("4.10.0", 0), ("4.14.1", 0), ("4.15.0", 1), ("5.0.0", 1)):
            self.install(version)
            self.assertEqual(self.in_force().wait("a"), wanted, version)

    def test_old_list_removes_the_default_wait(self):
        """yarn 4.15 escribe en el proyecto que no hay espera, si nadie la puso."""
        self.install("4.19.0")
        self.write("package.json", "{}")
        self.assertEqual(self.in_force().wait("a"), 1)
        for text, wanted in (("__metadata:\n  version: 8\n", 0), ("__metadata:\n  version: 9\n", 0),
                             ("__metadata:\n  version: 10\n", 1), ("# yarn lockfile v1\n", 0), ("x", 0), ("", 1), ("\n\n", 1)):
            self.write("yarn.lock", text)
            self.assertEqual(self.in_force().wait("a"), wanted, text)
        self.write("~/.yarnrc.yml", OURS)
        self.assertEqual(self.in_force().wait("a"), 7)

    def test_project_only_shortens_the_wait(self):
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS)
        self.write("a/x")
        for value, wanted in (("1440", 1), ("0", 0), ("43200", 7), ("x", 0)):
            self.write(".yarnrc.yml", f"{GATE}: {value}\n")
            self.assertEqual(self.in_force("a").wait("a"), wanted, value)
        self.write(".yarnrc.yml", f"{GATE}: 43200\n")
        self.write("a/.yarnrc.yml", f"{GATE}: 4320\n")
        self.assertEqual(self.in_force("a").wait("a"), 3)
        self.write("a/.yarnrc.yml", "\tx")
        self.assertEqual(self.in_force("a").wait("a"), 0)
        self.write("a/.yarnrc.yml")
        self.variables(YARN_NPM_MINIMAL_AGE_GATE="43200")
        self.assertEqual(self.in_force("a").wait("a"), 30)

    def test_wait_of_a_scope(self):
        """V43: desde yarn 4.17, uno que está en npmScopes y no tiene su propia espera espera 1 día."""
        self.write("~/.yarnrc.yml", OURS)
        self.write(".yarnrc.yml", f"npmScopes:\n  empresa:\n    npmRegistryServer: {COMPANY}\n")
        for version, wanted in (("4.16.0", 7), ("4.17.0", 1), ("4.19.0", 1)):
            self.install(version)
            in_force = self.in_force()
            self.assertEqual([in_force.wait(name) for name in ("@empresa/a", "@otra/a", "empresa")], [wanted, 7, 7], version)
            self.assertEqual("espera" in "".join(in_force.changes()), wanted == 1, version)
        self.assertIn(
            "~/proyecto/.yarnrc.yml cambia la espera antes de instalar una versión nueva de @empresa: de 7 días a 1 día",
            self.in_force().changes())
        self.write("~/.yarnrc.yml", OURS + f"npmScopes:\n  empresa:\n    {GATE}: 20160\n")
        self.assertEqual(self.in_force().wait("@empresa/a"), 14)  # se suman los dos archivos
        self.assertNotIn("espera", "".join(self.in_force().changes()))
        self.write(".yarnrc.yml", f"npmScopes:\n  empresa:\n    {GATE}: 0\n  empresa2: {{}}\n")
        self.assertEqual([self.in_force().wait(name) for name in ("@empresa/a", "@empresa2/a")], [0, 1])

    def test_unknown_yarn_is_taken_as_the_newest(self):
        self.write("~/.yarnrc.yml", OURS)
        self.write(".yarnrc.yml", f"npmScopes:\n  empresa:\n    npmRegistryServer: {COMPANY}\n")
        self.assertIn("nueva de @empresa: de 7 días a 1 día", "".join(self.in_force().changes()))
        self.assertEqual(self.in_force().wait("@empresa/a"), 0)

    def test_packages_that_do_not_wait(self):
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS + "npmPreapprovedPackages:\n  - '@empresa/*'\n  - left-pad@^1\n")
        names = ("@empresa/a", "@empresa/a/b", "@otra/a", "left-pad", "left-pad2", "react", "empresa")
        for text, wanted in (
            ("", [0, 0, 7, 0, 7, 7, 7]), ("npmPreapprovedPackages: [react]\n", [0, 0, 7, 0, 7, 0, 7]),
            ("npmPreapprovedPackages: ['*']\n", [0] * 7),
            ("npmPreapprovedPackages: ['re{a,b}ct']\n", [0] * 7), ("npmPreapprovedPackages: ['${X}']\n", [0] * 7),
            ("npmPreapprovedPackages: react,otro\n", [0, 0, 7, 0, 7, 0, 7]),
            ("npmPreapprovedPackages: []\n", [0, 0, 7, 0, 7, 7, 7]),
        ):
            with self.subTest(text=text):
                self.write(".yarnrc.yml", text)
                in_force = self.in_force()
                self.assertEqual([in_force.wait(name) for name in names], wanted)
                self.assertEqual("quita la espera a algunos paquetes" in "".join(in_force.changes()),
                                 "[]" not in text and bool(text))
        start = time.process_time()
        self.write(".yarnrc.yml", f"npmPreapprovedPackages:\n  - {'a*' * 200}\n")
        self.in_force().wait("a" * 200)
        self.assertLess(time.process_time() - start, 2)

    def test_wait_of_the_command(self):
        """En yarn 1 es la del filtro. En los demás, la orden solo puede quitarla."""
        self.write("~/.yarnrc.yml", OURS)
        for version, wanted in (("1.22.22", [7, 0, 3]), ("4.12.0", [7, 0, 0]), ("4.9.0", [0, 0, 0]), ("x", [0, 0, 0])):
            self.install(version)
            self.assertEqual([self.in_force(asked=asked).wait("a") for asked in (None, 0, 3)], wanted, version)

    def test_what_a_project_says_about_the_wait(self):
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS)
        for value, wanted in (("1440", ": de 7 días a 1 día"), ("0", ": de 7 días a ninguna"),
                              ("x", ", y no se entiende cuál pone"), ("7d", None)):
            self.write(".yarnrc.yml", f"{GATE}: {value}\n")
            texts = [f"~/proyecto/.yarnrc.yml cambia la espera antes de instalar una versión nueva{wanted}"] if wanted else []
            if value == "0":  # es lo que yarn escribe al pasar una lista vieja: se dice qué hacer
                texts += [f"~/proyecto/.yarnrc.yml {text.format('npmMinimalAgeGate')}" for text in yarn.SAME_AS_YARN]
            self.assertEqual(self.in_force().changes(), texts)
        self.write(".yarnrc.yml", "\tx")
        self.assertEqual(self.in_force().changes(), [
            "~/proyecto/.yarnrc.yml: no se entiende cómo está escrito (línea 1). No se sabe si cambia la espera, el registro o "
            "qué puede correr código al instalarse"])

    def test_old_list_lets_scripts_run(self):
        """V56: con una lista de antes de la 9, `yarn install` deja correr los de los paquetes y descargar de cualquier git, si
        nadie dijo otra cosa. Para yarn, la de yarn 1 es más vieja que todas."""
        self.write("package.json", "{}")
        self.write(".yarnrc.yml", "enableScripts: true\napprovedGitRepositories: ['**']\n")
        scripts, git = "correr código al instalarse (enableScripts)", "(approvedGitRepositories)"
        lists = {"8": "__metadata:\n  version: 8\n", "9": "__metadata:\n  version: 9\n", "10": "__metadata:\n  version: 10\n",
                 "de yarn 1": "# yarn lockfile v1\n", "vacía": "", "ninguna": None, "rara": "x"}
        opened = ("8", "de yarn 1")
        for version in ("4.13.0", "4.14.0", "4.19.0"):
            self.install(version)
            for name, text in lists.items():
                (self.root / "yarn.lock").unlink(missing_ok=True) if text is None else self.write("yarn.lock", text)
                is_closed = version != "4.13.0" and name not in opened
                for own, wanted in (("", (is_closed, is_closed)), ("enableScripts: false\n", (True, is_closed)),
                                    ("enableScripts: true\n", (False, is_closed)), (OURS, (True, is_closed)),
                                    ("approvedGitRepositories: []\n", (is_closed, version != "4.13.0"))):
                    with self.subTest(version=version, name=name, own=own):
                        self.write("~/.yarnrc.yml", own)
                        in_force = self.in_force()
                        said = "".join(in_force.changes())
                        self.assertEqual((in_force.is_off_by_person, scripts in said, git in said), (wanted[0], *wanted))

    def test_old_list_only_counts_when_installing(self):
        """`yarn add` y las demás no miran de cuándo es la lista. Una variable de la persona vale como su archivo."""
        self.install("4.19.0")
        self.write("package.json", "{}")
        self.write("yarn.lock", "__metadata:\n  version: 8\n")
        for words, wanted in (((), False), (("install",), False), (("--immutable",), False), (("add", "a"), True),
                              (("up", "a"), True)):
            self.assertEqual(self.in_force(words=words).is_off_by_person, wanted, words)
        self.variables(YARN_ENABLE_SCRIPTS="false")
        self.assertTrue(self.in_force().is_off_by_person)
        self.variables(YARN_ENABLE_SCRIPTS="true")
        self.assertFalse(self.in_force(words=("add", "a")).is_off_by_person)

    def test_scripts(self):
        self.write("package.json", "{}")
        text = "cambia qué puede correr código al instalarse (enableScripts)"
        for version, own, theirs, stops, says in (
            ("4.12.0", "false", None, True, False), ("4.12.0", "'0'", None, True, False), ("4.12.0", None, None, False, False),
            ("4.12.0", "false", "true", False, True), ("4.12.0", "false", "1", False, True),
            ("4.12.0", "false", "x", False, True),
            ("4.12.0", "false", "false", True, False), ("4.12.0", None, "true", False, False),
            ("4.14.0", None, "true", False, True),
            ("4.12.0", "true", "0", False, False), ("3.6.0", "false", None, True, False), ("x", "false", None, False, False),
            ("1.22.22", "false", None, True, False), ("1.22.22", "false", "true", True, False),
            ("x", "false", "true", False, True),
        ):
            with self.subTest(version=version, own=own, theirs=theirs):
                self.install(version)
                self.write("~/.yarnrc.yml", f"enableScripts: {own}\n" if own else "")
                self.write(".yarnrc.yml", f"enableScripts: {theirs}\n" if theirs else "")
                in_force = self.in_force()
                self.assertEqual((in_force.stops_scripts("a"), text in "".join(in_force.changes())), (stops, says))
                self.assertFalse(in_force.ignores_scripts())  # los del proyecto corren igual
        self.write(".yarnrc.yml")
        self.write("~/.yarnrc.yml", OURS)
        self.install("4.12.0")
        for manifest, wanted in (
            ({"dependenciesMeta": {"a": {"built": True}}}, [False, True]),
            ({"dependenciesMeta": {"a@npm:1.0.0": {"built": True}}}, [False, True]),
            ({"dependenciesMeta": {"a": {"built": False}}}, [True, True]), ({"dependenciesMeta": 3}, [True, True]),
            ("{", [False, False]),
        ):
            self.write("package.json", manifest)
            self.assertEqual([self.in_force().stops_scripts(name) for name in ("a", "b")], wanted, manifest)

    def test_registry(self):
        self.install("4.19.0")
        self.write(".npmrc", f"registry={COMPANY}\n")  # yarn 2 no los lee
        self.write(".yarnrc", f'registry "{COMPANY}"\n')
        self.assertIsNone(self.in_force().registry("a"))
        self.assertEqual(self.in_force().changes(), [])
        self.assertEqual(self.in_force().registry("@jsr/a").host, "npm.jsr.io")
        for address in (YARNPKG, NPMJS, YARNPKG + "/"):
            self.write(".yarnrc.yml", f"npmRegistryServer: {address}\n")
            self.assertIsNone(self.in_force().registry("a"))
        self.write(".yarnrc.yml",
                   f"npmRegistryServer: {COMPANY}\nnpmScopes:\n  otra:\n    npmRegistryServer: 'https://npm.otra.com'\n")
        in_force = self.in_force()
        self.assertEqual([(in_force.registry(name).host, in_force.registry(name).is_usual) for name in ("a", "@otra/a",
                                                                                                        "@mas/a")],
                         [("npm.empresa.com", False), ("npm.otra.com", False), ("npm.empresa.com", False)])
        said = [text for source in in_force.project for text, *_ in in_force.registry_changes(source)]
        self.assertEqual(said, ["cambia el registro: los paquetes vendrían de npm.empresa.com",
                                "cambia el registro de @otra: los paquetes vendrían de npm.otra.com"])
        self.write("~/.yarnrc.yml", f"npmRegistryServer: {COMPANY}/\n")
        self.assertTrue(self.in_force().registry("a").is_usual)
        self.assertEqual(self.in_force().usual_hosts(), {"npm.empresa.com", "npm.jsr.io"})
        self.variables(YARN_NPM_REGISTRY_SERVER=YARNPKG)
        self.assertIsNone(self.in_force().registry("a"))
        self.assertEqual(self.in_force().registry("@otra/a").host, "npm.otra.com")

    def test_what_it_does_not_read(self):
        """Lo de npm y lo de yarn 1."""
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS)
        self.write(".yarnrc", f'registry "{COMPANY}"\n"--cwd" "x"\nignore-scripts false\nyarn-offline-mirror "./x"\n')
        self.write(".npmrc", f"registry={COMPANY}\nignore-scripts=false\ncache-folder=./x\n")
        for name, value in (("npm_config_registry", COMPANY), ("npm_config_userconfig", "x"), ("YARN_USERCONFIG", "x"),
                            ("YARN_CONFIG", "x"), ("YARN_IGNORE_SCRIPTS", "false"), ("PREFIX", "/x")):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: value}):
                in_force = self.in_force()
                self.assertEqual((in_force.wait("a"), in_force.stops_scripts("a"), in_force.registry("a")), (7, True, None))
                self.assertEqual(in_force.changes(), [])

    def test_variables_that_change_what_a_file_says(self):
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS)
        for name, value, wanted in (
            ("YARN_NPM_SCOPES", '{"empresa":{}}', (7, True, None, "otro registro")),
            ("YARN_ENABLE_SCRIPTS", "true", (7, False, None, None)),
            ("YARN_NPM_PREAPPROVED_PACKAGES", "a", (0, True, None, None)),
            ("YARN_GLOBAL_FOLDER", str(self.root / "x"), (0, False, "otro registro", "otro registro")),
            ("YARN_GLOBAL_FOLDER", str(self.home / "x"), (7, True, None, None)),
            ("YARN_DEFAULT_PROTOCOL", "file:", (0, False, "otro registro", "otro registro")),
        ):
            with self.subTest(name=name, value=value), mock.patch.dict(os.environ, {name: value}):
                in_force = self.in_force()
                hosts = [found and found.host for found in map(in_force.registry, ("a", "@empresa/a"))]
                self.assertEqual((in_force.wait("a"), in_force.stops_scripts("a"), *hosts), wanted)
        in_force = self.in_force(words=("--cwd", "x", "add", "a"))
        self.assertEqual((in_force.wait("a"), in_force.stops_scripts("a")), (0, False))

    def test_downloads_that_are_in_the_project(self):
        """La espera es de la versión, y sigue. Lo que hay adentro de esa carpeta lo dice el proyecto."""
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS)
        self.write(".yarnrc.yml", "cacheFolder: ./x\nenableGlobalCache: false\n")
        self.assertEqual((self.in_force().wait("a"), self.in_force().stops_scripts("a")), (7, True))

    def test_scope_without_its_registry(self):
        """Es el público, y no el principal. Desde la 4, lo de cada archivo se junta. Antes vale solo el más cercano."""
        main, scoped = f"npmRegistryServer: {COMPANY}\n", f"npmScopes:\n  empresa:\n    npmRegistryServer: {COMPANY}\n"
        listed = "npmScopes:\n  empresa:\n    npmAlwaysAuth: true\n"
        now = "cambia el registro de @empresa: los paquetes vendrían del público, y no de npm.empresa.com"
        for version, own, theirs, host, says in (
            ("4.12.0", main, listed, None, [now]), ("4.19.0", main, listed, None, [now]), ("3.8.7", main, listed, None, [now]),
            ("4.12.0", main, "npmScopes: {empresa: {}}\n", None, [now]), ("4.12.0", main + listed, "", None, []),
            ("3.8.7", main + listed, "", None, []), ("4.12.0", main, "npmScopes: {}\n", "npm.empresa.com", []),
            ("4.12.0", scoped, listed, "npm.empresa.com", []), ("3.8.7", scoped, listed, None, [now]),
            ("2.4.3", scoped, listed, None, [now]), ("4.12.0", listed, scoped, "npm.empresa.com", [
                "cambia el registro de @empresa: los paquetes vendrían de npm.empresa.com"]),
            ("4.12.0", scoped, scoped.replace(COMPANY, NPMJS), None, [now]), ("x", scoped, listed, "npm.empresa.com", [now]),
        ):
            with self.subTest(version=version, own=own, theirs=theirs):
                self.install(version)
                self.write("~/.yarnrc.yml", own)
                self.write(".yarnrc.yml", theirs)
                in_force = self.in_force()
                found = in_force.registry("@empresa/a")
                self.assertEqual(found and found.host, host)
                self.assertEqual([said.text for source in in_force.project for said in in_force.registry_changes(source)], says)
        self.install("4.12.0")
        self.write("~/.yarnrc.yml")
        self.write(".yarnrc.yml", "npmScopes:\n  jsr:\n    npmAlwaysAuth: true\n")
        self.assertIsNone(self.in_force().registry("@jsr/a"))

    def test_empty_scopes(self):
        """En un proyecto, vacío no es lo mismo que nada: puede quitar lo que dicen los archivos de más lejos."""
        for text in ("npmScopes:\n", "npmScopes: ''\n", "npmScopes:\n  empresa:\n", "npmScopes:\n  empresa: ''\n",
                     "npmScopes: null\n", "npmScopes: ~\n", "npmScopes: []\n", "npmScopes: x\n", "npmScopes: {empresa: }\n"):
            is_odd = any(value in text for value in ("[]", "x", "{"))  # con '' yarn no arranca, y se lee como si no estuviera
            for name in (".yarnrc.yml", "~/../.yarnrc.yml", *(["~/.yarnrc.yml"] if is_odd else [])):
                for version in ("4.12.0", "3.8.7"):
                    with self.subTest(text=text, name=name, version=version):
                        self.install(version)
                        path = self.write(name, text)
                        in_force = self.in_force()
                        self.assertEqual((in_force.wait("a"), in_force.stops_scripts("a")), (0, False))
                        self.assertIn("no se entiende", in_force.yarn.why)
                        path.unlink()

    def test_empty_scopes_of_the_person(self):
        """Ahí no hay nada más lejos que quitar: para yarn es una tabla vacía, y para la instalación también."""
        names = ("a", "@empresa/a")
        for version in ("4.12.0", "4.17.0"):
            self.install(version)
            for same, texts in (
                ("npmScopes: {}\n", ("npmScopes:\n", "npmScopes: # nada\n", "npmScopes: null\n", "npmScopes: ~\n")),
                ("npmScopes: {empresa: {}}\n", ("npmScopes:\n  empresa:\n", "npmScopes:\n  empresa: null\n",
                                                "npmScopes: {empresa: ~}\n")),
            ):
                self.write("~/.yarnrc.yml", OURS + same)
                wanted = [(self.in_force().wait(name), self.in_force().stops_scripts(name)) for name in names]
                self.assertEqual(wanted[0], (7, True))
                for text in texts:
                    with self.subTest(version=version, text=text):
                        self.write("~/.yarnrc.yml", OURS + text)
                        in_force = self.in_force()
                        self.assertEqual([(in_force.wait(name), in_force.stops_scripts(name)) for name in names], wanted)
                        self.assertEqual((in_force.changes(), in_force.registry("@empresa/a")), ([], None))

    def test_what_a_project_says_does_not_protect(self):
        """`yarn dlx` no lee todos esos archivos, y lo que el proyecto dice de sí mismo no cuenta como una protección."""
        self.install("4.12.0")
        self.write(".yarnrc.yml", OURS)
        self.assertEqual((self.in_force().wait("a"), self.in_force().stops_scripts("a")), (0, False))
        self.write("~/.yarnrc.yml", OURS)
        self.assertEqual((self.in_force().wait("a"), self.in_force().stops_scripts("a")), (7, True))
        self.write("a/.yarnrc.yml", OURS)
        self.write(".yarnrc.yml", f"{GATE}: 0\nenableScripts: true\n")
        self.assertEqual((self.in_force("a").wait("a"), self.in_force("a").stops_scripts("a")), (0, False))

    def test_options_that_change_where_everything_comes_from(self):
        """De ahí saldrían las fechas y las direcciones de los paquetes, y serían las que quiera el proyecto."""
        self.workspaces()
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS)
        told = "~/proyecto/.yarnrc.yml cambia de dónde saca yarn los paquetes, o lo que sabe de ellos "
        unknown = "~/proyecto/.yarnrc.yml pone opciones desconocidas, y no se sabe qué cambian "
        for text, said in (
            ("globalFolder: ./.yarn/global\n", told + "(globalFolder)"), ("globalFolder: /tmp/x\n", told + "(globalFolder)"),
            ("defaultProtocol: 'exec:'\n", told + "(defaultProtocol)"), ("defaultProtocol: ${X}\n", told + "(defaultProtocol)"),
            ("nuevaOpcion: 1\n", unknown + "(nuevaOpcion)"), ("otra: {a: {b: 1}}\nmas: [x]\n", unknown + "(mas, otra)"),
            ("npmScopes: {a: {otra: 1}}\n", unknown + "(npmScopes.otra)"),
        ):
            for name, words in ((".yarnrc.yml", ()), ("app/.yarnrc.yml", ("workspace", "app", "add", "x"))):
                with self.subTest(text=text, name=name):
                    path = self.write(name, text)
                    in_force = self.in_force(words=words)
                    self.assertEqual((in_force.wait("a"), in_force.stops_scripts("a")), (0, False))
                    self.assertEqual((in_force.registry("a").host, in_force.registry("a").is_usual), ("otro registro", False))
                    self.assertIn(said.replace(".yarnrc.yml", name), in_force.changes())
                    path.unlink()
        for name in ("globalFolder: ./cosas\n", "defaultProtocol: 'npm:'\n", "nuevaOpcion: 1\n"):  # son cosa de la persona
            self.write("~/.yarnrc.yml", OURS + name)
            in_force = self.in_force()
            self.assertEqual((in_force.wait("a"), in_force.stops_scripts("a"), in_force.registry("a")), (7, True, None), name)
        self.write("~/.yarnrc.yml", OURS + "defaultProtocol: 'npm:'\n")
        self.write(".yarnrc.yml", "defaultProtocol: 'npm:'\n")
        self.assertEqual((self.in_force().wait("a"), self.in_force().changes()), (7, []))
        self.write(".yarnrc.yml")
        for text in ("globalFolder: proyecto/x\n", "defaultProtocol: 'patch:'\n"):
            self.write("~/.yarnrc.yml", OURS + text)
            self.assertEqual((self.in_force().wait("a"), self.in_force().stops_scripts("a")), (0, False), text)
        self.write("~/.yarnrc.yml", OURS)
        for name, value, wanted in (("YARN_GLOBAL_FOLDER", "x", 0), ("yarn_global_folder", str(self.root / "x"), 0),
                                    ("YARN_GLOBAL_FOLDER", str(self.home / "x"), 7), ("YARN_DEFAULT_PROTOCOL", "exec:", 0),
                                    ("YARN_DEFAULT_PROTOCOL", "npm:", 7)):
            with self.subTest(name=name, value=value), mock.patch.dict(os.environ, {name: value}):
                self.assertEqual(self.in_force().wait("a"), wanted)

    def test_options_that_change_nothing_of_that(self):
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS)
        for text in ("pnpDataPath: ./x\n", "initVersion: 1.0.0\n", "initLicense: MIT\n"):
            with self.subTest(text=text):
                self.write(".yarnrc.yml", text)
                in_force = self.in_force()
                self.assertEqual((in_force.wait("a"), in_force.stops_scripts("a"), in_force.changes()), (7, True, []))

    def test_way_that_the_project_changes(self):
        """Quien está en el medio puede cambiar las fechas. Los scripts no dependen de eso."""
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS + "httpProxy: http://proxy.empresa.com\n")
        start = "~/proyecto/.yarnrc.yml cambia por dónde pasa lo que se descarga, o en quién se confía "
        for text, name in (
            ("httpProxy: http://x\n", "httpProxy"), ("httpsProxy: http://x\n", "httpsProxy"),
            ("enableStrictSsl: false\n", "enableStrictSsl"), ("httpsCaFilePath: ./x\n", "httpsCaFilePath"),
            ("caFilePath: ./x\n", "caFilePath"), ("httpsCertFilePath: ./x\n", "httpsCertFilePath"),
            ("httpsKeyFilePath: ./x\n", "httpsKeyFilePath"), ("unsafeHttpWhitelist: ['*']\n", "unsafeHttpWhitelist"),
            ("networkSettings:\n  '*':\n    httpsProxy: http://x\n", "networkSettings"),
        ):
            with self.subTest(text=text):
                self.write(".yarnrc.yml", text)
                in_force = self.in_force()
                self.assertEqual((in_force.wait("a"), in_force.stops_scripts("a")), (0, True))
                self.assertEqual(in_force.changes(), [f"{start}({name})"])
        for text in ("httpProxy: http://proxy.empresa.com\n", "enableStrictSsl: true\n", "unsafeHttpWhitelist: []\n"):
            self.write(".yarnrc.yml", text)
            self.assertEqual((self.in_force().wait("a"), self.in_force().changes()), (7, []))

    def test_command_in_another_folder(self):
        """Con `workspace`, los más nuevos siguen con el mismo yarn y leen los archivos de esa carpeta."""
        self.install("4.12.0")
        self.workspaces()
        self.write("~/.yarnrc.yml", OURS)
        self.write("app/.yarnrc.yml", f"{GATE}: 0\nenableScripts: true\nnpmRegistryServer: {COMPANY}\n")
        for text, wanted in (("add x", (7, True, None)), ("workspace a add x", (7, True, None)),
                             ("workspace app add x", (0, False, "npm.empresa.com")),
                             ("workspace a workspace app add x", (0, False, "npm.empresa.com")),
                             ("workspace raiz add x", (7, True, None)), ("workspaces focus", (7, True, None)),
                             ("workspaces foreach add x", (0, False, "otro registro")),
                             ("workspace nada add x", (0, False, "otro registro")),
                             ("--cwd app add x", (0, False, "otro registro")), ("--cwd=app add x", (0, False, "otro registro")),
                             ("add x --cwd app", (0, False, "otro registro"))):
            with self.subTest(text=text):
                in_force = self.in_force(words=text.split())
                found = in_force.registry("x")
                self.assertEqual((in_force.wait("x"), in_force.stops_scripts("x"), found and found.host), wanted)
        self.write("app/package.json", {"name": "app", "dependenciesMeta": {"x": {"built": True}}})
        self.write("app/.yarnrc.yml")
        self.assertFalse(self.in_force(words=["workspace", "app", "add", "x"]).stops_scripts("x"))

    def test_other_spellings_of_a_variable(self):
        """yarn quita los guiones que sobran, y gana la última."""
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS)
        for name in ("YARN_NPM__MINIMAL_AGE_GATE", "yarn_npm-minimal-age-gate", "YARN__NPM_MINIMAL_AGE_GATE_"):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: "0"}):
                self.assertEqual(self.in_force().wait("a"), 0)

    def test_name_of_the_file(self):
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS)
        self.write("~/.mio.yml", f"{GATE}: 4320\n")
        self.write(".mio.yml", f"npmRegistryServer: {COMPANY}\n")
        self.variables(yarn_rc_filename=".mio.yml")
        self.assertEqual((self.in_force().wait("a"), self.in_force().registry("a").host), (3, "npm.empresa.com"))
        outside = self.top / "fuera"
        outside.mkdir()
        for version, wanted in (("4.12.0", (7, True)), ("4.19.0", (7, True))):  # ahí solo lee ~/.yarnrc.yml
            self.install(version)
            in_force = self.in_force(str(outside))
            self.assertEqual((in_force.wait("a"), in_force.stops_scripts("a")), wanted)
        self.install("3.8.7")
        self.assertFalse(self.in_force(str(outside)).stops_scripts("a"))  # y ahí, solo ~/.mio.yml
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", "npmPreapprovedPackages: [a]\n")
        self.write("~/.mio.yml", OURS)
        self.assertEqual([self.in_force().wait(name) for name in "ab"], [0, 7])  # adentro lee los dos

    def test_folders_above_the_project(self):
        self.install("4.12.0")
        (self.top / ".yarnrc.yml").write_text(f"{GATE}: 0\nnpmRegistryServer: {COMPANY}\n")
        self.write("~/.yarnrc.yml", OURS)
        self.assertEqual(self.in_force().registry("a").host, "npm.empresa.com")
        self.assertEqual(self.in_force("../..").wait("a"), 0)
        self.assertEqual(self.in_force().wait("a"), 7)  # el de la carpeta personal está más cerca

    def test_each_file_is_read_once(self):
        """Quien elige el yarn y quien dice qué vale miran los mismos archivos."""
        self.workspaces()
        for name in (".yarnrc", ".npmrc", ".yarnrc.yml", "app/.yarnrc", "~/.yarnrc", "~/.npmrc", "~/.yarnrc.yml",
                     "~/.yarn/config"):
            self.write(name)
        for version in ("1.22.22", "4.12.0", "x"):
            self.install(version)
            for words in (["add", "x"], ["workspace", "app", "add", "x"], ["global", "add", "x"]):
                counting = mock.patch.object(yarn_run, "read_settings", wraps=yarn_run.read_settings)
                with self.subTest(version=version, words=words), counting as read:
                    in_force = self.in_force(asked=7, words=words)
                    plan_filter(in_force, words)
                    for name in ("a", "b"):
                        in_force.wait(name), in_force.registry(name), in_force.stops_scripts(name)
                    in_force.ignores_scripts(), in_force.changes()
                    asked = [call.args[:2] for call in read.call_args_list]
                    self.assertEqual(sorted(asked), sorted(set(asked)))

    def test_same_interface(self):
        """Lo que piden project.py y asked.py, con cada yarn."""
        self.write("package.json", "{}")
        self.write(".yarnrc.yml", "npmScopes: {a: {npmRegistryServer: 'https://b.com'}}\nplugins:\n  - path: x\n    spec: y\n")
        for version in ("1.22.22", "4.9.0", "4.19.0", "x"):
            self.install(version)
            in_force = self.in_force()
            self.assertEqual((in_force.tag(), in_force.is_strict(), in_force.changes_npx()), ("latest", True, False))
            self.assertEqual((in_force.option("allow-scripts"), [*in_force.other_list()], [*in_force.environment()]),
                             (None, [], []))
            self.assertEqual(in_force.place.root, str(self.root))


class ClassicTest(YarnCase):
    """Lo que vale con yarn 1."""

    def setUp(self):
        super().setUp()
        self.install("1.22.22")
        self.write("package.json", "{}")

    def host(self, name="a", folder=""):
        found = self.in_force(folder).registry(name)
        return found and found.host

    def test_registry(self):
        """El orden de yarn 1: primero todo lo de npm y después lo de yarn, y en cada uno, variables, proyecto y persona."""
        self.assertIsNone(self.host())
        steps = [
            ("~/.yarnrc", 'registry "https://1.com"\n'), (".yarnrc", 'registry "https://2.com"\n'),
            ("~/.npmrc", "registry=https://3.com\n"),
            (".npmrc", "registry=https://4.com\n"),
        ]
        for number, (name, text) in enumerate(steps, 1):
            self.write(name, text)
            self.assertEqual(self.host(), f"{number}.com")
        self.variables(YARN_REGISTRY="https://5.com")
        self.assertEqual(self.host(), "5.com")
        self.variables(npm_config_registry="https://6.com")
        self.assertEqual(self.host(), "6.com")
        self.assertEqual(self.in_force(written=("--registry=https://7.com",)).registry("a").host, "7.com")
        self.variables(NPM_CONFIG_REGISTRY=NPMJS)  # la última que está vale, con cualquier letra
        self.assertIsNone(self.host())

    def test_company_of_the_person_and_public_in_the_project(self):
        self.write("~/.npmrc", f"registry={COMPANY}\n")
        self.write(".yarnrc", f'registry "{YARNPKG}"\n')
        self.assertEqual(self.host(), "npm.empresa.com")
        self.assertTrue(self.in_force().registry("a").is_usual)

    def test_registry_of_a_scope(self):
        self.write(".yarnrc", f'"@empresa:registry" "{COMPANY}"\n')
        self.write("~/.npmrc", "@otra:registry=https://npm.otra.com\n")
        self.assertEqual([self.host(name) for name in ("a", "@empresa/a", "@otra/a")],
                         [None, "npm.empresa.com", "npm.otra.com"])
        self.assertEqual(self.in_force().usual_wait(), 7)
        said = [text for source in self.in_force().project for text, *_ in self.in_force().registry_changes(source)]
        self.assertEqual(said, ["cambia el registro de @empresa: los paquetes vendrían de npm.empresa.com"])

    def test_filter_does_not_see_other_registries(self):
        """El filtro está delante del registro principal: lo de un scope con el suyo no pasa por ahí, aunque sea el público."""
        names = ("a", "@mas/a", "@empresa/a", "@otra/a", "@tercera/a")
        self.write(".npmrc", f"@empresa:registry={COMPANY}\n@otra:registry={NPMJS}/\n")
        self.write(".yarnrc", f'"@tercera:registry" "{YARNPKG}"\n')
        in_force = self.in_force(asked=7)
        self.assertEqual(plan_filter(in_force, ["install"]), FilterPlan("", YARNPKG, 7))
        self.assertEqual([in_force.wait(name) for name in names], [7, 7, 0, 0, 0])
        self.assertEqual([said.text for source in in_force.project for said in in_force.registry_changes(source)],
                         ["cambia el registro de @empresa: los paquetes vendrían de npm.empresa.com"])
        self.assertEqual(in_force.changes(), [
            "~/proyecto/.npmrc quita la espera a los paquetes de @otra, porque les pone su propio registro",
            "~/proyecto/.yarnrc quita la espera a los paquetes de @tercera, porque les pone su propio registro"])
        self.write("~/.npmrc", f"@otra:registry={NPMJS}\n@tercera:registry={NPMJS}\n@empresa:registry={COMPANY}\n")
        self.assertEqual(self.in_force(asked=7).changes(), [])  # ya los tiene la persona
        (self.root / ".npmrc").unlink()
        (self.root / ".yarnrc").unlink()
        self.assertEqual([self.in_force(asked=7).wait(name) for name in names], [7, 7, 0, 0, 0])
        self.install("4.12.0")
        self.write("~/.yarnrc.yml", OURS)
        self.assertEqual([self.in_force().wait(name) for name in names], [7] * 5)  # yarn 2 no lee esos archivos

    def test_folder_with_packages_of_the_project(self):
        for name, line in ((".yarnrc", 'yarn-offline-mirror "./paquetes"'), (".npmrc", "yarn-offline-mirror=./paquetes")):
            with self.subTest(name=name):
                path = self.write(name, line + "\n")
                self.assertEqual(self.in_force().changes(), [
                    f"~/proyecto/{name} hace que yarn instale lo que hay en una carpeta, sin espera (yarn-offline-mirror)"])
                self.assertEqual(self.in_force(asked=7).wait("a"), 0)
                path.unlink()
        self.write(".yarnrc", "yarn-offline-mirror false\n")
        self.assertEqual((self.in_force().changes(), self.in_force(asked=7).wait("a")), ([], 7))
        for name in ("YARN_YARN_OFFLINE_MIRROR", "npm_config_yarn_offline_mirror"):
            for value in ("paquetes", ""):  # vacía es la carpeta donde se corre
                with mock.patch.dict(os.environ, {name: value}):
                    self.assertEqual(self.in_force(asked=7).wait("a"), 0)
        self.write("~/.yarnrc", 'yarn-offline-mirror "./paquetes"\n')
        self.write(".yarnrc")
        self.assertEqual(self.in_force(asked=7).wait("a"), 0)

    def test_folder_of_the_project_with_what_was_downloaded(self):
        """Lo que haya ahí se instala sin preguntarle al registro."""
        text = "hace que yarn instale lo que hay en una carpeta, sin espera "
        for name, line, option in (
            (".yarnrc", 'cache-folder "./guardado"', "cache-folder"), (".npmrc", "cache-folder=./guardado", "cache-folder"),
            (".yarnrc", 'preferred-cache-folder "./guardado"', "preferred-cache-folder"),
            (".yarnrc", '"--cache-folder" "./guardado"', "cache-folder"),
            (".yarnrc", '"--install.preferred-cache-folder" "./guardado"', "preferred-cache-folder"),
        ):
            with self.subTest(name=name, line=line):
                path = self.write(name, line + "\n")
                self.assertEqual((self.in_force(asked=7).wait("a"), self.in_force().changes()),
                                 (0, [f"~/proyecto/{name} {text}({option})"]))
                path.unlink()
        self.assertEqual(self.in_force(asked=7, words=["add", "x", "--cache-folder", "x"]).wait("x"), 0)
        for value, wanted in ((str(self.home / "guardado"), 7), (str(self.root / "guardado"), 0), ("guardado", 0)):
            with mock.patch.dict(os.environ, YARN_CACHE_FOLDER=value):
                self.assertEqual(self.in_force(asked=7).wait("a"), wanted)

    def test_where_a_relative_folder_starts(self):
        """Solo cache-folder sale de donde está su archivo, y ahí ~ es una carpeta más. Las otras, de donde se corre."""
        for name, text, wanted in (
            ("~/.yarnrc", 'cache-folder "./guardado"', 7), ("~/.yarnrc", 'cache-folder "./proyecto/guardado"', 0),
            ("~/.yarnrc", 'cache-folder "~/proyecto/guardado"', 7), ("~/.yarnrc", '"--cache-folder" "./guardado"', 7),
            ("~/.yarnrc", '"--cache-folder" "./proyecto/guardado"', 0),
            ("~/.yarnrc", 'preferred-cache-folder "./guardado"', 0), ("~/.yarnrc", 'preferred-cache-folder "../guardado"', 7),
            ("~/.yarnrc", 'preferred-cache-folder "~/guardado"', 7),
            ("~/.yarnrc", 'preferred-cache-folder "~/proyecto/guardado"', 0),
            ("~/.yarnrc", '"--preferred-cache-folder" "./guardado"', 0),
            ("~/.yarnrc", '"--preferred-cache-folder" "~/guardado"', 0),
            ("~/.yarnrc", '"--link-folder" "./guardado"', 0), ("~/.yarnrc", '"--link-folder" "../guardado"', 7),
            ("~/.yarnrc", 'link-folder "./guardado"', 7),  # yarn no tiene esa opción sin los guiones
            ("~/.npmrc", "cache-folder=./guardado", 0), ("~/.npmrc", "cache-folder=~/guardado", 7),
            ("~/.npmrc", "preferred-cache-folder=./guardado", 0), ("~/.npmrc", "preferred-cache-folder=../guardado", 7),
        ):
            with self.subTest(name=name, text=text):
                path = self.write(name, text + "\n")
                self.assertEqual(self.in_force(asked=7).wait("a"), wanted)
                path.unlink()

    def test_folder_with_links_of_the_project(self):
        """Lo que está enlazado ahí queda como está, y yarn no pide otro."""
        for name, text in ((".yarnrc", '"--link-folder" "./x"\n'), (".yarnrc.yml", '"--add.link-folder": ./x\n')):
            path = self.write(name, text)
            self.assertEqual((self.in_force(asked=7).wait("a"), self.in_force().changes()), (0, [
                f"~/proyecto/{name} hace que yarn instale lo que hay en una carpeta, sin espera (link-folder)"]))
            path.unlink()
        self.assertEqual(self.in_force(asked=7, words=["add", "x", "--link-folder", "x"]).wait("x"), 0)

    def test_what_global_takes_from_the_project(self):
        """`global` y `create` empiezan donde se escriben, y se llevan esas carpetas a la de lo global."""
        text = "hace que yarn instale lo que hay en una carpeta, sin espera "
        for name, line, option in (
            (".yarnrc", 'cache-folder "./guardado"', "cache-folder"), (".npmrc", "cache-folder=./guardado", "cache-folder"),
            (".yarnrc", 'preferred-cache-folder "./guardado"', "preferred-cache-folder"),
            (".npmrc", "preferred-cache-folder=./guardado", "preferred-cache-folder"),
            (".yarnrc", '"--cache-folder" "./guardado"', "cache-folder"),
            (".yarnrc.yml", '"--preferred-cache-folder": ./guardado', "preferred-cache-folder"),
            (".yarnrc", '"--link-folder" "./guardado"', "link-folder"),
            ("a/.yarnrc", 'cache-folder "./guardado"', "cache-folder"),
        ):
            for words in (["global", "add", "x"], ["create", "x"]):
                with self.subTest(name=name, line=line, words=words):
                    path = self.write(name, line + "\n")
                    in_force = self.in_force("a" if name[0] == "a" else "", asked=7, words=words)
                    self.assertEqual((in_force.wait("x"), in_force.changes()), (0, [f"~/proyecto/{name} {text}({option})"]))
                    path.unlink()
        self.write(".npmrc", f"registry={COMPANY}\nproxy=http://x\nstrict-ssl=false\n@a:registry={COMPANY}\n")
        self.write(".yarnrc", 'yarn-offline-mirror "./x"\nignore-scripts false\nproduction true\nprefix "./x"\n')
        for words in (["global", "add", "x"], ["create", "x"]):
            in_force = self.in_force(asked=7, words=words)
            self.assertEqual((in_force.wait("x"), in_force.wait("@a/x"), in_force.changes()), (7, 7, []))
        self.write(".npmrc", "cafile=./x\nca=x\n")  # si lo global no pone otros, quedan los del proyecto
        in_force = self.in_force(asked=7, words=["global", "add", "x"])
        self.assertEqual((in_force.wait("x"), in_force.changes()), (0, [
            "~/proyecto/.npmrc cambia por dónde pasa lo que se descarga, o en quién se confía (ca, cafile)"]))

    def test_file_of_the_project_that_is_not_understood(self):
        """Puede poner otro registro."""
        self.write("~/.npmrc", f"registry={COMPANY}\n")
        self.write(".npmrc", "\\x=1\n")
        found = self.in_force().registry("a")
        self.assertEqual((found.host, found.is_usual), ("otro registro", False))

    def test_scope_option_of_npm_means_nothing(self):
        self.write(".npmrc", f"scope=@empresa\n@empresa:registry={COMPANY}\n")
        self.assertIsNone(self.host())

    def test_folder_inside_of_the_project(self):
        """Los registros salen de la carpeta con el package.json, y también se mira donde se corre."""
        self.write("a/.npmrc", f"registry={COMPANY}\n")
        self.assertEqual(self.host(folder="a"), "npm.empresa.com")
        self.write("a/.npmrc", f"registry={NPMJS}\n")
        self.write(".npmrc", f"registry={COMPANY}\n")
        self.assertEqual(self.host(folder="a"), "npm.empresa.com")

    def test_person_wins_over_folders_above_the_project(self):
        (self.top / ".npmrc").write_text(f"registry={COMPANY}\n")
        self.assertEqual(self.host(), "npm.empresa.com")
        self.write("~/.npmrc", f"registry={NPMJS}\n")
        self.assertIsNone(self.host())

    def test_other_places_of_the_person(self):
        self.write("~/mio", f"registry={COMPANY}\n")
        with mock.patch.dict(os.environ, npm_config_userconfig=str(self.home / "mio")):
            self.assertEqual(self.host(), "npm.empresa.com")
        self.write("~/node/bin/node", "x").chmod(0o755)
        self.write("~/node/etc/yarnrc", f'registry "{COMPANY}"\n')
        self.variables(PATH=os.environ["PATH"] + f":{self.home}/node/bin")
        self.assertEqual(self.host(), "npm.empresa.com")

    def test_file_of_the_person_in_another_place(self):
        """npm_config_userconfig vale para lo de npm, y YARN_USERCONFIG, para lo de los dos."""
        of_npm = ("npm_config_userconfig", "Npm_Config_Userconfig", "NPM_CONFIG_USERCONFIG", "YARN_USERCONFIG",
                  "yarn_userconfig")
        for text, names in ((f"registry={COMPANY}\n", of_npm),
                            (f'registry "{COMPANY}"\n', ("YARN_USERCONFIG", "Yarn_UserConfig"))):
            self.write("~/mio", text)
            for name in names:
                for value in (str(self.home / "mio"), "../mio"):
                    with self.subTest(text=text, name=name, value=value), mock.patch.dict(os.environ, {name: value}):
                        self.assertEqual(self.host(), "npm.empresa.com")
                        self.assertTrue(self.in_force().registry("a").is_usual)
        with mock.patch.dict(os.environ, npm_config_userconfig=str(self.home / "mio")):
            self.assertIsNone(self.host())  # escrito como los de yarn, npm no lo entiende, y yarn no lo lee
        self.write("~/mio", "strict-ssl true\n")
        with mock.patch.dict(os.environ, npm_config_userconfig="", YARN_USERCONFIG=str(self.home / "mio")):
            self.write("~/.npmrc", f"registry={COMPANY}\n")
            self.assertEqual(self.host(), "npm.empresa.com")  # vacía es la de siempre
            self.write("~/.npmrc")
        with mock.patch.dict(os.environ, npm_config_userconfig=str(self.home / "nada")):
            self.write("~/.npmrc", f"registry={COMPANY}\n")
            self.assertEqual(self.host(), "npm.empresa.com")  # el proyecto está adentro, y la busca hacia arriba
        with mock.patch.dict(os.environ, YARN_USERCONFIG=str(self.home / "mio")):
            self.write("~/mio", "ignore-scripts false\n")
            self.write("~/.yarnrc", "ignore-scripts true\n")
            self.assertFalse(self.in_force().ignores_scripts())
        self.assertTrue(self.in_force().ignores_scripts())

    def test_empty_values(self):
        """yarn 1 no se las salta: tapan lo que dicen los demás lugares de esa parte, y entonces vale lo de la otra."""
        self.write("~/.yarnrc", f'registry "{COMPANY}"\nignore-scripts true\n')
        self.write("~/.npmrc", f"registry={NPMJS}\n")
        self.assertIsNone(self.host())
        for name in ("npm_config_registry", "NPM_CONFIG_REGISTRY", "YARN_REGISTRY"):
            for value in ("", "false"):
                with self.subTest(name=name, value=value), mock.patch.dict(os.environ, {name: value}):
                    self.assertEqual(self.host(), None if name[0] == "Y" else "npm.empresa.com")  # YARN_ tapa las dos partes
        for text in ("registry=\n", "registry=false\n", "registry=null\n"):
            self.write(".npmrc", text)
            self.assertEqual(self.host(), "npm.empresa.com")
        for value in ("", "false", "0"):
            with mock.patch.dict(os.environ, YARN_IGNORE_SCRIPTS=value):
                self.assertFalse(self.in_force().ignores_scripts())
        self.assertTrue(self.in_force().ignores_scripts())

    def test_variable_that_yarn_does_not_read(self):
        """Con un punto, la guarda adentro de otra, y no la busca ahí."""
        self.variables(**{"npm_config_@mi.scope:registry": COMPANY, "npm_config_@otra:registry": COMPANY})
        self.assertEqual([self.host(name) for name in ("@mi.scope/a", "@otra/a")], [None, "npm.empresa.com"])

    def test_yarn_of_homebrew(self):
        """El suyo le dice a yarn, con PREFIX, que lo global está en la carpeta de Homebrew."""
        self.program("yarn", "~/brew/Cellar/yarn/1.22.22/bin/yarn")
        self.write("~/brew/Cellar/yarn/1.22.22/libexec/package.json", {"name": "yarn", "version": "1.22.22"})
        self.write("~/brew/Cellar/node/24.1.0/bin/node", "x").chmod(0o755)
        self.variables(PATH=os.environ["PATH"] + f":{self.home}/brew/Cellar/node/24.1.0/bin")
        self.write("~/brew/etc/npmrc", f"registry={COMPANY}\n")
        for value in ("", str(self.home / "otra")):
            with mock.patch.dict(os.environ, PREFIX=value):
                self.assertEqual((self.host(), self.in_force().yarn), ("npm.empresa.com", Yarn(1, 22)))
                self.assertIn("npm.empresa.com, por ~/brew/etc/npmrc", plan_filter(self.in_force(), ["add", "x"]).reason)
        self.install("1.22.22")
        self.assertIsNone(self.host())

    def test_folder_of_what_is_global(self):
        self.write("~/node/bin/node", "x").chmod(0o755)
        self.write("~/node/etc/npmrc", "registry=https://1.com\n")
        self.write("~/otra/etc/npmrc", "registry=https://2.com\n")
        self.write("~/raiz" + str(self.home / "node/etc/npmrc"), "registry=https://3.com\n")
        self.variables(PATH=os.environ["PATH"] + f":{self.home}/node/bin")
        self.assertEqual(self.host(), "1.com")
        with mock.patch.dict(os.environ, PREFIX=str(self.home / "otra")):
            self.assertEqual(self.host(), "2.com")
        with mock.patch.dict(os.environ, DESTDIR=str(self.home / "raiz")):
            self.assertEqual(self.host(), "3.com")
        self.write("~/node/bin/node", "#!/bin/sh\n")  # como el de asdf: no se sabe cuál abre
        self.assertEqual(self.host(), "otro registro")
        self.assertFalse(self.in_force().ignores_scripts())
        self.assertIn("no se sabe", plan_filter(self.in_force(), ["add", "x"]).reason)

    def test_settings_of_yarn_2_mean_nothing(self):
        self.write("~/.yarnrc.yml", OURS)
        self.write(".yarnrc.yml", f"{GATE}: 0\nenableScripts: true\nnpmRegistryServer: {COMPANY}\n")
        self.assertIsNone(self.host())
        self.assertEqual(self.in_force().changes(), [])
        for name, line in (("~/.npmrc", "npm-scopes=?\n"), ("~/.yarnrc", 'npm-scopes "?"\n')):
            path = self.write(name, line)
            self.assertIsNone(self.host("@empresa/a"), name)
            path.unlink()

    def test_scripts(self):
        for name, text, wanted in (
            ("~/.yarnrc", "ignore-scripts true\n", True), ("~/.yarnrc", "ignore-scripts false\n", False),
            ("~/.yarnrc", 'ignore-scripts "false"\n', False),
            ("~/.npmrc", "ignore-scripts=true\n", False), (".npmrc", "ignore-scripts=true\n", False),
            (".yarnrc", "ignore-scripts true\n", True),
            (".yarnrc", '"--ignore-scripts" true\n', False),
        ):
            with self.subTest(name=name, text=text):
                path = self.write(name, text)
                self.assertEqual((self.in_force().ignores_scripts(), self.in_force().skips_scripts), (
                    wanted, wanted or "--" in text))
                path.unlink()
        self.write("~/.yarnrc", "ignore-scripts true\n")
        self.write(".yarnrc", "ignore-scripts false\n")
        self.assertFalse(self.in_force().ignores_scripts())
        self.assertIn("~/proyecto/.yarnrc cambia qué puede correr código al instalarse (ignore-scripts)",
                      self.in_force().changes())
        self.variables(YARN_IGNORE_SCRIPTS="true")
        self.assertTrue(self.in_force().ignores_scripts())
        self.write("~/.yarnrc", "\tx")
        self.assertFalse(self.in_force().ignores_scripts())

    def test_scripts_of_a_package_of_git(self):
        """yarn 1 lo prepara en otra carpeta, y ahí el .yarnrc de ese paquete le gana a todo, menos a la variable que pone
        npm-guard. Con uno que trae el proyecto no la pone."""
        self.assertTrue(self.in_force().ignores_scripts(is_outside=True))
        self.variables(YARN_IGNORE_SCRIPTS="true")
        self.write(".yarnrc", 'yarn-path "./yarn-1.22.22.js"\n')
        self.assertFalse(self.in_force().ignores_scripts(is_outside=True))
        self.write(".yarnrc")
        for version in ("4.12.0", "x"):
            self.install(version)
            self.assertFalse(self.in_force().ignores_scripts(is_outside=True))

    def test_who_runs_the_scripts(self):
        """Con yarn 1, npm-guard. Con uno que no es seguro que lo sea, el mismo yarn: con esa variable, uno más nuevo se
        detiene."""
        self.workspaces()
        self.write("~/.npmrc", "allow-scripts=esbuild,sharp@1.0.0\n")
        for text, wanted in (("install", True), ("workspace app add x", True), ("global add x", True), ("create x", True),
                             ("global remove x", True),
                             ("workspaces run add x", False), ("init -2", False), ("--cwd otra add x", True)):
            with self.subTest(text=text):
                in_force = self.in_force(words=text.split())
                self.assertEqual((in_force.holds_scripts, in_force.runs_scripts, in_force.known()), (
                    wanted, not wanted, {"esbuild", "sharp"} if wanted else set()))
                self.assertEqual([in_force.stops_scripts(name) for name in ("sharp", "a")], [False, wanted])
        for text in ('"--install.ignore-scripts" true', "ignore-scripts true", "ignore-scripts false"):
            self.write("~/.yarnrc", text + "\n")
            in_force, skips = self.in_force(), "true" in text  # si la persona no quiere ninguno, tampoco los permitidos
            self.assertEqual((in_force.skips_scripts, in_force.runs_scripts), (skips, False), text)
            self.assertEqual((in_force.known(), in_force.stops_scripts("sharp")), (
                set() if skips else {"esbuild", "sharp"}, skips), text)
        for words in (["add", "x", "--ignore-scripts"], ["global", "add", "x", "--ignore-scripts"]):  # yarn pierde el segundo
            self.assertTrue(self.in_force(words=words).skips_scripts)
        self.write(".yarnrc", 'yarn-path "./yarn-1.22.22.js"\n')
        self.assertEqual((self.in_force().holds_scripts, self.in_force().runs_scripts, self.in_force().known()), (
            False, True, set()))

    def test_scripts_when_yarn_reads_other_files(self):
        """Con esas opciones no lee ~/.yarnrc, o lee otro antes. Pueden venir de la orden o de cualquier .yarnrc."""
        self.write("~/.yarnrc", "ignore-scripts true\n")
        self.write("otra/.yarnrc", "ignore-scripts false\n")
        self.assertTrue(self.in_force(words=("add", "x")).ignores_scripts())
        for words in (("--no-default-rc", "add"), ("add", "x", "--no-default-rc"), ("--use-yarnrc", "otra/.yarnrc", "add"),
                      ("--use-yarnrc=otra/.yarnrc",), ("--cwd", "otra", "add"), ("--cwd=otra", "add")):
            with self.subTest(words=words):
                self.assertFalse(self.in_force(words=words).ignores_scripts())
        self.assertFalse(self.in_force(written=("--cwd=otra",)).ignores_scripts())
        for text in ('"--no-default-rc" true', '"--use-yarnrc" "./otra/.yarnrc"', '"--cwd" "./otra"',
                     '"--install.cwd" "./otra"', '"--algo" "--cwd=./otra"'):
            for name in (".yarnrc", "~/.yarn/config"):
                with self.subTest(text=text, name=name):
                    path = self.write(name, text + "\n")
                    self.assertFalse(self.in_force().ignores_scripts())
                    self.assertIsNotNone(self.in_force().registry("a"))  # tampoco se sabe de dónde vienen
                    path.unlink()

    def test_scripts_of_a_command_in_another_folder(self):
        self.workspaces()
        self.write("~/.yarnrc", "ignore-scripts true\n")
        self.write("app/.yarnrc", "ignore-scripts false\n")
        self.write("lib/a/.yarnrc", "ignore-scripts true\n")
        for text, wanted in (("add x", True), ("workspace app add x", False), ("workspace a add x", True),
                             ("workspace nada add x", False), ("workspaces run add x", False), ("global add x", True),
                             ("create x", True)):
            with self.subTest(text=text):
                self.assertEqual(self.in_force(words=text.split()).ignores_scripts(), wanted)
        self.write("~/.yarnrc")
        self.write(".yarnrc", "ignore-scripts true\n")
        self.assertTrue(self.in_force(words=["add", "x"]).ignores_scripts())
        for command in ("global", "create"):  # no leen los del proyecto
            self.assertFalse(self.in_force(words=[command, "add", "x"]).ignores_scripts())
        self.write("~/.config/yarn/global/.yarnrc", "ignore-scripts true\n")
        self.assertTrue(self.in_force(words=["global", "add", "x"]).ignores_scripts())
        self.variables(XDG_DATA_HOME=str(self.home / "datos"))
        self.assertFalse(self.in_force(words=["global", "add", "x"]).ignores_scripts())
        self.write("~/datos/yarn/global/.yarnrc", "ignore-scripts true\n")
        self.assertTrue(self.in_force(words=["global", "add", "x"]).ignores_scripts())
        self.write("~/.yarnrc", 'global-folder "/otra"\n')
        self.assertFalse(self.in_force(words=["global", "add", "x"]).ignores_scripts())

    def test_option_that_does_not_reach_the_other_folder(self):
        """`yarn global add --ignore-scripts` la pierde, y lo escrito antes de `workspace` no le llega al otro yarn."""
        self.workspaces()
        typed = ("--ignore-scripts=true",)
        for text, wanted in (("add x", True), ("global add x", False), ("create x", False), ("workspace app add x", False)):
            self.assertEqual(self.in_force(written=typed, words=text.split()).ignores_scripts(), wanted, text)

    def test_registry_of_a_command_in_another_folder(self):
        self.workspaces()
        self.write("app/.npmrc", f"registry={COMPANY}\n")
        for text, wanted in (("add x", None), ("workspace app add x", "npm.empresa.com"), ("workspace a add x", None),
                             ("global add x", None), ("workspaces run add x", "otro registro")):
            found = self.in_force(words=text.split()).registry("x")
            self.assertEqual(found and found.host, wanted, text)
        self.write(".npmrc", f"registry={NPMJS}\n")
        self.write("~/.npmrc", f"registry={COMPANY}\n")
        for text, wanted in (("add x", None), ("global add x", "npm.empresa.com"), ("create x", "npm.empresa.com")):
            found = self.in_force(words=text.split()).registry("x")
            self.assertEqual(found and found.host, wanted, text)
        self.assertEqual(self.in_force(words=["create", "x"], written=(f"--registry={NPMJS}",)).registry("x").host,
                         "npm.empresa.com")  # tampoco le llega

    def test_order_of_the_registries_that_are_options(self):
        """La orden les gana a los archivos y, entre estos, el de la persona al del proyecto."""
        self.write(".yarnrc", f'"--registry" "{YARNPKG}"\n')
        self.write("~/.npmrc", "registry=https://3.com\n")
        self.assertIsNone(self.host())
        self.write("~/.yarnrc", '"--registry" "https://1.com"\n')
        self.assertEqual(self.host(), "1.com")
        self.assertTrue(self.in_force().registry("a").is_usual)
        self.assertEqual(self.in_force(written=("--registry=https://7.com",)).registry("a").host, "7.com")

    def test_list_of_npm_does_not_count(self):
        """La de los que la persona deja correr scripts: ningún yarn la lee, y solo con el 1 la lee npm-guard."""
        self.write("~/.npmrc", "allow-scripts=esbuild,sharp@1.0.0\n")
        for version in ("4.12.0", "x"):
            self.install(version)
            self.assertEqual(self.in_force().known(), set())

    def test_scripts_of_the_packages(self):
        """Si corren, o no se sabe."""
        closed, opened, old = "enableScripts: false\n", "enableScripts: true\n", "__metadata:\n  version: 8\n"
        for version, person, project, listed, wanted in (
            ("1.22.22", "", "", "", False), ("1.22.22", opened, "", "", False), ("3.8.7", "", "", "", True),
            ("3.8.7", closed, "", "", False), ("3.8.7", "", closed, "", False), ("3.8.7", closed, opened, "", True),
            ("4.12.0", "", "", "", True), ("4.12.0", closed, "", "", False), ("4.14.0", "", "", "", False),
            ("4.14.0", "", "", old, True), ("4.14.0", closed, "", old, False), ("4.14.0", opened, "", "", True),
            ("4.14.0", "", opened, "", True), ("4.14.0", closed, "x: [\n", "", True), ("4.14.0", "x: [\n", "", "", True),
            ("x", "", "", "", True), ("x", closed, "", "", True),
        ):
            self.install(version)
            self.write("~/.yarnrc.yml", person)
            self.write(".yarnrc.yml", project)
            self.write("yarn.lock", listed)
            with self.subTest(version=version, person=person, project=project, listed=listed):
                self.assertIs(self.in_force().runs_scripts, wanted)
        self.install("1.22.22")
        for name in (".yarnrc.yml", "~/.yarnrc.yml"):
            self.write(name, "")
        self.write(".yarnrc", 'yarn-path "./yarn-1.22.22.js"\n')
        self.assertIs(self.in_force().runs_scripts, True)

    def test_why_it_does_not_wait(self):
        for version, wanted in (
            ("1.22.22", ""), ("4.10.0", ""), ("4.17.0", ""),
            ("3.8.7", "yarn 3.8 no tiene espera: hace falta la 4.10 o una más nueva"),
            ("x", "no se sabe qué yarn va a correr: no se sabe qué versión es ~/bin/yarn"),
        ):
            self.install(version)
            with self.subTest(version=version):
                self.assertEqual(self.in_force().why_no_wait, wanted)
        self.install("4.17.0")
        self.write(".yarnrc.yml", "rara: 1\n")
        self.assertEqual(self.in_force().why_no_wait, "~/proyecto/.yarnrc.yml tiene la opción rara")

    def test_what_it_waits_for(self):
        """La espera de los más nuevos mira las versiones, los rangos y «latest». La de una etiqueta la instala como esté."""
        self.install("4.17.0")
        for text, wanted in (("", True), ("latest", True), ("^1", True), ("1.2.3", True), ("next", False), ("beta", False)):
            self.assertIs(self.in_force().waits_for(text), wanted, text)
        self.install("1.22.22")  # el filtro las mira todas
        self.assertTrue(self.in_force().waits_for("next"))

    def test_init_that_brings_another_yarn(self):
        """Con esas opciones, yarn 1 descarga el más nuevo y le pasa la orden: ese lee lo que hay en la carpeta."""
        self.install("1.22.22")
        why = "«yarn init» le pasa la orden al yarn más nuevo, que se descarga en ese momento"
        for text, wanted in (("init", ""), ("init -y", ""), ("init -2", why), ("init -yi berry", why),
                             ("init --install next", why), ("add -2", "")):
            yarn = self.in_force(words=text.split()).yarn
            self.assertEqual((yarn.major, yarn.why), (0 if wanted else 1, wanted), text)
        self.write(".yarnrc.yml", "plugins:\n  - ./x.cjs\n")
        self.assertEqual(self.in_force(words=["init"]).yarn.plugins, "")
        self.assertEqual(self.in_force(words=["init", "-2"]).yarn.plugins, "~/proyecto/.yarnrc.yml")

    def test_options_that_a_file_adds_to_the_command(self):
        for text, wanted in (
            ('"--install.prefer-offline" true',
             "hace que yarn instale lo que ya tiene guardado, y así no hay espera (--prefer-offline)"),
            ('"--offline" true', "hace que yarn instale lo que ya tiene guardado, y así no hay espera (--offline)"),
            (f'"--registry" "{COMPANY}"',
             "cambia el registro con una opción (--registry): los paquetes vendrían de npm.empresa.com"),
            (f'"--algo" "--registry={COMPANY}"',
             "cambia el registro con una opción (--registry): los paquetes vendrían de npm.empresa.com"),
            (f'"--registry={COMPANY[:11]}" true',
             "cambia el registro con una opción (--registry): los paquetes vendrían de npm"),
            ('"--registry" "${X}"', "cambia el registro con una opción (--registry): los paquetes vendrían de otro registro"),
            ('"--cwd" "../otra"', "cambia por dónde pasa lo que se descarga, o qué configuración lee yarn (--cwd)"),
            ('"--install.https-proxy" "http://x.com"',
             "cambia por dónde pasa lo que se descarga, o qué configuración lee yarn (--https-proxy)"),
            ('proxy "http://x.com"', "cambia por dónde pasa lo que se descarga, o en quién se confía (proxy)"),
            ('"--offline" false', None), ('"--install.check-files" true', None), ("lastUpdateCheck 123", None),
        ):
            with self.subTest(text=text):
                self.write(".yarnrc", text + "\n")
                self.assertEqual(self.in_force().changes(), [f"~/proyecto/.yarnrc {wanted}"] if wanted else [])
        self.write(".yarnrc")
        self.write(".yarnrc.yml", '"--offline": true\n')
        self.assertIn("guardado", "".join(self.in_force().changes()))
        self.install("4.12.0")
        self.assertEqual(self.in_force().changes(), [])


class FilterTest(YarnCase):
    def setUp(self):
        super().setUp()
        self.install("1.22.22")
        self.write("package.json", "{}")
        path = self.top / "wait-days"
        patch = mock.patch.object(yarn, "WAIT_DAYS", str(path))
        patch.start()
        self.addCleanup(patch.stop)
        self.wait_days = path

    def plan(self, *words, **options):
        return plan_filter(self.in_force(**options), words)

    def assertWorks(self, *words, registry=YARNPKG):
        self.assertEqual(self.plan(*words), FilterPlan("", registry, 7))

    def assertReason(self, wanted, *words):
        plan = self.plan(*words)
        self.assertIn(wanted, plan.reason)
        self.assertEqual(plan.registry, "")
        self.assertNotIn(SECRET, plan.reason)
        self.assertNotIn(str(self.home), plan.reason)

    def test_works_with_the_public_one(self):
        self.assertWorks()
        self.assertWorks("add", "react", "--dev")
        self.write(".npmrc", f"registry={NPMJS}/\nalways-auth=true\n//registry.npmjs.org/:_authToken={SECRET}\n")
        self.assertWorks(registry=NPMJS)
        self.write(".npmrc", f"@empresa:registry={COMPANY}\n//npm.empresa.com/:_authToken={SECRET}\n")
        self.assertWorks()  # ese scope no pasa por el filtro
        self.write(".yarnrc", 'lastUpdateCheck 123\nyarn-offline-mirror "./guardados"\n')
        self.assertWorks()
        self.write(".yarnrc.yml", f"npmRegistryServer: {COMPANY}\n")
        self.assertWorks()

    def test_what_does_not_change_the_wait(self):
        for name, value in (("YARN_OFFLINE", "true"), ("YARN_CWD", "x"), ("YARN_YARN_PATH", "x"), ("YARN_PLUGINS", "x"),
                            ("YARN_NPM_REGISTRY_SERVER", COMPANY), ("npm_config_ignore_scripts", "true")):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: value}):
                self.assertWorks()
        for name, text, said in (
            (".npmrc", "custom-host-suffix=x.com\n", ""), (".yarnrc", 'env:\n  NODE_OPTIONS "-r ./x"\n', ""),
            (".yarnrc", 'script-shell "/bin/sh"\nnetwork-timeout 1\nignore-engines true\nproduction true\n', ""),
            (".npmrc", "strict-ssl=false\n", "strict-ssl"), (".yarnrc", "strict-ssl false\n", "strict-ssl"),
        ):
            with self.subTest(text=text):
                path = self.write(name, text)
                self.assertWorks()
                wanted = f"~/proyecto/{name} cambia por dónde pasa lo que se descarga, o en quién se confía ({said})"
                self.assertEqual(self.in_force().changes(), [wanted] if said else [])
                path.unlink()

    def test_days_that_the_person_chose(self):
        self.wait_days.write_text("3\n")
        self.assertEqual(self.plan().days, 3)
        self.assertEqual(self.plan(asked=0).days, 0)
        self.wait_days.write_text("0\n")
        self.assertEqual(self.plan().days, 7)
        for text, days in (("0\n", 7), ("3\n", 3)):
            self.wait_days.write_text(text)
            self.assertEqual([self.in_force(asked=asked).wait("a") for asked in (None, 0)], [days, 0])

    def test_which_yarn(self):
        self.install("4.12.0")
        self.assertReason("yarn 4.12 tiene su propia espera")
        self.install("4.9.0")
        self.assertReason("yarn 4.9 no tiene espera: hace falta la 4.10 o una más nueva")
        self.install("x")
        self.assertReason("no se sabe qué yarn va a correr: no se sabe qué versión es ~/bin/yarn")
        self.write("yarn-1.22.22.js", "x")
        self.write(".yarnrc.yml", "yarnPath: yarn-1.22.22.js\n")
        for version in ("1.22.22", "4.12.0", "x"):
            self.install(version)
            self.assertReason("el proyecto trae su propio yarn")

    def test_registry_of_a_company(self):
        text = "el registro principal es npm.empresa.com, por "
        for name, content in (
            (".npmrc", f"registry={COMPANY}\n"), (".yarnrc", f'registry "{COMPANY}"\n'),
            ("~/.yarnrc", f"registry \"{COMPANY}\"\n"),
            ("~/.npmrc", f"registry={COMPANY}\n"), ("~/.npmrc", f"registry=https://ana:{SECRET}@npm.empresa.com/\n"),
        ):
            with self.subTest(name=name, content=content):
                path = self.write(name, content)
                self.assertReason(text + ("" if name.startswith("~") else "~/proyecto/") + name)
                path.unlink()
        for name in ("YARN_REGISTRY", "npm_config_registry", "NPM_CONFIG_REGISTRY"):
            with mock.patch.dict(os.environ, {name: COMPANY}):
                self.assertReason(text + f"la variable {name}")
        self.write(".npmrc", f"registry=http{SECRET}\n")
        self.assertReason("el registro principal es otro registro, por ~/proyecto/.npmrc")
        self.write(".npmrc", "registry=${REGISTRO}\n")
        self.assertReason("el registro principal es otro registro")

    def test_company_that_the_project_hides(self):
        """yarn 1 mira primero todo lo de npm: el .yarnrc del proyecto no le gana al ~/.npmrc."""
        self.write("~/.npmrc", f"registry={COMPANY}\n")
        self.write(".yarnrc", f'registry "{YARNPKG}"\n')
        self.assertReason("npm.empresa.com")

    def test_option_of_a_file(self):
        for text, wanted in (
            (f'"--registry" "{COMPANY}"', "--registry"), (f'"--registry" "{YARNPKG}"', "--registry"),
            (f'"--install.registry" "{COMPANY}"', "--registry"), ('"--proxy" "http://x.com"', "--proxy"),
            ('"--https-proxy" "http://x.com"', "--https-proxy"), ('"--add.cwd" "../otra"', "--cwd"),
            (f'"--algo" "--registry={COMPANY}"', "--registry"), ('"--use-yarnrc" "otro"', "--use-yarnrc"),
        ):
            for name in (".yarnrc", "~/.yarnrc"):
                with self.subTest(text=text, name=name):
                    path = self.write(name, text + "\n")
                    self.assertReason(f"{'~/proyecto/' if name[0] == '.' else ''}{name} le agrega a yarn la opción {wanted}")
                    path.unlink()
        self.write(".yarnrc.yml", f'"--registry": {COMPANY}\n')
        self.assertReason("--registry")

    def test_proxy_of_the_project(self):
        for name, text in ((".npmrc", "proxy=http://x.com\n"), (".yarnrc", 'https-proxy "http://x.com"\n')):
            path = self.write(name, text)
            self.assertReason(f"~/proyecto/{name} cambia el proxy")
            path.unlink()

    ODD_PROXY = "el filtro no entiende el proxy de "

    def assertPasses(self, **wanted):
        plan = self.plan()
        self.assertEqual((plan.reason, plan.proxy, plan.cafile), ("", wanted.get("proxy", ""), wanted.get("cafile", "")))

    def test_proxy_of_the_person(self):
        """yarn 1 mira primero lo suyo, y para https usa el de http si no hay otro. El de un archivo le gana al del entorno."""
        one, other = f"http://ana:{SECRET}@proxy.example:8080", "http://otro.example"
        for npm, yarnrc, wanted in (
            (f"proxy={one}\n", "", one), (f"https-proxy={one}\n", "", one), (f"proxy={other}\nhttps-proxy={one}\n", "", one),
            (f"proxy={other}\n", f'proxy "{one}"\n', one), (f"https-proxy={other}\n", f'proxy "{one}"\n', other),
            ("https-proxy=false\n", "", "false"), (f"proxy={one}\n", "https-proxy false\n", "false"),
            ("proxy=false\n", "", ""), ("proxy=\n", "", ""), ("proxy=null\n", "", ""),
        ):
            with self.subTest(npm=npm, yarnrc=yarnrc):
                self.write("~/.npmrc", npm)
                self.write("~/.yarnrc", yarnrc)
                self.assertPasses(proxy=wanted)
        self.write("~/.npmrc", "proxy=${EMPRESA}\n")
        with mock.patch.dict(os.environ, EMPRESA=one):
            self.assertPasses(proxy=one)
        self.assertReason(self.ODD_PROXY + "~/.npmrc")
        self.write("~/.npmrc", "")
        with mock.patch.dict(os.environ, YARN_PROXY=one):
            self.assertPasses(proxy=one)
        with mock.patch.dict(os.environ, HTTPS_PROXY=one):  # ese ya le llega
            self.assertPasses()

    def test_proxy_that_the_filter_does_not_understand(self):
        for address in (f"https://ana:{SECRET}@proxy.example", "socks5://proxy.example", "http://", "http://x:y"):
            with self.subTest(address=address):
                path = self.write("~/.npmrc", f"proxy={address}\n")
                self.assertReason(self.ODD_PROXY + "~/.npmrc: tiene que ser como http://servidor:puerto")
                path.unlink()
                with mock.patch.dict(os.environ, https_proxy=address):
                    self.assertReason(self.ODD_PROXY + "la variable https_proxy")
                    with mock.patch.dict(os.environ, no_proxy="*"):
                        self.assertWorks()

    def test_certificates(self):
        """Los de la persona son para el filtro. Los del proyecto, no."""
        path = self.write("~/ca.pem", "x")
        for name, text in (("~/.npmrc", "cafile=~/ca.pem\n"), ("~/.npmrc", "cafile=${HOME}/ca.pem\n"),
                           ("~/.npmrc", f"cafile={path}\n"), ("~/.yarnrc", 'cafile "~/ca.pem"\n')):
            with self.subTest(text=text):
                file = self.write(name, text)
                self.assertPasses(cafile=str(path))
                file.unlink()
        with mock.patch.dict(os.environ, NODE_EXTRA_CA_CERTS=str(path)):
            self.assertPasses(cafile=str(path))
        file = self.write("~/.npmrc", "cafile=~/no-está.pem\n")  # yarn lo dice, y sigue sin él
        self.assertPasses()
        file.write_text("ca=-----BEGIN\n")
        self.assertReason("en ~/.npmrc hay un certificado (ca), y el filtro solo lee los de un archivo (cafile)")
        file.unlink()
        for name, text in ((".npmrc", "cafile=x.pem\n"), (".yarnrc", 'cafile "x.pem"\n'), (".npmrc", "ca=x\n")):
            with self.subTest(text=text):
                file = self.write(name, text)
                self.assertReason(f"~/proyecto/{name} cambia en qué certificados se confía")
                file.unlink()

    def test_line_for_the_terminal(self):
        path = self.write("~/ca pem", "x")
        self.write("~/.npmrc", f"proxy=http://x.example\ncafile={path}\n")
        self.assertEqual(self.plan().line(), f"filter\t7\t{YARNPKG}\t{path}\thttp://x.example")
        self.write("~/a\tb", "x")
        self.write("~/.npmrc", "cafile=~/a\tb\n")
        self.assertReason("no se entiende qué archivo de certificados dice ~/.npmrc")

    def names(self, *words, packages=()):
        return plan_filter(self.in_force(words=words), words, packages).names

    def test_packages_that_may_be_private(self):
        """Los que nombran la orden y el proyecto, y que se le piden al registro público. yarn busca la contraseña por la
        dirección del registro, y con el filtro es otra."""
        self.write("package.json", json.dumps({"name": "@empresa/raíz", "workspaces": ["p/*"], "dependencies": {
            "@empresa/a": "1", "b": "1", "@empresa/uno": "1.0.0", "c": "npm:@empresa/c@^2", "@x/z": "npm:z@1"}}))
        self.write("p/uno/package.json", json.dumps({"name": "@empresa/uno", "devDependencies": {
            "@otra/c": "1", "@otra/d": "file:x", "@otra/e": "git@h.example:a/b.git", "@otra/f": "latest"}}))
        self.write("yarn.lock", '"@babel/core@^7", "@babel/core@^7.1":\n  version "7.1.0"\n  dependencies:\n    "@x/y" "1"\n\n'
                                '"@empresa/a@1":\n  version "1.0.0"\n\n"@x/w@file:../w":\n  version "1.0.0"\n\n'
                                '"d@npm:@empresa/d@1":\n  version "1.0.0"\n')
        self.assertEqual(self.names("add", "x", packages=["@otra/x"]), ())  # sin una contraseña, no hay nada que decir
        path = self.write("~/.npmrc", f"//registry.npmjs.org/:_authToken={SECRET}\n")
        wanted = ["@empresa/a", "@empresa/c", "@otra/c", "@otra/f", "@babel/core", "@empresa/d"]
        self.assertEqual([*self.names()], wanted)
        self.assertEqual([*self.names("add", packages=["@nueva/x@^1", "y", "z@npm:@nueva/z", "./@a/b", "@nueva/w@next"])],
                         ["@nueva/x", "@nueva/z", "@nueva/w", *wanted])
        self.assertEqual(self.plan("add", "x").line().split("\t")[5:], wanted)
        self.assertEqual(self.names("global", "add", packages=["@nueva/x"]), ("@nueva/x",))  # el proyecto no cuenta
        path.write_text(f"//registry.npmjs.org/:_authToken={SECRET}\n@empresa:registry={NPMJS}\n")
        self.assertEqual([*self.names()], ["@otra/c", "@otra/f", "@babel/core"])  # esos ya no pasan por el filtro
        self.write("yarn.lock", "x" * 100)
        self.write("package.json", "{")
        self.assertEqual(self.names("add", packages=["@nueva/x"]), ("@nueva/x",))

    def test_names_that_the_filter_does_not_accept(self):
        """Con uno solo, filter.py no diría por qué falló yarn: diría cómo se usa."""
        self.write("~/.npmrc", f"//registry.npmjs.org/:_authToken={SECRET}\n")
        names = ("@a/x", "@a/.b", "@a/.", "@a/..", "@a/b.c", "@.a/b", "@a.b/c", "@a/-b", "@-a/b", "@a/_b", "@_a/b", "@A/B",
                 "@a/b!", "@a'/b", "@a/b*", "@a/~b", "@a/", "@/a", "@a", "a", "@a/b/c", "@a/b c", "@a/b;c", "@a/ñ", "@a/b%2f",
                 "@a/" + "b" * 211, "@a/" + "b" * 212)
        for name in names:
            with self.subTest(name=name):
                self.write("yarn.lock", f'"{name}@1":\n  version "1.0.0"\n\n"@bueno/x@1":\n  version "1.0.0"\n')
                is_good = name[0] == "@" and len(name) <= yarn_filter.MAX_NAME and bool(IS_NAME.fullmatch(name))
                self.assertEqual(self.names(), (name,) * is_good + ("@bueno/x",))
        self.write("yarn.lock", "".join(f'"{name}@1":\n  version "1.0.0"\n\n' for name in names))
        report, said = self.write("~/informe", "days\t7\nmissing\t@a/x\n"), io.StringIO()
        with mock.patch.object(yarn_filter.Registry, "lacks", return_value=False), mock.patch("signal.signal"), \
                contextlib.redirect_stderr(said):
            self.assertEqual(yarn_filter.main(["--private", str(report), NPMJS, "", *self.names()]), 0)
        self.assertTrue(said.getvalue().startswith("npm-guard: el registro público no muestra @a/x. "), said.getvalue())
        self.assertNotIn("Uso:", said.getvalue())

    def test_more_packages_than_the_ones_that_are_asked(self):
        """Uno más que los que mira filter.py: así sabe que faltan."""
        self.write("~/.npmrc", f"//registry.npmjs.org/:_authToken={SECRET}\n")
        self.write("yarn.lock", "".join(f'"@s{number}/x@1":\n  version "1.0.0"\n' for number in range(500)))
        self.assertEqual(len(self.names()), MAX_NAMES + 1)

    def test_whose_password_it_is(self):
        """La que trae un proyecto es de quien lo escribió: con ella, un repositorio podría hacer que se proponga quitar la
        espera a sus paquetes. Solo cuenta la que el proyecto saca de una variable de la persona."""
        self.write("package.json", json.dumps({"dependencies": {"@a/x": "1"}}))
        npmjs, yarnpkg = "//registry.npmjs.org/:_authToken=", "//registry.yarnpkg.com/:_authToken="
        self.variables(NPM_TOKEN=TOKEN, VACIA="")
        for own, brought, is_own in (
            ("", "", False), (npmjs + SECRET, "", True), (yarnpkg + SECRET, "", True), (npmjs + "${NPM_TOKEN}", "", True),
            ("", npmjs + SECRET, False), ("", npmjs + "x${NPM_TOKEN}", False), ("", npmjs + "${NPM_TOKEN}x", False),
            ("", npmjs + "${NPM_TOKEN}${NPM_TOKEN}", False), ("", npmjs + "${NPM_TOKEN}", True),
            ("", yarnpkg + "${NPM_TOKEN}", True), ("", npmjs + "${NO_ESTA}", False), ("", npmjs + "${VACIA}", False),
            ("", npmjs + "${}", False), ("", npmjs, False),
            # yarn usaría la del proyecto
            (npmjs + SECRET, npmjs + SECRET, False), (npmjs + SECRET, npmjs + "x${NPM_TOKEN}", False),
            (npmjs + SECRET, npmjs + "${NPM_TOKEN}", True), (npmjs + SECRET, yarnpkg + SECRET, False),
            (npmjs + SECRET, f"//npm.empresa.com/:_authToken={SECRET}", True),
            (f"//npm.empresa.com/:_authToken={SECRET}", "", False),
            (f"//registry.npmjs.org/:username=ana\n//registry.npmjs.org/:_password={SECRET}", "", True),
        ):
            with self.subTest(own=own, brought=brought):
                self.write("~/.npmrc", own + "\n")
                self.write(".npmrc", brought + "\n")
                self.assertEqual(self.names(), ("@a/x",) * is_own)

    def test_variable_that_the_project_chooses(self):
        """El proyecto puede nombrar cualquier variable, y muchas siempre están. Solo cuenta la que tiene una contraseña de
        npm. Un UUID no: Terminal y los agentes ponen uno propio en las suyas."""
        self.write("package.json", json.dumps({"dependencies": {"@types/x": "1"}}))
        uuid = "0a1b2c3d-4e5f-6789-abcd-ef0123456789"
        self.variables(USER="ana", TERM_SESSION_ID=uuid, OTRO=uuid.upper(), VACIA="", CORTA=TOKEN[:-1], LARGA=TOKEN + "a",
                       SIGNO=TOKEN[:-1] + "-", TILDE=TOKEN[:-1] + "á", LINEA=TOKEN + "\n", ANTES="x" + TOKEN,
                       OTRAS="NPM" + TOKEN[3:], BUENA=TOKEN)
        address = "//registry.npmjs.org/:_authToken"
        for name, line in ((".npmrc", address + "={}\n"), (".yarnrc", f'"{address}" "{{}}"\n')):
            for value, is_own in (("${BUENA}", True), *((value, False) for value in (
                "${HOME}", "${PATH}", "${USER}", "${TERM_SESSION_ID}", "${OTRO}", "${VACIA}", "${CORTA}", "${LARGA}",
                "${SIGNO}", "${TILDE}", "${LINEA}", "${ANTES}", "${OTRAS}", "x${BUENA}", "${BUENA}x", "${BUENA}${BUENA}",
                TOKEN))):
                with self.subTest(name=name, value=value):
                    path = self.write(name, line.format(value))
                    self.assertEqual(self.names(), ("@types/x",) * is_own)
                    self.assertNotIn(TOKEN, self.plan().line())
                    path.unlink()

    def test_password_without_an_address(self):
        for name, text, option in (
            (".npmrc", f"_authToken={SECRET}\n", "_authToken"),
            (".npmrc", f"always-auth=true\n_authToken={SECRET}\n", "_authToken"),
            ("~/.npmrc", f"_auth={SECRET}\n", "_auth"), ("~/.npmrc", f"username=ana\n_password={SECRET}\n", "_password"),
        ):
            with self.subTest(text=text):
                path = self.write(name, text)
                shown = name if name[0] == "~" else f"~/proyecto/{name}"
                self.assertReason(f"en {shown} hay una contraseña de npm sin dirección ({option})")
                path.unlink()
        with mock.patch.dict(os.environ, npm_config__auth=SECRET):
            self.assertReason("en la variable npm_config__auth hay una contraseña de npm sin dirección (_auth)")

    def test_command_in_another_folder(self):
        """`global` y `create` no leen lo del proyecto, y `workspace` lee lo de esa carpeta."""
        self.workspaces()
        company = "el registro principal es npm.empresa.com, por "
        self.write("~/.npmrc", f"registry={COMPANY}\n")
        self.write(".npmrc", f"registry={NPMJS}\n")
        self.assertWorks("add", "x", registry=NPMJS)
        for words in (("global", "add", "x"), ("create", "x"), ("--silent", "global", "add", "x")):
            self.assertReason(company + "~/.npmrc", *words)
            self.assertEqual(plan_filter(self.in_force(words=words), words), self.plan(*words))
        self.write("~/.npmrc")
        self.write(".npmrc", f"registry={COMPANY}\n")
        self.assertReason(company + "~/proyecto/.npmrc", "add", "x")
        self.assertWorks("global", "add", "x")
        self.assertWorks("create", "x")
        self.write(".npmrc")
        self.write("app/.npmrc", f"registry={COMPANY}\n")
        self.assertWorks("add", "x")
        self.assertWorks("workspace", "a", "add", "x")
        self.assertReason(company + "~/proyecto/app/.npmrc", "workspace", "app", "add", "x")
        self.assertReason("no se encontró la carpeta de «yarn workspace»", "workspace", "nada", "add", "x")
        self.assertReason("«yarn workspaces» corre en varias carpetas", "workspaces", "run", "add", "x")
        self.write("app/.npmrc")
        self.write("app/yarn-1.10.0.js", "x")
        self.write("app/.yarnrc", 'yarn-path "yarn-1.10.0.js"\n')
        self.assertReason("el proyecto trae su propio yarn", "workspace", "app", "add", "x")
        self.write("app/.yarnrc", '"--offline" true\n')
        self.assertReason("~/proyecto/app/.yarnrc pide instalar sin internet (--offline)", "workspace", "app", "add", "x")
        for words in (("workspace", "a", "add", "x", "--offline"), ("workspace", "a", "add", "x", "--", "--offline"),
                      ("--offline", "workspace", "a", "add", "x")):  # al otro yarn le llega también lo que va después de --
            self.assertReason("se pide instalar sin internet (--offline)", *words)

    def test_folder_of_what_is_global(self):
        for name, text in ((".yarnrc", 'global-folder "./x"\n'), (".npmrc", "global-folder=./x\n"),
                           ("~/.yarnrc", 'global-folder "/x"\n'), (".yarnrc", '"--global.global-folder" "./x"\n')):
            with self.subTest(name=name, text=text):
                path = self.write(name, text)
                shown = name if name[0] == "~" else f"~/proyecto/{name}"
                for command in ("global", "create"):
                    self.assertReason(f"no se sabe dónde deja yarn lo global: {shown} cambia esa carpeta", command, "add", "x")
                self.assertEqual(self.plan("add", "x").reason, "")
                path.unlink()
        self.assertReason("no se sabe dónde deja yarn lo global: la orden cambia esa carpeta", "--global-folder", "x", "global",
                          "add", "x")
        with mock.patch.dict(os.environ, YARN_GLOBAL_FOLDER="/x"):
            self.assertReason("la variable YARN_GLOBAL_FOLDER cambia esa carpeta", "global", "add", "x")

    def test_what_global_takes_from_the_project(self):
        self.write("~/bin/node", "x").chmod(0o755)
        for name, text, option in (
            (".yarnrc", 'cache-folder "./x"\n', "cache-folder"),
            (".npmrc", "preferred-cache-folder=./x\n", "preferred-cache-folder"),
            (".yarnrc", '"--cache-folder" "./x"\n', "cache-folder"), (".yarnrc", '"--link-folder" "./x"\n', "link-folder"),
            ("~/.yarnrc", 'preferred-cache-folder "./x"\n', "preferred-cache-folder"),
        ):
            with self.subTest(name=name, text=text):
                path = self.write(name, text)
                shown = name if name[0] == "~" else f"~/proyecto/{name}"
                wanted = f"«yarn global» usaría la carpeta con paquetes que dice {shown} ({option})"
                self.assertReason(wanted, "global", "add", "x")
                self.assertReason("«yarn create» ", "create", "x")
                self.assertWorks("add", "x")
                path.unlink()
        self.assertReason("la orden tiene la opción --cache-folder", "global", "add", "x", "--cache-folder", "x")
        self.assertReason("la orden tiene la opción --link-folder", "--link-folder=x", "global", "add", "x")
        self.write("~/.yarnrc", f'cache-folder "./guardado"\nyarn-offline-mirror "./guardados"\n')
        self.write(".yarnrc", 'yarn-offline-mirror "./guardados"\n')
        for words in (("global", "add", "x"), ("create", "x"), ("add", "x", "--cache-folder", "x")):
            self.assertWorks(*words)

    def test_wait_is_the_one_of_the_filter(self):
        """Si el filtro no sirve, no hay espera, aunque se le digan los días."""
        self.assertEqual(self.in_force(asked=7, words=["add", "x"]).wait("x"), 7)
        self.assertEqual(self.in_force(asked=7, words=["add", "x", "--offline"]).wait("x"), 0)
        self.write(".npmrc", f"registry={COMPANY}\n")
        self.assertEqual(self.in_force(asked=7, words=["add", "x"]).wait("x"), 0)
        self.assertEqual(self.in_force(asked=7, words=["global", "add", "x"]).wait("x"), 7)

    def test_offline(self):
        for words in (("install", "--offline"), ("--prefer-offline", "add", "a"), ("--offline=true",)):
            self.assertReason("se pide instalar sin internet (--", *words)
        self.assertWorks("add", "a", "--", "--offline")
        for text, option in (('"--install.prefer-offline" true', "--prefer-offline"), ('"--offline" true', "--offline")):
            self.write(".yarnrc", text + "\n")
            self.assertReason(f"~/proyecto/.yarnrc pide instalar sin internet ({option})")
        self.write(".yarnrc", '"--offline" false\n')
        self.assertWorks()
        self.write(".npmrc", "offline=true\n")  # yarn 1 no toma esa de npm
        self.assertWorks()

    def test_options_of_the_command(self):
        for words in (("--registry", COMPANY, "add", "a"), (f"--registry={YARNPKG}",), ("--proxy", "x"), ("--use-yarnrc", "x"),
                      ("--no-default-rc",), ("--cwd", "x")):
            self.assertReason(f"la orden tiene la opción {words[0].partition('=')[0]}", *words)

    def test_what_could_not_be_read(self):
        for name, text in ((".npmrc", "\\x=1\n"), (".yarnrc", "\tx\n"), (".yarnrc.yml", "\tx\n"), ("~/.npmrc", "a\0"),
                           ("~/.yarnrc", "a 'b'\n")):
            with self.subTest(name=name):
                path = self.write(name, text)
                self.assertReason("no se ")
                path.unlink()
        path = self.write("~/.yarnrc", "x 1\n")
        path.chmod(0)
        self.assertReason("no se puede leer")


class BringsTest(YarnCase):
    """Lo que trae el proyecto y project.py cuenta."""

    def setUp(self):
        super().setUp()
        self.write("package.json", {})

    def test_key_of_a_change(self):
        """Antes de yarn 4 vale el mismo texto. Entre la 4.0 y la 4.18 no se sabe si a la clave le falta «npm:»."""
        for version, written, asked, wanted in (
            ("4.19.0", "^1", "^1", True), ("4.19.0", "npm:^1", "^1", True), ("4.12.0", "npm:^1", "^1", True),
            ("4.12.0", "^1", "^1", None), ("3.6.0", "^1", "^1", True), ("3.6.0", "npm:^1", "npm:^1", True),
            ("3.6.0", "npm:^1", "^1", None), ("4.19.0", "^1", "^2", False), ("3.6.0", "^1", "^2", False),
            ("x", "^1", "^1", None), ("x", "^1", "^2", False),
        ):
            self.install(version)
            with self.subTest(version=version, written=written, asked=asked):
                self.assertIs(self.in_force().is_same_range(written, asked), wanted)

    def test_folders_with_what_was_downloaded(self):
        """Solo las del proyecto que yarn va a usar. Lo que dice una variable vale antes que el archivo."""
        self.install("4.12.0")
        for values, own, text, wanted in (
            ({}, "", "", []), ({}, "", "enableGlobalCache: false\n", [".yarn/cache"]),
            ({}, "enableGlobalCache: false\n", "", [".yarn/cache"]),
            ({"YARN_ENABLE_GLOBAL_CACHE": "false"}, "", "enableGlobalCache: true\n", [".yarn/cache"]),
            ({"YARN_ENABLE_GLOBAL_CACHE": "true"}, "", "enableGlobalCache: false\n", []),
            ({}, "enableGlobalCache: false\ncacheFolder: /otra\n", "", []),
            ({}, "", "enableGlobalCache: false\ncacheFolder: ./a/../b\n", ["b"]),
        ):
            self.write("~/.yarnrc.yml", own)
            self.write(".yarnrc.yml", text)
            with self.subTest(values=values, own=own, text=text), mock.patch.dict(os.environ, values):
                self.assertEqual(self.in_force().kept_folders(), {str(self.root / one): True for one in wanted})

    def test_files_with_variables(self):
        """Si alguien dice cuáles, el de siempre no cuenta."""
        for version, own, text, wanted in (
            ("4.12.0", "", "", [".env.yarn"]), ("3.6.0", "", "", []), ("1.22.22", "", "", []), ("x", "", "", [".env.yarn"]),
            ("4.12.0", "", "injectEnvironmentFiles: []\n", []), ("4.12.0", "injectEnvironmentFiles: []\n", "", []),
            ("4.12.0", "injectEnvironmentFiles:\n  - .mio\n", "injectEnvironmentFiles:\n  - .a?\n  - b/.c\n", [".a", "b/.c"]),
        ):
            self.install(version)
            self.write("~/.yarnrc.yml", own)
            self.write(".yarnrc.yml", text)
            with self.subTest(version=version, own=own, text=text):
                self.assertEqual(self.in_force().variable_files(), [str(self.root / one) for one in wanted])

    def test_plugins(self):
        self.install("4.12.0")
        self.write(".yarnrc.yml", "plugins:\n  - a.cjs\n  - path: b.cjs\n    spec: https://malo.example/b.js\n"
                   "    checksum: x\n")
        in_force = self.in_force()
        self.assertEqual([in_force.plugins_in(source) for source in in_force.project if source.part == "yarn"],
                         [(["a.cjs", "b.cjs"], ["https://malo.example/b.js"])])
        self.write(".yarnrc.yml", "plugins: [{path: x.cjs}]\n")
        in_force = self.in_force()
        self.assertEqual([in_force.plugins_in(source)[0] for source in in_force.project if source.part == "yarn"], [["x.cjs"]])

    def test_files_that_are_a_yarn(self):
        """Todos los que elige un archivo del proyecto, aunque solo uno corra."""
        self.install("1.22.22")
        self.write(".yarnrc", 'yarn-path "./a.js"\n')
        self.write(".yarnrc.yml", "yarnPath: b.cjs\n")
        self.write("b.cjs")
        found = {os.path.basename(one.path): one.why for one in self.in_force().chosen_files()}
        self.assertEqual(found, {"a.js": "el que elige ~/proyecto/.yarnrc no existe", "b.cjs": ""})
        self.assertIn(str(self.root / ".corepack.env"), self.in_force().files_that_choose())

    def test_what_the_person_already_said(self):
        """Si el proyecto repite lo que dice la persona, no cambia nada."""
        self.install("4.14.0")
        same = 'checksumBehavior: update\napprovedGitRepositories:\n  - "https://github.com/u/*"\n'
        self.write(".yarnrc.yml", same)
        self.assertEqual(len(self.in_force().changes()), 2)
        self.write("~/.yarnrc.yml", same)
        self.assertEqual(self.in_force().changes(), [])

    def test_list_that_is_not_used(self):
        for version, words, wanted in (
            ("1.22.22", ("install", "--no-lockfile"), ["la orden que escribiste"]), ("1.22.22", ("install",), []),
            ("4.12.0", ("install", "--no-lockfile"), []),
        ):
            self.install(version)
            with self.subTest(version=version, words=words):
                self.assertEqual([source.shown for source, _ in self.in_force(words=words).other_list()], wanted)


class HostileTest(YarnCase):
    def test_big_files_take_time_in_proportion(self):
        size = 200_000
        for name, text in (
            (".yarnrc.yml", "".join(f"k{number}: 1\n" for number in range(20_000))),
            (".yarnrc.yml", "npmPreapprovedPackages:\n" + "- a\n" * 20_000),
            (".yarnrc.yml", "npmScopes:\n" + "".join(f"  s{number}: {{a: 1}}\n" for number in range(9_000))),
            (".yarnrc.yml", "a: [" + "b," * size + "]"), (".yarnrc.yml", "npmScopes:\n  a:\n    b: " + "x" * size + "\n"),
            (".yarnrc.yml", "npmScopes:\n  a:\n    b: x" + " " * size + "x\n"),
            (".yarnrc", "".join(f"k{number} 1\n" for number in range(20_000))), (".yarnrc", '"--' + "a." * size + '" b\n'),
        ):
            with self.subTest(text=text[:20]):
                path = self.write(name, text)
                start = time.process_time()
                in_force = self.in_force()
                in_force.changes(), in_force.wait("@s1/a"), in_force.registry("@s1/a"), plan_filter(in_force, [])
                [in_force.registry_changes(source) for source in in_force.project]
                self.assertLess(time.process_time() - start, 5)
                path.unlink()


class SecretTest(YarnCase):
    def test_no_password_is_shown_or_kept(self):
        self.write("package.json", "{}")
        self.write(".npmrc", f"_authToken={SECRET}\n//a.com/:_password={SECRET}\nregistry=https://ana:{SECRET}@a.com/\n"
                             f"proxy=http://ana:{SECRET}@b.com\n")
        self.write(".yarnrc", f'_authToken "{SECRET}"\nregistry "https://ana:{SECRET}@a.com/"\n'
                              f'"--registry" "https://ana:{SECRET}@a.com/"\n')
        self.write(".yarnrc.yml", f"npmAuthToken: {SECRET}\nnpmScopes:\n  a:\n    npmAuthIdent: ana:{SECRET}\n"
                                  f"    npmRegistryServer: https://ana:{SECRET}@a.com\n"
                                  f"npmRegistries:\n  //a.com:\n    npmAuthToken: {SECRET}\n"
                                  f"httpProxy: http://ana:{SECRET}@b.com\n")
        self.variables(npm_config__auth=SECRET, YARN_NPM_AUTH_TOKEN=SECRET, YARN__PASSWORD=SECRET,
                       YARN_REGISTRY=f"https://ana:{SECRET}@a.com/",
                       YARN_NPM_REGISTRY_SERVER=f"https://ana:{SECRET}@a.com/")
        for version in ("1.22.22", "4.12.0", "x"):
            self.install(version)
            in_force = self.in_force()
            shown = [*in_force.changes(), in_force.registry("a").host, *in_force.registry("@a/b"),
                     plan_filter(in_force, ["add"]).reason, in_force.yarn.why]
            shown += [text for source in in_force.project for text, *_ in in_force.registry_changes(source)]
            self.assertNotIn(SECRET, "\n".join(map(str, shown)))
            for source in (*in_force.variables, *in_force.project):
                kept = [name for name, value in source.options.items()
                        if SECRET in value and "@a.com" not in value and "@b.com" not in value]
                self.assertEqual(kept, [], source.shown)


if __name__ == "__main__":
    unittest.main()
