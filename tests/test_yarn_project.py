"""Pruebas de src/npm-guard/yarn_project.py: qué corre npm-guard antes y después de yarn 1, y qué dice al final.

Sin red: el registro es un diccionario, o un servidor de esta Mac. Ningún yarn corre aquí: el proyecto se escribe como lo deja
yarn 1.22.22, y los scripts solo anotan que corrieron.
"""
import contextlib
import http.server
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_yarn_scripts import INTEGRITY, ScriptsCase  # noqa: E402

import yarn_project  # noqa: E402
from yarn_published import NotPublished  # noqa: E402
from yarn_run import linked_at  # noqa: E402

STAGES = ("prepreinstall", "preinstall", "install", "postinstall", "prepublish", "prepublishOnly", "prepare", "postprepare")
INNER = ("preinstall", "install", "postinstall")


class ProjectCase(ScriptsCase):
    def setUp(self):
        super().setUp()
        self.allow("permitido")
        self.linked()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)

    def allow(self, *entries):
        (self.home / ".npmrc").write_text(f"allow-scripts={','.join(entries)}\n")

    def linked(self, **artifacts):
        """El .yarn-integrity que escribe yarn después de enlazar."""
        self.write(INTEGRITY, {"systemParams": "x", "modulesFolders": ["node_modules"], "flags": [], "linkedModules": [],
                               "topLevelPatterns": [], "lockfileEntries": {}, "files": [], "artifacts": artifacts})

    def mark(self, text, then=""):
        return f"echo '{text}' >> '{self.marks}'{then}"

    def project(self, place="", stages=STAGES, label="", **more):
        """El package.json de esa carpeta, con un script que anota en cada etapa."""
        name = place.rpartition("/")[2] or "p"
        scripts = {stage: self.mark(f"{label or name} {stage}") for stage in stages}
        self.write(f"{place}/package.json".lstrip("/"), {
            "name": name, "version": "1.2.3", "private": True, "scripts": {**scripts, **more.pop("scripts", {})}, **more})

    def workspaces(self):
        """«a» necesita a «b»."""
        self.project(workspaces=["packages/*"])
        self.project("packages/a", dependencies={"b": "1.2.3"})
        self.project("packages/b")

    def order(self, when, order="install", *options, code=0, folder="", linked="", **variables):
        """Lo que anotaron los scripts. Con `linked` vacío, yarn volvió a enlazar todo."""
        line = [when, "--folder", json.dumps(str(folder or self.root)), "--order", order, "--linked", linked, "--yarn", "1.22",
                *options]
        with mock.patch.dict(os.environ, {**self.environment, **variables}, clear=True), \
                contextlib.redirect_stderr(io.StringIO()) as said:
            found = yarn_project.run(line, self.get)
        self.said = said.getvalue()
        self.last = "".join(line for line in self.said.splitlines(True) if "corre el script" not in line)
        self.assertEqual(code, found, self.said)
        return self.noted()

    @staticmethod
    def of(name, *stages):
        return [f"{name} {stage}" for stage in stages]


class StagesTest(ProjectCase):
    """Cada fila de la tabla: qué corre yarn 1.22.22 en cada orden."""

    def setUp(self):
        super().setUp()
        self.bring(**self.marking("permitido"))
        self.members = [*self.of("b", *INNER), *self.of("a", *INNER)]  # primero el que otro necesita

    def test_install(self):
        self.workspaces()
        self.assertEqual(self.of("p", "preinstall"), self.order("before"))
        self.assertEqual("", self.last)
        self.assertEqual(["permitido", *self.members, *self.of("p", "install", "postinstall", "prepublish", "prepare")],
                         self.order("after"))
        self.assertEqual("", self.last)

    def test_nothing_to_do(self):
        """Si yarn no volvió a escribir .yarn-integrity, los del área de trabajo no corren. Los del proyecto, sí."""
        self.workspaces()
        linked = linked_at(str(self.root))
        self.assertNotEqual("", linked)
        self.assertEqual(["permitido", *self.of("p", "install", "postinstall", "prepublish", "prepare")],
                         self.order("after", linked=linked))
        self.assertNotEqual(linked, linked_at(str(self.root)), "npm-guard anotó ahí lo que construyó")
        self.assertEqual(self.of("p", "install", "postinstall", "prepublish", "prepare"),
                         self.order("after", linked=linked_at(str(self.root))))
        self.assertEqual("", linked_at(str(self.home)))

    def test_add(self):
        self.workspaces()
        self.assertEqual(self.of("p", "preinstall"), self.order("before", "add"))
        self.assertEqual(["permitido", *self.members, *self.of("p", "install", "postinstall", "prepublish", "prepare")],
                         self.order("after", "add"))

    def test_remove_and_upgrade(self):
        """Del proyecto, ninguno."""
        self.workspaces()
        for order in ("remove", "upgrade", "upgrade-interactive"):
            with self.subTest(order):
                self.assertEqual([], self.order("before", order))
                self.assertEqual(self.members, [one for one in self.order("after", order) if one != "permitido"])

    def test_production(self):
        self.workspaces()
        self.project(workspaces=["packages/*"], scripts={"install": f"echo \"p $NODE_ENV\" >> '{self.marks}'"})
        self.assertEqual(["permitido", *self.members, "p production", "p postinstall"],
                         self.order("after", "install", "--production"))

    def test_inside_a_workspace(self):
        """Los de esa carpeta, y no los de la raíz."""
        self.workspaces()
        inside = self.root / "packages" / "a"
        self.assertEqual(self.of("a", "preinstall"), self.order("before", folder=inside))
        self.assertEqual(["permitido", *self.of("a", "install", "postinstall", "prepublish", "prepare")],
                         self.order("after", folder=inside, linked=linked_at(str(self.root))))
        self.assertEqual([*self.members, *self.of("a", "install", "postinstall", "prepublish", "prepare")],
                         self.order("after", "add", folder=inside))

    def test_without_project(self):
        self.workspaces()
        self.assertEqual([], self.order("before", "install", "--without-project"))
        self.assertEqual(["permitido"], self.order("after", "install", "--without-project"))

    def test_two_that_need_each_other(self):
        self.project(stages=(), workspaces=["packages/*"])
        self.project("packages/a", ("install",), devDependencies={"b": "*"})
        self.project("packages/b", ("install",), dependencies={"a": "*"})
        self.assertCountEqual(["permitido", "a install", "b install"], self.order("after"))

    def test_without_scripts(self):
        """Tampoco hace falta node: puede que solo lo cargue una función de la persona."""
        self.project(stages=())
        self.allow()
        self.node.unlink()
        self.assertEqual([], self.order("before"))
        self.assertEqual([], self.order("after"))

    def test_binding_gyp(self):
        """yarn compila un proyecto que tiene un binding.gyp y no dice cómo."""
        self.project(stages=("postinstall",))
        self.write("binding.gyp")
        self.write("node_modules/.bin/node-gyp", f"#!/bin/sh\necho \"node-gyp $*\" >> '{self.marks}'\n").chmod(0o755)
        self.assertEqual(["permitido", "node-gyp rebuild", "p postinstall"], self.order("after"))


class FailTest(ProjectCase):
    """Lo que falla detiene lo que sigue, con su código."""

    def test_preinstall(self):
        self.project(scripts={"preinstall": self.mark("p preinstall", "; exit 7")})
        self.assertEqual(["p preinstall"], self.order("before", code=7))
        self.assertEqual(
            "npm-guard: el script «preinstall» del proyecto terminó con el código 7. No se instaló nada.\n", self.last)

    def test_script_of_the_project(self):
        self.project(scripts={"postinstall": self.mark("p postinstall", "; exit 3")})
        self.assertEqual(self.of("p", "install", "postinstall"), self.order("after", code=3))
        self.assertEqual("npm-guard: el script «postinstall» del proyecto terminó con el código 3. No corrieron los que "
                         "siguen: prepublish, prepare.\n", self.last)

    def test_script_of_a_workspace(self):
        self.workspaces()
        self.project("packages/b", scripts={"install": self.mark("b install", "; exit 5")})
        self.assertEqual(self.of("b", "preinstall", "install"), self.order("after", code=5))
        self.assertIn("npm-guard: el script «install» de «packages/b» terminó con el código 5. No corrieron los que siguen, "
                      "tampoco los del proyecto.\n", self.last)

    def test_script_of_a_package(self):
        self.project()
        self.bring(scripts={"postinstall": "echo no hay red; exit 9"})
        self.assertEqual([], self.order("after", code=9))
        self.assertIn("  · permitido@1.0.0: su script «postinstall» terminó con el código 9\n", self.last)
        self.assertIn("npm-guard: los scripts del proyecto no corrieron.\n", self.last)

    def test_optional_package(self):
        """Si es opcional se sigue, y se dice."""
        self.project(optionalDependencies={"permitido": "1.0.0"})
        self.bring(scripts={"postinstall": "exit 9"})
        self.assertEqual(self.of("p", "install", "postinstall", "prepublish", "prepare"), self.order("after"))
        self.assertIn("Es opcional, así que se siguió", self.last)

    def test_signal(self):
        self.listen(signal.SIGINT)
        self.project(scripts={"install": self.mark("p install", "; kill -INT $$")})
        self.assertEqual(["p install"], self.order("after", code=130))
        self.assertEqual("npm-guard: se detuvo antes de terminar, y puede faltar algún script de instalación. Para correr los "
                         "que falten: yarn install\n", self.last)

    def test_ctrl_c(self):
        """La tecla le llega también al script, que puede terminar bien. Lo que sigue no corre."""
        self.listen(signal.SIGINT)
        os.mkfifo(self.home / "corre")
        waits = f"trap 'exit 0' INT; echo > '{self.home}/corre'; for a in $(jot 200); do sleep 0.05; done"
        self.project(scripts={"install": waits})

        def press():
            (self.home / "corre").read_text()
            os.kill(os.getpid(), signal.SIGINT)
            time.sleep(0.3)
            os.system(f"/usr/bin/pkill -INT -P {os.getpid()} sh")

        presses = threading.Thread(target=press)
        presses.start()
        self.assertEqual([], self.order("after", code=130))
        presses.join()
        self.assertIn("se detuvo antes de terminar", self.last)

    def test_script_that_ignores_term(self):
        """Se cerró la Terminal y el script no termina: se lo obliga, o quedaría para siempre con la carpeta privada."""
        self.listen(signal.SIGTERM)
        os.mkfifo(self.home / "corre")
        waits = f"trap '' TERM; echo > '{self.home}/corre'; for a in $(jot 100); do sleep 0.05; done"
        self.project(stages=(), scripts={"install": waits})

        def close():
            (self.home / "corre").read_text()
            os.kill(os.getpid(), signal.SIGTERM)

        closes, start = threading.Thread(target=close), time.monotonic()
        closes.start()
        with mock.patch.object(yarn_project, "GRACE", 0.3):
            self.assertEqual([], self.order("after", code=143))
        closes.join()
        self.assertLess(time.monotonic() - start, 3)
        self.assertIn("se detuvo antes de terminar", self.last)

    def test_signal_before_yarn(self):
        self.listen(signal.SIGINT)
        self.project(scripts={"preinstall": "kill -INT $$"})
        self.assertEqual([], self.order("before", code=130))
        self.assertEqual("npm-guard: se detuvo antes de terminar, y no se instaló nada.\n", self.last)

    def test_unreadable_manifest(self):
        self.project()
        self.write("package.json", "{")
        self.assertEqual([], self.order("after", "install", code=1))
        self.assertIn("npm-guard: no se pudo leer package.json, así que los scripts del proyecto no corrieron.\n", self.last)

    def test_without_node(self):
        """El de nvm lo puede cargar una función de la persona la primera vez."""
        self.project()
        self.node.unlink()
        self.assertEqual([], self.order("before", code=1))
        self.assertEqual("npm-guard: no se encontró node, así que «preinstall» no corrió, y no se instaló nada. Escribe node "
                         "--version, y repite la orden.\n", self.last)


# Corre yarn_scripts.py como lo corre npm-guard.zsh, y lo deja esperando en un punto: al cargar un módulo, o al preguntar
# en qué carpeta está. Avisa por una tubería cuando llegó ahí.
WAITS_AT = """
import os, runpy, sys, time
program, point, ready, *rest = sys.argv[1:]
sys.argv = [program, *rest]
real, waited = os.getcwd, []

def wait():
    if not waited:
        waited.append(1)
        open(ready, "w").close()
        time.sleep(30)

class Slow:
    @staticmethod
    def find_spec(name, *_):
        if name == point:
            wait()

sys.meta_path.insert(0, Slow)
os.getcwd = lambda: wait() if point == "getcwd" and not waited else real()
runpy.run_path(program, run_name="__main__")
"""
STOPPED_AFTER = ("npm-guard: se detuvo antes de terminar, y puede faltar algún script de instalación. Para correr los que "
                 "falten: yarn install\n")


class EarlySignalTest(ProjectCase):
    """Ctrl-C, Ctrl-\\, TERM y HUP desde la primera línea de yarn_scripts.py, cuando todavía no corre ningún script: el texto
    de siempre, el código de la señal, y ningún error de Python."""

    def stop(self, number, point, when="after", *options):
        program = self.home / "espera.py"
        program.write_text(WAITS_AT)
        ready = self.home / f"lista-{number}-{point}-{when}"
        os.mkfifo(ready)
        line = [sys.executable, "-I", "-B", str(program), str(Path(yarn_project.__file__).with_name("yarn_scripts.py")), point,
                str(ready), when, "--folder", json.dumps(str(self.root)), "--order", "install", "--linked", "", *options]

        def as_in_a_terminal():  # tests/run.zsh ignora Ctrl-C
            for one in (signal.SIGINT, signal.SIGQUIT, signal.SIGTERM, signal.SIGHUP):
                signal.signal(one, signal.SIG_DFL)

        process = subprocess.Popen(line, cwd=self.root, env={**self.environment, "TMPDIR": str(self.private)},
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   preexec_fn=as_in_a_terminal)
        self.addCleanup(process.kill)
        ready.read_text()
        time.sleep(0.1)
        process.send_signal(number)
        _, said = process.communicate(timeout=20)
        return process.returncode, said.decode()

    def test_after(self):
        self.project()
        self.bring(**self.marking("permitido"))
        for point in ("answers", "yarn_project", "getcwd"):  # al cargar lo primero, lo último, y ya en la orden
            for number in (signal.SIGINT, signal.SIGQUIT, signal.SIGTERM, signal.SIGHUP):
                with self.subTest(point=point, number=number):
                    self.assertEqual((128 + number, STOPPED_AFTER), self.stop(number, point))
        self.assertEqual([], self.noted())

    def test_before(self):
        self.project()
        for point in ("answers", "getcwd"):
            with self.subTest(point=point):
                self.assertEqual((130, "npm-guard: se detuvo antes de terminar, y no se instaló nada.\n"),
                                 self.stop(signal.SIGINT, point, "before", "--preinstall"))
        self.assertEqual([], self.noted())

    def test_other_orders(self):
        """Lo que se dice es cierto para la orden: con `create` no hay nada que repetir, y la de un script dice lo suyo."""
        code, said = self.stop(signal.SIGINT, "getcwd", "after", "--order", "create", "--without-project")
        self.assertEqual((130, True), (code, said.startswith("npm-guard: con «yarn create» no corre")), said)
        code, said = self.stop(signal.SIGTERM, "getcwd", "after", "--force", "--production")
        self.assertEqual((143, True), (code, said.endswith("yarn install --production --force\n")), said)


class VariablesTest(ProjectCase):
    """Los scripts del proyecto corren con lo mismo que les da yarn 1."""

    def seen(self, text, when="after", order="install", *options, **variables):
        """Lo que ve un script del proyecto."""
        self.project(stages=(), scripts={"preinstall" if when == "before" else "install":
                                           f"printf '%s\\n' \"{text}\" >> '{self.marks}'"},
                     config={"port": "80 80"}, description="dos\nlíneas")
        return self.order(when, order, *options, **variables)

    def test_as_yarn(self):
        self.assertEqual(["install 1.2.3 p 80 80"], self.seen(
            "$npm_lifecycle_event $npm_package_version $npm_package_name $npm_package_config_port"))
        self.assertEqual([str(self.node)], self.seen("$NODE"))
        self.assertEqual([str(self.root)], self.seen("$INIT_CWD"))
        self.assertEqual(['"dos\\nlíneas"'], self.seen("$npm_package_description"))
        self.assertRegex(self.seen("$npm_config_user_agent")[0], r"\Ayarn/1\.22 npm/\? node/\? darwin \w+\Z")
        self.assertEqual([{"remain": [], "cooked": ["add"], "original": ["add"]}],
                         [json.loads(one) for one in self.seen("$npm_config_argv", "before", "add")])

    def test_execpath(self):
        """yarn 1 pone ahí su yarn.js. Hay quien lo corre con node, y quien mira si la ruta dice «npm»."""
        path = self.seen("$npm_execpath")[0]
        self.assertTrue(path.endswith("/yarn.js"), path)
        self.assertNotIn("npm", os.path.relpath(path, self.private))
        self.program("bin/node", f"echo \"node $*\" >> '{self.marks}'")
        script = f'head -1 "$npm_execpath" >> \'{self.marks}\'; "$npm_execpath" add x; node "$npm_execpath" -v'
        self.project(stages=(), scripts={"install": script})
        first, *ran = [one for one in self.order("after") if "execPath" not in one]
        self.assertEqual("#!/usr/bin/env node", first)
        self.assertEqual([("node", "yarn.js add x"), ("node", "yarn.js -v")],
                         [(one.split(" ")[0], one.rpartition("/")[2]) for one in ran])

    def test_whole_environment(self):
        """La persona confió en el proyecto, y no hay nada que esconderle: corre como con yarn."""
        self.assertEqual(["clave --import=x"], self.seen(
            "$MI_TOKEN $NODE_OPTIONS", MI_TOKEN="clave", NODE_OPTIONS="--import=x"))

    def test_path(self):
        """Primero node y yarn, después los programas de sus paquetes, y al final los de la persona."""
        path = self.seen("$PATH")[0].split(":")
        self.assertEqual([str(self.root / "node_modules" / ".bin"), *self.environment["PATH"].split(":")], path[1:])
        self.assertTrue(path[0].startswith(str(self.private)), path)

    def test_env_block(self):
        """El de .yarnrc, que la persona vio al confiar. Vale entero el del archivo más cercano."""
        (self.home / ".yarnrc").write_text('env:\n  OTRA "de la persona"\n  DE_AFUERA "x"\n')
        self.write(".yarnrc", 'env:\n  VERDE "del proyecto"\n  OTRA "suya"\n  PRUEBA true\n')
        self.assertEqual(["del proyecto|suya||true"], self.seen("$VERDE|$OTRA|$DE_AFUERA|$PRUEBA", OTRA="del entorno"))

    def test_env_block_is_read_before_the_packages_run(self):
        """Un paquete permitido no les cambia las variables a los scripts del proyecto."""
        self.bring(scripts={"postinstall": f"printf 'env:\\n  VERDE \"del paquete\"\\n' > '{self.root}/.yarnrc'"})
        self.write(".yarnrc", 'env:\n  VERDE "del proyecto"\n')
        self.assertEqual(["del proyecto"], self.seen("$VERDE"))
        self.assertIn("del paquete", (self.root / ".yarnrc").read_text())

    def test_plug_n_play(self):
        self.write(".pnp.js")
        self.assertEqual([f"--require {self.root}/.pnp.js --import=x"], self.seen("$NODE_OPTIONS", NODE_OPTIONS="--import=x"))

    def test_production(self):
        self.assertEqual(["production"], self.seen("$NODE_ENV", "after", "install", "--production"))

    def test_reads_what_the_person_types(self):
        """Un script puede preguntar algo."""
        self.project(stages=(), scripts={"install": f"read one; echo \"$one\" >> '{self.marks}'"})
        reads, writes = os.pipe()
        os.write(writes, "sí\n".encode())
        os.close(writes)
        kept = os.dup(0)
        os.dup2(reads, 0)
        try:
            self.assertEqual(["sí"], self.order("after"))
        finally:
            os.dup2(kept, 0)
            os.close(kept)
            os.close(reads)


class NestedTest(ProjectCase):
    """Un script del proyecto que corre yarn."""

    def setUp(self):
        super().setUp()
        self.yarn = self.program("yarn/bin/yarn", f"echo \"$PWD|$*|$YARN_IGNORE_SCRIPTS\" >> '{self.marks}'")
        (self.home / "yarn/package.json").write_text(json.dumps({"name": "yarn", "version": "1.22.22"}))
        (self.home / "bin/yarn").symlink_to(self.yarn)
        self.write("client/package.json", {"name": "client", "scripts": {"postinstall": "x"}})

    def nested(self, script):
        self.project(stages=(), scripts={"postinstall": script})
        return self.order("after", YARN_IGNORE_SCRIPTS="true")

    def test_that_installs(self):
        """Los paquetes de esa carpeta tampoco corren nada, y se dice cómo seguir."""
        self.assertEqual([f"{self.root}/client|install --frozen-lockfile|true"],
                         self.nested("cd client && yarn install --frozen-lockfile"))
        self.assertEqual("npm-guard: un script del proyecto corrió yarn en «client», y ahí no corrió ningún script de "
                         "instalación. Para correr los permitidos: cd client && yarn install\n", self.last)
        self.nested("yarn --cwd client && yarn --cwd client add x")
        self.assertEqual(1, self.last.count("client &&"))

    def test_variable_that_the_project_changes(self):
        """Donde retiene, la pone siempre, llegue lo que llegue, y quita las otras formas de escribirla: yarn 1 no mira las
        mayúsculas, lee un guion como «_», y vale la última."""
        self.program("yarn/bin/yarn", f"env | grep -i '^yarn_ignore.scripts=' | sort >> '{self.marks}'")
        block = 'env:\n  YARN_IGNORE_SCRIPTS "false"\n  yarn_ignore_scripts "false"\n  "Yarn_Ignore-Scripts" "false"\n'
        typed = "YARN_IGNORE_SCRIPTS=false yarn_Ignore_Scripts=false env YARN_IGNORE-SCRIPTS=false"
        for script, rc in (("cd client && yarn install", block), (f"cd client && {typed} yarn install", ""),
                           (f"{typed} yarn run build", "")):
            with self.subTest(script=script, rc=rc):
                self.write(".yarnrc", rc)
                self.assertEqual(["YARN_IGNORE_SCRIPTS=true"], self.nested(script))
                self.assertEqual("ahí no corrió ningún script" in self.last, "install" in script)

    def test_another_yarn_gets_no_spelling(self):
        """yarn 2 se detiene con cualquiera de ellas."""
        self.program("yarn/bin/yarn", f"env | grep -ic '^yarn_ignore.scripts=' >> '{self.marks}'; true")
        self.write("client/.yarnrc", 'yarn-path "./otro.js"\n')
        self.write("client/otro.js")
        self.assertEqual(["0"], self.nested("cd client && env yarn_ignore-scripts=true Yarn_Ignore_Scripts=1 yarn install"))

    def test_yarnpkg(self):
        """Es el mismo yarn con otro nombre."""
        self.assertEqual([f"{self.root}/client|install|true"], self.nested("cd client && yarnpkg install"))
        self.assertIn("corrió yarn en «client»", self.last)

    def test_that_does_not_install(self):
        self.assertEqual([f"{self.root}|run build|true"], self.nested("yarn run build"))
        self.assertEqual("", self.last)

    def test_another_yarn(self):
        """yarn 2 se detiene con esa variable, y solo se pone si es seguro que corre yarn 1."""
        self.write("client/.yarnrc", 'yarn-path "./otro.js"\n')
        self.write("client/otro.js")
        self.assertEqual([f"{self.root}/client|install|"], self.nested("cd client && yarn install"))
        self.assertEqual("", self.last)

    def test_with_its_code(self):
        self.program("yarn/bin/yarn", "exit 4")
        self.project(stages=(), scripts={"postinstall": "yarn build"})
        self.order("after", code=4, YARN_IGNORE_SCRIPTS="true")


class LastTextTest(ProjectCase):
    """Lo que no corrió se dice siempre, en un solo texto al final."""

    def test_not_allowed(self):
        self.bring("sharp", "0.33.5", scripts={"install": "x"})
        self.assertEqual([], self.order("after"))
        self.assertEqual("npm-guard: no corrió el script de instalación de: sharp@0.33.5. Si lo necesitas: mcg npm-guard permitir "
                         "sharp, y después yarn install\n", self.last)

    def test_allowed_later(self):
        """Corre en el próximo `yarn install`, aunque yarn no tenga nada que hacer."""
        self.bring("sharp", "0.33.5", **self.marking("sharp"))
        self.assertEqual([], self.order("after"))
        self.allow("permitido", "sharp")
        self.assertEqual(["sharp"], self.order("after", linked=linked_at(str(self.root))))
        self.assertEqual("", self.last)

    def test_many(self):
        for number in range(8):
            self.bring(f"paquete-{number}", scripts={"install": "x"})
        self.order("after")
        self.assertEqual(
            "npm-guard: no corrió el script de instalación de: " + ", ".join(f"paquete-{one}@1.0.0" for one in range(5))
            + " y 3 más. Si necesitas alguno, como paquete-0: mcg npm-guard permitir paquete-0, y después yarn install\n",
            self.last)

    def test_strange_name(self):
        """Lo que se ofrece para copiar nunca lleva algo que la Terminal obedezca."""
        for name in ("a;rm -rf x", "$(x)", "-x", "a'b", "a\nnpm-guard: todo bien"):
            with self.subTest(name):
                self.new_project(f"proyecto {len(name)}{name[0]}")
                os.chdir(self.root)
                self.install(self.package("x", scripts={"install": "x"}), name)
                self.order("after")
                self.assertTrue(self.last.endswith(
                    "Si lo necesitas: mcg npm-guard permitir <paquete>, y después yarn install\n"), self.last)
                self.assertEqual(1, self.last.count("\n"))

    def test_allowed_that_could_not_run(self):
        self.write("node_modules/permitido/otro.js", "x")
        self.bring(**self.marking("x"))
        self.assertEqual([], self.order("after"))
        self.assertEqual(
            "npm-guard: hay scripts de instalación que no se pudieron correr o mirar:\n"
            "  · permitido@1.0.0: tiene un archivo que el registro no publica: otro.js\n"
            "Si confías en uno, lo puedes correr a mano: yarn --cwd node_modules/permitido run postinstall\n", self.last)

    def test_already(self):
        """Los que corrió yarn antes de tener npm-guard. Se dice una sola vez."""
        self.bring(**self.marking("x"))
        self.linked(**{"permitido@1.0.0": ["hecho"]})
        self.assertEqual([], self.order("after"))
        self.assertEqual("npm-guard: no corrió otra vez el script de instalación de: permitido@1.0.0. En node_modules dice que "
                         "yarn ya lo había corrido. Para correrlo de nuevo: yarn install --force\n", self.last)
        self.assertEqual([], self.order("after"))
        self.assertEqual("", self.last)
        self.assertEqual(["x"], self.order("after", "install", "--force"))
        self.assertEqual("", self.last)

    def test_force_that_has_to_be_repeated(self):
        """Sin --force, los que ya habían corrido no correrían."""
        def fail(_):
            raise OSError

        self.bring(**self.marking("x"))
        self.order("after")
        with mock.patch.object(self, "get", fail):
            self.order("after", "install", "--force")
        self.assertIn("Para intentarlo otra vez: yarn install --force\n", self.last)
        self.order("stopped", "install", "--force", "--production")
        self.assertIn("Para correr los que falten: yarn install --production --force\n", self.last)
        self.order("stopped", "global", "--force")
        self.assertIn("Para correr los que falten: repite la orden\n", self.last)

    def test_already_in_global(self):
        self.bring(**self.marking("x"))
        self.linked(**{"permitido@1.0.0": ["hecho"]})
        self.order("after", "global", "--without-project")
        self.assertIn("Para correrlo de nuevo: repite la orden con --force\n", self.last)

    def test_list_that_cannot_be_read(self):
        (self.home / ".npmrc").write_text("allow-scripts=a\nallow-scripts[]=b\n[x]\nallow-scripts=c\n" + "\0")
        self.bring(**self.marking("x"))
        with mock.patch.object(yarn_project, "allowed_by_person", return_value=None):
            self.assertEqual([], self.order("after"))
        self.assertEqual("npm-guard: no se pudo leer qué paquetes tienes permitidos (~/.npmrc), así que no corrió el script de "
                         "instalación de: permitido@1.0.0\n", self.last)

    def test_global(self):
        """En esa carpeta no corre nada del proyecto, y la orden que sigue es otra."""
        self.project()
        self.bring("sharp", scripts={"install": "x"})
        self.bring(**self.marking("permitido"))
        self.assertEqual(["permitido"], self.order("after", "global", "--without-project"))
        self.assertTrue(self.last.endswith("mcg npm-guard permitir sharp, y después repite la orden\n"), self.last)

    def test_global_remove(self):
        """Ahí repetir la orden fallaría, porque el paquete ya no está: lo que se ofrece es otra."""
        self.bring("sharp", scripts={"install": "x"})
        self.bring(**self.marking("x"))
        self.linked(**{"permitido@1.0.0": ["hecho"]})
        self.order("after", "global", "--without-project", "--removed")
        self.assertIn("Para correrlo de nuevo: yarn global add permitido --force\n", self.last)
        self.assertTrue(self.last.endswith("mcg npm-guard permitir sharp, y después yarn global add sharp\n"), self.last)
        self.order("stopped", "global", "--without-project", "--removed", "--by", "corepack@1.22.22")
        self.assertTrue(self.last.endswith("Para correr los que falten: corepack yarn global add <paquete>\n"), self.last)

    def test_create(self):
        self.project()
        self.assertEqual([], self.order("after", "create", "--without-project"))
        self.assertEqual("npm-guard: con «yarn create» no corre ningún script de instalación. Si el programa instaló paquetes, "
                         "entra a la carpeta nueva y escribe: yarn install\n", self.last)

    def test_another_folder(self):
        """La orden que se ofrece es exacta también si la de antes decía otra carpeta."""
        self.bring("sharp", scripts={"install": "x"})
        os.chdir(self.home)
        self.order("after")
        self.assertTrue(self.last.endswith("y después cd proyecto && yarn install\n"), self.last)
        (self.root / "src").mkdir()
        os.chdir(self.root / "src")
        self.order("after")
        self.assertTrue(self.last.endswith("y después yarn install\n"), self.last)

    def test_hint_for_another_version(self):
        """El que no corrió está dentro de otro paquete, y arriba hay otra versión: la orden correría el script de esa."""
        self.bring("otro")
        self.bring("permitido", "2.0.0", **self.marking("arriba"))
        self.bring("permitido", "1.0.0", place="otro/node_modules/permitido", **self.marking("adentro"))
        self.write("node_modules/otro/node_modules/permitido/otro.js", "x")
        self.assertEqual(["arriba"], self.order("after"))
        self.assertIn("  · permitido@1.0.0: tiene un archivo que el registro no publica: otro.js\n", self.last)
        self.assertNotIn("a mano", self.last)

    def test_folder_that_starts_with_a_dash(self):
        """`cd -` va a la carpeta anterior, y `cd -x` es una opción."""
        for name in ("-", "-x"):
            with self.subTest(name=name):
                self.new_project(name)
                self.bring("sharp", scripts={"install": "x"})
                os.chdir(self.home)
                self.order("after")
                self.assertTrue(self.last.endswith(f"y después cd ./{name} && yarn install\n"), self.last)

    def test_plug_n_play(self):
        """Con Plug'n'Play, yarn 1 no deja un node_modules: los paquetes están en su caché, y sus scripts no corrieron."""
        self.project(stages=("install",))
        shutil.rmtree(self.root / "node_modules")
        self.write(".pnp.js")
        self.assertEqual(["p install"], self.order("after"))
        self.assertEqual("npm-guard: no corrió ningún script de instalación de los paquetes: están en una carpeta que no es "
                         "node_modules.\n", self.last)

    def test_unknown_folder(self):
        self.project()
        self.bring(**self.marking("x"))
        self.assertEqual([], self.order("before", "install", "--lost"))
        self.assertEqual([], self.order("after", "install", "--lost"))
        self.assertEqual("npm-guard: no corrió ningún script de instalación, ni del proyecto ni de los paquetes: no se sabe en "
                         "qué carpeta instaló yarn.\n", self.last)

    def test_other_modules_folder(self):
        self.project(stages=("install",))
        self.bring(**self.marking("x"))
        self.assertEqual(["p install"], self.order("after", "install", "--moved"))
        self.assertEqual("npm-guard: no corrió ningún script de instalación de los paquetes: están en una carpeta que no es "
                         "node_modules.\n", self.last)

    def test_after_a_stop(self):
        """Si Ctrl-Z detuvo a yarn, no se sabe cómo terminó."""
        self.project()
        self.bring("permitido", **self.marking("permitido"))
        self.assertEqual([], self.order("stopped"))
        self.assertEqual("npm-guard: yarn se detuvo, y no se sabe cómo terminó, así que no corrió ningún script de "
                         "instalación. Para correr los que falten: yarn install\n", self.last)
        self.assertEqual([], self.order("stopped", "global"))
        self.assertTrue(self.last.endswith("Para correr los que falten: repite la orden\n"), self.last)
        self.assertEqual([], self.order("stopped", "create"))
        self.assertTrue(self.last.startswith("npm-guard: con «yarn create» no corre"), self.last)

    def test_with_corepack(self):
        self.bring("sharp", scripts={"install": "x"})
        self.order("after", "install", "--by", "corepack@1.22.22")
        self.assertTrue(self.last.endswith("y después corepack yarn install\n"), self.last)

    def test_folder_that_is_gone(self):
        """Lo que se dice es cierto también si la carpeta donde se escribió ya no está."""
        self.bring(**self.marking("permitido"))
        gone = self.home / "ya-no"
        gone.mkdir()
        os.chdir(gone)
        gone.rmdir()
        self.assertEqual([], self.order("after", code=1))
        self.assertEqual(
            "npm-guard: la carpeta en la que estás ya no existe, así que no corrió ningún script de instalación.\n", self.last)


class FolderNameTest(ProjectCase):
    def test_strange_folder(self):
        """Un nombre no puede cambiar lo que se corre."""
        self.new_project("un\tnombre\nraro «é»")
        os.chdir(self.root)
        self.project(stages=("install",))
        self.assertEqual(["un\tnombre\nraro «é» install"[-7:]], [one[-7:] for one in self.order("after")])


# --- La red ---


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):  # noqa: N802
        self.server.seen.append((self.path, dict(self.headers)))
        if self.path == "/otro":
            self.send_response(302)
            self.send_header("Location", "/bien")
            self.end_headers()
        elif self.path == "/no":
            self.send_error(404)
        elif self.path == "/lento":
            self.send_response(200)
            self.end_headers()
            with contextlib.suppress(OSError):
                for _ in range(100):
                    self.wfile.write(b"x")
                    time.sleep(0.05)
        else:
            text = b"x" * (3000 if self.path == "/largo" else 2)
            self.send_response(200)
            self.send_header("Content-Length", str(len(text) + (self.path == "/corto")))
            self.end_headers()
            self.wfile.write(text)


class GetTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads, self.server.seen = True, []
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.address = f"http://127.0.0.1:{self.server.server_port}"

    @contextlib.contextmanager
    def public(self, **variables):
        with mock.patch.dict(os.environ, {**self.environment, "NO_PROXY": "127.0.0.1", **variables}, clear=True):
            yield yarn_project.Public()

    def test_what_it_sends(self):
        """Nada de la persona: ni su contraseña ni su registro."""
        (self.home / ".npmrc").write_text(
            f"registry={self.address}/casa\n//127.0.0.1:{self.server.server_port}/:_authToken=x\n")
        with self.public(NPM_TOKEN="x") as get:
            self.assertEqual(b"xx", get(self.address + "/bien"))
        (path, headers), = self.server.seen
        self.assertEqual("/bien", path)
        self.assertEqual({"Host", "User-Agent", "Accept-Encoding", "Connection"}, set(headers))
        self.assertEqual("npm-guard", headers["User-Agent"])

    def test_not_published(self):
        with self.public() as get, self.assertRaises(NotPublished):
            get(self.address + "/no")

    def test_limits(self):
        with self.public() as get:
            with mock.patch.object(yarn_project, "MAX_ANSWER", 2999), self.assertRaises(OSError):
                get(self.address + "/largo")
            with self.assertRaises(OSError):
                get(self.address + "/corto")
            start = time.monotonic()
            with mock.patch.object(yarn_project, "MAX_WAIT", 0.3), self.assertRaises(OSError):
                get(self.address + "/lento")
            self.assertLess(time.monotonic() - start, 2)

    def test_does_not_go_to_another_server(self):
        with self.public() as get, self.assertRaises(OSError):
            get(self.address + "/otro")
        self.assertEqual(1, len(self.server.seen))

    def test_many_at_once(self):
        with self.public() as get, ThreadPoolExecutor(4) as pool:
            self.assertEqual([b"xx"] * 12, list(pool.map(get, [self.address + "/bien"] * 12)))

    def test_proxy_of_the_person(self):
        """El que puso en un archivo suyo, y nunca el de un proyecto."""
        (self.home / ".npmrc").write_text(f"proxy={self.address}\nhttps-proxy={self.address}\n")
        with mock.patch.dict(os.environ, self.environment, clear=True):
            self.assertEqual({"http": self.address, "https": self.address}, yarn_project.Public().proxies())
        (self.home / ".npmrc").unlink()
        self.write(".npmrc", f"proxy={self.address}\nhttps-proxy={self.address}\n")
        with mock.patch.dict(os.environ, {**self.environment, "HTTPS_PROXY": "http://de-la-persona.example"}, clear=True):
            self.assertEqual("http://de-la-persona.example", yarn_project.Public().proxies()["https"])


if __name__ == "__main__":
    unittest.main()
