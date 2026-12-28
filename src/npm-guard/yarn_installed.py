"""Qué paquetes hay instalados en un proyecto de yarn 1, qué pide cada uno y cuáles corren algo al instalarse.

Los nombres y los package.json los pudo escribir un atacante, y esto se mira en cada orden de yarn: todo tiene un límite.
"""
import json
import os
import stat
import sys
import time
from typing import Callable, Dict, Iterator, List, NamedTuple, Set, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from config_readers import Limit, Problem, refuse  # noqa: E402
from project import BEFORE  # noqa: E402
from seals import cut  # noqa: E402
from workspaces import MANIFEST, TooMany, members, read_manifest, upwards  # noqa: E402

MODULES = "node_modules"
PNP = ".pnp.js"

MAX_FILE = 1024 * 1024  # de un package.json
MAX_LOOKING = 10  # segundos, para mirar qué hay en node_modules
MAX_LETTERS = 100_000_000  # de todos los package.json que hay ahí. Lo demás que se mira cuenta para el mismo límite:
FOLDER = 1000  # letras, por cada carpeta
SEARCH = 50  # y por cada lugar donde se busca un nombre

NO_MANIFEST = "no se pudo leer su package.json"
IS_LINK = "es un enlace a otra carpeta"


class Unchecked(Exception):
    """No se pudo comprobar. El mensaje se lee después del nombre del paquete."""


class Brought(NamedTuple):
    name: str  # el de su carpeta, que es el que usa quien lo carga
    version: str
    folder: str
    stages: Tuple[Tuple[str, str], ...]  # etapa y orden. Vacía si no se pudo saber qué corre
    is_optional: bool

    # Todo lo de arriba está como lo escribió otro. Para mostrarlo:

    @property
    def label(self) -> str:
        return _label(self.name, self.version)

    @property
    def shown_stages(self) -> Tuple[Tuple[str, str], ...]:
        return tuple((stage, shown(" ".join(command.split()))) for stage, command in self.stages)


def shown(text: str, limit: int = 100) -> str:
    return cut("".join(one if one.isprintable() else "?" for one in text), limit)


# --- Los package.json ---


def read_limited(path: str, limit: int) -> bytes:
    """Sin seguir un enlace ni quedarse esperando a una tubería."""
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise OSError
        content = file.read(limit + 1)
    if len(content) > limit:
        raise OSError
    return content


def manifest_of(folder: str, count: Callable[[int], None] = lambda letters: None) -> Dict[str, object]:
    """Como lo lee node: de un nombre repetido vale el último. FileNotFoundError si no hay."""
    try:
        content = read_limited(os.path.join(folder, MANIFEST), MAX_FILE)
        count(len(content))
        text = content.decode("utf-8", "replace").lstrip("\ufeff")
        document = json.loads(text, parse_int=bool, parse_float=bool, parse_constant=refuse)  # ningún número importa aquí
    except FileNotFoundError:
        raise
    except (OSError, ValueError, RecursionError) as error:
        raise Unchecked(NO_MANIFEST) from error
    if not isinstance(document, dict):
        raise Unchecked(NO_MANIFEST)
    return document


def texts_in(document: Dict[str, object], *groups: str) -> Dict[str, str]:
    found: Dict[str, str] = {}
    for group in groups:
        value = document.get(group)
        found.update((name, text) for name, text in (value.items() if isinstance(value, dict) else ()) if isinstance(text, str))
    return found


def asked_in(document: Dict[str, object], *groups: str) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Lo que necesita, y lo opcional. Lo que está en los dos es opcional, como en yarn."""
    optional = texts_in(document, "optionalDependencies")
    return {name: text for name, text in texts_in(document, *groups).items() if name not in optional}, optional


def stages_of(document: Dict[str, object], folder: str) -> Tuple[Tuple[str, str], ...]:
    """Con un binding.gyp y sin «install», yarn compila."""
    scripts = texts_in(document, "scripts")
    if not scripts.get("install") and os.path.lexists(os.path.join(folder, "binding.gyp")):
        scripts["install"] = "node-gyp rebuild"
    return tuple((stage, scripts[stage]) for stage in BEFORE if scripts.get(stage))


# --- Qué hay en node_modules ---


class Module(NamedTuple):
    name: str
    version: str
    folder: str
    stages: Tuple[Tuple[str, str], ...] = ()
    needs: Tuple[str, ...] = ()  # los nombres que pide, si hay algo con ese nombre
    wishes: Tuple[str, ...] = ()  # lo opcional
    why: str = ""  # por qué no se sabe qué trae

    @property
    def label(self) -> str:
        return _label(self.name, self.version)


def _label(name: str, version: str) -> str:
    return shown(f"{name}@{version}" if version else name)


def _name_in(folder: str) -> str:
    """El nombre de un paquete, por su carpeta."""
    return folder.rpartition(f"/{MODULES}/")[2]


class Modules:
    """Los paquetes instalados en un proyecto y en los de su área de trabajo. No entra en ningún enlace.

    Se mira en cada orden, y uno que nadie permitió puede traer lo que quiera: todo cuenta para el mismo límite.
    """

    def __init__(self, root: str) -> None:
        self.root = root
        self.found: Dict[str, Module] = {}
        self.links: Set[str] = set()
        self.letters, self.end = 0, time.monotonic() + MAX_LOOKING
        if os.path.lexists(os.path.join(root, PNP)):
            self._note(PNP, os.path.join(root, PNP), "yarn usa Plug'n'Play aquí, y así no se sabe qué hay instalado")
        self.projects = [root]
        for member in members("yarn", root):
            place = os.path.realpath(member)
            if place.startswith(root + "/"):
                self.projects.append(place)
            elif place != root:
                self._note(os.path.relpath(member, root), member, "es una carpeta de fuera del proyecto")
        places, closed = self._places()
        self.names = set(map(_name_in, (*places, *self.links)))
        for folder in places:
            self._add(folder)
        for owner in closed:
            if owner not in self.found or not self.found[owner].why:  # si no, ya se dice de su dueño
                modules = os.path.join(owner, MODULES)
                self._note(os.path.relpath(modules, root), modules, "no se puede leer")
        self.owners: Dict[str, Set[str]] = {}  # de cada nombre, en qué carpetas está su node_modules
        for folder in (*self.found, *self.links):
            self.owners.setdefault(_name_in(folder), set()).add(folder.rpartition(f"/{MODULES}/")[0])
        self.with_modules = set().union(*self.owners.values())
        self.found = dict(sorted(self.found.items()))

    def _count(self, letters: int) -> None:
        self.letters += letters
        if self.letters > MAX_LETTERS:
            raise TooMany()
        if time.monotonic() > self.end:  # puede ser un disco lento
            raise Limit("tardó demasiado en leerse")

    def _note(self, name: str, folder: str, why: str) -> None:
        self.found[folder] = Module(name, "", folder, why=why)

    def _places(self) -> Tuple[List[str], List[str]]:
        """Las carpetas que pueden ser de un paquete, y aquellas donde node_modules no se puede leer."""
        places, closed, waiting = [], [], list(dict.fromkeys(self.projects))
        while waiting:
            owner = waiting.pop()
            modules = os.path.join(owner, MODULES)
            try:
                kind = os.lstat(modules).st_mode
                if stat.S_ISLNK(kind):
                    self._note(os.path.relpath(modules, self.root), modules, IS_LINK)
                found = self._folders(modules) if stat.S_ISDIR(kind) else []
                for scope in [one for one in found if os.path.basename(one)[0] == "@"]:
                    found.remove(scope)
                    found += self._folders(scope)
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError:
                closed.append(owner)
                continue
            places += found
            waiting += found
        return places, closed

    def _folders(self, folder: str) -> List[str]:
        found = []
        with os.scandir(folder) as entries:
            for entry in entries:
                self._count(FOLDER)
                if entry.name[0] == ".":
                    continue
                if entry.is_symlink():
                    self.links.add(entry.path)
                elif entry.is_dir(follow_symlinks=False):
                    found.append(entry.path)
        return found

    def _add(self, folder: str) -> None:
        try:
            document = manifest_of(folder, self._count)
        except FileNotFoundError:
            return
        except Unchecked as error:
            return self._note(_name_in(folder), folder, str(error))
        version = document.get("version")
        self.found[folder] = Module(_name_in(folder), version if type(version) is str else "", folder,
                                    stages_of(document, folder), *self._installed(document, "dependencies"))

    def _is_here(self, name: str) -> bool:
        """Si algún node_modules tiene algo con ese nombre, o un enlace en el lugar de su scope."""
        return name in self.names or name.partition("/")[0] in self.names

    def _installed(self, document: Dict[str, object], *groups: str) -> Iterator[Tuple[str, ...]]:
        """Lo que pide, y lo opcional. Solo los nombres de algo que está: los demás no llevan a nada, y pueden ser miles."""
        for asked in asked_in(document, *groups):
            yield tuple(sys.intern(name) for name in asked if self._is_here(name))

    def _above(self, folder: str) -> List[str]:
        """Las carpetas en las que node busca desde esa."""
        return [one for one in upwards(folder) if one in self.with_modules]

    def _find(self, above: List[str], name: str) -> str:
        real, scope = self.owners.get(name, ()), self.owners.get(name.partition("/")[0], ())
        owner = next((one for one in above if one in real or one in scope), None)
        return f"{owner}/{MODULES}/{name}" if owner else ""

    def find(self, folder: str, name: str) -> str:
        """Dónde encuentra node ese paquete desde esa carpeta. Vacío si no está. Puede ser un enlace."""
        return self._find(self._above(folder), name) if self._is_here(name) else ""

    def optional(self) -> Set[str]:
        """Los que solo hacen falta por algo opcional. De uno que nadie pide no se sabe, y no cuenta."""
        asks = {}
        for project in self.projects:
            try:
                document = read_manifest(project)
            except Problem:  # sin saber qué pide, lo suyo no cuenta como opcional
                continue
            asks[project] = tuple(self._installed(document, "dependencies", "devDependencies"))
        needed = self._reach(asks, with_optional=False)
        return self._reach(asks, with_optional=True) - needed

    def _reach(self, asks: Dict[str, Tuple[Tuple[str, ...], ...]], with_optional: bool) -> Set[str]:
        seen: Set[str] = set()
        waiting = [(folder, *asked) for folder, asked in asks.items()]
        while waiting:
            folder, needs, wishes = waiting.pop()
            names = needs + wishes if with_optional else needs
            above = self._above(folder) if names else []
            self._count(SEARCH * len(above) * len(names))
            for name in names:
                place = self._find(above, name)
                if place in self.found and place not in seen:
                    seen.add(place)
                    waiting.append((place, self.found[place].needs, self.found[place].wishes))
        return seen

    def with_scripts(self) -> List[Brought]:
        optional = self.optional()
        return [Brought(one.name, one.version, one.folder, one.stages, one.folder in optional)
                for one in self.found.values() if one.stages or one.why]


def with_scripts(root: str) -> List[Brought]:
    """Los paquetes instalados que corren algo al instalarse, y los que no se pudieron leer, sin etapas. Falla con Problem si no
    se puede saber cuáles son."""
    return Modules(os.path.realpath(root)).with_scripts()
