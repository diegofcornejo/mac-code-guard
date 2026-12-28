"""Corre los scripts de instalación de los paquetes que la persona permitió en un proyecto de yarn 1, y de ningún otro.

yarn 1 corre los de todos sin preguntar. npm-guard hace que instale sin scripts, y después corre estos. El nombre de una carpeta
de node_modules no dice qué hay adentro: un alias, un enlace, la caché de yarn o el mismo repositorio pueden poner otra cosa.
Por eso cada paquete se compara, archivo por archivo, con lo que publica el registro público, y también todo lo que usa.

Lo que corre nunca son los archivos del proyecto: es una copia privada, hecha con lo que se descargó y se comprobó. Así, lo que
cambie en el proyecto después de la comprobación no corre. Lo que el script construye se guarda en el proyecto si terminó bien.

Los nombres, los package.json y los .tgz los pudo escribir un atacante. Ante cualquier duda el script no corre, y se dice por
qué.
"""
import os
import signal
import sys
from types import FrameType, TracebackType
from typing import Optional, Type

SIGNALS = (signal.SIGINT, signal.SIGQUIT, signal.SIGTERM, signal.SIGHUP)


class Cut(BaseException):
    """Ctrl-C, Ctrl-\\, o se cerró la Terminal, cuando no corre ningún script. Ningún `except Exception` la detiene."""


def _cut(number: int, _: Optional[FrameType]) -> None:
    for one in SIGNALS:  # una sola vez: lo que sigue es decirlo y salir
        signal.signal(one, signal.SIG_IGN)
    raise Cut(number)


def _say_cut(kind: Type[BaseException], error: BaseException, trace: Optional[TracebackType]) -> None:
    """En lugar del error de Python, el texto de siempre y el código de la señal."""
    if not isinstance(error, Cut):
        sys.__excepthook__(kind, error, trace)
        return
    try:
        from yarn_project import stopped_early  # noqa: PLC0415  (lo que se cargaba a medias se carga de nuevo)
        stopped_early(sys.argv[1:], error.args[0])
    except Exception:  # noqa: BLE001
        print("npm-guard: se detuvo antes de terminar, y puede faltar algún script de instalación.", file=sys.stderr)
    sys.stderr.flush()
    os._exit(128 + error.args[0])


# Antes de cargar lo demás, que tarda: desde aquí, una señal ya no muestra un error de Python ni termina sin decir nada.
# Mientras corre un script manda Watch, que solo la anota. La que ya se ignoraba, como con nohup, se sigue ignorando
if __name__ == "__main__":
    sys.excepthook = _say_cut
    for _one in SIGNALS:
        if signal.getsignal(_one) != signal.SIG_IGN:
            signal.signal(_one, _cut)

import collections  # noqa: E402
import contextlib  # noqa: E402
import errno  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import queue  # noqa: E402
import re  # noqa: E402
import secrets  # noqa: E402
import shlex  # noqa: E402
import shutil  # noqa: E402
import stat  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from typing import (  # noqa: E402
    BinaryIO, Callable, Collection, Deque, Dict, FrozenSet, Iterator, List, NamedTuple, Sequence, Set, Tuple, Union,
)

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from answers import Question  # noqa: E402
from config_readers import Number, Problem, refuse  # noqa: E402
from lockfiles import VERSION, program_files  # noqa: E402
from redact import NAME as SECRET_NAME  # noqa: E402
from specs import is_older, understand, without_password  # noqa: E402
from store import O_NOFOLLOW_ANY  # noqa: E402
from workspaces import MANIFEST, upwards  # noqa: E402
from yarn_installed import (  # noqa: E402
    IS_LINK, MODULES, NO_MANIFEST, Brought, Module, Modules, Unchecked, asked_in, manifest_of, read_limited, shown, stages_of,
    texts_in,
)
from yarn_published import (  # noqa: E402
    FINDER, MARK, NO_COPY, ODD_ANSWER, Differs, Get, Missing, compare, fetch, is_of_finder, opener, private_folder, question_of,
    remove_folder, say, unpack,
)
from yarn_run import INTEGRITY, is_inside  # noqa: E402

MAX_CHECKING = 60  # segundos, para comprobar todos
MAX_INTEGRITY = 10_000_000
MAX_NODE = 5  # segundos, para que node diga dónde está
MAX_OUTPUT = 20_000  # de lo que escribió un script que falló, lo último
WORKERS = 4
GRACE = 3  # segundos que tiene un script para terminar antes de que se lo obligue
POLL = 0.1

GYP = "node_modules/npm/node_modules/node-gyp/bin/node-gyp.js"
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
LOADERS = ("NODE_OPTIONS", "NODE_PATH", "BASH_ENV", "ENV")  # hacen que node o sh carguen algo más
SECRET = re.compile(rf"{SECRET_NAME}|(?:\w*_)?(?:PAT|SK|JWT|SESSION|PASSPHRASE|WEBHOOK|COOKIES?)(?:_|\Z)", re.I | re.A)
USER = re.compile(r"[^\s/:@]+:[^\s/@]+@")  # ana:clave@proxy.example:80
ENTRY = re.compile(r"((?:@[^\s/@]+/)?[^\s/@]+)(?:@(.*))?", re.S)
# Los colores, y lo demás que obedece la Terminal
ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?)?")

TOO_SLOW = "comprobar todos los paquetes tardó demasiado"
STOPPED = "se detuvo antes de terminar"
NOT_SAVED = "no se pudo guardar lo que construyó"


class Stopped(Exception):
    """Ctrl-C, Ctrl-\\, o se cerró la Terminal."""


class Result(NamedTuple):
    code: int
    ran: Tuple[str, ...]  # nombre@versión
    skipped: Tuple[Brought, ...]  # los que nadie permitió
    unchecked: Tuple[Tuple[str, str], ...]  # nombre@versión, y por qué no corrió o no terminó
    already: Tuple[str, ...] = ()  # los que no corrieron solo porque un archivo del proyecto dice que yarn ya los corrió


# --- Cuándo parar ---


class Watch:
    """El tiempo que queda para comprobar, y si la persona pidió parar.

    Con `with`, una señal solo se anota: así se puede terminar el script y borrar la copia antes de salir.
    """

    SIGNALS = SIGNALS

    def __init__(self) -> None:
        self.number = 0
        self.deadline = time.monotonic() + MAX_CHECKING
        self.before: Dict[int, object] = {}

    def __enter__(self) -> "Watch":
        if threading.current_thread() is threading.main_thread():
            # La que ya se ignoraba, como con nohup, se sigue ignorando
            self.before = {one: signal.signal(one, self._note) for one in self.SIGNALS
                           if signal.getsignal(one) != signal.SIG_IGN}
        return self

    def __exit__(self, *_: object) -> None:
        for one, handler in self.before.items():
            signal.signal(one, signal.SIG_DFL if handler is None else handler)

    def _note(self, number: int, _: Optional[FrameType]) -> None:
        self.number = self.number or number

    def go_on(self) -> None:
        if self.number:
            raise Stopped()

    def check(self) -> None:
        self.go_on()
        if time.monotonic() > self.deadline:
            raise Unchecked(TOO_SLOW)


# --- Comprobar cada paquete, y todo lo que usa ---


class Node:
    """Un paquete en su lugar del proyecto, con el nombre con el que hay que buscarlo en el registro."""

    def __init__(self, label: str, folder: str = "", why: str = "", owner: Optional["Node"] = None) -> None:
        self.label, self.folder, self.why = label, folder, why
        self.owner = owner  # el que lo trae adentro
        self.question: Question = ("", "")
        self.identity = (0, 0)  # qué carpeta era cuando se comprobó
        self.source = ""  # la copia de lo publicado
        self.document: Dict[str, object] = {}
        self.needs: Dict[str, "Node"] = {}
        self.peers: Set[str] = set()  # cuáles de esos pide en peerDependencies
        self.is_settled = bool(why)


class Checks:
    def __init__(self, modules: Modules, private: str, get: Get, watch: Watch, built: Dict[str, FrozenSet[str]]) -> None:
        self.modules, self.private, self.get, self.watch = modules, private, get, watch
        self.built = built  # de las carpetas donde el script ya corrió, lo que construyó
        self.tree = os.path.join(private, "proyecto")  # la copia: cada paquete en el mismo lugar que en el proyecto
        self.nodes: Dict[Tuple[str, str], Node] = {}
        self.answers: Dict[Question, Union[str, Unchecked]] = {}  # la carpeta con lo publicado
        self.asking: Dict[Question, List[Node]] = {}
        self.waiting: Deque[Question] = collections.deque()
        self.ready: Deque[Node] = collections.deque()
        self.downloading = 0
        self.done: "queue.Queue[Tuple[Question, Union[bytes, Unchecked]]]" = queue.Queue()
        self.heavy = threading.Lock()

    def check(self, wanted: Sequence[Module]) -> None:
        """Después de esto no se lee nada más del proyecto: lo que se va a correr ya está en la copia."""
        for module in wanted:
            self._want(module.folder, module.name)
        try:
            while self.ready or self.waiting or self.downloading:
                if self.ready:
                    self.watch.check()
                    self._settle(self.ready.popleft())
                else:
                    self._download()
        except Unchecked as error:  # se acabó el tiempo
            for node in self.nodes.values():
                node.why = node.why or ("" if node.is_settled else str(error))
        self._place(wanted)

    def node(self, module: Module) -> Node:
        return self.nodes[module.folder, module.name]

    def reach(self, node: Node, with_peers: bool = True) -> List[Node]:
        """Todo lo que usa, y él. Primero lo que otro necesita."""
        def needs_of(one: Node) -> Iterator[Node]:
            return (need for name, need in one.needs.items() if with_peers or name not in one.peers)

        found, seen, waiting = [], {node}, [(node, needs_of(node))]
        while waiting:
            one, needs = waiting[-1]
            need = next((need for need in needs if need not in seen), None)
            if need:
                seen.add(need)
                waiting.append((need, needs_of(need)))
            else:
                found.append(one)
                waiting.pop()
        return found

    def why_not(self, module: Module) -> str:
        """Por qué no se puede correr. Vacío si se comprobó."""
        node = self.node(module)
        return node.why or next((f"usa {one.label}: {one.why}" for one in self.reach(node) if one.why), "")

    # --- Descargar ---

    def _want(self, folder: str, name: str) -> Node:
        """Lo pone en la cola, si nadie lo pidió antes."""
        if (folder, name) in self.nodes:
            return self.nodes[folder, name]
        module = self.modules.found[folder]
        node = self.nodes[folder, name] = Node(module.label, folder, module.why)
        if node.why:
            return node
        try:
            node.question = question_of(name, module.version)
        except Unchecked as error:
            node.why, node.is_settled = str(error), True
            return node
        if node.question in self.answers:
            self.ready.append(node)
        elif node.question in self.asking:
            self.asking[node.question].append(node)
        else:
            self.asking[node.question] = [node]
            self.waiting.append(node.question)
        return node

    def _download(self) -> None:
        """Pide los que faltan, unos pocos a la vez, y abre el primero que llegue."""
        while self.waiting and self.downloading < WORKERS:
            threading.Thread(target=self._fetch, args=(self.waiting.popleft(),), daemon=True).start()
            self.downloading += 1
        while True:
            self.watch.check()
            with contextlib.suppress(queue.Empty):
                question, data = self.done.get(timeout=POLL)
                break
        self.downloading -= 1
        self.answers[question] = self._open(data)
        self.ready += self.asking.pop(question)

    def _fetch(self, question: Question) -> None:
        try:
            self.done.put((question, fetch(question, self.get, self.heavy)))
        except Unchecked as error:
            self.done.put((question, error))
        except Exception:  # sin una respuesta, se la seguiría esperando
            self.done.put((question, Unchecked(ODD_ANSWER)))

    def _open(self, data: Union[bytes, Unchecked]) -> Union[str, Unchecked]:
        if isinstance(data, Unchecked):
            return data
        folder = os.path.join(self.private, "paquetes", str(len(self.answers)))
        try:
            os.makedirs(os.path.dirname(folder), exist_ok=True)
            unpack(data, folder, self.watch.check)
        except Unchecked as error:
            return error
        except OSError:
            return Unchecked(NO_COPY)
        return folder

    # --- Comprobar ---

    def _settle(self, node: Node) -> None:
        node.is_settled = True
        try:
            if not node.owner:
                answer = self.answers[node.question]
                if isinstance(answer, Unchecked):
                    raise answer
                info = os.lstat(node.folder)
                node.identity = (info.st_dev, info.st_ino)
                compare(node.folder, answer, self.watch.check, self.built.get(node.folder, ()))
                node.source = answer
            try:
                node.document = manifest_of(node.source)
            except FileNotFoundError as error:
                raise Unchecked(NO_MANIFEST) from error
            # Lo que pide sale de lo publicado: el del proyecto pudo cambiar desde que se comparó
            needs, wishes = asked_in(node.document, "dependencies")
            peers = {name: text for name, text in texts_in(node.document, "peerDependencies").items()
                     if name not in needs and name not in wishes}
            node.peers = set(peers)
            for asked, can_be_missing in ((needs, False), (wishes, True), (peers, True)):
                for name, text in asked.items():
                    self.watch.check()
                    self._need(node, name, text, can_be_missing)
        except Unchecked as error:
            node.why = f"{error}{self._advice(error)}"
        except OSError:
            node.why = "no se puede leer su carpeta"

    def _advice(self, error: Unchecked) -> str:
        """Qué hacer, si pudo ser una herramienta de la persona."""
        def is_used(name: str) -> bool:
            return os.path.lexists(os.path.join(self.modules.root, name))

        if isinstance(error, Missing) and is_used(".yarnclean"):
            return ". Lo pudo quitar «yarn autoclean»: borra .yarnclean y corre «yarn install --force»"
        if isinstance(error, Differs) and is_used("patches"):
            return ". Lo pudo cambiar patch-package: corre «yarn install --force», que lo deja como estaba"
        return ""

    def _need(self, node: Node, name: str, text: str, can_be_missing: bool) -> None:
        place = self.modules.find(node.folder, name)
        if not place:
            if can_be_missing:  # lo opcional casi siempre es de otro sistema, y lo de peerDependencies yarn no lo instala
                return
            raise Unchecked(f"usa {shown(name)}, y no está instalado")
        spec, module = understand(name, text), self.modules.found.get(place)
        if not module:
            need = Node(shown(name), why=IS_LINK)
        elif self._is_inside(node, place):
            need = self._bundled(node.owner or node, place)
        elif spec.kind not in ("registry", "unknown"):
            need = Node(module.label, why="no viene del registro público")
        else:
            # La versión la elige el proyecto, y una vieja puede pedir un nombre que hoy es de otro
            is_old = is_older(module.version, spec.range) if VERSION.fullmatch(module.version) else False
            if is_old and name in node.peers:  # como si no estuviera
                return
            if is_old or is_old is None or spec.kind == "unknown":
                why = "pide" if is_old else "no se entiende qué versión pide:"
                raise Unchecked(f"usa {module.label}, y {why} {shown(text)}")
            need = self._want(place, spec.name)  # con un alias, su nombre de verdad
        node.needs[name] = need

    def _is_inside(self, node: Node, place: str) -> bool:
        """Si lo trae adentro el mismo paquete: ya se comparó con él."""
        owner = node.owner or node
        return place.startswith(owner.folder + "/") and os.path.isdir(owner.source + place[len(owner.folder):])

    def _bundled(self, owner: Node, place: str) -> Node:
        key = (place, "")
        if key not in self.nodes:
            module = self.modules.found[place]
            node = self.nodes[key] = Node(module.label, place, module.why, owner)
            node.source = owner.source + place[len(owner.folder):]
            if not node.why:
                self.ready.append(node)
        return self.nodes[key]

    # --- La copia ---

    def place_of(self, node: Node) -> str:
        return os.path.join(self.tree, os.path.relpath(node.folder, self.modules.root))

    def _place(self, wanted: Sequence[Module]) -> None:
        """Pone cada uno en su lugar, para que node encuentre todo como en el proyecto."""
        found = {one.folder: one for module in wanted if not self.why_not(module)
                 for one in self.reach(self.node(module)) if not one.owner}
        uses = collections.Counter(node.source for node in found.values())
        for _, node in sorted(found.items()):  # así, el que trae a otro adentro va antes
            self.watch.go_on()
            uses[node.source] -= 1
            place = self.place_of(node)
            try:
                if ":" in place:
                    raise Unchecked("está en una carpeta que tiene «:» en su ruta")
                if os.path.lexists(place):  # lo trae otro adentro. Tienen que ser iguales
                    compare(place, node.source, self.watch.go_on)
                    continue
                os.makedirs(os.path.dirname(place), exist_ok=True)
                if uses[node.source]:
                    shutil.copytree(node.source, place)
                else:
                    os.rename(node.source, place)
            except Unchecked as error:
                node.why = str(error)
            except (OSError, RecursionError):  # con cientos de carpetas, una adentro de otra
                node.why = NO_COPY


def is_published(package: Brought, get: Get) -> str:
    """Vacío si su carpeta es lo que publica el registro público, o por qué no se pudo comprobar. No mira lo que usa."""
    watch = Watch()
    try:
        with private_folder() as private:
            published = os.path.join(private, "paquete")
            unpack(fetch(question_of(package.name, package.version), get), published, watch.check)
            compare(package.folder, published, watch.check)
    except Unchecked as error:
        return str(error)
    return ""


# --- node, y con qué variables corre ---


def clean(environment: Dict[str, str]) -> Dict[str, str]:
    """Sin la configuración de npm y de yarn, sin contraseñas, y sin lo que hace que node o sh carguen algo más. Una con un
    nombre raro, como «BASH_FUNC_cp%%», es para sh una función que se pone en el lugar de un programa."""
    return {name: value for name, value in environment.items()
            if re.fullmatch(r"[A-Za-z_]\w*", name, re.A) and not name.lower().startswith(("npm_", "yarn_"))
            and name not in LOADERS and not SECRET.match(name) and without_password(value) == value and not USER.match(value)}


class Runner:
    """Corre una orden en su propio grupo de procesos, para poder terminarlos a todos."""

    def __init__(self, root: str, typed_in: str, private: str, environment: Dict[str, str], watch: Watch,
                 output: BinaryIO) -> None:
        self.root, self.typed_in, self.private, self.watch = root, typed_in, private, watch
        self.environment = clean(environment)
        # Si la raíz es la carpeta personal, ahí también está el node de nvm, que no es del proyecto
        self.is_home = is_inside(os.path.realpath(environment.get("HOME") or "/"), root)
        self.output = output  # sin nombre: el script no la puede borrar ni cambiar por otra cosa
        folders = [one for one in environment.get("PATH", "").split(":") if self._is_outside(one)]
        found = next((path for path in (os.path.join(one, "node") for one in folders) if _is_program(path)), "")
        if not found:
            raise Unchecked("no se encontró node")
        self.node = self._real_node(found, ":".join(folders))
        places = [os.path.join(os.path.dirname(os.path.dirname(node)), lib, GYP)
                  for node in (os.path.realpath(self.node), found) for lib in ("lib", "libexec/lib")]
        self.gyp = next(filter(os.path.isfile, places), "")
        self.path = self._folders()

    def _is_outside(self, path: str) -> bool:
        """Si no es del proyecto ni de un paquete, que pudo poner ahí su propio node."""
        real = os.path.realpath(path)
        return path.startswith("/") and MODULES not in f"{path}/{real}".casefold().split("/") and (
            self.is_home or not is_inside(real, self.root))

    def _real_node(self, found: str, path: str) -> str:
        """El de asdf, volta o mise elige la versión por la carpeta donde corre, y la copia está en otra."""
        with contextlib.suppress(OSError, ValueError):
            environment = {**self.environment, "PATH": f"{path}:{SYSTEM_PATH}"}
            code = self.call([found, "-p", "process.execPath"], self.root, environment, MAX_NODE)
            self.output.seek(0)
            real = self.output.read(4096).decode().strip()
            if not code and self._is_outside(real) and _is_program(real):
                return real
        return found

    def _folders(self) -> Tuple[str, str]:
        """La que solo tiene node, y la que solo tiene node-gyp, si se encontró."""
        only_node, only_gyp = os.path.join(self.private, "node"), os.path.join(self.private, "node-gyp")
        os.mkdir(only_node)
        os.symlink(self.node, os.path.join(only_node, "node"))
        if not self.gyp:
            return only_node, ""
        os.mkdir(only_gyp)
        with open(os.path.join(only_gyp, "node-gyp"), "x", encoding="utf-8", errors="surrogateescape") as file:
            file.write(f'#!/bin/sh\nexec {shlex.quote(self.node)} {shlex.quote(self.gyp)} "$@"\n')
        os.chmod(file.name, 0o755)
        return only_node, only_gyp

    def call(self, command: Sequence[str], folder: str, environment: Dict[str, str], limit: Optional[float] = None) -> int:
        """El código con que terminó. Lo que escribió queda en `output`."""
        end = time.monotonic() + limit if limit else None
        self.output.seek(0)
        self.output.truncate()
        process = subprocess.Popen(command, cwd=folder, env=environment, stdin=subprocess.DEVNULL, stdout=self.output,
                                   stderr=subprocess.DEVNULL if limit else subprocess.STDOUT, start_new_session=True)
        try:
            while True:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    code = process.wait(POLL)
                    return 128 - code if code < 0 else code
                self.watch.go_on()
                if end and time.monotonic() > end:
                    return 124
        finally:
            _end(process)

    def run(self, stage: str, command: str, folder: str, document: Dict[str, object]) -> int:
        programs = os.path.join(folder, MODULES, ".bin")
        only_node, only_gyp = self.path
        return self.call(["/bin/sh", "-c", command], folder, {
            **self.environment, "PATH": ":".join(filter(None, (only_node, programs, only_gyp, SYSTEM_PATH))),
            "INIT_CWD": self.typed_in, "NODE": self.node, "npm_node_execpath": self.node,
            "npm_lifecycle_event": stage, "npm_lifecycle_script": command, "npm_package_json": os.path.join(folder, MANIFEST),
            "npm_package_name": str(document.get("name", "")), "npm_package_version": str(document.get("version", "")),
            # Hay scripts que solo aceptan un gestor
            "npm_config_user_agent": f"yarn/1 npm/? node/? {sys.platform} {os.uname().machine}",
        })

    def last_output(self) -> str:
        self.output.seek(max(0, os.fstat(self.output.fileno()).st_size - MAX_OUTPUT))
        text = self.output.read(MAX_OUTPUT).decode("utf-8", "replace")
        text = ESCAPES.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
        return "".join(one for one in text if one.isprintable() or one in "\n\t")


def _is_program(path: str) -> bool:
    return os.path.isfile(path) and os.access(path, os.X_OK)


def _end(process: subprocess.Popen) -> None:
    """También lo que el script dejó corriendo: se va a borrar la carpeta donde está."""
    with contextlib.suppress(OSError):
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(GRACE)
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def _link_programs(node: Node, place: str, place_of: Callable[[Node], str]) -> None:
    """Los programas de lo que usa, como yarn. De los del proyecto, ninguno."""
    folder = os.path.join(place, MODULES, ".bin")
    for need in node.needs.values():
        home = place_of(need)
        for name, file in _programs(need.document, home).items():
            path = os.path.normpath(os.path.join(home, file))
            if path.startswith(home + "/") and os.path.isfile(path) and not os.path.islink(path):
                os.makedirs(folder, exist_ok=True)
                os.chmod(path, 0o755)
                with contextlib.suppress(FileExistsError):
                    os.symlink(path, os.path.join(folder, name))


def _programs(document: Dict[str, object], home: str) -> Dict[str, str]:
    name, folders = document.get("name"), document.get("directories")
    if document.get("bin"):
        found = program_files(document["bin"], name.rpartition("/")[2] if isinstance(name, str) else "")
    else:
        folder = os.path.normpath(folders["bin"]) if isinstance(folders, dict) and type(folders.get("bin")) is str else "/"
        is_inside = folder[0] not in "/." and os.path.isdir(os.path.join(home, folder))
        found = {one: os.path.join(folder, one) for one in (os.listdir(os.path.join(home, folder)) if is_inside else ())}
    return {one: file for one, file in found.items() if re.fullmatch(r"(?!\.{0,2}\Z)[\w.-]+", one, re.A)}


# --- Guardar lo que construyó ---

State = Dict[str, Tuple[int, ...]]


def state_of(folder: str) -> State:
    """Lo que hay, y con qué se sabe si cambió. Sin lo de node_modules, que yarn tampoco cuenta."""
    found: State = {}
    waiting = [""]
    while waiting:
        at = waiting.pop()
        with os.scandir(os.path.join(folder, at)) as entries:
            for entry in entries:
                if entry.name != MODULES and not is_of_finder(entry):
                    info, path = entry.stat(follow_symlinks=False), os.path.join(at, entry.name)
                    kind = stat.S_IFMT(info.st_mode)
                    found[path] = (kind, info.st_mode, info.st_ino, info.st_mtime_ns, info.st_ctime_ns)
                    waiting += [path] if kind == stat.S_IFDIR else []
    return found


class _Changed(OSError):
    """La carpeta del proyecto ya no es la que se comprobó."""


@contextlib.contextmanager
def _opened(path: str, dir_fd: Optional[int] = None) -> Iterator[int]:
    """Una carpeta del proyecto. Falla si hay un enlace en cualquier parte de la ruta."""
    try:
        fd = os.open(path or ".", os.O_RDONLY | os.O_DIRECTORY | O_NOFOLLOW_ANY, dir_fd=dir_fd)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            raise _Changed() from error
        raise
    try:
        yield fd
    finally:
        os.close(fd)


def _put(fd: int, name: str, make: Callable[[str], None]) -> None:
    """Hace algo con otro nombre, y recién entero toma el suyo."""
    temporary = f".npm-guard-{secrets.token_hex(8)}"
    try:
        make(temporary)
        os.rename(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary, dir_fd=fd)
        raise


def _put_file(fd: int, name: str, source: BinaryIO, mode: int = 0o644, times: Optional[Tuple[int, int]] = None) -> None:
    def make(temporary: str) -> None:
        new = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        with os.fdopen(new, "wb") as file:
            shutil.copyfileobj(source, file)
            file.flush()
            os.fchmod(file.fileno(), mode)
            if times:
                os.utime(file.fileno(), ns=times)

    _put(fd, name, make)


def _delete(fd: int, path: str) -> None:
    folder, name = os.path.split(path)
    with contextlib.suppress(FileNotFoundError), _opened(folder, fd) as parent:
        if stat.S_ISDIR(os.lstat(name, dir_fd=parent).st_mode):
            with contextlib.suppress(OSError), _opened(name, parent) as inside:
                os.unlink(FINDER, dir_fd=inside)
            os.rmdir(name, dir_fd=parent)
        else:
            os.unlink(name, dir_fd=parent)


def _copy(source: str, path: str, fd: int, own: Callable[[str], str]) -> None:
    """Lleva una sola cosa de la copia a la carpeta del proyecto. `own` cambia la ruta de la copia por la del proyecto."""
    whole = os.path.join(source, path)
    info = os.lstat(whole)
    folder, name = os.path.split(path)
    with _opened(folder, fd) as parent:
        if stat.S_ISDIR(info.st_mode):
            with contextlib.suppress(FileExistsError):
                os.mkdir(name, 0o755, dir_fd=parent)
        elif stat.S_ISLNK(info.st_mode):
            _put(parent, name, lambda temporary: os.symlink(own(os.readlink(whole)), temporary, dir_fd=parent))
        else:
            with open(whole, "rb", opener=opener) as file:
                if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                    raise OSError(f"no es un archivo normal: {path}")
                _put_file(parent, name, file, stat.S_IMODE(info.st_mode) & 0o777, (info.st_atime_ns, info.st_mtime_ns))


# --- Lo que ya corrió ---


class Notes:
    """Lo que yarn anota de lo que construyó cada script. Si no está escrito como lo escribe yarn, no se toca ni se cree."""

    def __init__(self, root: str) -> None:
        self.folder = os.path.join(root, MODULES)
        self.artifacts = self._load()[1]

    def _load(self) -> Tuple[Dict[str, object], Dict[str, List[str]]]:
        """Todo el archivo, y la parte de lo construido. Vacíos si no se entiende."""
        try:
            text = read_limited(os.path.join(self.folder, INTEGRITY), MAX_INTEGRITY).decode()
            document = json.loads(text, parse_int=Number, parse_float=Number, parse_constant=refuse)
            artifacts = document["artifacts"]
            is_fine = self._text(document) == text.encode() and isinstance(artifacts, dict) and all(
                isinstance(files, list) and all(isinstance(one, str) for one in files) for files in artifacts.values())
        except (OSError, ValueError, LookupError, TypeError, RecursionError):
            return {}, {}
        return (document, artifacts) if is_fine else ({}, {})

    @staticmethod
    def _text(document: Dict[str, object]) -> bytes:
        return json.dumps(document, indent=2, ensure_ascii=False).encode()

    def add(self, built: Dict[str, List[str]]) -> None:
        """Con la marca. Lo que no está ahí, yarn lo borra en la próxima instalación. Si no se puede escribir, el script correrá
        otra vez."""
        document, artifacts = self._load()
        if document:
            artifacts.update((label, sorted({MARK, *files})) for label, files in built.items())
            with contextlib.suppress(OSError), _opened(self.folder) as fd:
                _put_file(fd, INTEGRITY, io.BytesIO(self._text(document)))


def _mark_of(version: str, info: os.stat_result) -> bytes:
    """De qué carpeta de esta Mac es: así no vale una que vino en el repositorio, ni la de una copia."""
    return f"{version} {info.st_ino} {info.st_birthtime}\n".encode(errors="backslashreplace")


def _put_mark(fd: int, version: str) -> None:
    _put_file(fd, MARK, io.BytesIO(_mark_of(version, os.fstat(fd))))


def _is_marked(module: Module) -> bool:
    try:
        return read_limited(os.path.join(module.folder, MARK), 1000) == _mark_of(module.version, os.lstat(module.folder))
    except OSError:
        return False


# --- Correr ---


class Allowed:
    """Como el allow-scripts de npm: vale el nombre solo, o versiones exactas. Un rango no."""

    def __init__(self, entries: Sequence[str]) -> None:
        self.versions: Dict[str, Set[str]] = {}
        for entry in entries:
            found = ENTRY.fullmatch(entry.strip())
            if found:
                versions = {one.strip() for one in (found[2] if found[2] is not None else "*").split("||")}
                is_exact = versions == {"*"} or all(map(VERSION.fullmatch, versions))
                self.versions.setdefault(found[1], set()).update(versions if is_exact else ())

    def has(self, module: Module) -> bool:
        return not {"*", module.version}.isdisjoint(self.versions.get(module.name, ()))

    def names_in(self, link: str) -> List[str]:
        """Los que están en ese enlace, que también puede ser de un scope entero."""
        return [name for name in self.versions if f"{name}/".startswith(link + "/")]


class Run:
    """Los scripts de una instalación, ya comprobados."""

    def __init__(self, checks: Checks, runner: Runner, notes: Notes, saved: Collection[str]) -> None:
        self.checks, self.runner, self.notes = checks, runner, notes
        self.root, self.saved = checks.modules.root, saved  # las carpetas donde se guarda lo construido

    def run(self, node: Node) -> Tuple[int, str]:
        """Con qué código terminó, y qué pasó. 0 y vacío si todo salió bien."""
        place = self.checks.place_of(node)
        modules = place[:place.rindex(f"/{MODULES}/")] + f"/{MODULES}"
        try:
            _link_programs(node, place, self.checks.place_of)
            before, beside = state_of(place), set(os.listdir(modules))
        except OSError:
            return 1, NO_COPY
        for stage, command in stages_of(node.document, place):
            code, why = self._stage(node, stage, command, place)
            if why:
                return code, why
        if node.folder not in self.saved:
            return 0, ""
        try:
            files = self._save(node, place, before)
            self._save_beside(modules, sorted(set(os.listdir(modules)) - beside))
            self._mark(node, files)
        except _Changed:
            return 1, f"{NOT_SAVED}: su carpeta cambió"
        except OSError:
            return 1, NOT_SAVED
        return 0, ""

    def _stage(self, node: Node, stage: str, command: str, place: str) -> Tuple[int, str]:
        say(f"npm-guard: corre el script «{stage}» de {node.label}")
        try:
            code = self.runner.run(stage, command, place, node.document)
        except (OSError, ValueError):
            return 126, f"su script «{stage}» no se pudo correr"
        if not code:
            return 0, ""
        output = self.runner.last_output().strip("\n")
        if output:
            say(output)
        is_without_gyp = code == 127 and "node-gyp" in command and not self.runner.gyp
        return code, f"su script «{stage}» terminó con el código {code}" + (
            ": node-gyp viene con npm, y no se encontró" if is_without_gyp else "")

    def _own(self, path: str) -> str:
        """La misma ruta, en el proyecto."""
        tree = self.checks.tree
        return self.root + path[len(tree):] if path.startswith(tree + "/") else path

    @contextlib.contextmanager
    def _folder_of(self, node: Node) -> Iterator[int]:
        with _opened(node.folder) as fd:
            info = os.fstat(fd)
            if (info.st_dev, info.st_ino) != node.identity:
                raise _Changed()
            yield fd

    def _save(self, node: Node, place: str, before: State) -> List[str]:
        """Lo que hay de nuevo o de distinto, que ya queda guardado."""
        after = state_of(place)
        old = self.checks.built.get(node.folder, frozenset())  # si corre otra vez, queda como en la copia
        there = {path: state for path, state in state_of(node.folder).items() if path in old} if old else {}
        gone = {path for path, state in (*before.items(), *there.items()) if path not in after or after[path][0] != state[0]}
        changed = sorted(path for path, state in after.items() if state != before.get(path))
        with self._folder_of(node) as fd:
            for path in sorted(gone, reverse=True):  # primero lo de adentro
                _delete(fd, path)
            for path in sorted({*changed, *(old & after.keys())}):
                _copy(place, path, fd, self._own)
        return changed

    def _mark(self, node: Node, files: List[str]) -> None:
        """Va al final: con la marca, no corre otra vez."""
        name, version = node.question
        with self._folder_of(node) as fd:
            _put_mark(fd, version)
        self.notes.add({f"{name}@{version}": files})

    def _save_beside(self, modules: str, names: List[str]) -> None:
        """Lo que dejó al lado de su paquete, como node_modules/.prisma. Si ahí ya hay algo, no se toca."""
        folder = self._own(modules)
        with _opened(folder) as fd:
            for name in names:
                path = os.path.join(modules, name)
                if name[0] == "." and name != ".bin" and os.path.isdir(path) and not os.path.islink(path) and not (
                        os.path.lexists(os.path.join(folder, name))):
                    for one in (name, *(os.path.join(name, one) for one in sorted(state_of(path)))):
                        _copy(modules, one, fd, self._own)


def _refuse_near(private: str) -> None:
    """node también busca en el node_modules de cada carpeta de más arriba."""
    if any(os.path.lexists(os.path.join(place, MODULES)) for place in upwards(private)):
        raise Unchecked("hay una carpeta node_modules cerca de la de los archivos temporales, y node podría usarla")


class Plan:
    """Qué hacer con cada paquete que trae scripts."""

    def __init__(self, root: str, allowed: Allowed, again: bool = False) -> None:
        self.modules, self.notes = Modules(root), Notes(root)
        brought = self.modules.with_scripts()
        self.optional = {one.folder for one in brought if one.is_optional}
        self.unchecked = [(one.label, one.why) for one in self.modules.found.values() if one.why]
        self.unchecked += [(shown(name), IS_LINK) for link in sorted(self.modules.links)
                           for name in allowed.names_in(link.rpartition(f"/{MODULES}/")[2])]
        self.skipped: List[Brought] = []
        self.already: List[Module] = []
        self.ran: List[str] = []
        self.pending: Dict[str, Module] = {}  # los que faltan
        self.built: Dict[str, FrozenSet[str]] = {}  # los que ya corrieron, y lo que construyeron
        for one in brought:
            module = self.modules.found[one.folder]
            files = self.notes.artifacts.get(f"{one.name}@{one.version}")
            if module.why:
                continue
            if not allowed.has(module):
                self.skipped.append(one)
            elif again:
                self.pending[one.folder] = module
                self.built[one.folder] = frozenset(files or ())
            elif _is_marked(module):
                self.built[one.folder] = frozenset(files or ())
            elif files is not None and MARK not in files:  # lo corrió yarn: npm-guard también anota su marca
                self.built[one.folder] = frozenset(files)
                self.already.append(module)
            else:
                self.pending[one.folder] = module

    def mark_already(self) -> None:
        """Los que corrió yarn, para decirlo una sola vez. Si no se puede, se dirá otra vez."""
        done: Dict[str, List[str]] = {}
        failed: Set[str] = set()
        for module in self.already:
            label = f"{module.name}@{module.version}"
            try:
                with _opened(module.folder) as fd:
                    _put_mark(fd, module.version)
                done[label] = self.notes.artifacts[label]
            except OSError:
                failed.add(label)
        for label in failed:  # la misma versión puede estar en otra carpeta, y lo que se anota vale para las dos
            done.pop(label, None)
        if done:
            self.notes.add(done)

    def result(self, code: int = 0, why: str = "") -> Result:
        """`why` es por qué no corrieron los que faltan."""
        unchecked = [*self.unchecked, *((module.label, why) for module in self.pending.values())]
        already = tuple(module.label for module in self.already)
        return Result(code, tuple(self.ran), tuple(self.skipped), tuple(unchecked), already)

    def in_order(self, checks: Checks) -> List[Node]:
        """Los que se comprobaron, primero el que otro necesita.

        Si uno ya había corrido y otro lo necesita, corre otra vez, en la copia: lo que construyó está en el proyecto, que pudo
        cambiarlo.
        """
        found: Dict[Node, None] = {}
        for folder, module in list(self.pending.items()):
            why = checks.why_not(module)
            if why:
                self.unchecked.append((module.label, why))
                del self.pending[folder]
                continue
            for node in checks.reach(checks.node(module)):
                is_itself = checks.nodes.get((node.folder, self.modules.found[node.folder].name)) is node  # y no un alias
                if is_itself and (node.folder in self.pending or node.folder in self.built):
                    found[node] = None

        def uses(node: Node) -> Tuple[int, int]:
            """Cuánto usa: siempre es más que lo que usa cada uno de los suyos. Si dos se piden uno al otro es lo mismo, y
            entonces decide lo que no viene de peerDependencies."""
            return len(checks.reach(node)), len(checks.reach(node, with_peers=False))

        return sorted(found, key=uses)

    def run(self, private: str, runner: Runner, get: Get, watch: Watch) -> Tuple[int, str]:
        """Con qué código terminó, y por qué no corrieron los que faltan."""
        checks = Checks(self.modules, private, get, watch, self.built)
        checks.check(list(self.pending.values()))
        run = Run(checks, runner, self.notes, frozenset(self.pending))
        for node in self.in_order(checks):
            watch.go_on()
            code, why = run.run(node)
            self.pending.pop(node.folder, None)
            if not why:
                self.ran.append(node.label)
            elif node.folder in self.optional:
                self.unchecked.append((node.label, f"{why}. Es opcional, así que se siguió"))
                remove_folder(checks.place_of(node))  # como en yarn, para los que siguen no está
            else:
                self.unchecked.append((node.label, why))
                return code, f"no se llegó a correr, porque falló el de {node.label}"
        return 0, ""


def run_allowed(root: str, allowed: Sequence[str], get: Get, environment: Dict[str, str], typed_in: str,
                again: bool = False) -> Result:
    """Corre los scripts de los paquetes permitidos que todavía no corrieron, o los de todos si es `again`. `allowed` es como el
    allow-scripts de npm, y `typed_in`, la carpeta donde la persona escribió la orden."""
    try:
        plan = Plan(os.path.realpath(root), Allowed(allowed), again)
    except Problem as problem:
        return Result(0, (), (), ((MODULES, str(problem)),))
    plan.mark_already()
    if not plan.pending:
        return plan.result()
    watch, code, why = Watch(), 0, ""
    try:
        with watch, private_folder() as private, tempfile.TemporaryFile(dir=private) as output:
            _refuse_near(private)
            runner = Runner(plan.modules.root, os.path.realpath(typed_in), private, environment, watch, output)
            code, why = plan.run(private, runner, get, watch)
    except Stopped:
        pass
    except Unchecked as error:
        why = str(error)
    except OSError:
        why = NO_COPY
    if watch.number:  # también si llegó cuando el último ya había corrido
        code, why = 128 + watch.number, why or STOPPED
    return plan.result(code, why)


if __name__ == "__main__":
    sys.modules["yarn_scripts"] = sys.modules["__main__"]  # yarn_project.py lo usa, y así no se carga dos veces
    from yarn_project import run
    sys.exit(run(sys.argv[1:]))
