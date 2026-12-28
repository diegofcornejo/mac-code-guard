"""Qué código correría un proyecto al instalarse, qué protecciones cambia y qué paquetes trae.

Todo lo que se lee lo pudo escribir un atacante, y nada se corre para mirarlo. Los textos salen como están escritos: quien
los muestra los limpia y los corta.
"""
import base64
import contextlib
import functools
import hashlib
import itertools
import json
import os
import re
import sys
from typing import Callable, Container, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from answers import Answer, Question, is_from  # noqa: E402
from asked import ADDS, ODD, Asked, find_folders, shown_spec  # noqa: E402
from config_readers import (  # noqa: E402
    OTHER, Limit, NotUnderstood, Number, Problem, Unreadable, bare, pairs_in, read_file, read_json,
)
from in_force import InForce, Said, Source, package_name  # noqa: E402
from lockfiles import (  # noqa: E402
    INSTALLED, LOCKS, MADE, MAX_LOCK, NPM_LOCKS, PNPM_LOCKS, YARN_LOCK, Folder, Newer, Node, Package, Seen, is_git_in_newer,
    is_git_in_yarn_1, located, name_at, program_files, program_names, read_group, read_lock, source_of, taken_from_yarn,
)
from names import NAMES, asked_by  # noqa: E402
from script_words import (  # noqa: E402
    CALLS, EVERYONE, FOLDER, FOLDER_VARIABLE, MAX_CALLED, MAX_FOLDERS, MAX_NAMED_BY_ALL, MAX_WORDS, MEMBERS,
    INSTALLS, OTHER_NAMES, ROOT_ONLY, YARN_ALONE, all_words, is_there, moves_in, words_in,
)
from seals import (  # noqa: E402
    ALREADY, ALWAYS, IGNORE_PNPMFILE, IGNORE_SCRIPTS, MAX_NAMED_FILE, MAX_SHOWN, Fact, Seals, cut, files_under, seal_of,
    some, stop,
)
from specs import (  # noqa: E402
    PREFIX, is_git_in_npm, is_tag, lowest, repository_of, revision_of, understand, vkey, without_password,
)
from tasks import DANGEROUS  # noqa: E402
from workspaces import (  # noqa: E402
    BUNDLES, MANIFEST, MAX_PROJECTS, NPM_MARKS, PNPM_MARKS, PNPM_WORKSPACE, YARN_JSON, YARN_MARKS, YARN_METADATA,
    TooMany, expand, find_project, has_any, has_file, is_closed, members, read_manifest, upwards, workspace_patterns,
)
from yarn_brings import MODULE_LOADER, NEWER_LOADER, OLD_RULES, YARN_LOADER, YARN_RULES, YarnBrings  # noqa: E402

NO_WAIT = "no va a esperar antes de instalar una versión nueva"

AFTER = ("preprepare", "prepare", "postprepare")
BEFORE = ("preinstall", "install", "postinstall")
CHANGED = ("predependencies", "dependencies", "postdependencies")  # con cualquier orden que cambie algo en node_modules
# Los scripts del proyecto que corre cada uno: el de la raíz y los del área de trabajo. Al nombrar un paquete corren menos, y
# se dicen todos: lo que se acepta vale también para la próxima instalación.
ROOT_STAGES = {"npm": (*BEFORE, "prepublish", *AFTER, *CHANGED), "pnpm": ("pnpm:devPreinstall", *BEFORE, *AFTER),
               "bun": BEFORE + AFTER, "yarn": (*BEFORE, "prepublish", "prepare")}  # yarn 2 o más nuevo, solo los de siempre
INNER_STAGES = {"npm": (*BEFORE, "prepare"), "pnpm": BEFORE + AFTER, "bun": BEFORE + AFTER, "yarn": BEFORE}
MAX_DATA = 200_000_000  # lo que ocupan los package.json, más o menos: uno pequeño puede ocupar 70 veces su tamaño
LINKS = "link-workspace-packages"

# Los programas que casi todos los scripts dan por sentados: los del sistema y los de node
SYSTEM_PROGRAMS = ("/usr/bin", "/bin")
# Donde están los demás de la Mac. En node_modules/.bin es normal que haya uno que también está aquí, como prettier
OTHER_PROGRAMS = ("/usr/sbin", "/sbin", "/usr/local/bin", "/opt/homebrew/bin")
NODE_PROGRAMS = ("node", "npm", "npx", "node-gyp", "pnpm", "bun", "yarn")
# Los que un gestor, o el instalador de un paquete, corre por su nombre: esos, las shells, y los que usan node-gyp y sharp
STARTED = (*NODE_PROGRAMS, "sh", "bash", "zsh", "dash", "ksh", "csh", "tcsh", "python", "python3", "make", "cc", "c++", "ar",
           "xcrun", "xcodebuild", "sw_vers", "pkg-config", "brew")
# Los paquetes que son dueños de esos programas, y los que trae cada uno
OWNERS = {"node": ("node",), "npm": ("npm", "npx"), "pnpm": ("pnpm", "pnpx"), "bun": ("bun", "bunx"), "node-gyp": ("node-gyp",),
          "@electron/node-gyp": ("node-gyp",), "corepack": ("pnpm", "pnpx", "yarn", "yarnpkg"),
          **dict.fromkeys(("yarn", "@yarnpkg/cli-dist"), ("yarn", "yarnpkg")),
          **dict.fromkeys(("node-pre-gyp", "@mapbox/node-pre-gyp"), ("node-pre-gyp",)),  # el segundo es su nombre de ahora
          "dotenv-cli": ("dotenv",), "esbuild-wasm": ("esbuild",)}  # así se llaman dos paquetes que pide prisma
OF_YARN = ("yarn", "yarnpkg", "run")  # los que yarn 2 o más nuevo les da a los scripts, además de node y node-gyp

YARN_ALLOWS = "dependenciesMeta"
EXTENSIONS = (".npm-extension.mjs", ".npm-extension.cjs")
PNPMFILES = (".pnpmfile.mjs", ".pnpmfile.cjs")
# Un paquete, donde los guarda yarn
PACKED = re.compile(r"(?!\.yarn-tarball\.).*\.(?:zip|tgz|tar\.gz)|\.yarn-metadata\.json", re.I)
MAX_KEPT_SIZE = 500_000_000  # lo que se lee: medio segundo. De una más grande valen los tamaños y las fechas
PACKAGE_FILES = (MANIFEST, "binding.gyp")  # npm corre algo en una carpeta que tenga uno de estos
# Lo que tiene un proyecto que nace aquí: ningún archivo de un gestor, y un package.json que solo dice esto. Los scripts y el
# pnpm que pida se cuentan aparte.
MANAGER_FILES = (*NPM_MARKS, *PNPM_MARKS[1:], *PNPMFILES, "binding.gyp", "bunfig.toml", *YARN_MARKS, YARN_METADATA,
                 YARN_LOADER, NEWER_LOADER, MODULE_LOADER, YARN_RULES, OLD_RULES, ".corepack.env", ".env.yarn",
                 *(name for groups in LOCKS.values() for names in groups for name in names))
PLAIN_KEYS = {
    "name", "version", "description", "keywords", "author", "contributors", "maintainers", "license", "private", "homepage",
    "repository", "bugs", "funding", "type", "main", "module", "types", "typings", "browser", "exports", "imports", "files",
    "sideEffects", "engines", "scripts", "packageManager", "devEngines"}
PATCHES = "patchedDependencies"


@functools.lru_cache(maxsize=2)
def usual_programs(folders: Tuple[str, ...] = SYSTEM_PROGRAMS) -> Dict[str, str]:
    """Los nombres de esos programas y de los que hay en esas carpetas. En esta Mac, NODE y node son el mismo archivo."""
    names = list(STARTED)
    for folder in folders:
        with contextlib.suppress(OSError):  # no todas las Mac tienen Homebrew
            names += os.listdir(folder)
    return {name.casefold(): name for name in names}


def with_above(folders: Iterable[str], end: str = "") -> Iterator[str]:
    """Esas carpetas y las de más arriba, una vez cada una, hasta la raíz del disco o sin llegar a `end`. De un enlace, las de
    los dos lados: node usa la ruta de verdad."""
    seen: Set[str] = set()
    for path in (path for folder in folders for path in (os.path.realpath(folder), os.path.dirname(folder))):
        for one in upwards(path):
            if one in seen or one == end:
                break
            seen.add(one)
            yield one


def shadows(folders: Iterable[str]) -> Iterator[Tuple[str, Optional[List[str]]]]:
    """Los node_modules/.bin con programas que reemplazan a uno de la Mac, desde esas carpetas hasta la raíz del disco, y cómo se
    llaman ahí. Los gestores buscan ahí primero: con un «node» suyo, corre código del proyecto aunque el script sea de otro.
    None si no se puede ver qué hay."""
    for folder in with_above(folders):
        place = os.path.join(folder, "node_modules", ".bin")
        try:
            found = sorted(name for name in os.listdir(place) if name.casefold() in usual_programs())
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            yield place, None
            continue
        if found:
            yield place, found


def first_of(places: Sequence[str]) -> str:
    return " y ".join([*places[:1], *([f"{len(places) - 1} más"] if places[1:] else [])])


def scripts_in(document: Dict[str, object]) -> Dict[str, str]:
    """Como npm: lo que no es texto no es un script. Un número llega aquí como un texto de otro tipo."""
    scripts = document.get("scripts")
    return {name: text for name, text in (scripts.items() if isinstance(scripts, dict) else ()) if type(text) is str and text}


def is_filled(folder: str) -> bool:
    """Si ese node_modules tiene algo más que archivos escondidos sueltos. El de npm cuenta: le cree a esa lista. Menos si está
    vacía, que es como queda al desinstalar el último."""
    def is_list(one: os.DirEntry) -> bool:
        with contextlib.suppress(Problem):
            document = read_json(one.path)
            return not isinstance(document, dict) or any(map(document.get, ("packages", "dependencies")))
        return True

    with os.scandir(folder) as entries:
        return any(is_list(one) if one.name.casefold() == os.path.basename(INSTALLED) else one.name[0] != "." or one.is_dir()
                   for one in entries)


def packages_in(folder: str) -> Iterator[Tuple[str, bool]]:
    """Las carpetas de los paquetes de sus node_modules, también los de adentro, y si están ahí por un enlace."""
    seen: Set[str] = set()
    waiting = [os.path.join(os.path.realpath(folder), "node_modules")]
    while waiting:
        place = waiting.pop()
        real = os.path.realpath(place)
        if real in seen or not os.path.isdir(real):
            continue
        seen.add(real)
        with os.scandir(place) as entries:
            for one in entries:
                if one.name.startswith("@"):  # los de un scope están un nivel más adentro
                    waiting.append(one.path)
                elif not one.name.startswith(".") and os.path.isdir(one.path):
                    is_link = place != real or one.is_symlink()
                    yield one.path, is_link
                    if not is_link and os.path.isdir(os.path.join(one.path, "node_modules")):
                        waiting.append(os.path.join(one.path, "node_modules"))


def with_packages(folders: Iterable[str]) -> Iterator[str]:
    """Esas carpetas y las de todos sus paquetes, también los de las que pone un enlace."""
    waiting, seen = list(folders), set()
    for folder in waiting:  # crece mientras se recorre
        if os.path.realpath(folder) not in seen:
            seen.add(os.path.realpath(folder))
            yield folder
            for path, is_link in packages_in(folder):
                if is_link:
                    waiting.append(path)
                else:
                    yield path


def linked_in(folder: str) -> List[str]:
    """Las carpetas que un enlace de sus node_modules pone en el lugar de un paquete. Las de .store las puso npm ahí."""
    found = {os.path.realpath(path) for path, is_link in packages_in(folder) if is_link}
    return sorted(one for one in found if "/node_modules/.store/" not in one and has_file(one, PACKAGE_FILES))


def name_in(folder: str, document: Dict[str, object]) -> str:
    """El nombre de ese paquete. Si no lo dice con un texto, para npm es el de su carpeta."""
    name = document.get("name")
    return name if type(name) is str and name else name_at(folder)


def short_names(names: Iterable[str]) -> Set[str]:
    """Sin su scope, y como los busca el disco: así se puede llamar el programa que trae cada paquete."""
    return {name.rpartition("/")[2].casefold() for name in names}


def programs_in(folder: str, document: Dict[str, object]) -> Iterator[str]:
    """Los programas que pone el paquete de esa carpeta, como los lee npm: los de «bin» o, si no lo tiene, los archivos que hay en
    «directories.bin», que nunca es una carpeta de afuera. Un enlace puede llevar a todo el disco: solo se mira lo que hay
    ahí, y después falla si hay más carpetas."""
    places = document.get("directories")
    place = places.get("bin") if isinstance(places, dict) else None
    is_said = document.get("bin") and not isinstance(document["bin"], Number)  # para npm, 0 es como si no estuviera
    if is_said or not place or not isinstance(place, str):
        yield from program_names(document.get("bin"), name_in(folder, document))
        return
    inside = os.path.join(os.path.realpath(folder), os.path.normpath("/" + place.replace("\\", "/")).lstrip("/"))
    is_link = os.path.realpath(inside) != inside
    fail = functools.partial(stop, why="tiene una carpeta de programas que no se puede leer (directories.bin)")
    for _, folders, names in os.walk(inside, onerror=fail):
        yield from names
        if is_link and folders:
            raise Limit("saca sus programas de un enlace que tiene más carpetas (directories.bin)")


def place_of(package: Package) -> str:
    """Lo que se guarda de dónde sale, además de su `source`. «otro registro» no es uno solo: van el nombre y lo que dice."""
    return f"{package.name} {package.origin}" if package.source == OTHER else without_password(package.revision)


def sha512(content: bytes) -> str:
    """Como escribe npm una huella en su lista."""
    return "sha512-" + base64.b64encode(hashlib.sha512(content).digest()).decode()


def as_folder(name: str) -> str:
    """Una carpeta de la lista, que puede no decir que lo es."""
    return name if PREFIX.match(name) else "file:" + name


def find_root(manager: str, folder: str) -> Optional[str]:
    return find_project(manager, folder).root


# Los paquetes que pueden correr código, como los escribe cada gestor. Fallan si es otra cosa.
def names_of_npm(value: object) -> List[str]:
    if not isinstance(value, dict):
        raise ValueError
    return sorted(name for name, is_allowed in value.items() if is_allowed is True)


def names_of_bun(value: object) -> List[str]:
    if not isinstance(value, list) or not all(isinstance(name, str) for name in value):
        raise ValueError
    return sorted(value)


def names_of_yarn(value: object) -> List[str]:
    if not isinstance(value, dict):
        raise ValueError
    return sorted(name for name, one in value.items() if isinstance(one, dict) and one.get("built") not in (None, False))


def names_of_pnpm(text: str) -> List[str]:
    if text in ("", "[]", "{}"):
        return []
    if text.startswith("-"):
        return sorted(bare(re.sub(r"\s#.*", "", line)[1:].strip()) for line in text.split("\n"))
    pairs = pairs_in(text, "pnpm")
    if pairs is None:
        raise ValueError
    return sorted(name for name, value in pairs.items() if bare(value) != "false")


def names_in_list(text: str) -> List[str]:
    """También en una sola línea, si son nombres sencillos: [esbuild@0.25.1, '@swc/core']."""
    names = [name.strip() for name in text[1:-1].split(",")] if text[:1] + text[-1:] == "[]" else []
    if names and all(re.fullmatch(r"[\w.-]+(?:@[\w.^~+-]+)?|([\"'])@?[\w./-]+(?:@[^\"'\\]+)?\1", name, re.A) for name in names):
        return sorted(map(bare, names))
    return names_of_pnpm(text)


class Project:
    """Lo que hay en la carpeta de un proyecto, leído una sola vez."""

    def __init__(self, manager: str, root: str, in_force: InForce) -> None:
        self.manager, self.root, self.in_force = manager, root, in_force
        # Lo que se lee y se sella queda ahí, y también lo que no se pudo revisar
        self.seals = seals = Seals(manager, root, in_force)
        self.is_yarn_1, self.is_newer_yarn, self.is_only_newer = seals.is_yarn_1, seals.is_newer_yarn, seals.is_only_newer
        self.roots, self.no_scripts, self.problems = seals.roots, seals.no_scripts, seals.problems
        self.prints, self.not_followed, self.told = seals.prints, seals.not_followed, seals.told
        self._shown, self._name_of, self._doubt, self._files = seals.shown, seals.name_of, seals.doubt, seals.files
        self._script_of, self._lose, self._lose_virtual = seals.script_of, seals.lose, seals.lose_virtual
        self._print, self._prints_of, self._prints_in = seals.print_of, seals.prints_of, seals.prints_in
        self._seal_options = seals.seal_options
        self.asked = Asked(manager, root, in_force)
        self.manifests, self.inside, self.linked = self.asked.manifests, self.asked.inside, self.asked.linked
        self.there: Dict[Tuple[str, str], List[str]] = {}  # las carpetas que ya se buscaron
        self.copied: Set[str] = set()  # las que se piden como paquetes, y no solo como un enlace
        self.closed: Dict[str, None] = {}  # los node_modules que no se pueden leer
        self.others: Dict[str, Dict[str, object]] = {}  # los package.json de fuera del proyecto que nombra un script
        self.data = 0  # lo que ocupan los package.json que ya se leyeron
        self.registries: Dict[str, str] = {}
        self.packages: Optional[List[Package]] = None  # None si no hay lista, o no se entiende
        self.lock_problem = ""
        # Por carpeta, por qué no se entiende el yarn.lock que está junto a una lista de npm. Vacío si se entiende
        self.yarn_locks: Dict[str, str] = {}
        self.only_npm_11: Set[str] = set()  # las carpetas con npm-shrinkwrap.json y sin package-lock.json: npm 12 no lo lee
        # Lo que npm saca de ahí: su lista, ese yarn.lock, el nombre que busca y lo que encuentra
        self.filled: List[Tuple[str, str, str, Node]] = []
        self.not_listed: Optional[List[Tuple[str, str]]] = None
        self.is_empty = False  # si `facts` no encontró nada en node_modules
        self.is_told = True  # si dio todo lo que hay ahí
        self._read_locks()
        self._read_projects()

    # --- Leer ---

    def _read_locks(self) -> None:
        """La de la raíz y, si tiene una, la del proyecto más cercano: no se sabe cuál va a usar el gestor."""
        found: Dict[Package, None] = {}
        for folder in self.roots:
            lists: List[Seen] = []
            try:
                packages = read_lock(self.manager, folder, lists)
                more = self._read_yarn(folder, lists)
            except Problem as problem:
                self.lock_problem = ("" if folder == self.root else self._shown(folder) + "/") + str(problem)
                name, _, why = str(problem).partition(": ")
                path = os.path.join(folder, name)
                # El gestor puede leer otra lista, que sí corra algo. En cada instalación se dice que no se revisó
                if isinstance(problem.__cause__, (Limit, NotUnderstood)) or is_closed(path):
                    self._doubt(path, Problem(why), ("list",))  # cambia en cada instalación
                continue
            if packages is not None:
                found.update(dict.fromkeys([*packages, *more]))
                self.asked.lists += [(folder, one) for one in lists]
                self.packages = list(found)
        if self.lock_problem:
            self.packages = None

    def _read_yarn(self, folder: str, lists: List[Seen]) -> List[Package]:
        """Los paquetes del yarn.lock que está junto a una lista de npm. npm saca de ahí lo que a la suya le falta. bun puede
        usar cualquiera de las dos, y también queda en `lists`. Si la de npm es npm-shrinkwrap.json, npm 11 usa una y npm 12 la
        otra."""
        owns = [seen for seen in lists if seen.name in NPM_LOCKS]
        if self.manager not in ("npm", "bun") or not owns:
            return []
        if self.manager == "npm" and is_closed(os.path.join(folder, YARN_LOCK)):
            raise Problem(f"{YARN_LOCK}: no se puede leer, y así npm tampoco usa {owns[0].name}")
        if self.manager == "npm" and [seen.name for seen in owns] == [NPM_LOCKS[0]]:
            self.only_npm_11.add(folder)
        is_used = self.manager == "bun" or folder in self.only_npm_11
        if not is_used and not any(map(self._gaps, owns)):
            path = os.path.join(folder, YARN_LOCK)
            if os.path.isfile(path) and os.path.getsize(path) > MAX_LOCK:  # node no abre uno de más de 512 MB
                self._doubt(path, Problem("es demasiado grande"), ("list",))
                self.yarn_locks[folder] = f"es demasiado grande, y así npm puede no usar {owns[0].name}"
            return []
        found: List[Seen] = []
        try:
            packages = read_group(self.manager, folder, (YARN_LOCK,), found)
        except Problem as problem:
            # De una de yarn 2, npm no toma nada: si solo falta lo de los que vienen adentro de otro, no hay qué decir
            if not isinstance(problem.__cause__, Newer) or is_used or any(self._gaps(own, own.brought) for own in owns):
                who = "npm 12" if self.manager == "npm" else "bun"
                end = f"{who} puede usar esa lista" if is_used else "ahí dice de dónde se descarga cada paquete"
                self.yarn_locks[folder] = f"{str(problem).partition(': ')[2]}, y {end}"
            return []
        if packages is None:
            return []
        self.yarn_locks[folder] = ""
        lists += found if is_used else []
        filled = self._fill(folder, owns, found[0]) if self.manager == "npm" else []
        return packages if is_used else filled

    def _fill(self, folder: str, owns: List[Seen], yarn: Seen) -> List[Package]:
        """Los paquetes que npm saca de yarn.lock."""
        shown, start = self._shown(os.path.join(folder, YARN_LOCK)), len(self.filled)
        for own in owns:
            taken = taken_from_yarn(own, yarn)
            self.filled += [(self._shown(os.path.join(folder, own.name)), shown, *one) for one in taken]
            # También la huella: con ella, npm puede sacar de su caché otro paquete
            for one in (*(one for one in own.nodes.values() if id(one) in own.unhashed), *(node for _, node in taken)):
                if isinstance(one, Package) and one in yarn.hashes:
                    own.hashes.setdefault(one, {}).update(yarn.hashes[one])
        return [node for *_, node in self.filled[start:] if isinstance(node, Package)]

    @staticmethod
    def _gaps(seen: Seen, known: Container[int] = ()) -> List[str]:
        """Los paquetes de una lista de npm sin su dirección o sin su huella, menos los de `known`. De git, npm no usa la
        huella."""
        if seen.name not in NPM_LOCKS:
            return []
        return list(dict.fromkeys(one.name for one in seen.nodes.values() if isinstance(one, Package) and (
            id(one) in seen.unplaced or id(one) in seen.unhashed and one.source != "git") and id(one) not in known))

    def _read_projects(self) -> None:
        for folder in self.roots:
            try:
                self.inside.update(members(self.manager, folder))
                if self.is_yarn_1:
                    self.inside.update(expand(folder, workspace_patterns(self.manager, folder) or [], (YARN_JSON,)))
            except Problem as problem:
                self._doubt(os.path.join(folder, PNPM_WORKSPACE if self.manager == "pnpm" else MANIFEST), problem)
        waiting = dict.fromkeys([*self.roots, *sorted(self.inside)])
        for base, seen in self.asked.lists:
            for ask in seen.asks:
                waiting.update(dict.fromkeys(self._projects_in(os.path.join(base, ask.place), ask.name, ask.spec)))
            waiting.update(dict.fromkeys(one for name in seen.folders for one in self._projects_in(base, "", as_folder(name))))
        for shown, _, _, node in self.filled:
            base = os.path.join(self.root, os.path.dirname(shown))
            waiting.update(dict.fromkeys(self._projects_in(base, "", as_folder(node.path)) if isinstance(node, Folder) else ()))
        # Si no usa una lista suya, npm deja el enlace que ya está en node_modules, y corre el código de esa carpeta cada vez
        uses_links = self.manager == "npm" and (
            self.packages is None or bool(self.only_npm_11) or any(True for _ in self.in_force.other_list())
            or any(seen.name == YARN_LOCK for _, seen in self.asked.lists))
        while waiting:
            folder = next(iter(waiting))
            del waiting[folder]
            if folder not in self.roots and folder not in self.inside:
                self.linked.add(folder)
            path = os.path.join(folder, MANIFEST)
            self.manifests[folder] = {}
            if len(self.manifests) > 2 * MAX_PROJECTS:
                self._doubt(os.path.join(self.root, MANIFEST), TooMany())
                break
            try:
                self.manifests[folder] = self._read(folder)
            except Problem as problem:
                self._doubt(path, problem)
            if uses_links:
                try:
                    waiting.update(dict.fromkeys(one for one in linked_in(folder) if one not in self.manifests))
                except OSError:
                    self.closed[self._shown(os.path.join(folder, "node_modules"))] = None
            for name in self._other_manifests(os.path.exists(path)):
                if has_file(folder, (name,)):
                    self._doubt(os.path.join(folder, name), Problem("está en un formato que npm-guard no sabe leer"))
            if folder in self.roots[:-1]:  # van primero, y juntas: lo que cambia una también cambia lo que piden las demás
                continue
            asks = []
            if folder == self.roots[-1]:
                self.asked.read_changes(self.roots)
                asks = [(self.root, rule.name, rule.value) for rule in self.asked.all_rules()]
            asks += [(one, ask.name, spec) for one in (self.roots if folder == self.roots[-1] else [folder])
                     for ask in self.asked.wanted(one) for spec in self.asked.meanings(ask)]
            found = [one for ask in asks for one in self._projects_in(*ask)]
            waiting.update(dict.fromkeys(one for one in found if one not in self.manifests))
        for path, problem in self.asked.unclear.items():
            self._doubt(path, problem)
        self.asked.replaced = self._replaced()

    def _read(self, folder: str) -> Dict[str, object]:
        """Su package.json, si con los que ya se leyeron no son demasiados datos."""
        content = read_file(os.path.join(folder, MANIFEST)).content or b""
        self.data += len(content) + 50 * sum(map(content.count, (b",", b"[", b"{")))
        if self.data > MAX_DATA:
            raise Limit("tiene demasiados datos, con los de los demás proyectos")
        return read_manifest(folder)

    def _other_manifests(self, is_there: bool) -> Tuple[str, ...]:
        """Lo que ese gestor lee como un package.json, si está o si no."""
        if self.is_yarn_1:
            return (YARN_METADATA,) if is_there else (YARN_METADATA, YARN_JSON)
        return ("package.json5", "package.yaml") if self.manager == "pnpm" and not is_there else ()

    def _find(self, folder: str, spec: str) -> List[str]:
        if (folder, spec) not in self.there:
            starts = [folder]
            if self.is_yarn_1:  # las busca desde la raíz, y si es una palabra, desde donde trabaja
                starts += [self.root, *([self.in_force.nearest] if is_tag(spec) else [])]
            self.there[(folder, spec)] = list(dict.fromkeys(one for start in starts for one in find_folders(start, spec)))
        return self.there[(folder, spec)]

    def _is_only_linked(self, spec: str) -> bool:
        """Si de esa carpeta pnpm, o yarn 2 o más nuevo, no usa nada."""
        return spec.strip().lower().startswith("link:") and (self.manager == "pnpm" or self.is_only_newer)

    def _projects_in(self, folder: str, name: str, spec: str) -> List[str]:
        """Las carpetas que se piden así como un paquete."""
        if self.asked.understand(name, spec).kind not in ("folder", "archive") or self._is_only_linked(spec):
            return []
        files = (*PACKAGE_FILES, YARN_JSON, YARN_METADATA) if self.is_yarn_1 else PACKAGE_FILES
        found = [one for one in self._find(folder, spec) if has_file(one, files)]
        if not spec.strip().lower().startswith(("link:", "portal:")):
            self.copied.update(found)
        return found

    # --- El código ---

    def _document(self, folder: str) -> Dict[str, object]:
        """Su package.json, también si no es del proyecto."""
        if folder not in self.manifests and folder not in self.others:
            self.others[folder] = {}
            try:
                self.others[folder] = self._read(folder)
            except Problem as problem:
                self._doubt(os.path.join(folder, MANIFEST), problem)
        return self.manifests.get(folder) or self.others.get(folder, {})

    def _own_programs(self, folder: str) -> Dict[str, str]:
        """En yarn 2 o más nuevo, los programas del mismo paquete, y qué archivo es cada uno: sus scripts los ven antes que los
        de la Mac."""
        document = self._document(folder) if self.is_newer_yarn else {}
        return program_files(document.get("bin"), name_in(folder, document))

    @functools.cached_property
    def _with_script(self) -> Dict[str, Dict[str, str]]:
        """De cada nombre de script, las carpetas del área de trabajo que lo tienen, y qué dice en cada una."""
        found: Dict[str, Dict[str, str]] = {}
        for folder in (self.root, *sorted(self.inside)):
            for name, text in scripts_in(self._document(folder)).items():
                found.setdefault(name, {})[folder] = text
        return found

    @functools.cached_property
    def _with_name(self) -> Dict[str, List[str]]:
        """De cada paquete del área de trabajo, por su nombre y por su ruta, su carpeta."""
        found: Dict[str, List[str]] = {}
        for folder in (self.root, *sorted(self.inside)):
            for name in (name_in(folder, self._document(folder)), folder):
                found.setdefault(name, []).append(folder)
        return found

    def _called_from(self, place: str, text: str) -> Tuple[Set[str], bool]:
        """Las carpetas de los scripts que llama por su nombre uno que está en esa: ella misma, y las otras que dice. Y si
        además pueden ser todas las del área de trabajo, porque lo dice o no se sabe cuál es."""
        words, moves = words_in(text), moves_in(text)
        found, last, is_pnpm = {place}, place, "pnpm" in words
        is_any = len(moves) > MAX_FOLDERS or bool(FOLDER_VARIABLE.search(text))
        for one in moves:
            there = [path for path in (os.path.normpath(os.path.join(start, one[1])) for start in (last, place))
                     if os.path.isdir(path)]
            is_any = is_any or not there and (one[1][0] != "/" or "$" in one[1])
            found.update(there)
            last = there[0] if there else last
        for word, name in zip(words, (*words[1:], "")):
            if word in ROOT_ONLY or is_pnpm and word == "-w":
                found.add(self.root)
            elif word in EVERYONE or word in MEMBERS or is_pnpm and word == "-r":
                named = [one for key in (name, os.path.normpath(os.path.join(self.root, name))) if name and word in MEMBERS
                         for one in self._with_name.get(key, ())]
                is_any = is_any or not named
                found.update(named)
        return found, is_any

    def _called(self, place: str, text: str, everywhere: Set[str]) -> Iterator[Tuple[str, str, bool, str]]:
        """Lo demás que corre un script de esa carpeta: dónde está, cómo se llama, si es un programa y qué es. En `everywhere`
        quedan los que ya se dijeron de toda el área de trabajo: miles de paquetes pueden llamar a los mismos."""
        words = words_in(text)
        looked_for = {word.casefold() for word in words}
        words += ["ci"] if YARN_ALONE.search(text) else []
        yield from ((place, name, True, file) for name, file in self._own_programs(place).items()
                    if name.casefold() in looked_for)
        if not CALLS.search(text):
            return
        folders, is_any = self._called_from(place, text)
        here = sorted(folders, key=lambda one: (one != self.root, one))
        outside = {one: scripts_in(self._document(one)) for one in here if one != self.root and one not in self.inside}
        for word in dict.fromkeys(words):
            is_told = is_any and word in everywhere
            if is_told and not outside:
                continue
            everywhere.update([word] if is_any else ())
            for main in (word, *(name for name, others in OTHER_NAMES.items() if word in others)):
                for name in ("pre" + main, main, "post" + main):
                    inside = {} if is_told else self._with_script.get(name, {})
                    there = {one: own[name] for one, own in outside.items() if name in own}
                    there.update(inside if is_any else {one: inside[one] for one in here if one in inside})
                    if main != word and main in INSTALLS:
                        there.pop(self.root, "")  # los de la raíz ya se dicen aparte
                    if not there and self.is_newer_yarn and ":" in name and len(inside) == 1:
                        there = inside  # yarn 2 o más nuevo lo corre desde cualquier carpeta, si no hay otro igual
                    yield from ((one, name, False, there[one]) for one in sorted(there, key=lambda one: one != place))

    def _script(self, folder: str, stage: str, command: str) -> Fact:
        """Con los demás que llama: «npm run x» no dice nada."""
        def where_is(place: str) -> str:
            return "" if place == folder else "la raíz: " if place == self.root else self._shown(place) + ": "

        called: Dict[Tuple[str, str, bool], str] = {(folder, stage, False): command}
        waiting, everywhere, size = [(folder, command)], set(), 0
        for place, text in waiting:  # crece mientras se recorre
            for *one, more in self._called(place, text, everywhere):
                if tuple(one) in called:
                    continue
                size += len(more) + 100
                if size > MAX_CALLED:
                    waiting.clear()
                    break
                called[tuple(one)] = more
                waiting.append((one[0], more))
        for (place, *_), text in called.items():
            by = self._script_of(place)
            self._lose_virtual(*by, all_words(text))
            if len(moves_in(text)) > MAX_FOLDERS:
                self._lose(*by, f"tiene un script que cambia de carpeta más de {MAX_FOLDERS} veces")
            if len(words_in(text)) > MAX_WORDS:
                self._lose(*by, f"tiene un script de más de {MAX_WORDS} palabras")
        del called[folder, stage, False]
        texts = [(place == folder, f"{where_is(place)}{name} → {text}") for (place, name, _), text in called.items()]
        whole = "; ".join([command, *(text for _, text in texts)])
        away = sorted((text for is_here, text in texts if not is_here), key=lambda text: not DANGEROUS.search(text))
        shown = whole if len(away) <= MAX_SHOWN else "; ".join([
            command, *(text for is_here, text in texts if is_here), *away[:MAX_SHOWN], f"y {len(away) - MAX_SHOWN} más"])
        # Entre todos pueden pasar el límite de uno: entonces cada uno va aparte
        is_long = len(moves_in(whole, FOLDER)) > MAX_FOLDERS or len(words_in(whole)) > MAX_WORDS
        others: List[Tuple[str, object]] = []
        count, is_many = 0, size > MAX_CALLED
        for (place, name, is_program), text in called.items():
            if is_many:  # se pregunta siempre: no hace falta el sello
                break
            if is_program or place != folder or is_long:
                prints = self._prints_of(os.path.join(place, text)) if is_program else self._prints_in(place, text)
                others.append((name, prints))
                count += len(prints) if isinstance(prints, dict) else 1
                is_many = count > MAX_NAMED_BY_ALL
        if is_many:
            self._lose(*self._script_of(folder), "tiene un script que llama a demasiados")
        where = "" if folder == self.root else self._shown(folder) + ": "
        return Fact("code", f"{where}{stage} → {shown}", seal_of(
            "script", where, stage, whole, self._prints_in(folder, whole), *([others] if others else [])),
                    bool(DANGEROUS.search(whole)), self.no_scripts)

    def _scripts(self) -> Iterator[Fact]:
        for folder, document in self.manifests.items():
            if self.manager == "pnpm" and folder in self.linked:  # ahí, una que no es del área de trabajo necesita permiso
                continue
            if self.manager == "yarn" and folder in self.linked - self.copied:
                continue
            is_root = folder == self.root or folder in self.roots and (self.manager == "yarn" or folder not in self.inside)
            stages = (ROOT_STAGES if is_root and not self.is_only_newer else INNER_STAGES)[self.manager]
            if folder == self.root and self.is_newer_yarn:  # el node-gyp de su PATH busca primero uno de la raíz con ese nombre
                stages = (*stages, "node-gyp")
            scripts = scripts_in(document)
            for stage in stages:
                if stage in scripts:
                    yield self._script(folder, stage, scripts[stage])
            gyp = os.path.join(folder, "binding.gyp")
            has_own = {"install", "preinstall"} & set(scripts) or document.get("gypfile") is False
            if self.manager == "yarn":  # los más nuevos, solo en los paquetes
                has_own = "install" in scripts or self.is_only_newer and folder not in self.linked
            if not has_own and os.path.isfile(gyp):
                where = "" if folder == self.root else self._shown(folder) + ": "
                yield Fact("code", f"{where}install → node-gyp rebuild (binding.gyp)", seal_of("gyp", where, self._print(gyp)),
                           False, self.no_scripts)

    def _unknown(self) -> Iterator[Fact]:
        """Lo que hace que no se sepa qué corre: en lo que ya se siguió, en la carpeta y los programas de cada package.json, y
        en lo demás que entró en un sello."""
        for folder in (*self.manifests, *self.others) if self.is_newer_yarn else ():
            files = self._own_programs(folder).values()
            self._lose_virtual(*self._script_of(folder), files, (
                os.path.realpath(os.path.join(folder, file)) for file in ("", *files)))
        self._lose_virtual("el proyecto", "", (), [path for path, one in self.prints.items() if one and path not in self.told])
        for (who, stopped_by, why), paths in self.not_followed.items():
            shown = f" ({some(sorted(map(cut, paths)))})" if paths else ""
            yield Fact("code", f"{who} {why}{shown}: no se sabe qué corre", ALWAYS, True, stopped_by)

    def _with_any_manager(self) -> Iterator[str]:
        """Las carpetas que cada gestor tomaría como del proyecto. Lo que ya hay en ellas se dice una vez, y la persona
        puede instalar después con otro."""
        yield from self.manifests
        for manager in LOCKS:
            for root in find_project(manager, self.root).folders:
                yield root
                with contextlib.suppress(Problem):  # eso lo dice quien usa ese gestor
                    yield from members(manager, root)

    def _already(self) -> Iterator[Fact]:
        """Lo que ya hay en node_modules, en una línea de cada tipo. El repositorio lo puede traer, y lo corre el script de un
        paquete honesto, como el de esbuild: node busca también en las carpetas de más arriba. En la de la persona no escribe un
        repositorio, y solo cuenta si es el proyecto. También con npm ci: qué carpetas borra antes depende de cómo lee
        `workspaces`."""
        filled, places = [], []
        programs: Set[str] = set()
        folders = dict.fromkeys(self._with_any_manager())
        places_of_all = [os.path.join(folder, "node_modules") for folder in dict.fromkeys(
            [*map(os.path.realpath, self.manifests), *with_above(folders, self.in_force.home)])]
        if self.manager == "yarn":
            places_of_all += self.in_force.installed_folders()
        for place in places_of_all:
            try:
                if is_filled(place):
                    filled.append(self._shown(place))
            except (FileNotFoundError, NotADirectoryError):
                pass
            except OSError:
                self.closed[self._shown(place)] = None
        for place, names in shadows([*folders, *(self.in_force.linked_folders() if self.manager == "yarn" else ())]):
            if names is None:
                self.closed[self._shown(place)] = None
            else:
                places.append(self._shown(place))
                programs.update(usual_programs()[name.casefold()] for name in names)
        closed = list(self.closed)
        left = list(map(self._shown, self.in_force.left_by_another_install())) if self.manager == "yarn" and not filled else []
        self.is_empty = not (filled or closed or places or left)
        for found, text in (
            (filled, f"ya hay paquetes instalados, y {self.manager} puede usarlos sin descargarlos. Si no los instalaste tú, "
                     f"borra esto antes de instalar: {', '.join(filled)}"),
            (left, "yarn usa lo que guardó otra instalación, también qué programas trae cada paquete. Si no la hiciste tú, "
                   f"borra esto antes de instalar: {', '.join(left)}"),
            (places, f"{first_of(places)} tiene{'n' if places[1:] else ''} programas que corren en lugar de los de tu Mac: "
                     + ", ".join(sorted(programs))),
            (closed, f"{first_of(closed)} no se puede{'n' if closed[1:] else ''} leer: no se sabe qué corre ni qué cambia"),
        ):
            if found:
                yield Fact("code", text, ALREADY, False, self.no_scripts)

    @property
    def is_born(self) -> bool:
        """Si nace aquí: no hay nada que otra persona haya dejado para un gestor. Vale después de `facts`."""
        def has_files(folder: str) -> bool:  # en la carpeta de la persona, los de configuración son los suyos
            own = (".npmrc", ".yarnrc", ".yarnrc.yml") if folder == self.in_force.home else ()
            return has_any(folder, [name for name in MANAGER_FILES if name not in own])

        says = {key for folder in self.roots for key, value in self.manifests.get(folder, {}).items() if value and not (
            key == "directories" and isinstance(value, dict) and "bin" not in value)}  # npm init escribe dónde están docs y test
        return self.is_empty and not self.problems and says <= PLAIN_KEYS and not any(map(has_files, self.roots))

    def _option(self, name: str, describe: Callable[[str], str], stopped_by: str) -> Iterator[Fact]:
        """Una opción del proyecto que hace correr algo suyo."""
        for source in (*self.in_force.order, *self.in_force.project):
            value = source.options.get(name, "") if source.part == self.manager else ""
            if value not in ("", "{}", "[]", "null", "false") and self.in_force.is_new(name, value):
                yield Fact("code", f"{self._name_of(source)} → {describe(value)}",
                           self._seal_options(source, Said("", (name,), True)), False, stopped_by)

    def _npm_code(self) -> Iterator[Fact]:
        for base, seen in self.asked.lists:
            shown = self._shown(os.path.join(base, seen.name))
            strange = seen.strange.keys() - {"patched"} if seen.name in NPM_LOCKS else ()  # de yarn.lock, npm no usa ninguno
            for field in sorted(strange, key=lambda one: (one != "scripts", one)):
                found = seen.strange[field]
                what = sorted(found.items()) if field in ("scripts", "gypfile") else ""  # esos los corre: importa qué dicen
                who = [name_at(place) if "node_modules/" in place else place or os.path.basename(self.root) for place in found]
                yield Fact("code", f"{shown} tiene algo desconocido («{cut(field, 40)}»), y npm puede correrlo: "
                           + some([cut(one, 50) for one in who]), seal_of("field", shown, field, what), True, IGNORE_SCRIPTS)
            renamed = sorted(self.asked.renamed(base, seen, self._permitted())) if seen.nameless else ()
            for (name, other), (is_sure, is_there) in {one[:2]: one[2:] for one in renamed}.items():  # si se repite, el seguro
                where, runs = "con la dirección de" if is_there else "donde se pide", "corre" if is_sure else "puede correr"
                yield Fact("code", f"{shown} pone {cut(name)} {where} {cut(other)}, y npm {runs} su código con el permiso que le "
                           f"diste a {cut(other)}", seal_of("renamed", shown, name, other), is_sure, IGNORE_SCRIPTS)
            inside = seen.runs_inside()
            if inside:
                runs = "puede correr" if seen.is_old else "corre"  # esa no dice cuáles tienen código
                yield Fact("code", f"{shown} pone paquetes como parte de otro, y npm {runs} su código sin que lo permitas: "
                           + some(inside), seal_of("inside", shown, inside), False, IGNORE_SCRIPTS)
        for folder, key in itertools.product(self.manifests, BUNDLES):
            shown, value = self._shown(os.path.join(folder, MANIFEST)), self.manifests[folder].get(key)
            if value:
                who = sorted(map(str, value)) if isinstance(value, (list, dict)) else ["todos los que pide"]
                yield Fact("code", f"{shown} toma paquetes como parte suya, y npm corre su código sin que lo permitas: "
                           f"{some(who)} ({key})", seal_of("bundle", shown, key, ", ".join(who)), False, IGNORE_SCRIPTS)
        yield from self._option("save-bundle", lambda _: "lo que instalas queda como parte del proyecto, y npm corre su código "
                                "sin que lo permitas (save-bundle)", IGNORE_SCRIPTS)
        yield from self._files(EXTENSIONS, "que npm corre desde la versión 12", IGNORE_SCRIPTS)
        yield from self._option(
            "extension-file", lambda _: "otro archivo que npm corre desde la versión 12 (extension-file)", IGNORE_SCRIPTS)

    def _pnpm_code(self) -> Iterator[Fact]:
        def plugins(value: str) -> str:
            pairs = pairs_in(value, "pnpm")
            names = "no se entiende cuáles" if pairs is None else ", ".join(sorted(pairs))
            return f"complementos de pnpm: {names} (configDependencies)"

        yield from self._files(PNPMFILES, "que pnpm corre siempre", IGNORE_PNPMFILE)
        yield from self._option("pnpmfile", lambda _: "otro archivo que pnpm corre siempre (pnpmfile)", IGNORE_PNPMFILE)
        yield from self._option(
            "global-pnpmfile", lambda _: "otro archivo que pnpm corre siempre (globalPnpmfile)", IGNORE_PNPMFILE)
        yield from self._option("config-dependencies", plugins, IGNORE_PNPMFILE)
        yield from self._option("include", lambda _: "más configuración en otro archivo, que no se revisó (include)", "")
        installed = pnpm_version()
        for folder in self.roots:
            for name, wanted in wanted_managers(self.manifests.get(folder, {})):
                if wanted.partition("+")[0] != f"pnpm@{installed}":
                    shown = self._shown(os.path.join(folder, MANIFEST))
                    yield Fact("code", f"{shown} → otra versión de pnpm, si no es la que tienes: {wanted} ({name})",
                               seal_of("manager", shown, name, wanted))

    def _bun_code(self) -> Iterator[Fact]:
        yield from self._option("security", lambda _: "un programa que revisa los paquetes (install.security)", "")

    def _yarn_code(self) -> Iterator[Fact]:
        return YarnBrings(self.seals, self.manifests).code(self.asked)

    def _environment(self) -> Iterator[Fact]:
        for file in self.in_force.environment():
            shown = self._shown(file.path)
            if file.problem:
                self._doubt(file.path, file.problem)
            for kind, text, found in file.says():
                yield Fact(kind, shown + text, seal_of("env", shown, [(name, without_password(value)) for name, value in found]))

    def _programs(self) -> Iterator[Fact]:
        for source, said in self._said():
            for name in said.names if said.is_code else ():
                yield Fact("code", f"{self._name_of(source)} cambia qué programas corren al instalar ({name})",
                           self._seal_options(source, Said("", (name,), True)), False, "" if name == "git" else self.no_scripts)

    def _unclear(self) -> Iterator[Fact]:
        """Lo que se pide de una forma que no se entiende, o que no está: puede correr cualquier cosa."""
        for folder, path, ask in self.asked.places():
            shown = self._shown(path) if os.path.isabs(path) else path
            for spec in self.asked.meanings(ask):
                kind = self.asked.understand(ask.name, spec).kind
                if kind == "unknown":
                    why = f"pide «{ask.name}» de una forma que no se entiende{shown_spec(self.asked.readable(spec))}"
                elif kind == "folder" and not self._find(folder, spec) and not (
                        self.manager == "yarn" and self._is_only_linked(spec)):  # puede no estar todavía, como ./dist
                    why = f"pide una carpeta que no se encontró, «{ask.name}»{shown_spec(self.asked.readable(spec))}"
                else:
                    continue
                yield Fact("code", f"{shown} {why}: no se sabe qué corre",
                           seal_of("unclear", shown, ask.name, self.asked.readable(spec)))
        for base, seen in self.asked.lists:
            shown = self._shown(os.path.join(base, seen.name))
            for name in seen.folders:
                is_missing = not self._find(base, as_folder(name))
                if is_missing and not (self.manager == "yarn" and self._is_only_linked(name)):
                    yield Fact("code", f"{shown} nombra una carpeta que no se encontró ({name}): no se sabe qué corre",
                               seal_of("unclear", shown, name))

    def _code(self) -> Iterator[Fact]:
        yield from self._scripts()
        yield from self._unclear()
        yield from {"npm": self._npm_code, "pnpm": self._pnpm_code, "bun": self._bun_code,
                    "yarn": self._yarn_code}[self.manager]()
        yield from self._programs()

    # --- Las protecciones ---

    def _said(self) -> Iterator[Tuple[Source, Said]]:
        for source in (*self.in_force.variables, *self.in_force.project):
            if source.problem and source.path:
                self._doubt(source.path, source.problem)
            for said in (*self.in_force.said(source), *self.in_force.registry_changes(source)):
                yield source, said

    def _lists(self) -> Iterator[Tuple[str, str, object, Callable[[object], List[str]]]]:
        """Dónde se dice qué paquetes pueden correr código, con qué nombre, qué dice y cómo se lee."""
        for folder, document in self.manifests.items():
            shown = self._shown(os.path.join(folder, MANIFEST))
            if self.manager == "npm" and folder in self.roots and document.get("allowScripts"):
                yield shown, "allowScripts", document["allowScripts"], names_of_npm
            elif self.manager == "bun" and document.get("trustedDependencies"):
                yield shown, "trustedDependencies", document["trustedDependencies"], names_of_bun
            elif folder == self.root and self.is_newer_yarn and self.in_force.is_off_by_person and document.get(YARN_ALLOWS):
                yield shown, YARN_ALLOWS, document[YARN_ALLOWS], names_of_yarn
        for source in self.in_force.project if self.manager == "pnpm" else ():
            for name, option, read in (("allowBuilds", "allow-builds", names_of_pnpm),
                                       ("onlyBuiltDependencies", "only-built-dependencies", names_in_list)):
                if source.options.get(option):
                    yield self._shown(source.path), name, source.options[option], read

    def _allowed(self) -> Set[str]:
        """Los paquetes que deja el proyecto."""
        found: List[str] = []
        for _, _, value, read in self._lists():
            with contextlib.suppress(ValueError):  # eso ya se dice
                found += read(value)
        return set(map(package_name, found)) - {""}

    def _permitted(self) -> Set[str]:
        """Los que corren sus scripts: los que permitió la persona y los que deja el proyecto. Con yarn pueden ser todos."""
        if self.manager == "yarn" and self.in_force.runs_scripts:
            return {one.name for one in self.packages or []} | {name for name, _ in self.unlisted()}
        if self.in_force.holds_scripts:  # lo que diga el proyecto no cuenta
            return self.in_force.known()
        found = [*self.in_force.known(), *(self.in_force.option("allow-scripts") or "").split(",")]
        return set(map(package_name, found)) - {""} | self._allowed()

    def runs_packages(self, reviewed: Sequence[Dict[str, object]]) -> bool:
        """Si puede correr el script de uno de los que se instalan."""
        if self.manager == "yarn" and self.in_force.runs_scripts:
            return bool(self.packages or self.unlisted() or reviewed)
        names = {one.name for one in self.packages or []} | {name for name, _ in self.unlisted()}
        return bool(self._permitted() & (names | {str(one["name"]) for one in reviewed}))

    @property
    def _asks_registry(self) -> Set[str]:
        """Los paquetes de los que hay que saber qué buscan sus instaladores. Si con yarn corren todos, ninguno: serían cientos,
        y de los más usados lo dice names.py."""
        if self.manager != "yarn" or self.in_force.holds_scripts:
            return self.in_force.known()
        return set() if self.in_force.runs_scripts else self._allowed()

    def _patches(self) -> Iterator[Tuple[str, str, Dict[str, str]]]:
        """Los paquetes que el proyecto cambia después de descargarlos."""
        name = PATCHES
        if self.manager == "yarn":
            yield self.root, "el proyecto", self._patches_of_yarn()
            return
        if self.manager == "pnpm":
            for source in self.in_force.project:
                value = source.options.get("patched-dependencies", "")
                pairs = pairs_in(value, source.part) or ({"?": value} if value else {})
                yield os.path.dirname(source.path), self._shown(source.path), pairs
        else:
            for folder in self.roots:
                value = self.manifests.get(folder, {}).get(name)
                if value:
                    patches = {key: str(one) for key, one in value.items()} if isinstance(value, dict) else {"?": str(value)}
                    yield folder, self._shown(os.path.join(folder, MANIFEST)), patches
            for base, seen in self.asked.lists:  # la de npm 12 los repite: solo importa el que no está en package.json
                said = self.manifests.get(base, {}).get(name)
                there = {name_at(place): str(one.get("path") if isinstance(one, dict) else one)
                         for place, one in seen.strange.get("patched", {}).items()}
                yield base, self._shown(os.path.join(base, seen.name)), {
                    key: path for key, path in there.items() if not isinstance(said, dict) or path not in said.values()}

    def _patches_of_yarn(self) -> Dict[str, str]:
        """Lo que dice la lista y, si todavía no está ahí, lo que se pide. Los que trae yarn no son del proyecto."""
        found: Dict[str, List[str]] = {}
        for base, seen in self.asked.lists:
            for key, paths in seen.strange.get("patched", {}).items():
                places = [os.path.normpath(os.path.join(base, one)) for one in paths.split("\n")]
                found.setdefault(key, []).extend(map(self._shown, places))
        listed = {key for _, seen in self.asked.lists for key in (*seen.nodes, *seen.bound)}
        for folder, _, ask in self.asked.places():
            for spec in self.asked.meanings(ask):
                if self.is_newer_yarn and spec.startswith("patch:") and f"{ask.name}@{spec}" not in listed:
                    paths = [self._shown(one) for one in self.asked.files_of(folder, ask.name, spec)]
                    name, real = self.asked.inner(ask.name, spec)  # si no se entiende, es el mismo «patch:»
                    found.setdefault(f"{name}@{self.asked.readable(real)}", []).extend(paths)
        return {key: "\n".join(dict.fromkeys(paths)) for key, paths in found.items() if paths}

    def _settings(self) -> Iterator[Fact]:
        for source, said in self._said():
            if not said.is_code:
                yield Fact("settings", f"{self._name_of(source)} {said.text}", self._seal_options(source, said))
        for shown, name, value, read in self._lists():
            try:
                names = read(value)
                if not names:
                    continue
                who = "a: " + ", ".join(names)
            except ValueError:
                names, who = [json.dumps(value)], "a paquetes, y no se entiende a cuáles"
            yield Fact("settings", f"{shown} deja correr código al instalarse {who} ({name})",
                       seal_of("allowed", shown, name, names))
        for folder, shown, patches in self._patches():
            if patches:
                is_yarn = self.manager == "yarn"
                prints = {one: self._print(os.path.join(folder, one)) for text in patches.values() for one in text.split("\n")
                          } if is_yarn else self._prints_in(folder, " ".join(patches.values()), shown)
                who = some(sorted(patches)) if is_yarn else ", ".join(sorted(patches))
                yield Fact("packages" if is_yarn else "settings", f"{shown} cambia el código de paquetes que descarga: {who} "
                           f"({self.patches_name})", seal_of("patches", shown, sorted(patches.items()), prints))

    @property
    def patches_name(self) -> str:
        return "patch:" if self.manager == "yarn" else PATCHES

    # --- Los paquetes ---

    def replaces(self, names: Set[str]) -> List[str]:
        """Por qué, al nombrar ese paquete, no se instalaría el del registro como es, o correría su código. `names` son su nombre
        y su alias."""
        found = [f"el proyecto lo cambia por otra cosa{shown_spec(self.asked.readable(rule.value))}, que no se revisó "
                 f"({self.asked.table})" for name in sorted(names) for rule in self.asked.changes_of(name)]
        for _, shown, patches in self._patches():
            if any(package_name(key) in names for key in patches):
                found.append(f"{shown} le cambia el código después de descargarlo ({self.patches_name})")
            elif "?" in patches:
                found.append(f"{shown} les cambia el código a paquetes que descarga, y no se entiende a cuáles "
                             f"({self.patches_name})")
        for shown, name, value, read in self._lists():
            try:
                listed = read(value)
            except ValueError:
                listed = ["*"]
            if any(set(one) & set("*?[]{}()!") for one in listed):
                found.append(f"{shown} deja correr código al instalarse a paquetes, y no se entiende a cuáles ({name})")
            elif names & set(map(package_name, listed)):
                found.append(f"{shown} ya deja que corra su código al instalarse ({name})")
        for ask in (ask for folder in self.roots for ask in self.asked.wanted(folder) if ask.name in names):
            wanted = self.asked.understand(ask.name, ask.spec)
            if wanted.kind != "registry" or wanted.name != ask.name:
                found.append(f"el proyecto ya lo pide de otra forma{shown_spec(self.asked.readable(ask.spec))}: puede que se "
                             "instale eso, que no se revisó")
        if names & set(self.asked.replaced):
            found.append("el proyecto tiene una carpeta con ese nombre: puede que se use esa, y no el paquete")
        return list(dict.fromkeys(found))

    def runs_with_dlx(self) -> List[str]:
        """Lo que corre del proyecto con «pnpm dlx», que instala en otra carpeta. La 12 ya no lee sus archivos."""
        found = [name for name in PNPMFILES if has_file(self.root, (name,))] if has_file(self.root, (PNPM_WORKSPACE,)) else []
        program = self.in_force.program
        version = lowest(program.partition("@")[2]) if program else vkey(pnpm_version())
        if self.manager != "pnpm" or not found or (version or (0,))[0] >= 12:
            return []
        return [f"si tu pnpm es anterior al 12, corre también código del proyecto ({', '.join(found)})"]

    def registry_of(self, name: str) -> str:
        """De qué registro vendría ese paquete, "" si es el público. Es el mismo para todos los de un scope."""
        scope = name.partition("/")[0] if name.startswith("@") else ""
        if scope not in self.registries:
            registry = self.in_force.registry(name)
            self.registries[scope] = registry.host if registry else ""
        return self.registries[scope]

    def _source(self, package: Package) -> str:
        return package.source or self.registry_of(package.name)

    def public(self) -> List[Tuple[str, str]]:
        """Los que se pueden buscar en la lista de malware: los del registro público con su versión."""
        return list(dict.fromkeys((one.name, one.version) for one in self.packages or []
                                  if one.version and not self._source(one)))

    def unreviewed(self) -> Dict[str, int]:
        """Cuántos quedan sin buscar, por de dónde vienen. "" son los que no dicen su versión."""
        count: Dict[str, int] = {}
        for package in self.packages or []:
            source = self._source(package)
            if source or not package.version:
                count[source] = count.get(source, 0) + 1
        return count

    def _filled_by_yarn(self) -> Iterator[Fact]:
        """Lo que npm busca en yarn.lock si su lista no lo dice, cuando sale de otro lugar, es otro paquete o no se sabe."""
        def tell(own: str, shown: str, where: str, names: List[str], seal: str) -> Fact:
            goes, looks = ("salen", "los busca") if names[1:] else ("sale", "lo busca")
            end = f"y ahí {goes if where.startswith('de ') else 'es'} {where}" if where else "que no se entiende"
            return Fact("packages", f"{own} no dice de dónde {goes} {some(names)}. npm {looks} en {shown}, {end}", seal)

        for base, seen in self.asked.lists if self.manager == "npm" else ():
            names, shown = self._gaps(seen), self._shown(os.path.join(base, YARN_LOCK))
            if names and self.yarn_locks.get(base):
                yield tell(self._shown(os.path.join(base, seen.name)), shown, "", names, seal_of("yarn", shown))
        found: Dict[Tuple[str, str, str], Dict[str, Set[str]]] = {}  # de dónde salen, cuáles, y qué versión de su repositorio
        for own, shown, name, node in self.filled:
            if isinstance(node, Folder):
                where = f"de la carpeta {cut(PREFIX.sub('', node.path, count=1))}"
            elif not node.source:
                where = f"{node.name}@{node.version}"
            elif node.listed or node.source not in self.in_force.usual_hosts():
                where = "de " + ("un archivo" if node.source == "archivo" else node.source) + shown_spec(node.repository or ODD)
            else:
                continue
            revision = "" if isinstance(node, Folder) else place_of(node)
            found.setdefault((own, shown, where), {}).setdefault(name, set()).add(revision)
        for place, names in found.items():
            said = sorted((name, sorted(revisions)) for name, revisions in names.items())
            yield tell(*place, list(names), seal_of("filled", *place, said))

    def _package_facts(self, is_stopped: bool) -> Iterator[Fact]:
        for package in self.packages or []:
            if package.listed and not self.asked.is_replaced(package):
                yield Fact("packages", f"la lista dice {package.listed}, pero descarga otro: {package.name}@{package.version}",
                           seal_of("listed", package.listed, package.name, package.version), True)
        yield from self._filled_by_yarn()
        yield from self._kept()
        yield from self._of_jsr()
        for folder in self.roots if self.manager not in ("pnpm", "yarn") else ():
            shown, more = self._shown(os.path.join(folder, MANIFEST)), self.manifests.get(folder, {}).get(ADDS)
            if more:
                who = some(list(map(str, more))) if isinstance(more, dict) else "no se entiende a cuáles"
                yield Fact("packages", f"los que {shown} les agrega a otros: {who} ({ADDS})", seal_of("more", shown, more))
        # Sin la suya, bun convierte la primera que sabe leer, y no son las mismas que se entienden aquí: no se sabe cuál usa.
        # Con npm, solo si la suya es npm-shrinkwrap.json: npm 12 no la lee
        for folder in self.roots if self.manager in ("npm", "bun") else ():
            if self.manager == "bun" and has_file(folder, ("bun.lock", "bun.lockb")):
                continue
            before = [name for name in (*NPM_LOCKS, YARN_LOCK) if has_any(folder, (name,))]
            is_other = YARN_LOCK in before[1:] if self.manager == "bun" else (
                before == [NPM_LOCKS[0], YARN_LOCK] and not is_closed(os.path.join(folder, YARN_LOCK)))
            if is_other and self.yarn_locks.get(folder) != "":
                why = "entiende" if folder in self.yarn_locks else "revisó"
                yield Fact("packages", f"en lugar de {before[0]}, {self.manager} puede usar yarn.lock, que no se {why}",
                           seal_of("converted", *([self.manager] if self.manager == "npm" else []), YARN_LOCK))
            if self.manager == "bun" and has_any(folder, PNPM_LOCKS):
                does = "puede convertir pnpm-lock.yaml y copiar" if before else "convierte pnpm-lock.yaml y copia"
                yield Fact("packages", f"bun {does} a package.json lo que el proyecto puso para pnpm: qué paquetes cambia y "
                           "cuáles pueden correr código. No se revisó", seal_of("converted", *PNPM_LOCKS))
        for shown in (self._shown(os.path.join(base, seen.name)) for base, seen in self.asked.lists if seen.is_old):
            yield Fact("packages", f"{shown} es de una versión vieja de npm, y no dice todos los que se instalan", seal_of("old", shown))
        count: Dict[Tuple[str, str], int] = {}
        revisions: Dict[Tuple[str, str], Set[str]] = {}
        usual = self.in_force.usual_hosts()
        unlisted = [(name, spec) for name, spec in self.unlisted() if understand(name, spec).kind != "registry"]
        others = [(located(name, "", spec), spec) for name, spec in unlisted]
        git = {package: self._as_git(package, spec) for package, spec in (*others, *self._listed_specs())
               if self._is_page_of_git(spec)}
        for package in (git.get(one, one) for one in (*(self.packages or []), *(package for package, _ in others))):
            if package.source and package.source not in (*usual, MADE):  # de esos ya se dijo qué programa los hace
                place = (package.source, package.repository)
                count[place] = count.get(place, 0) + 1
                revisions.setdefault(place, set()).add(place_of(package))
        for (source, repository), number in sorted(count.items()):
            # npm y yarn preparan los de git en otra carpeta, y ahí corren sus scripts sin mirar si tienen permiso
            is_code = self.manager in ("npm", "yarn") and source == "git" and not is_stopped
            is_held = source == "git" and self.in_force.holds_scripts
            why = f", y {self.manager} puede correr su código sin que lo permitas" if is_code else (
                ", y se instalan sin correr el código que los construye" * is_held)
            yield Fact("code" if is_code else "packages", f"vienen de {source}{why}: {number}{shown_spec(repository or ODD)}",
                       seal_of("source", source, repository, sorted(revisions[(source, repository)]),
                               *([self._archives()] if source == "archivo" else [])), False,
                       IGNORE_SCRIPTS if is_code and self.manager == "npm" and not self.in_force.ignores_scripts() else "")

    def _of_jsr(self) -> Iterator[Fact]:
        """De dónde salen los que se piden con «jsr:»: yarn 4 ya lo sabe, y no lo dice ningún archivo."""
        names = {self.asked.inner(ask.name, spec)[0] for _, _, ask in self.asked.places() if ask.spec.startswith("jsr:")
                 for spec in self.asked.meanings(ask)}
        hosts = [self.registry_of(name) for name in names if name.startswith("@jsr/")] if self.is_newer_yarn else []
        usual = self.in_force.usual_hosts() if hosts and self.in_force.has_own_jsr() else ()
        for host in sorted({*hosts} - {"", *usual}):
            yield Fact("packages", f"vienen de {host}: {hosts.count(host)}", seal_of("source", host, "jsr:"))

    def _listed_specs(self) -> Iterator[Tuple[Package, str]]:
        """Los paquetes de la lista que no son del registro, y cómo se pide cada uno. De la de npm, solo sus páginas de git."""
        for _, seen in self.asked.lists:
            yield from seen.pages.items()
            yield from ((node, key[1:].partition("@")[2]) for key, node in seen.nodes.items()
                        if self.manager == "yarn" and isinstance(node, Package) and node.source)

    def _is_page_of_git(self, spec: str) -> bool:
        """Si se descarga con git aunque parezca una página o un archivo: entonces corren sus scripts para prepararlo."""
        return (self.manager == "npm" and is_git_in_npm(spec) or self.is_yarn_1 and is_git_in_yarn_1(spec)
                or self.is_newer_yarn and is_git_in_newer(spec))

    @staticmethod
    def _as_git(package: Package, spec: str) -> Package:
        address = "git+" + spec.replace("\\", "/")
        return package._replace(source="git", repository=package.repository or repository_of(address),
                                revision=package.revision or revision_of(address))

    def _archives(self) -> Dict[str, str]:
        """La huella de cada archivo del proyecto que se instala como un paquete: puede cambiar sin que cambie nada más."""
        asks = [(folder, self.asked.inner(ask.name, spec)) for folder, _, ask in self.asked.places()
                for spec in self.asked.meanings(ask)]
        found = [(folder, spec) for folder, (name, spec) in asks if understand(name, spec).kind == "archive"]
        found += [(root, package.origin) for package in self.packages or () for root in self.roots
                  if package.source == "archivo"]
        return {self._shown(file): self._print(file) for folder, spec in dict.fromkeys(found)
                for start in (folder, self.root)
                for file in find_folders(start, spec, lambda one: os.path.isfile(one) or is_there(one) is None)}

    def _kept(self) -> Iterator[Fact]:
        """Los paquetes que el proyecto trae descargados para yarn."""
        for folder, is_written in self.in_force.kept_folders().items() if self.manager == "yarn" else ():
            shown = self._shown(folder)
            try:
                files = files_under(folder)
            except Problem as problem:
                self._doubt(folder, problem)
                continue
            count = sum(1 for file in files if PACKED.fullmatch(os.path.basename(file)))
            if count:
                is_small = sum(info.st_size for info in files.values()) <= MAX_KEPT_SIZE
                prints = {os.path.relpath(file, folder): self._print(file) if is_small else f"{info.st_size} {info.st_ctime_ns}"
                          for file, info in files.items()}
                more = "s" if count > 1 else ""
                yield Fact("packages", f"{shown} trae {count} paquete{more} ya descargado{more}: su contenido sale del "
                           "proyecto, y npm-guard no lo comparó con el del registro", seal_of("kept", shown, prints),
                           is_written=is_written)

    # --- Lo que pone en el lugar de otra cosa ---

    @functools.cached_property
    def given(self) -> Dict[Tuple[str, str], str]:
        """Los nombres de paquetes que pone el proyecto y de dónde sale cada uno. A quien pida ese nombre el gestor le da ese, y
        no el del registro. Lo que sigue es si sale de su área de trabajo («member»), de git («git»), de un archivo o una
        dirección que no se abren («from» y cuál), si es un alias que, según la lista, pide un paquete del registro («alias»), o si
        se llama casi como ese paquete («twin»), como string-width-cjs."""
        found = {(name_in(folder, self.manifests.get(folder, {})), os.path.realpath(folder)): "member"
                 for folder in sorted(self.inside - {self.root})}
        members = {name for name, _ in found}
        asks = [(folder, ask.name, ask.spec) for folder in self.manifests for ask in self.asked.wanted(folder)]
        asks += [(self.root, rule.name, rule.value) for rule in self.asked.all_rules()]
        asks += [(self.root, ask.name, ask.spec) for *_, ask in self.asked.added]
        for folder, name, spec in ((folder, name, one) for folder, name, spec in asks for one in self.asked.real(name, spec)):
            wanted = self.asked.understand(name, spec)
            if wanted.kind == "folder":
                for place in self._find(folder, spec):
                    found.setdefault((name, place), "")
            elif wanted.kind == "registry" and wanted.name != name:
                found.setdefault((name, wanted.name), "")
            elif wanted.kind not in ("registry", "unknown") and not (wanted.kind == "workspace" and name in members):
                place = repository_of(spec)
                kinds = {"workspace": "", "made": "", "web": f"from {place or source_of(spec)}",
                         "archive": f"from {source_of(spec)}"}
                found.setdefault((name, place or self.asked.readable(spec)), kinds.get(wanted.kind, "git"))
        for base, seen in self.asked.lists:  # y lo que ya está en la lista, aunque nadie lo pida todavía
            for (place, name, node), aliases in seen.others():
                is_folder = isinstance(node, Folder)
                there = self._find(os.path.join(base, place), as_folder(node.path)) if is_folder else [node.name]
                kind = "" if is_folder else "twin" if name.startswith(node.name + "-") else "alias" if aliases == {node.name} else ""
                for one in there:
                    found.setdefault((name, one), kind)
            said = {name for (name, _), kind in found.items() if kind == "from archivo"}
            for _, name, node in seen.given:  # también los que la lista saca de un archivo, que no se sabe cuál es
                if isinstance(node, Package) and node.source == "archivo" and name not in said:
                    found[name, "un archivo"] = "from archivo"
        return found

    def questions(self, reviewed: Sequence[Dict[str, object]]) -> List[Question]:
        """Qué hace falta saber del registro: solo de los paquetes que la persona deja correr scripts. De los de la lista, esa
        versión. De los que se instalan sin saber cuál, y de los demás si el proyecto pone nombres, cualquiera."""
        known, told = self._asks_registry, {one["name"] for one in reviewed if "needs" in one}
        listed = {(one.name, one.version) for one in self.packages or [] if one.name in known and not one.source}
        exact = {one for one in listed if one[1]}
        others = {name for name, version in listed if not version} | known & {understand(*one).name for one in self.unlisted()}
        others |= known - {name for name, _ in exact} if set(self.given.values()) - {"twin"} else set()
        return [*sorted(exact), *((name, "") for name in sorted(others - told))]

    def wanted(self, reviewed: Sequence[Dict[str, object]], answers: Dict[Question, Answer]) -> Dict[str, str]:
        """Quién pide cada nombre, de los paquetes que la persona deja correr scripts: es lo que van a buscar sus instaladores. Lo
        dicen el registro y, si no contestó por la versión de la lista, la tabla de names.py: la lista la escribe el proyecto."""
        is_open = self.manager == "yarn" and self.in_force.runs_scripts
        known = self._permitted() if is_open else self._asks_registry
        asked = ((name, "") for name in sorted(known & NAMES.keys())) if is_open else self.questions(reviewed)
        silent = [name for name, version in asked if not version or (name, version) not in answers]
        found = {one: name for name in silent for one in asked_by(name)}
        found.update((one, name) for (name, _), answer in answers.items() for one in answer.names)
        found.update((one, str(each["name"])) for each in reviewed if each["name"] in known for one in each.get("needs", ()))
        return found

    def _users(self, reviewed: Sequence[Dict[str, object]]) -> Dict[str, str]:
        """De cada nombre, un paquete que lo pide, según la lista y lo que se revisó."""
        users = {name: str(one["name"]) for one in reviewed for name in one.get("needs", ())}
        for _, seen in self.asked.lists:
            users.update(seen.users)
        return users

    def _brought(self, reviewed: Sequence[Dict[str, object]]) -> List[Tuple[str, str, List[str]]]:
        """Los paquetes que ponen programas: el nombre, de qué registro vienen y cuáles."""
        packages = [(one.name, self._source(one), names) for _, seen in self.asked.lists for one, names in seen.programs.items()]
        return packages + [(one["name"], self.registry_of(one["name"]), one["programs"]) for one in reviewed if one.get("programs")]

    def _programs_of(self, folder: str) -> List[str]:
        found = set()
        try:
            for name in programs_in(folder, self.manifests.get(folder) or read_manifest(folder)):
                found.add(name)
        except (Limit, Unreadable) as problem:  # valen los que ya dio
            self._doubt(os.path.join(folder, MANIFEST), problem)
        except Problem:  # eso ya se dijo
            pass
        return sorted(found)

    def _names(self, reviewed: Sequence[Dict[str, object]], wanted: Dict[str, str], is_known: bool) -> Iterator[Fact]:
        """Los que pide otro paquete van uno por uno, y primero los de `wanted`. Los miembros que no pide nadie van juntos, y uno
        nuevo no pregunta otra vez. Cada parte se corta aparte: una carpeta de nombre largo no puede tapar quién lo pide."""
        is_open = self.manager == "yarn" and self.in_force.runs_scripts  # a los que corren no se les preguntó qué buscan
        def puts(folder: str) -> str:
            names = self._programs_of(folder)
            return f" (programas: {some(list(map(cut, names)), 100)})" if names else ""

        # El disco de una Mac no distingue las mayúsculas, y el que lo busca lo encuentra igual
        wanted = {name.casefold(): who for name, who in wanted.items()}
        users = {**{name.casefold(): who for name, who in self._users(reviewed).items()}, **wanted}
        members = [(cut(name, 50), puts(place)) for (name, place), kind in self.given.items()
                   if kind == "member" and name.casefold() not in users]
        if members:
            end = "" if is_known else ", y no se sabe quién los pide"
            shown = some(["".join(one) for one in sorted(members, key=lambda one: not one[1])])
            yield Fact("names", f"salen de este proyecto y no del registro{end}: {shown}", "", False, self.no_scripts, is_known)
        for (name, place), kind in sorted(self.given.items(), key=lambda one: one[0][0].casefold() not in wanted):
            who = (wanted if kind in ("alias", "twin") else users).get(name.casefold(), "")
            is_closed = kind.startswith("from ")
            if who or not kind or is_closed:  # si nadie pide lo que viene de git, ya se dice de dónde viene
                shown = self._shown(place) if os.path.isabs(place) else place
                text = f"es en realidad {cut(shown)}" + ", sin abrir: puede poner programas y otros nombres" * is_closed
                if os.path.isabs(place):
                    text = f"sale de {cut(shown)}{puts(place)} y no del registro"
                is_sure = is_known and not is_open
                end = f", y lo pide {cut(who)}" if who else "" if is_sure else ", y no se sabe quién lo pide"
                yield Fact("names", f'"{cut(name)}" {text}{end}', seal_of("name", name, kind if is_closed else shown), False,
                           self.no_scripts, is_sure and not who and not is_closed, bool(who))

    def _put_programs(self, reviewed: Sequence[Dict[str, object]], wanted: Dict[str, str]) -> Iterator[Fact]:
        """Los programas que quedan en node_modules/.bin, donde se buscan antes que los de la Mac: de las carpetas del proyecto,
        cualquiera, y de un paquete del registro, los que usan los instaladores, si no es su dueño."""
        looked_for, hosts = {*STARTED, *short_names(wanted)}, {"", *self.in_force.usual_hosts()}
        here = usual_programs((*SYSTEM_PROGRAMS, *OTHER_PROGRAMS))
        found, usual = [], {**{name: name for name in looked_for}, **here}
        own = {name for name in self._own_programs(self.root) if name.casefold() in {*usual_programs(), *OF_YARN}}
        found.append(("el proyecto", own, False, self.root))
        for folder in dict.fromkeys([*(place for _, place in self.given if os.path.isabs(place)), *self.linked]):
            names = {usual.get(name.casefold()) for name in self._programs_of(folder)} - {None}
            found.append((self._shown(folder), names, False, folder))
        for name, source, names in self._brought(reviewed):
            risky = {one for one in names if one.casefold() in (STARTED if name in wanted else looked_for)}
            strange = risky - set(OWNERS.get("pnpm" if name.startswith("@pnpm/") else name, ()))
            # Su dueño, de otro lugar, en amarillo
            found.append((name, strange if source in hosts else risky, bool(strange), ""))
        for who, names, is_red, folder in found:
            if names:
                shown = ", ".join(sorted(names, key=lambda name: (name.casefold() not in STARTED, name)))
                why = "corren en lugar de los de tu Mac" if folder == self.root or any(
                    name.casefold() in here for name in names) else "puede buscar el instalador de otro paquete"
                files = self._own_programs(folder) if folder else {}
                prints = [(name, self._prints_of(os.path.join(folder, file))) for name, file in sorted(files.items())
                          if name.casefold() in {*map(str.casefold, names)}]
                yield Fact("programs", f"{cut(who)} pone programas que {why}: {shown}",
                           seal_of("programs", who, sorted(names), *([prints] if prints else [])), is_red, self.no_scripts)

        for base, seen in self.asked.lists:
            for one in seen.unnamed:
                yield Fact("programs", f"{cut(one.name)} pone todos los programas de una carpeta suya, y "
                           f"{self._shown(os.path.join(base, seen.name))} no dice cuáles: puede haber un node",
                           seal_of("unnamed", one.name, one.source), False, self.no_scripts)

    @property
    def hides_programs(self) -> str:
        """La lista que no dice qué programas trae cada paquete, si tiene uno que puede correr código al instalarse: si otro
        trae un `node`, correría ese. La de pnpm y la de yarn 1 no lo dicen."""
        names = [seen.name for _, seen in self.asked.lists if (
            seen.name in PNPM_LOCKS or seen.name == YARN_LOCK and seen.format == 1) and not any(seen.programs.values())]
        if not names or self.in_force.holds_scripts:  # esos los corre npm-guard, y no buscan programas en el proyecto
            return ""
        return names[0] if self._permitted() & {one.name for one in self.packages or []} else ""

    def _other_hashes(self, answers: Dict[Question, Answer]) -> Iterator[Fact]:
        """Los paquetes con permiso que en la lista tienen la huella de otro."""
        for package, texts in (one for _, seen in self.asked.lists for one in seen.hashes.items()):
            answer = answers.get((package.name, package.version)) if not package.source else None
            if answer and not all(is_from(text, answer.hashes) for text in texts):
                yield Fact("packages", f"la huella de {package.name}@{package.version} en la lista no es la del registro: "
                           "alguien pudo cambiar la lista", seal_of("hash", package[:2], sorted(texts)), True)

    def borrowed(self, reviewed: Sequence[Dict[str, object]], answers: Dict[Question, Answer], is_known: bool) -> List[Fact]:
        """Lo que pone en el lugar de un paquete del registro o de un programa de la Mac. `reviewed` es lo que se supo de los
        paquetes que no están en la lista. `answers`, lo que contestó el registro de los que la persona deja correr scripts, y
        `is_known`, si contestó por todos. Todo eso queda puesto aunque no corra ningún script."""
        wanted, before = self.wanted(reviewed, answers), list(self.problems.values())
        found = [*self._names(reviewed, wanted, is_known), *self._put_programs(reviewed, wanted), *self._other_hashes(answers)]
        return list(dict.fromkeys([*(one for one in self.problems.values() if one not in before), *found]))

    def _replaced(self) -> Dict[str, str]:
        """Los paquetes que no se descargan porque hay uno con ese nombre en el área de trabajo, con su versión."""
        says = [source.options[LINKS] for source in self.in_force.project if LINKS in source.options]
        if self.manager == "pnpm" and not {"true", "deep"} & set(says) or self.manager == "bun" and set(says) - {"true"}:
            return {}
        if self.manager == "yarn" and self.in_force.asks_for_own():
            return {}
        documents = {folder: self.manifests.get(folder, {}) for folder in self.inside - {self.root}}
        return {name_in(folder, one): str(one.get("version")) for folder, one in documents.items()}

    def unlisted(self) -> List[Tuple[str, str]]:
        """Los paquetes que se van a pedir y no están en la lista."""
        if self.not_listed is None:
            self.not_listed = self.asked.unlisted(self.packages or [], not any(True for _ in self.in_force.other_list()))
        return self.not_listed

    @property
    def lacking(self) -> int:
        """Cuántos son, con los que están en otro lugar de la lista."""
        self.unlisted()
        return self.asked.lacking

    def odd(self) -> List[str]:
        """Dónde se piden o se cambian paquetes de una forma que no se entiende: puede que se instalen otros."""
        found = {path: dict(keys) for path, keys in self.asked.odd.items()}
        for _, path, ask in self.asked.places():
            if ask.kind != "overrides" and any(
                    self.asked.understand(ask.name, spec).kind == "unknown" for spec in self.asked.real(ask.name, ask.spec)):
                found.setdefault(path, {})[ask.name] = None
        return [f"{self._shown(path)} pide o cambia paquetes de una forma que no se entiende ({', '.join(names)})"
                for path, names in found.items()]

    def _is_extended_by_others(self, base: str, seen: Seen) -> bool:
        """Si las marcas de extensiones de package-lock.json no son de las que tiene el proyecto. npm 12 lo ve igual, con la
        huella de cada una."""
        if self.manager != "npm" or seen.name != NPM_LOCKS[1] or not seen.extended:
            return False
        found, more = {}, self.manifests.get(base, {}).get(ADDS)
        if more is not None:
            plain = json.dumps(more, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            found["packageExtensionsHash"] = sha512(plain.encode("utf-8", "replace"))
        for name in (self.in_force.option("extension-file") or "", *EXTENSIONS):
            path = os.path.normpath(os.path.join(base, name))
            with contextlib.suppress(Problem, ValueError):  # npm no acepta una de afuera
                content = read_file(path, MAX_NAMED_FILE).content if path.startswith(base + "/") else None
                if content is not None:
                    found.setdefault("npmExtensionHash", sha512(f"npm-extension:v1:{path[-3:]}\n".encode() + content))
        return any(found.get(field) != text for field, text in seen.extended.items())

    def doubts(self) -> List[str]:
        """Por qué la lista no dice todo lo que se va a instalar."""
        if self.packages is None:
            return []
        lists = [seen for _, seen in self.asked.lists]
        name = LOCKS[self.manager][0][-1]
        found = []
        for source, names in self.in_force.other_list():
            who = "la orden que escribiste" if source in self.in_force.order else self._name_of(source)
            found.append(f"{self.manager} no va a usar {name}, por {who} ({', '.join(names)}): se revisó lo que pide el "
                         "proyecto, y no se sabe qué más trae")
        is_other = bool(found)
        found += [f"{self._shown(os.path.join(folder, YARN_LOCK))}: {why}" for folder, why in self.yarn_locks.items() if why]
        if not is_other and self.only_npm_11 - self.yarn_locks.keys():
            found.append(f"npm 12 no usa {NPM_LOCKS[0]}, y puede instalar otros paquetes: solo se revisaron los que dice esa "
                         "lista")
        if self.manager == "npm" and not is_other and any(seen.name == YARN_LOCK for seen in lists):
            found.append(f"con {YARN_LOCK}, npm vuelve a preguntar qué necesita cada paquete: solo se revisaron los que dice "
                         "la lista")
        found += [f"{self._shown(os.path.join(base, seen.name))} se escribió con otras extensiones ({ADDS} o .npm-extension): "
                  "npm 12 puede instalar otra versión de los paquetes que cambiaban"
                  for base, seen in self.asked.lists if not is_other and self._is_extended_by_others(base, seen)]
        if all(base != self.root for base, _ in self.asked.lists):
            found.append(f"no hay {name} en la raíz: no se sabe qué más se instala")
        found += [f"{seen.name} es de una versión vieja de npm: solo se revisaron los paquetes que dice"
                  for seen in lists if seen.is_old]
        if any(self.asked.is_ignored(*one) for one in self.asked.lists):
            found.append(f"{YARN_LOCK} es de yarn 2 o más nuevo, y yarn 1 no lo usa: no se sabe qué se instala"
                         if self.manager == "yarn" else
                         "a bun.lock le falta algo que piden sus paquetes, y así bun no la usa: no se sabe qué se instala")
        found += [f"{source.shown}: {source.problem}. Los paquetes no se buscan en la lista de malware: no se sabe su "
                  "registro, y pueden ser privados"
                  for source in self.in_force.person if source.problem and self.packages and self.registry_of("x") == OTHER]
        own = sum(seen.own_lists for seen in lists)
        if own:
            found.append(f"{own} {'paquete trae' if own == 1 else 'paquetes traen'} su propia lista, que no se revisó")
        return found

    def facts(self, ignored: Sequence[str] = ()) -> List[Fact]:
        """Lo que hay que contar, menos lo que no corre con las opciones `ignored`."""
        is_stopped = self.manager != "yarn" and IGNORE_SCRIPTS in ignored or self.in_force.ignores_scripts(is_outside=True)
        if self.in_force.ignores_scripts():
            ignored = (*ignored, IGNORE_SCRIPTS)
        already = list(self._already())
        found = [*self._code(), *self._settings(), *self._environment(), *self._package_facts(is_stopped)]
        found += self._unknown()  # lo llenan los de arriba
        found = [*already, *self.problems.values(), *found]  # las dos últimas van en este orden: la segunda llena la primera
        kinds = ("code", "settings", "packages")
        unique = dict.fromkeys(fact for fact in found if not fact.stopped_by or fact.stopped_by not in ignored)
        self.is_told = unique.keys() >= set(already)
        return sorted(unique, key=lambda fact: kinds.index(fact.kind))


def facts(manager: str, root: str, in_force: InForce) -> List[Fact]:
    return Project(manager, root, in_force).facts()


# --- El pnpm que hay y el que pide el proyecto ---


def pnpm_version() -> str:
    """La del pnpm de esta Mac, sin correrlo: en la carpeta de un proyecto, correría la que el proyecto pide. "" si no se
    sabe."""
    import shutil  # noqa: PLC0415  (tarda en cargar, y solo hace falta con pnpm)
    folder = os.path.dirname(os.path.realpath(shutil.which("pnpm") or "/"))
    for _ in range(4):
        try:
            document = read_manifest(folder)
        except Problem:
            return ""
        if document.get("name") in ("pnpm", "@pnpm/exe"):
            return str(document.get("version"))
        folder = os.path.dirname(folder)
    return ""


def wanted_managers(document: Dict[str, object]) -> Iterator[Tuple[str, str]]:
    """Dónde pide ese package.json un pnpm, y cuál."""
    wanted = document.get("packageManager")
    if isinstance(wanted, str) and wanted.startswith("pnpm@"):
        yield "packageManager", wanted
    engines = document.get("devEngines")
    listed = engines.get("packageManager") if isinstance(engines, dict) else None
    for one in listed if isinstance(listed, list) else [listed]:
        if isinstance(one, dict) and one.get("name") == "pnpm" and one.get("version"):
            yield "devEngines.packageManager", f"pnpm@{one['version']}"
