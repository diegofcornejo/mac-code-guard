"""Lo que corre npm-guard antes y después de yarn 1, y lo que dice al final.

yarn 1 tiene una sola opción para los scripts: o corren los de todos los paquetes y los del proyecto, o no corre ninguno.
npm-guard hace que no corra ninguno, y en su lugar corre, en este orden:
    before    el `preinstall` del proyecto. Si falla, yarn no corre
    after     los de los paquetes que la persona permitió, los del área de trabajo y los demás del proyecto
Lo que falla detiene lo que sigue, con su código, y lo que no corrió se dice en un solo texto, al final.

Los del proyecto corren como con yarn, con todo lo que hay en la Terminal: la persona los vio, y confió. Los de los paquetes
no: mira yarn_scripts.py, que también es quien recibe la orden de npm-guard.zsh:
    yarn_scripts.py before|after|stopped --folder CARPETA --order ORDEN [--linked TEXTO] [--yarn VERSIÓN] [--by COREPACK]
                    [--production] [--force] [--without-project] [--removed] [--moved] [--lost] [--preinstall]
Las opciones las escribe yarn_plan.py. CARPETA va como un texto de JSON, porque puede tener un salto de línea.
"""
import contextlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import (
    TYPE_CHECKING, BinaryIO, Callable, Dict, FrozenSet, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple,
)

if TYPE_CHECKING:
    import urllib.request

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from config_readers import Document, Problem, bare, parse, read_file  # noqa: E402
from in_force import allowed_by_person  # noqa: E402
from seals import some  # noqa: E402
from workspaces import MANIFEST, find_project, members, read_manifest  # noqa: E402
from yarn_installed import MODULES, PNP, Brought, Unchecked, manifest_of, shown, stages_of, texts_in  # noqa: E402
from yarn_order import CREATE, GLOBAL, WITH_PROJECT  # noqa: E402
from yarn_published import MAX_SIZE, Get, NotPublished, private_folder, say  # noqa: E402
from yarn_run import Where, files_of_yarn_1, linked_at  # noqa: E402
from yarn_scripts import GRACE, POLL, TOO_SLOW, Result, Runner, Stopped, Watch, run_allowed  # noqa: E402

FIRST = "preinstall"
LAST = ("install", "postinstall", "prepublish", "prepare")
NOT_IN_PRODUCTION = ("prepublish", "prepare")
HELD = "YARN_IGNORE_SCRIPTS"  # con ella en «true», yarn 1 no corre ningún script

MAX_WAIT = 60  # segundos, para una descarga entera
MAX_ANSWER = 5_000_000  # de lo que el registro dice de una versión. Lo demás es un .tgz
MAX_SHOWN = 5  # paquetes que se muestran
PIECE = 65_536

# De un package.json, lo que yarn no pone en las variables
LEFT_OUT = {"readme", "notice", "licenseText", "activationEvents", "contributes"}
PLAIN_NAME = re.compile(r"(?:@[A-Za-z0-9][\w.-]*/)?[A-Za-z0-9_][\w.-]*", re.A)  # el de un paquete, para escribirlo en una orden
# Lo que va en npm_execpath: le pasa la orden al `yarn` de OwnRunner, y sale con su código
AS_YARN_JS = """#!/usr/bin/env node
const done = require("child_process").spawnSync(%s, %s.concat(process.argv.slice(2)), {stdio: "inherit"});
const number = require("os").constants.signals[done.signal] || 0;
process.exit(done.error ? 127 : done.status === null ? 128 + number : done.status);
"""
NO_ANSWER = ("no se pudo preguntar al registro público", TOO_SLOW)


# --- La red ---


class Public:
    """Descarga del registro público, sin nada de la persona: ni su registro ni su contraseña. Su proxy y sus certificados sí,
    porque sin ellos puede no haber red. Los que dice un proyecto no cuentan.

    Lo de la red se carga al usarlo: es la cuarta parte de lo que tarda este programa, y casi nunca hay algo que descargar."""

    def __init__(self) -> None:
        self.lock = threading.Lock()  # la piden varios hilos a la vez
        self.opener: Optional["urllib.request.OpenerDirector"] = None

    @staticmethod
    def _way() -> Tuple[str, str]:
        from yarn import YarnInForce  # noqa: PLC0415
        usual = YarnInForce("yarn", "/")  # ahí no hay ningún proyecto
        return usual.filter_proxy[1], usual.filter_cafile[1]

    def proxies(self) -> Dict[str, str]:
        import urllib.request  # noqa: PLC0415
        address = self._way()[0]
        if address:
            return {} if address == "false" else {"http": address, "https": address}
        return urllib.request.getproxies()

    def _open(self) -> "urllib.request.OpenerDirector":
        import ssl  # noqa: PLC0415
        import urllib.request  # noqa: PLC0415

        class Stays(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *_: object) -> None:
                """No se sigue a otro servidor."""

        with self.lock:
            if not self.opener:
                context, cafile = ssl.create_default_context(), self._way()[1]
                if cafile:
                    context.load_verify_locations(cafile)
                self.opener = urllib.request.build_opener(
                    urllib.request.ProxyHandler(self.proxies()), urllib.request.HTTPSHandler(context=context), Stays())
                self.opener.addheaders = [("User-Agent", "npm-guard")]
            return self.opener

    def __call__(self, url: str) -> bytes:
        import http.client  # noqa: PLC0415
        import urllib.error  # noqa: PLC0415
        end, limit = time.monotonic() + MAX_WAIT, MAX_SIZE if url.endswith(".tgz") else MAX_ANSWER
        found = bytearray()
        try:
            with self._open().open(url, timeout=MAX_WAIT) as answer:
                while True:
                    piece = answer.read1(PIECE)
                    found += piece
                    if len(found) > limit:
                        raise OSError("contestó demasiado")
                    if time.monotonic() > end:
                        raise OSError("tardó demasiado")
                    if not piece:
                        break
                if answer.length:  # http.client no avisa que faltó una parte
                    raise OSError("se cortó")
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise NotPublished() from error
            raise
        except http.client.HTTPException as error:
            raise OSError("se cortó") from error
        return bytes(found)


# --- La orden ---


class Asked(NamedTuple):
    """Lo que dijo la revisión."""

    folder: str  # donde trabaja yarn: la del package.json más cercano o, con `yarn global`, la de lo global
    order: str
    linked: str = ""  # el .yarn-integrity que había antes de yarn
    yarn: str = "1"
    by: str = ""  # corepack, con la versión que se escribió
    options: FrozenSet[str] = frozenset()

    @property
    def is_production(self) -> bool:
        return "--production" in self.options


def read(words: Sequence[str]) -> Asked:
    values, options, waiting = {}, set(), iter(words)
    for word in waiting:
        if word in ("--folder", "--order", "--linked", "--yarn", "--by"):
            values[word[2:]] = next(waiting)
        else:
            options.add(word)
    return Asked(**{**values, "folder": json.loads(values["folder"]), "options": frozenset(options)})


class Script(NamedTuple):
    folder: str
    stage: str
    command: str
    document: Dict[str, object]


def scripts_of(folder: str, stages: Sequence[str]) -> List[Script]:
    """Los de ese package.json en esas etapas, en ese orden. Con un binding.gyp y sin «install», yarn compila."""
    document = read_manifest(folder)
    found = {**texts_in(document, "scripts"), **dict(stages_of(document, folder))}
    return [Script(folder, stage, found[stage], document) for stage in stages if found.get(stage)]


def in_order(folders: Sequence[str]) -> List[str]:
    """Los proyectos del área de trabajo, primero el que otro necesita."""
    documents = {folder: read_manifest(folder) for folder in folders}
    named = {document.get("name"): folder for folder, document in documents.items() if isinstance(document.get("name"), str)}
    found: Dict[str, None] = {}
    seen: Set[str] = set()
    for first in folders:
        waiting = [(first, False)]
        while waiting:
            folder, is_ready = waiting.pop()
            if is_ready:
                found[folder] = None
            elif folder not in seen:
                seen.add(folder)
                asked = texts_in(documents[folder], "dependencies", "devDependencies", "optionalDependencies")
                waiting += [(folder, True), *((named[name], False) for name in asked if name in named)]
    return list(found)


# --- Correr los del proyecto ---


def _flat(document: Dict[str, object]) -> Iterator[Tuple[str, str]]:
    """Cada valor de un package.json con el nombre de su variable, como los da yarn 1."""
    waiting: List[Tuple[str, object]] = [("", document)]
    while waiting:
        name, value = waiting.pop()
        if isinstance(value, (dict, list)):
            pairs = value.items() if isinstance(value, dict) else enumerate(value)
            inner = ((f"{name}_{key}" if name else str(key), one) for key, one in pairs)
            waiting += [one for one in inner if one[0][:1] not in ("", "_") and one[0] not in LEFT_OUT]
        else:
            text = value if isinstance(value, str) else json.dumps(value)
            yield re.sub(r"\W", "_", name, flags=re.A), json.dumps(text, ensure_ascii=False) if "\n" in text else text


def variables_of(folder: str) -> Dict[str, str]:
    """El bloque `env` de .yarnrc: vale entero el del primer archivo que lo tiene."""
    path = os.environ.get("PATH", "").split(":")
    where = Where(folder, os.path.realpath(os.path.expanduser("~")), path, (), "yarn", {})
    for part, file, _ in files_of_yarn_1(where, folder):
        content = read_file(file).content if part == "yarnrc" else None
        found = parse("yarnrc", Document(content)).found if content else {}
        if "env" in found:
            return {name[4:]: bare(entry.value) for name, entry in found.items() if name.startswith("env.") and entry.value}
    return {}


def _write_program(path: str, text: str) -> None:
    with open(path, "x", encoding="utf-8", errors="surrogateescape") as file:
        file.write(text)
    os.chmod(path, 0o755)


class OwnRunner(Runner):
    """Corre los scripts del proyecto, con la Terminal y las variables de la persona, y las que agrega yarn 1."""

    def __init__(self, asked: Asked, root: str, typed_in: str, private: str, named: str, watch: Watch,
                 output: BinaryIO, given: Callable[[], Dict[str, str]]) -> None:
        """`named` es otra carpeta privada, con un nombre que no dice «npm», y `given`, el bloque `env` de .yarnrc."""
        super().__init__(root, typed_in, private, dict(os.environ), watch, output)
        self.asked, self.given = asked, given()
        self.nested = os.path.join(private, "yarn")  # donde se anota en qué carpetas instaló un yarn que corrió un script
        program = [sys.executable, "-I", "-B", os.path.join(HERE, "yarn_scripts.py"), "yarn", self.nested, asked.by or "yarn"]
        for name in ("yarn", "yarnpkg"):
            _write_program(os.path.join(self.path[0], name), f'#!/bin/sh\nexec {" ".join(map(shlex.quote, program))} "$@"\n')
        # yarn 1 pone ahí su yarn.js: hay quien lo corre con node, y quien mira si la ruta dice «npm» o «yarn»
        self.yarn = os.path.join(named, "yarn.js")
        _write_program(self.yarn, AS_YARN_JS % (json.dumps(program[0]), json.dumps(program[1:])))

    def _variables(self, script: Script) -> Dict[str, str]:
        own, order = {"NODE": self.node, "INIT_CWD": self.typed_in, **os.environ, **self.given}, self.asked.order
        bins = [os.path.join(place, MODULES, ".bin") for place in dict.fromkeys((script.folder, self.root))]
        pnp = os.path.join(self.root, PNP)
        if os.path.exists(pnp):
            own["NODE_OPTIONS"] = f"--require {pnp} {own.get('NODE_OPTIONS', '')}".strip()
        return {
            "npm_execpath": self.yarn, **own, **{f"npm_package_{name}": value for name, value in _flat(script.document)},
            "npm_node_execpath": own["NODE"], "npm_lifecycle_event": script.stage, "npm_lifecycle_script": script.command,
            "npm_config_argv": json.dumps({"remain": [], "cooked": [order], "original": [order]}),
            # Hay proyectos que solo aceptan un gestor, y lo miran aquí
            "npm_config_user_agent": f"yarn/{self.asked.yarn} npm/? node/? {sys.platform} {os.uname().machine}",
            **({"NODE_ENV": "production"} if self.asked.is_production else {}),
            "PATH": ":".join(filter(None, (self.path[0], *bins, self.path[1], own.get("PATH")))),
        }

    def run_own(self, script: Script) -> int:
        """Con qué código terminó. Una tecla como Ctrl-C le llega también a él: se espera a que termine. Si se cerró la
        Terminal se le pide que termine, y después se lo obliga: si no, quedaría para siempre con la carpeta privada."""
        process = subprocess.Popen(["/bin/sh", "-c", script.command], cwd=script.folder, env=self._variables(script))
        end = 0.0
        while True:
            with contextlib.suppress(subprocess.TimeoutExpired):
                code = process.wait(POLL)
                return 128 - code if code < 0 else code
            if self.watch.number not in (0, signal.SIGINT, signal.SIGQUIT):
                end = end or time.monotonic() + GRACE
                process.send_signal(signal.SIGTERM if time.monotonic() < end else signal.SIGKILL)

    def installed_by_scripts(self) -> List[str]:
        try:
            with open(self.nested, encoding="utf-8") as file:
                return list(dict.fromkeys(map(json.loads, file)))
        except FileNotFoundError:
            return []


def _is_held(name: str) -> bool:
    """Si yarn 1 lee esa variable como la que retiene los scripts: no mira las mayúsculas, y un guion le vale como «_». Si
    hay varias, usa la última."""
    lowered = name.lower()
    return lowered.startswith("yarn_") and re.sub("([^_])_", r"\1-", lowered[5:].replace("__", ".")) == "ignore-scripts"


def run_nested(words: Sequence[str]) -> int:
    """El `yarn` que corre un script del proyecto: ARCHIVO PROGRAMA ARGUMENTO…

    Si es seguro que es yarn 1, tampoco ahí corren los scripts de los paquetes: la variable se pone siempre, llegue lo que
    llegue. En ese archivo queda en qué carpeta instaló.
    yarn 2 se detiene con esa variable: si no es seguro, se quita.
    """
    from yarn_plan import Plan  # noqa: PLC0415  (tarda en cargar)
    notes, program, *rest = words
    whole = os.environ.get("PATH", "")
    os.environ["PATH"] = ":".join(one for one in whole.split(":") if not one.startswith(os.path.dirname(notes) + "/"))
    plan = Plan(rest, program)
    in_force = plan.in_force()
    file = in_force.where.find_yarn()
    if not file:
        say("yarn: command not found")
        return 127
    # Lo que llega lo pudo cambiar el proyecto, con el bloque `env` de .yarnrc o en el mismo script
    for name in [one for one in os.environ if _is_held(one)]:
        del os.environ[name]
    if in_force.holds_scripts:
        os.environ[HELD] = "true"
        if plan.order.kind:
            with open(notes, "a", encoding="utf-8") as where:
                where.write(json.dumps(in_force.nearest) + "\n")
    is_corepack = os.path.basename(file) == "corepack"
    os.environ["PATH"] = whole
    os.execv(file, [file, *([program.replace("corepack", "yarn", 1)] if is_corepack else []), *rest])


# --- Los pasos ---


class Steps:
    def __init__(self, asked: Asked, typed_in: str, get: Get) -> None:
        self.asked, self.typed_in, self.get = asked, typed_in, get
        self.root = asked.folder if asked.order in (GLOBAL, CREATE) else (
            find_project("yarn", asked.folder).root or asked.folder)
        self.has_project = asked.order in WITH_PROJECT and "--without-project" not in asked.options
        self.last: List[str] = []  # lo que se dice al final

    def before(self) -> int:
        try:
            scripts = scripts_of(self.asked.folder, [FIRST]) if self.has_project else []
        except Problem:  # yarn dirá que no lo entiende
            return 0
        return self._run_own(scripts, lambda: variables_of(self.asked.folder))

    def _read_given(self) -> Callable[[], Dict[str, str]]:
        """El bloque `env` de .yarnrc, ya leído. Si no se puede leer, se dice cuando toque correr los scripts."""
        try:
            found = variables_of(self.asked.folder)
        except (Problem, OSError) as error:
            return lambda: _fail(error)
        return lambda: found

    def _is_elsewhere(self) -> bool:
        """Si los paquetes no están en node_modules: con otra carpeta, o con Plug'n'Play, que no deja ninguna."""
        return "--moved" in self.asked.options or self.asked.order != GLOBAL and not os.path.lexists(
            os.path.join(self.root, MODULES))

    def after(self) -> int:
        if self.asked.order == CREATE:
            self._tell("con «yarn create» no corre ningún script de instalación. Si el programa instaló paquetes, entra a la "
                       "carpeta nueva y escribe: yarn install")
            return 0
        # Se leen antes de que corra nada, con sus variables: un paquete no puede cambiar los que siguen
        scripts, problem = self._scripts()
        given = self._read_given()
        if self._is_elsewhere():
            self._tell(f"no corrió ningún script de instalación de los paquetes: están en una carpeta que no es {MODULES}.")
            result = Result(0, (), (), ())
        else:
            allowed = allowed_by_person()
            result = run_allowed(self.root, allowed or (), self.get, dict(os.environ), self.typed_in,
                                 "--force" in self.asked.options)
            self._tell_packages(result, allowed is not None)
        if result.code:
            if scripts and not self._is_signal(result.code):
                self._tell("los scripts del proyecto no corrieron.")
            return result.code
        if problem:
            self._tell(problem)
            return 1
        return self._run_own(scripts, given)

    def after_a_stop(self) -> int:
        """zsh no sabe cómo terminó yarn."""
        if self.asked.order == CREATE:
            return self.after()
        self._tell("yarn se detuvo, y no se sabe cómo terminó, así que no corrió ningún script de instalación. Para correr los "
                   f"que falten: {self._retry()}")
        return 0

    def _scripts(self) -> Tuple[List[Script], str]:
        """Los del área de trabajo, si yarn volvió a enlazar todo, y los del proyecto. O por qué no se pueden correr."""
        found: List[Script] = []
        folder = self.root
        try:
            if self.asked.order != GLOBAL and "--without-project" not in self.asked.options and (
                    linked_at(self.root) != self.asked.linked):
                for folder in in_order(members("yarn", self.root)):
                    found += scripts_of(folder, (FIRST, *LAST[:2]))
            if self.has_project:
                folder = self.asked.folder
                found += scripts_of(folder, [
                    stage for stage in LAST if not (self.asked.is_production and stage in NOT_IN_PRODUCTION)])
        except Problem:
            path = os.path.relpath(os.path.join(folder, MANIFEST), self.root)
            return [], f"no se pudo leer {shown(path)}, así que los scripts del proyecto no corrieron."
        return found, ""

    def _run_own(self, scripts: List[Script], given: Callable[[], Dict[str, str]]) -> int:
        if not scripts:
            return 0
        is_before = scripts[0].stage == FIRST and len(scripts) == 1 and scripts[0].folder == self.asked.folder
        try:
            with Watch() as watch, private_folder() as private, private_folder("yarn-") as named, \
                    tempfile.TemporaryFile(dir=private) as output:
                runner = OwnRunner(self.asked, self.root, self.typed_in, private, named, watch, output, given)
                code = self._run_each(scripts, runner, watch, is_before)
                self._tell_nested(runner.installed_by_scripts())
                return code
        except (Unchecked, Problem, OSError) as error:
            self._tell_not_started(error, is_before)
            return 1
        except Stopped:
            return self._stopped(watch.number, is_before)

    def _run_each(self, scripts: List[Script], runner: OwnRunner, watch: Watch, is_before: bool) -> int:
        for number, script in enumerate(scripts):
            watch.go_on()
            is_own = script.folder == self.asked.folder
            whose = "del proyecto" if is_own else f"de «{shown(os.path.relpath(script.folder, self.root))}»"
            say(f"npm-guard: corre el script «{script.stage}» {whose}: {shown(' '.join(script.command.split()))}")
            try:
                code = runner.run_own(script)
            except (OSError, ValueError):
                code = 126
            watch.go_on()
            if self._is_signal(code):
                return self._stopped(code - 128, is_before)
            if code:
                self._tell(f"el script «{script.stage}» {whose} terminó con el código {code}." + (
                    " No se instaló nada." if is_before else self._that_follow(scripts[number + 1:], is_own)))
                return code
        return 0

    @staticmethod
    def _that_follow(scripts: List[Script], is_own: bool) -> str:
        if not scripts:
            return ""
        return f" No corrieron los que siguen: {', '.join(one.stage for one in scripts)}." if is_own else (
            " No corrieron los que siguen, tampoco los del proyecto.")

    # --- Lo que se dice ---

    def _tell(self, text: str) -> None:
        self.last.append(f"npm-guard: {text}")

    def say_last(self) -> None:
        if self.last:
            text = "\n".join(self.last)
            say(f"\033[33m{text}\033[0m" if sys.stderr.isatty() else text)

    @staticmethod
    def _is_signal(code: int) -> bool:
        return code - 128 in Watch.SIGNALS

    def _stopped(self, number: int, is_before: bool = False) -> int:
        self._tell("se detuvo antes de terminar, y " + (
            "no se instaló nada." if is_before else
            f"puede faltar algún script de instalación. Para correr los que falten: {self._retry()}"))
        return 128 + number

    def _tell_not_started(self, error: Exception, is_before: bool) -> None:
        why = str(error) if isinstance(error, Unchecked) else "no se pudo preparar la carpeta donde corren"
        scripts = f"«{FIRST}» no corrió, y no se instaló nada" if is_before else "los scripts del proyecto no corrieron"
        # El de nvm lo puede cargar una función de la persona, la primera vez que lo usa
        self._tell(f"{why}, así que {scripts}." + (
            " Escribe node --version, y repite la orden." if "node" in why else ""))

    def _here(self, folder: str) -> str:
        """Esa carpeta, para escribirla en una orden. Con un guion al principio, `cd` la leería como una opción."""
        path = shown(os.path.relpath(folder, self.typed_in), 300)
        return shlex.quote(f"./{path}" if path.startswith("-") else path)

    def _again(self, *options: str, name: str = "") -> str:
        """La orden para que corra lo que faltó. `name` es un paquete al que le faltó."""
        by = ["corepack"] if self.asked.by else []
        if "--removed" in self.asked.options:  # repetir `yarn global remove x` fallaría: ese ya no está
            return " ".join((*by, "yarn global add", name if PLAIN_NAME.fullmatch(name) else "<paquete>", *options))
        if self.asked.order == GLOBAL:
            return " con ".join(("repite la orden", *options))
        order = " ".join((*by, "yarn install",
                          *(["--production"] if self.asked.is_production else []), *options))
        is_there = (find_project("yarn", self.typed_in).root or self.typed_in) == self.root
        return order if is_there else f"cd {self._here(self.asked.folder)} && {order}"

    def _retry(self) -> str:
        """La misma, para algo de esta orden. Si era con --force, sin él no corren los que ya habían corrido."""
        is_forced = "--force" in self.asked.options and self.asked.order != GLOBAL
        return self._again(*(["--force"] if is_forced else []))

    def _tell_packages(self, result: Result, is_known: bool) -> None:
        if self._is_signal(result.code):
            self._stopped(result.code - 128)
            return
        if result.already:
            self._tell(f"no corrió otra vez el script de instalación de: {some(result.already, most=MAX_SHOWN)}. En {MODULES} "
                       "dice que yarn ya lo había corrido. Para correrlo de nuevo: "
                       f"{self._again('--force', name=result.already[0].rpartition('@')[0])}")
        if result.unchecked:
            lines = [f"  · {label}: {why}" for label, why in result.unchecked[:MAX_SHOWN]]
            lines += [f"  · y {len(result.unchecked) - MAX_SHOWN} más"] if len(result.unchecked) > MAX_SHOWN else []
            self._tell("\n".join(("hay scripts de instalación que no se pudieron correr o mirar:", *lines,
                                  *self._next(result.unchecked))))
        if result.skipped:
            self._tell_skipped(result.skipped, is_known)

    def _tell_skipped(self, skipped: Sequence[Brought], is_known: bool) -> None:
        listed = f"no corrió el script de instalación de: {some([one.label for one in skipped], most=MAX_SHOWN)}"
        if not is_known:
            self._tell(f"no se pudo leer qué paquetes tienes permitidos (~/.npmrc), así que {listed}")
            return
        name = next((one.name for one in skipped if PLAIN_NAME.fullmatch(one.name)), "")
        needs = f"Si necesitas alguno, como {name}" if name and len(skipped) > 1 else "Si lo necesitas"
        self._tell(f"{listed}. {needs}: mcg npm-guard permitir {name or '<paquete>'}, y después {self._again(name=name)}")

    def _next(self, unchecked: Sequence[Tuple[str, str]]) -> Iterator[str]:
        """Cómo seguir."""
        if any(why.endswith(NO_ANSWER) for _, why in unchecked):
            yield f"Para intentarlo otra vez: {self._retry()}"
            return
        for label, _ in unchecked:
            name, _, version = label.rpartition("@")
            folder = os.path.join(self.root, MODULES, name)
            with contextlib.suppress(OSError, Unchecked):
                document = manifest_of(folder) if PLAIN_NAME.fullmatch(name) else {}
                # El que no corrió puede estar dentro de otro paquete, y arriba, otra versión: la orden correría el de esa
                stages = stages_of(document, folder) if document.get("version") == version else ()
                if stages:
                    orders = " && ".join(f"yarn --cwd {self._here(folder)} run {stage}" for stage, _ in stages)
                    yield f"Si confías en uno, lo puedes correr a mano: {orders}"
                    return

    def _tell_nested(self, folders: Sequence[str]) -> None:
        if folders:
            shown_folders = ", ".join(f"«{shown(os.path.relpath(one, self.typed_in))}»" for one in folders[:MAX_SHOWN])
            self._tell(f"un script del proyecto corrió yarn en {shown_folders}, y ahí no corrió ningún script de instalación. "
                       f"Para correr los permitidos: cd {self._here(folders[0])} && yarn install")


def _fail(error: Exception) -> Dict[str, str]:
    raise error


def stopped_early(argv: Sequence[str], number: int) -> None:
    """Dice lo de siempre cuando una señal llega y no corre ningún script: yarn_scripts.py las recibe desde su primera línea."""
    when, *words = argv
    if when == "yarn":  # ese es el yarn de un script: lo dice quien lo corre
        return
    asked = read(words)
    if "--lost" in asked.options or asked.order == CREATE and when != "before":
        run(argv)  # ahí no hay nada que repetir, y se dice lo mismo que sin la señal
        return
    steps = Steps(asked, os.path.realpath(os.getcwd()), Public())
    steps._stopped(number, when == "before")  # noqa: SLF001
    steps.say_last()


def run(argv: Sequence[str], get: Optional[Get] = None) -> int:
    when, *words = argv
    if when == "yarn":
        return run_nested(words)
    asked = read(words)
    if "--lost" in asked.options:
        if when == "after":
            say("npm-guard: no corrió ningún script de instalación, ni del proyecto ni de los paquetes: no se sabe en qué "
                "carpeta instaló yarn.")
        return 0
    try:
        typed_in = os.path.realpath(os.getcwd())
    except OSError:
        say("npm-guard: la carpeta en la que estás ya no existe, así que no corrió ningún script de instalación.")
        return 1
    steps = Steps(asked, typed_in, get or Public())
    code = {"before": steps.before, "after": steps.after, "stopped": steps.after_a_stop}[when]()
    steps.say_last()
    return code
