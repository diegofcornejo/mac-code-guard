"""Los paquetes que dice la lista de un proyecto: package-lock.json, pnpm-lock.yaml, bun.lock o yarn.lock.

La lista la pudo escribir un atacante, para que quien la revise vea unos paquetes y el gestor descargue otros. Por eso
el nombre que vale es el de la dirección de donde se descarga, y lo que no tiene la forma que escribe cada gestor se
rechaza con Problem: otro lector podría entender otra cosa.
"""
import binascii
import contextlib
import os
import re
import sys
from typing import Callable, Dict, Iterable, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple, Union
from urllib.parse import parse_qsl, unquote

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from config_readers import OTHER, Limit, NotUnderstood, Number, Problem, parse_json, read_file, text_of  # noqa: E402
from specs import (  # noqa: E402
    ARCHIVE, NPM_SITES, PREFIX, SCP, SITES, UPWARDS, from_jsr, is_git_in_npm, repository_of, revision_of, understand,
)
from yaml_text import MAX_LINE, yaml_values  # noqa: E402

MAX_LOCK = 10_000_000  # la de un proyecto muy grande no llega a 5 MB
MAX_PACKAGES = 20_000
# Signos que hay en la lista: 9 MB de {} ocuparían 800 al leerla. Una de 5000 paquetes tiene unos 300 000, y si npm anota
# mucho de cada uno, un millón.
MAX_SIGNS = 1_200_000
MAX_NAME = 214  # el límite de npm

NPM_LOCKS = ("npm-shrinkwrap.json", "package-lock.json")  # npm 11 prefiere la primera, y npm 12 ya no la lee
PNPM_LOCKS = ("pnpm-lock.yaml",)
YARN_LOCK = "yarn.lock"
INSTALLED = "node_modules/.package-lock.json"
# Se usa el primer grupo que exista. Sin la suya, bun convierte la de otro gestor, en el orden que dice su documentación.
LOCKS = {
    "npm": (NPM_LOCKS, (YARN_LOCK,)), "pnpm": (PNPM_LOCKS,),
    "bun": (("bun.lock",), ("bun.lockb",), NPM_LOCKS, (YARN_LOCK,), PNPM_LOCKS), "yarn": ((YARN_LOCK,),),
}
UNREADABLE = {"bun.lockb": "está en un formato binario que npm-guard no sabe leer"}
GROUPS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
# Lo que npm escribe de cada paquete. A lo demás, como «scripts», le cree igual que si lo dijera el package.json
FIELDS = frozenset((
    *GROUPS, "version", "resolved", "integrity", "link", "name", "license", "deprecated", "funding", "bin", "workspaces",
    "peerDependenciesMeta", "bundleDependencies", "acceptDependencies", "engines", "os", "cpu", "libc", "inBundle",
    "hasShrinkwrap", "hasInstallScript", "extraneous", "peer", "dev", "optional", "devOptional", "ideallyInert",
    "packageExtensionsApplied", "packageExtensionsHash", "npmExtensionApplied", "npmExtensionHash"))  # desde npm 12
# De qué tipo escribe el gestor cada uno
KINDS = {
    **dict.fromkeys(("link", "inBundle", "bundled", "hasInstallScript", "hasShrinkwrap", "dev", "optional", "devOptional",
                     "peer", "extraneous", "ideallyInert"), bool),
    **dict.fromkeys((*GROUPS, "requires", "packageExtensionsApplied", "npmExtensionApplied"), dict),
    **dict.fromkeys(("bundleDependencies", "optionalPeers"), list),
    **dict.fromkeys(("name", "version", "resolved", "from", "integrity", "packageExtensionsHash", "npmExtensionHash"), str)}
# La huella de lo que el proyecto agrega a otros paquetes, y la marca que npm 12 deja en cada uno de esos
EXTENDED = {"packageExtensionsHash": "packageExtensionsApplied", "npmExtensionHash": "npmExtensionApplied"}
MARKS = ("<" * 7, "=" * 7, ">" * 7)  # las de un conflicto de git
MADE = "un programa del proyecto"  # el `source` de un paquete que hace uno de sus programas, y no se descarga

VERSION = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?", re.A)
NAME = re.compile(r"(?:@[^\s/@]+/)?[^\s/@]+")
PUBLIC_TARBALL = re.compile(
    r"https://registry\.npmjs\.org/((?:@[\w.~-]+(?:/|%2[fF]))?[\w.~-]+)/-/([^\s/?#%]+)\.tgz(?:#[0-9a-f]*)?", re.A)
# Donde npm lee el nombre de un paquete, en cualquier servidor. Solo si la versión está bien escrita, y sin nada después
NUMBER, PART = r"(?:0|[1-9]\d{0,14})", r"(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)"
TARBALL = re.compile(
    r"(?!.*/(?:\.|%2[eE]))https?://[^\s?#\\/]+/(?:(?:(?!%2[fF])[^\s?#\\])*?/)??((?:@[^\s?#\\/%]+(?:/|%2[fF]))?(\w[\w.~-]*))/-/\2-"
    rf"(?=.{{0,260}}\Z){NUMBER}\.{NUMBER}\.{NUMBER}(?:-{PART}(?:\.{PART})*)?\.tgz", re.A)
PUBLIC_REGISTRY = re.compile(r"https://registry\.npmjs\.org/*")
HOST = re.compile(r"https?://(?:[^\s@/?#\\]*@)?([a-z0-9-]+(?:[.][a-z0-9-]+)*(?::[0-9]{1,5})?)(?:/[^\s\\]*)?", re.A | re.I)


class Package(NamedTuple):
    name: str
    version: str  # "" si la lista no la dice
    source: str  # "" si viene del registro público; si no, el servidor, «git», «archivo», «otro registro» o MADE
    listed: str = ""  # lo que dice la lista, si la dirección es de otro paquete
    repository: str = ""  # de cuál, si viene de git
    revision: str = ""  # y qué versión suya
    origin: str = ""  # lo que dice su entrada, si viene de «otro registro» o de un archivo: no es uno solo


class Folder(NamedTuple):
    """Una carpeta de esta Mac que la lista toma como un paquete, y que puede correr sus scripts."""

    path: str  # como está escrita


class Ask(NamedTuple):
    """Un paquete que pide otro de la lista."""

    place: str  # quién lo pide, como lo nombra la lista
    name: str
    spec: str
    kind: str  # el grupo de su package.json donde está. "peerOptional" si no hace falta


Node = Union[Package, Folder]


class Newer(Problem):
    """Una lista bien escrita de yarn 2 o más nuevo, que npm y bun no usan."""


class Seen:
    """Lo demás que dice una lista, para compararlo con lo que pide el proyecto."""

    def __init__(self, name: str = "") -> None:
        self.name = name
        self.format = 0  # el de yarn.lock: 1, o el número que dice desde yarn 2
        self.asked: Dict[str, Dict[str, str]] = {}  # por carpeta, lo que pedía su package.json cuando se escribió
        self.folders: Dict[str, None] = {}
        self.nodes: Dict[str, Node] = {}  # lo que hay en cada lugar
        self.given: List[Tuple[str, str, Node]] = []  # qué da a quien pida cada nombre, y desde qué carpeta
        self.strange: Dict[str, Dict[str, object]] = {}  # lo que no está en FIELDS: por campo, qué dice en cada lugar
        self.asks: List[Ask] = []
        self.missing: List[Tuple[str, str]] = []  # lo que la misma lista nombra y no trae
        self.overrides: Dict[str, str] = {}  # los que había cuando se escribió
        self.places: Dict[str, str] = {}  # cómo nombra la lista a cada carpeta, si no es con su ruta
        self.bare: Set[int] = set()  # el id de lo que npm tiene sin su dirección: si se pide con una etiqueta, lo busca otra vez
        self.nameless: Dict[int, str] = {}  # por su id, los que en su dirección no tienen su nombre, y cuál lee npm ahí
        # El id de los que npm busca en yarn.lock: sin dirección, y sin huella. Y el de los que vienen adentro de otro, que
        # también busca, y que en una lista honesta casi nunca tienen alguna de las dos
        self.unplaced: Set[int] = set()
        self.unhashed: Set[int] = set()
        self.brought: Set[int] = set()
        self.is_old = False  # si el gestor vuelve a preguntar qué necesita cada paquete
        self.own_lists = 0  # cuántos paquetes dicen que traen su propia lista
        self.users: Dict[str, str] = {}  # de cada nombre, un paquete que lo pide
        self.inside: List[Tuple[str, str]] = []  # los que son parte de otro: desde qué lugar se piden, y cómo
        self.runs: Set[str] = set()  # los lugares de los que pueden correr código al instalarse. Solo lo dice la lista de npm
        self.aliases: Dict[str, Set[str]] = {}  # con qué paquetes da cada nombre la de pnpm, que no dice quién lo pide así
        self.hashes: Dict[Package, Dict[str, None]] = {}  # las huellas de cada paquete, y "" si le falta eso o su dirección
        self.programs: Dict[Package, List[str]] = {}  # los que pone cada paquete. La lista de pnpm no los dice
        self.unnamed: Dict[Package, None] = {}  # los que ponen todos los de una carpeta suya: la de bun no dice cuáles son
        self.versions: Dict[str, Dict[str, Dict[Node, None]]] = {}  # los de yarn.lock con dirección: por nombre, y por versión
        self.bound: Dict[str, Dict[str, Node]] = {}  # los de yarn.lock que dicen para quién son: sin esa parte, y por quién
        # Los programas del proyecto que hacen un paquete, y cuál. Solo los dice yarn.lock
        self.makers: Dict[Tuple[str, str], None] = {}
        self.pages: Dict[Package, str] = {}  # los que npm descarga con git, aunque su dirección sea la de una página
        self.extended: Dict[str, str] = {}  # las huellas de EXTENDED que dice la lista. "" si solo tiene la marca
        self.find: Callable[[str, str], Optional[Node]] = lambda place, name: None  # lo que usaría ese lugar

    def ask(self, place: str, entry: Dict[str, object]) -> None:
        """Anota lo que pide esa entrada. Lo que dice que trae adentro no se descarga aparte."""
        who = self.nodes.get(place)
        if isinstance(who, Package):
            self.programs.setdefault(who, []).extend(program_names(entry.get("bin"), who.name))
        optional = entry.get("optionalPeers") or ()  # así lo escribe bun
        inside = entry.get("bundleDependencies") or ()
        for group in ("dependencies", "optionalDependencies", "peerDependencies"):
            for name, spec in specs_in(entry, group).items():
                is_optional = name in optional or is_yes(optional_in(entry, name))
                # Si también está en otro grupo, npm usa ese
                if name not in inside and not (group[0] == "p" and any(
                        name in (entry.get(other) or {}) for other in ("dependencies", "optionalDependencies"))):
                    self.asks.append(Ask(place, name, spec, "peerOptional" if group[0] == "p" and is_optional else group))
                    if isinstance(who, Package):
                        self.users.setdefault(name, who.name)

    def note_hash(self, node: Node, text: object, address: object = True) -> None:
        if isinstance(node, Package):
            self.hashes.setdefault(node, {}).update(dict.fromkeys([str(text or ""), *([] if address or node.source else [""])]))
            said = name_in_address(address)
            self.nameless.update({id(node): said} if said != node.name else {})

    def note_npm(self, node: Node, entry: Dict[str, object], is_brought: bool) -> None:
        """Lo que la lista de npm dice de dónde sale ese paquete, y lo que no dice."""
        if is_brought:
            self.brought.add(id(node))
            if isinstance(node, Package) and entry.get("integrity"):
                self.hashes.setdefault(node, {})[str(entry["integrity"])] = None
        else:
            self.note_hash(node, entry.get("integrity"), entry.get("resolved"))
        address = str(entry.get("resolved") or entry.get("version"))
        if isinstance(node, Package) and node.source and is_git_in_npm(address):
            self.pages[node] = address
        self.unplaced.update(() if entry.get("resolved") else [id(node)])
        self.unhashed.update(() if entry.get("integrity") else [id(node)])

    def runs_inside(self) -> List[str]:
        """Los que npm toma como parte de otro, también los que pide uno de ellos, y corren código al instalarse."""
        places = {id(node): place for place, node in self.nodes.items()}
        asks: Dict[str, List[str]] = {}
        for ask in self.asks:
            asks.setdefault(ask.place, []).append(ask.name)
        found: Set[str] = set()
        waiting = list(self.inside)
        for place, name in waiting:  # crece mientras se recorre
            there = places.get(id(self.find(place, name)))
            if there and there not in found:
                found.add(there)
                waiting += [(there, one) for one in asks.get(there, ())]
        return sorted(map(name_at, found & self.runs))

    def others(self) -> Iterator[Tuple[Tuple[str, str, Node], Set[str]]]:
        """Lo que da de `given` que es una carpeta, o un paquete con otro nombre, y con qué paquetes lo piden los del registro que
        trae: el alias que pide uno de ellos no lo puso el proyecto."""
        found = [one for one in self.given if isinstance(one[2], Folder) or one[2].name != one[1] and not one[2].listed]
        aliases = {name: set(self.aliases.get(name, ())) for _, name, _ in found}
        for ask in self.asks:
            if ask.name in aliases and isinstance(self.nodes.get(ask.place), Package):
                aliases[ask.name].add(understand(ask.name, ask.spec).name)
        return ((one, aliases[one[1]]) for one in found)


# --- De dónde viene cada uno ---

# Fuera de http, lo que está antes de los dos puntos puede ser el servidor
PASSWORD = re.compile(r"\A(https?://|[^:]*://[^\s@/?#\\:]*:)[^\s@/?#\\]*@", re.I)
SERVER = re.compile(r"[^/\\]*[/\\]{2}[^/\\?#]*")


def origin_of(address: object, version: str = "") -> str:
    """Lo que dice una entrada de dónde sale su paquete, sin la contraseña ni la versión: otra del mismo lugar da lo mismo."""
    text = PASSWORD.sub(r"\1@", str(address))
    version = version or re.split("[:@]", text)[-1]  # como work:1.0.0
    server = SERVER.match(text)
    start = server.end() if server else 0  # ahí un número igual a la versión es otra cosa
    return text[:start] + (text[start:].replace(version, "*") if VERSION.fullmatch(version) else text[start:])


def source_of(address: object) -> str:
    if not isinstance(address, str):
        return OTHER
    host = HOST.fullmatch(address)
    if host:  # una dirección rara del registro público no se da por buena
        return OTHER if host[1].lower() == "registry.npmjs.org" else host[1].lower()
    return {"git": "git", "archive": "archivo", "folder": "archivo"}.get(understand("", address).kind, OTHER)


def located(name: str, version: str, address: object) -> Package:
    """El paquete que hay en esa dirección, que puede no ser el que dice la lista."""
    found = PUBLIC_TARBALL.fullmatch(address) if isinstance(address, str) else None
    if not found:
        source = source_of(address)
        git = (repository_of(address), revision_of(address)) if isinstance(address, str) else ("", "")
        return Package(name, version, source, "", *git, origin_of(address, version) if source == OTHER else
                       str(address) if source == "archivo" else "")
    real = re.sub("%2f", "/", found[1], flags=re.I)
    start = real.rpartition("/")[2] + "-"
    there = found[2][len(start):] if found[2].startswith(start) else ""
    if not VERSION.fullmatch(there):
        return Package(name, version, OTHER, origin=origin_of(address, version))
    if real == name and there in (version, version.partition("+")[0], version or there):
        return Package(name, version or there, "")
    return Package(real, there, "", f"{name}@{version}" if version else name)


def name_in_address(address: object) -> str:
    """El nombre que npm lee en ella. Si no lee ninguno, usa el nombre con que alguien pide el paquete."""
    found = TARBALL.fullmatch(address) if isinstance(address, str) else None
    return re.sub("%2f", "/", found[1], flags=re.I) if found else ""


def from_spec(name: str, spec: str) -> Node:
    """El de «nombre@spec»."""
    if VERSION.fullmatch(spec):
        return Package(name, spec, "")
    kind = understand(name, spec).kind
    return Folder(spec.partition(":")[2] if kind == "workspace" else spec) if kind in ("folder", "workspace") else (
        located(name, "", spec))


def split_id(text: str) -> Tuple[str, str]:
    """El nombre y lo que sigue: @s/a@1.0.0 es @s/a y 1.0.0."""
    name, _, rest = text[1:].partition("@")
    name = text[:1] + name
    if not rest or len(name) > MAX_NAME or not NAME.fullmatch(name):
        raise NotUnderstood()
    return name, rest


def table(value: object) -> Dict[str, object]:
    if not isinstance(value, dict):
        raise NotUnderstood()
    return value


def table_in(entry: Dict[str, object], field: str) -> Dict[str, object]:
    """La que hay en ese campo. null es como si faltara."""
    value = entry.get(field)
    return {} if value is None else table(value)


def specs_in(entry: Dict[str, object], group: str) -> Dict[str, object]:
    specs = table_in(entry, group)
    if any(type(spec) is not str for spec in specs.values()):  # un número llega como un texto de otro tipo
        raise NotUnderstood()
    return specs


def checked(value: object) -> Dict[str, object]:
    """Una entrada de la lista, si cada campo es del tipo que escribe el gestor. Con otro, él y Python pueden entender lo
    contrario: en JavaScript [] y {} valen como sí, y 0 como no. null vale como no en los dos."""
    entry = table(value)
    for field, one in entry.items():
        kind = KINDS.get(field)
        is_right = not kind or type(one) is kind or (one is None and kind is not bool) or (
            field == "resolved" and one is False)  # npm 6 lo escribía en los que vienen adentro de otro
        if not is_right or kind is list and any(type(name) is not str for name in one or ()):
            raise NotUnderstood()
    return entry


def npm_entry(path: str, value: object) -> Dict[str, object]:
    """La de ese lugar en la lista de npm. De una carpeta, él copia dos campos como los escribió su autor: la versión, que
    aquí no se usa, y lo que pide para desarrollar, que puede ser una lista vacía."""
    entry = table(value)
    if "node_modules/" not in path:
        entry = {field: one for field, one in entry.items() if (field, one) != ("devDependencies", []) and field != "version"}
    return checked(entry)


def optional_in(entry: Dict[str, object], name: str) -> object:
    """Si puede faltar, como lo dice peerDependenciesMeta en esa entrada o en ese package.json. Puede ser cualquier cosa."""
    details = entry.get("peerDependenciesMeta")
    detail = details.get(name) if isinstance(details, dict) else None
    return detail.get("optional") if isinstance(detail, dict) else None


def is_yes(value: object) -> bool:
    """Si JavaScript lo toma por sí, como hace npm: también [], {} y "false"."""
    return isinstance(value, (list, dict)) or bool(float(value) if isinstance(value, Number) else value)


def program_names(value: object, name: str) -> List[str]:
    """Los programas que pone el paquete `name` con ese «bin», como los lee npm: un texto es uno con su nombre, y de «x/node»,
    «x:node» o «node/.» queda node."""
    names = [name] if value and isinstance(value, str) else value if isinstance(value, (dict, list)) else ()
    parts = ([part for part in re.split(r"[/\\:]", one) if part not in ("", ".")] for one in names if isinstance(one, str))
    return [found[-1] for found in parts if found]


def program_files(value: object, name: str) -> Dict[str, str]:
    """Qué archivo es cada uno de esos programas. Para yarn 2 o más nuevo, una \\ también separa las carpetas."""
    pairs = {name: value} if isinstance(value, str) else value if isinstance(value, dict) else {}
    return {one: file.replace("\\", "/") for key, file in pairs.items() if isinstance(file, str) and file
            for one in program_names([key], "")}


def is_virtual(path: str) -> bool:
    """Si pasa por una carpeta que yarn 2 o más nuevo inventa. Con PnP, node va de ahí a otra: la que está tantas más arriba
    como diga la misma ruta."""
    path = path.casefold()  # en una Mac es la misma carpeta, y node pregunta cómo se llama en el disco
    return "virtual" in path and not {"__virtual__", "$$virtual"}.isdisjoint(os.path.normpath(path).split("/"))


def is_outside(path: str) -> bool:
    """Si esa ruta, de yarn 2 o más nuevo, sale de la carpeta donde se busca."""
    return (os.path.normpath(path) + "/").startswith(("/", "../")) or is_virtual(path)


def _goes_up(path: str) -> bool:
    """Si esa parte de una ruta puede sacarla de su carpeta."""
    return ".." in re.split(r"[\\/]", path)


def note_project(seen: Seen, folder: str, project: Dict[str, object]) -> None:
    seen.folders[folder] = None
    for group in GROUPS:
        seen.asked.setdefault(folder, {}).update((name, str(spec)) for name, spec in specs_in(project, group).items())


# --- npm ---


STEP = re.compile(r"(?:@[^/]+/)?[^/]+")


def name_at(place: str) -> str:
    """Con qué nombre se pide lo que hay en ese lugar: el último, con su scope."""
    return "".join(STEP.findall(place)[-1:])


def _npm_package(name: str, entry: Dict[str, object]) -> Node:
    if len(name) > MAX_NAME or not NAME.fullmatch(name):
        raise NotUnderstood()
    written, address = entry.get("version"), entry.get("resolved")
    if any(isinstance(one, str) and SCP.match(one.strip()) for one in (written, address)):
        raise NotUnderstood()
    if entry.get("link"):  # una carpeta del proyecto
        return Folder(address if isinstance(address, str) else "?")
    is_alias = isinstance(written, str) and written.startswith("npm:") and "resolved" not in entry
    if is_alias:  # como npm:string-width@4.2.3
        name, written = split_id(written[4:])
        if "npm:" in name + written:
            raise NotUnderstood()
    version = written if isinstance(written, str) and VERSION.fullmatch(written) else ""
    if "resolved" in entry:
        is_folder = isinstance(address, str) and understand(name, address).kind == "folder"
        return Folder(address) if is_folder else located(name, version, address)
    if version or not is_alias and (not isinstance(written, str) or not set(written) & set(":/")):
        return Package(name, version, "")
    return from_spec(name, written)


# --- la parte vieja de esa lista ---

# Lo que npm toma por un nombre y por una versión. Lo demás lo leería como una etiqueta o un archivo, o no lo usaría
OLD_NAME = re.compile(r"(?!(?:node_modules|favicon\.ico)\Z)(?:@[\w.!~*'()-]+/(?!\.)|(?![._-]))[\w.!~*'()-]+", re.A | re.I)
NUMBER, LABEL = r"(?:0|[1-9]\d{0,14})", r"(?:0|[1-9]\d*|\d*[a-z-][0-9a-z-]*)"
OLD_VERSION = re.compile(
    rf"(?!.{{257}}|.*\.(?:tgz|tar\.gz|tar)\Z){NUMBER}\.{NUMBER}\.{NUMBER}(?:-{LABEL}(?:\.{LABEL})*)?"
    r"(?:\+[0-9a-z-]+(?:\.[0-9a-z-]+)*)?", re.A | re.I)
OLD_ADDRESS = re.compile(r"(https?|git(?:\+(?:ssh|https?|file))?)://(?:[^\s@/?#\\]*@)?([\w.-]*)(?::(\d{1,5})(?=/))?"
                         r"([:/])([^\s?#\\]*)((?:[?#][^\s\\]*)?)", re.A)


def _old_kind(text: str) -> str:
    """Qué es esa dirección, si es de las que escribe npm: "file", "git" o "web"."""
    if text.startswith("file:"):
        return "" if re.search(r"[\0-\x1f\\%#?]|\s\Z|\Afile:/*~(?:/|\Z)", text) else "file"
    short, _, rest = text.partition(":")
    found = OLD_ADDRESS.fullmatch(f"git+ssh://{SITES[short]}/{rest}" if short in SITES else text)
    if not found or SCP.match(text) or int(found[3] or 0) > 65535 or bool(found[2]) == (found[1] == "git+file"):
        return ""
    scheme, host, port, mark, path, rest = found.groups()
    is_web, site = scheme.startswith("http"), host.lower()
    paths = NPM_SITES.get(site[4:] if site.startswith("www.") else site)
    if UPWARDS.search(path) or paths and not re.fullmatch(paths[is_web], path):
        return ""
    if is_web:
        return "web" if mark == "/" else ""
    if not re.fullmatch(r"[\w.~+%-]+(?:/[\w.~+%-]+)*(?:#[\w./+-]+)?", path + rest, re.A):
        return ""
    if paths and (port or "%" in path or ".." in path or site.startswith("www.")):  # en ellos, npm la vuelve a escribir
        return ""
    is_plain = mark == "/" or scheme == "git+ssh" and not re.match(r"\d+(?:/|\Z)", path)
    return "git" if is_plain else ""


def _npm_old_package(name: str, entry: Dict[str, object], is_used: bool) -> Node:
    """El de la parte vieja. Ahí npm toma la dirección de `version`, de `from` o de `resolved`, según cuáles haya: una puede
    esconder la otra. Solo se entiende lo que él escribió, donde no hay duda. `is_used`: si npm 7 en adelante lee esa parte."""
    written, address = str(entry.get("version") or ""), str(entry.get("resolved") or "")
    has_hash, is_asked, is_alias = bool(entry.get("integrity")), bool(entry.get("from")), written.startswith("npm:")
    real, version = split_id(written[4:]) if is_alias else (name, written)
    is_file = is_alias and re.fullmatch(r"[^@].*\.(?:tgz|tar\.gz|tar)", real, re.I)  # eso, npm no lo toma por un nombre
    if len(name) > MAX_NAME or is_file or not OLD_NAME.fullmatch(name) or not OLD_NAME.fullmatch(real):
        raise NotUnderstood()
    kind = _old_kind(address or written)
    if OLD_VERSION.fullmatch(version):
        # npm 4 y los de antes también escribían `from`, siempre con la dirección y sin huella
        if address and (not kind or has_hash and kind != "web") or is_asked and (has_hash or not address):
            raise NotUnderstood()
        return _npm_package(real, {"version": version, **({"resolved": address} if address else {})})
    if not written and not address and not is_asked:  # uno que no se instaló en esa Mac
        return Package(name, "", "")
    # Con una huella, npm pierde el commit y usa el último
    if not kind or address or is_asked and kind != "git" or has_hash and kind == "git" and is_used:
        raise NotUnderstood()
    return from_spec(name, written)


def _npm_finder(nodes: Dict[str, Node]) -> Callable[[str, str], Optional[Node]]:
    """Como busca npm: en el node_modules de quien lo pide, y después en los de más arriba."""
    def find(place: str, name: str) -> Optional[Node]:
        start = place
        while True:
            path = f"{place}/node_modules/{name}" if place else f"node_modules/{name}"
            if path in nodes and (place in ("", start) or place in nodes):  # en otra carpeta, npm no lo ve
                return nodes[path]
            if not place:
                return None
            above, is_inside, _ = place.rpartition("node_modules/")
            place = above.rstrip("/") if is_inside else place.rpartition("/")[0]

    return find


def read_npm(text: str, seen: Seen) -> Iterator[Node]:
    lock = table(parse_json(text))
    if "packages" not in lock and "dependencies" not in lock and "lockfileVersion" not in lock:
        raise NotUnderstood()
    seen.find = _npm_finder(seen.nodes)
    seen.is_old = not re.fullmatch(r"[2-9]|[1-9]\d+", str(lock.get("lockfileVersion")), re.A)
    entries, level = table_in(lock, "packages"), table_in(lock, "dependencies")  # la segunda es de antes de npm 7
    if lock.get("packages") == {} and level:  # npm no mira la segunda, y así no usa nada de la lista
        raise NotUnderstood()
    for path, value in entries.items():
        entry = npm_entry(path, value)
        for field in entry.keys() - FIELDS:
            seen.strange.setdefault(field, {})[path] = entry[field]
        for field, mark in EXTENDED.items():
            if not path and entry.get(field):
                seen.extended[field] = str(entry[field])
            elif entry.get(mark):
                seen.extended.setdefault(field, "")
        if "node_modules/" in path:
            node = _npm_package(str(entry.get("name") or path.rpartition("node_modules/")[2]), entry)
            seen.own_lists += bool(entry.get("hasShrinkwrap"))
            seen.note_npm(node, entry, bool(entry.get("inBundle")) and path.count("node_modules/") > 1)
            if not re.match("https?://", str(entry.get("resolved")), re.I):
                seen.bare.add(id(node))
            yield node
        else:  # el proyecto, o uno de su área de trabajo
            note_project(seen, path, entry)
            node = Folder(path)
        seen.nodes[path] = node
        if not entry.get("link"):
            seen.ask(path, entry)
        seen.runs.update([path] if entry.get("hasInstallScript") or seen.is_old else [])  # si es vieja, npm mira en cada paquete
        seen.inside += [(path.rpartition("node_modules/")[0].rstrip("/"), name_at(path))] if entry.get("inBundle") else []
        seen.inside += [(path, name) for name in entry.get("bundleDependencies") or ()]
    waiting = [("", level)]
    while waiting:
        above, level = waiting.pop()
        for name, value in level.items():
            entry = checked(value)
            place = f"{above}/node_modules/{name}" if above else f"node_modules/{name}"
            node = _npm_old_package(name, entry, not entries)
            yield node
            if not entries:
                seen.note_npm(node, entry, bool(above and entry.get("bundled")))
                seen.nodes[place] = node
                seen.runs.update([place] if seen.is_old else [])
                seen.inside += [(above, name)] if entry.get("bundled") else []
                seen.ask(place, {"dependencies": entry.get("requires")})
            waiting.append((place, table_in(entry, "dependencies")))
    seen.given = [("", name_at(path), node) for path, node in seen.nodes.items() if "node_modules/" in path]
    if any({"", ".", ".."} & set(path.partition("node_modules/")[2].split("/")) for path in seen.nodes if "node_modules/" in path):
        raise NotUnderstood()


# --- bun ---

JSONC = re.compile(r'"|,(?=\s*[\]}])|//[^\n]*|/\*')
STRING_END = re.compile(r'\\.|"', re.S)


def plain_json(text: str) -> str:
    """Sin los comentarios ni las comas que sobran al final de una lista."""
    parts: List[str] = []
    position = 0
    while True:
        found = JSONC.search(text, position)
        if not found:
            return "".join(parts) + text[position:]
        parts.append(text[position:found.start()])
        position = found.end()
        if found[0] == '"':
            end = next((end for end in STRING_END.finditer(text, position) if end[0] == '"'), None)
            if not end:
                raise NotUnderstood()
            position = end.end()
            parts.append(text[found.start():position])
        elif found[0] == "/*":
            position = text.find("*/", position) + 2
            if position < 2:
                raise NotUnderstood()


def _bun_finder(nodes: Dict[str, Node]) -> Callable[[str, str], Optional[Node]]:
    """En bun.lock, «a/b» es el b que usa a. Si no está, usa el de más arriba."""
    def find(place: str, name: str) -> Optional[Node]:
        steps = STEP.findall(place)
        while steps and "/".join([*steps, name]) not in nodes:
            steps.pop()
        return nodes.get("/".join([*steps, name]))

    return find


def _bun_table(value: object) -> Dict[str, object]:
    """Sin null: no se sabe si para bun es como si faltara."""
    entry = checked(value)
    if None in entry.values():
        raise NotUnderstood()
    return entry


def read_bun(text: str, seen: Seen) -> Iterator[Node]:
    lock = _bun_table(parse_json(plain_json(text)))
    if "packages" not in lock and "workspaces" not in lock:
        raise NotUnderstood()
    seen.find = _bun_finder(seen.nodes)
    for folder, value in table_in(lock, "workspaces").items():
        project = _bun_table(value)
        note_project(seen, folder, project)
        seen.places[folder] = str(project.get("name", "")) if folder else ""
    for key, entry in table_in(lock, "packages").items():
        kinds = [type(one) for one in entry] if isinstance(entry, list) else []
        if kinds[:1] != [str] or set(kinds) - {str, dict} or kinds.count(dict) > 1:
            raise NotUnderstood()
        name, spec = split_id(entry[0])
        if VERSION.fullmatch(spec) and kinds != [str, str, dict, str][:len(kinds)]:  # los del registro
            raise NotUnderstood()
        node = from_spec(name, spec)
        address = entry[1] if len(entry) > 1 else ""
        # Un paquete del registro dice de cuál, o su dirección
        if isinstance(node, Package) and node.version and address != "":
            is_public = isinstance(address, str) and PUBLIC_REGISTRY.fullmatch(address)
            node = node if is_public else located(name, spec, address)
        seen.nodes[key] = node
        seen.note_hash(node, entry[-1] if len(entry) > 3 else "")
        seen.ask(key, _bun_table(next((one for one in entry if isinstance(one, dict)), {})))
        if isinstance(node, Package) and any(isinstance(one, dict) and "binDir" in one for one in entry):
            seen.unnamed[node] = None
        yield node
    seen.given = [("", name_at(key), node) for key, node in seen.nodes.items()]


# --- pnpm ---

# Claves del primer nivel que lee alguna versión de pnpm, y que no son de las listas 9.x: la 12 toma «projects» por «importers»,
# y las otras son de las listas viejas. Las que no lee ninguna, como «bit», no cambian nada
NOT_IN_9 = {"projects", "dependencies", "devDependencies", "optionalDependencies", "specifiers", "__proto__"}
# Dónde dice cada tipo de `resolution` lo que pnpm descarga. Sin tipo es un paquete de un registro
PNPM_ADDRESS = {"": "tarball", "git": "repo", "directory": "directory", "binary": "url",
                "variations": r"(?:\d+\.)*variants\.-\.resolution\.(?:tarball|url)"}
PNPM_START = re.compile(r"https?://|file:")  # si no, pnpm puede completarla con la del registro
# //sitio/x.tgz sale de ese sitio, y no es una carpeta. En una clave o una referencia va sola o después del nombre
ANOTHER_SITE = re.compile(r"(?:\A|@)\s*[/\\]{2}")
PNPM_TYPE = re.compile(r"type|(?:\d+\.)*variants\.-\.resolution\.type")
NOTHING = re.compile(r"(?:~|null|false|[-+.\d].*)?", re.I | re.S)  # como tipo, para pnpm puede ser no decir nada


def _without_peers(key: str) -> str:
    """Sin los paréntesis del final, que dicen con qué se usa el paquete y pueden llevar otros dentro. Como en pnpm, si no
    cierran son parte de la clave."""
    inside = 0
    for end in range(len(key) if key.endswith(")") else 0, 0, -1):
        if key[end - 1] in "()":
            inside += 1 if key[end - 1] == ")" else -1
        elif not inside:
            return key[:end]
    return key


def _pnpm_packages(name: str, spec: str, fields: Dict[str, str], own: Dict[str, str]) -> Iterator[Node]:
    """Lo que descarga una entrada, según su `resolution`. La de un programa puede tener una dirección por sistema.
    Sin dirección, pnpm la arma con el nombre y la versión que dice la entrada. Tienen que ser los de la clave, que puede ser la
    dirección normal de esa versión en un registro."""
    version = spec if VERSION.fullmatch(spec) else ""
    kinds = {key: "" if NOTHING.fullmatch(text) else text for key, text in fields.items() if PNPM_TYPE.fullmatch(key)}
    kind = kinds.pop("type", "")
    inside = set(kinds.values()) if kind == "variations" else set()  # los de sus variantes
    is_known = kind in PNPM_ADDRESS
    places = [key for key in fields if is_known and key.rpartition(".")[2] in ("tarball", "url", "repo", "directory")]
    # Una dirección que pnpm no usa no puede tapar a la otra
    if inside & {"git", "directory", "variations"} or not all(re.fullmatch(PNPM_ADDRESS[kind], key) for key in places):
        raise NotUnderstood()
    addresses = [fields[key] for key in places]
    if not kind and not addresses:
        said, address = own.get("version", spec), re.sub("(?i)%2f", "/", spec)
        usual = f"/{name}/-/{name.rpartition('/')[2]}-{said}.tgz"
        if own.get("name", name) != name or said != spec and not (
                address.endswith(usual) and re.fullmatch(r"https?://[^?#\\]+", address)):
            raise NotUnderstood()
    if spec.startswith("file:") and fields and addresses != [spec[5:] if kind == "directory" else spec]:
        raise NotUnderstood()  # pnpm 11 usa lo que dice la clave, y pnpm 10 y 12 la dirección
    if kind == "directory":
        yield Folder(fields.get("directory") or spec)
    elif kind == "git":
        repo = fields.get("repo", "")  # esta se la pasa a git como está
        if re.match(r"[^/:]*:(?!//)[^/]*@", repo):  # git se conecta a lo que está antes de los dos puntos
            raise NotUnderstood()
        yield Package(name, version, "git", "", repository_of("git+" * (repo[:4] != "ssh:") + repo), fields.get("commit", ""))
    elif not kind and not addresses:
        yield from_spec(name, spec)
    else:
        yield from (located(name, version, address) for address in addresses)
        if not addresses or inside - PNPM_ADDRESS.keys():  # de una variante no se sabe cuál es su dirección
            said = [(key, origin_of(text, version)) for key, text in fields.items() if key.rpartition(".")[2] != "integrity"]
            yield Package(name, version, OTHER, origin=str(sorted(said)))


def _pnpm_node(nodes: Dict[str, Node], name: str, reference: str) -> Optional[Node]:
    """Lo que hay en la lista para «nombre: referencia». La referencia es una versión, o el nombre y la versión de otro."""
    text = _without_peers(reference)
    if text.startswith("link:"):
        return Folder(text)
    return nodes.get(f"{name}@{text}") or nodes.get(text.lstrip("/"))


PNPM_13 = re.compile(r'\{\s*"lockfileVersion": "13\.0"')


def _pnpm_documents(text: str) -> Tuple[str, str]:
    """El que dice qué pnpm pide el proyecto, si está, y el de sus paquetes, cortados como pnpm 11 y 12: el primero solo está
    si el texto empieza con «---». Cada uno queda en las mismas líneas."""
    first, main = "", text
    if text.startswith("---\n"):
        first, cut, main = text[4:].partition("\n---\n")
        if not cut:  # para ellos no hay lista
            raise NotUnderstood()
        first, main = "\n" + first, "\n" * (first.count("\n") + 3) + main
    if any("\n---\n" in f"\n{one}\n" for one in (first, main)):
        raise NotUnderstood()
    if PNPM_13.match(main.lstrip("\n")):
        raise NotUnderstood(why="está en un formato nuevo de pnpm (13.0), que todavía no se revisa")
    return first, main


def read_pnpm(text: str, seen: Seen) -> Iterator[Node]:
    first, main = _pnpm_documents(text.replace("\r\n", "\n"))
    tools = Seen(seen.name)  # lo que hay en el primero se descarga, pero el proyecto no usa nada de ahí
    tools.hashes, tools.missing, tools.users, tools.aliases = seen.hashes, seen.missing, seen.users, seen.aliases
    if first:
        yield from _read_pnpm_document(first, tools)
    yield from _read_pnpm_document(main, seen)
    seen.given += tools.given


# pnpm 12 lee cada sección sola, y una de más de 128 KB la corta en líneas con dos espacios justos y algo después, también un
# comentario. Así, lo que está dentro de un paquete puede ser otro si los paquetes tienen un solo espacio, si después de un
# comentario con dos hay más sangría, o si sigue una clave que empieza con un espacio raro, que para él es de la misma sección.
# pnpm no escribe ninguna de esas líneas
PNPM_12_CUT = re.compile(r"^(?: [^ ]|  #|[^\S \n])", re.M)


def _read_pnpm_document(text: str, seen: Seen) -> Iterator[Node]:
    cut = PNPM_12_CUT.search(text)
    if cut:
        raise NotUnderstood(text.count("\n", 0, cut.start()))
    # De cada clave, su `resolution`, y el nombre y la versión que dice
    entries: Dict[str, Dict[str, Tuple[Dict[str, str], Dict[str, str]]]] = {"packages": {}, "snapshots": {}}
    together: Dict[str, Tuple[Dict[str, str], Dict[str, str]]] = {}  # lo mismo, por paquete
    is_known = is_odd = is_old = False
    used: Dict[str, Dict[str, str]] = {}  # por carpeta, la referencia de cada paquete que pide
    needed: Dict[Tuple[str, str], None] = {}  # las que usan los paquetes de la lista
    for _, path, value in yaml_values(text):
        section, *rest = path
        is_odd = is_odd or section in NOT_IN_9
        if path == ("lockfileVersion",):
            is_known, is_old = bool(re.fullmatch(r"(?:9|6)\.\d", value)), value.startswith("6")
        elif section in ("packages", "snapshots"):
            depth = 3 if rest[1:2] in (["resolution"], ["dependencies"], ["optionalDependencies"]) else 2
            if len(rest) < depth and value not in ("", "{}") or "-" in rest[:depth]:  # hasta ahí son tablas
                raise NotUnderstood()
            if not rest:
                continue
            fields, own = entries[section].setdefault(rest[0], ({}, {}))
            field = rest[1] if len(rest) > 1 else ""
            # Lo que no está en packages, pnpm lo toma de snapshots, y con __proto__ lo que falta puede salir de otra parte
            if "__proto__" in rest or section == "snapshots" and field in ("resolution", "version") or (
                    field == "resolution" and value == "{}"):
                raise NotUnderstood()
            is_odd = is_odd or field == "id"
            if field in ("name", "version"):
                if len(rest) > 2:
                    raise NotUnderstood()
                own[field] = value
            if len(rest) < 3:
                continue
            if field == "resolution":
                # Un tipo que no es un texto, o un texto que no se lee: con algo escapado, o de varias líneas
                if "\\" in value or value == "…" or "type" in rest[2:-1]:
                    raise NotUnderstood()
                if rest[-1] in ("tarball", "url") and not PNPM_START.match(value):
                    raise NotUnderstood()
                key = ".".join(rest[2:])
                fields[f"{len(fields)}." * key.count(".") + key if key in fields else key] = value
            elif field in ("dependencies", "optionalDependencies") and len(rest) == 3:
                needed[(rest[2], value)] = None
                seen.users.setdefault(rest[2], split_id(rest[0].lstrip("/"))[0])
        elif section == "overrides" and len(rest) == 1:
            seen.overrides[rest[0]] = value
        elif section in GROUPS or section == "importers" and len(rest) == 4:  # con un solo proyecto, la 6 no dice importers
            folder, group, *one = rest if section == "importers" else (".", *path)
            if group in GROUPS and one[1:] in (["specifier"], ["version"]):
                there = seen.asked if one[1] == "specifier" else used
                there.setdefault("" if folder == "." else folder, {})[one[0]] = value
    if not is_known or is_odd and not is_old:  # de la 6 no se sabe cuáles son todas
        raise NotUnderstood()
    references = *(one for _, one in needed), *(one for names in used.values() for one in names.values())
    if any(map(ANOTHER_SITE.search, (*entries["packages"], *entries["snapshots"], *references))):
        raise NotUnderstood()
    for section in ("packages", "snapshots"):
        for key, entry in entries[section].items():
            if together.setdefault(_without_peers(key).lstrip("/"), entry) != entry and section == "packages":
                raise NotUnderstood()  # se vería una, y pnpm descargaría la otra
    for key, (fields, own) in together.items():
        for node in _pnpm_packages(*split_id(key), fields, own):
            seen.nodes.setdefault(key, node)
            seen.note_hash(node, fields.get("integrity"))
            yield node
    for name, reference in needed:
        if not _pnpm_node(seen.nodes, name, reference):
            spec = _without_peers(reference).lstrip("/")
            seen.missing.append((name, spec if VERSION.fullmatch(spec) or ":" in spec else "npm:" + spec))
    seen.find = lambda place, name: _pnpm_node(seen.nodes, name, used.get(place, {}).get(name, "?"))
    given = [("", name, _pnpm_node(seen.nodes, name, reference)) for name, reference in needed]
    for _, name, node in given:
        if isinstance(node, Package) and node.name != name:
            seen.aliases.setdefault(name, set()).add(node.name)
    given += [(folder, name, seen.find(folder, name)) for folder, names in used.items() for name in names]
    seen.given = [(folder, name, node) for folder, name, node in given if node]


# --- yarn ---

# En esta lista no hay lugares: dice qué se usa para cada «nombre@lo que se pide», y esas son las claves de `nodes`. Quien pide
# algo es una de ellas, o la ruta de una carpeta.
YARN_HEAD = re.compile(r"(?:#[^\n]*(?:\n|\Z))*")
YARN_REGISTRY = "https://registry.yarnpkg.com/"
Given = Dict[Tuple[str, str, Node], None]  # las partes de `given`, sin repetir


def yarn_format(text: str) -> int:
    """1, o el número que dice `__metadata` desde yarn 2. 0 si no se sabe."""
    text = text.replace("\r\n", "\n")
    said = re.findall(r"^#[^\S\n]*yarn[^\S\n]+lockfile[^\n]*", YARN_HEAD.match(text)[0], re.I | re.M)
    if said:
        return int(said == ["# yarn lockfile v1"])
    found = re.search(r"^__metadata:\n  version: ([2-9]|[1-9]\d{1,3})$", text, re.A | re.M)
    return int(found[1]) if found else 0


def _is_name(name: str) -> bool:
    return len(name) <= MAX_NAME and bool(NAME.fullmatch(name)) and ":" not in name and (
        not {".", ".."} & set(name.split("/")))


def _yarn_key(text: str) -> Tuple[str, str]:
    """El nombre y lo que se pide. Sin nombre si es solo una dirección."""
    name, at, spec = text[1:].partition("@")
    return (text[:1] + name, spec) if at and _is_name(text[:1] + name) else ("", text)


def _is_place(text: str) -> bool:
    """Si es una dirección o una carpeta."""
    kind = understand("", text).kind
    return kind in ("git", "web") or kind in ("folder", "archive") and bool(
        PREFIX.match(text) or re.match(r"\.{0,2}/|~/", text))


def _public(address: str) -> str:
    """En esta lista, el registro público también puede tener la dirección que le pone yarn."""
    return "https://registry.npmjs.org/" + address[len(YARN_REGISTRY):] if address.startswith(YARN_REGISTRY) else address


def _check_names(tables: Iterable[object]) -> None:
    if not all(_is_name(name) for one in tables if isinstance(one, dict) for name in one):
        raise NotUnderstood()


def _yarn_finder(seen: Seen, places: Dict[str, str]) -> Callable[[str, str], Optional[Node]]:
    """En `places` está con qué clave quedó lo que pide cada una de las demás de su entrada."""
    specs = {(ask.place, ask.name): ask.spec for ask in seen.asks}

    def find(place: str, name: str) -> Optional[Node]:
        spec = specs.get((places.get(place, place), name))
        return None if spec is None else seen.nodes.get(f"{name}@{spec}")

    return find


def read_yarn(text: str, seen: Seen) -> Iterator[Node]:
    text = text.replace("\r\n", "\n")
    number = yarn_format(text)
    if not number or not text.replace("\n", "").isprintable():  # para algunos lectores, otros signos también terminan la línea
        raise NotUnderstood()
    seen.format = number
    places: Dict[str, str] = {}
    given: Given = {}
    yield from (_read_yarn_1 if number == 1 else _read_berry)(text, seen, places, given)
    seen.given = list(given)
    seen.find = _yarn_finder(seen, places)


# --- yarn 1 ---

# npm corta las claves en las comas que están entre comillas, y yarn no. yarn sigue con la misma entrada después de una línea
# vacía, y npm no. Por eso solo vale lo que escribe yarn, que los dos leen igual.
WORD = r'(?:"[^"\\]*"|(?!true|false)[A-Za-z][^\s"\\:,\[\]]*)'
YARN_KEYS = re.compile(rf"{WORD}(?:, {WORD})*:")
YARN_PAIR = re.compile(rf"( *)({WORD}) ({WORD})")
YARN_FIELDS = ("name", "version", "uid", "resolved", "integrity", "registry")
YARN_TABLES = ("dependencies", "optionalDependencies", "permissions", "prebuiltVariants")


def _is_next(field: str, entry: Dict[str, object]) -> bool:
    """Si va después de los que ya tiene la entrada: yarn y npm los escriben siempre en ese orden."""
    order = (*YARN_FIELDS, *YARN_TABLES)
    return not entry or order.index(field) > order.index(next(reversed(entry)))


def _yarn_entries(text: str) -> Iterator[Tuple[int, List[str], Dict[str, object]]]:
    """Cada entrada: en qué línea empieza, sus claves y sus campos."""
    head = YARN_HEAD.match(text)[0]
    start, keys = 0, []
    entry: Dict[str, object] = {}
    inner: Optional[Dict[str, str]] = None
    for number, line in enumerate([*text[len(head):].split("\n"), ""], head.count("\n")):
        if not line:
            if keys:
                yield start, keys, entry
            keys, inner = [], None
            continue
        pair = YARN_PAIR.fullmatch(line) if len(line) <= MAX_LINE else None
        indent, field, value = (len(pair[1]), pair[2], pair[3].strip('"')) if pair else (0, line[2:-1], "")
        if pair and indent == 4 and inner is not None and field.strip('"') not in inner:
            inner[field.strip('"')] = value
        elif pair and indent == 2 and keys and field in YARN_FIELDS and _is_next(field, entry):
            entry[field], inner = value, None
        elif keys and field in YARN_TABLES and line == f"  {field}:" and _is_next(field, entry):
            entry[field] = inner = {}
        elif not keys and len(line) <= MAX_LINE and YARN_KEYS.fullmatch(line):
            start, keys, entry = number, [one.strip('"') for one in re.findall(WORD, line)], {}
        else:
            raise NotUnderstood(number)


def _yarn_address(text: str) -> Tuple[str, str]:
    """La dirección de «resolved», y la huella que yarn le pone al final. En una de git, eso es el commit."""
    text, sign, end = _public(text).partition("#")
    path = text.partition("?")[0]
    if re.fullmatch("[0-9a-f]{40}", end) and (ARCHIVE.search(path) or "/tar.gz/" in path):
        return text, "sha1-" + binascii.b2a_base64(bytes.fromhex(end), newline=False).decode()
    return text + sign + end, ""


def _yarn_node(name: str, version: str, address: str, spec: str) -> Node:
    """Lo que se instala. Sin dirección, lo que se pide."""
    kind = understand(name, address or spec).kind
    if address and kind not in ("folder", "archive", "git", "web"):  # npm instalaría lo que dice, como «npm:otro@1.0.0»
        raise NotUnderstood()
    if kind in ("folder", "workspace"):
        return Folder(address or spec)
    return located(name, version, address or spec) if address or kind != "registry" else Package(name, version, "")


def _yarn_entry(keys: List[str], entry: Dict[str, object], seen: Seen, given: Given) -> Iterator[Node]:
    said, written, resolved = (str(entry.get(field, "")) for field in ("name", "version", "resolved"))
    integrity = str(entry.get("integrity", ""))  # puede tener varias, con un espacio entre ellas
    if not written or integrity != " ".join(integrity.split()) or any(
            " " in str(entry.get(field, "")) for field in YARN_FIELDS if field != "integrity"):
        raise NotUnderstood()
    _check_names(entry.get(group) for group in ("dependencies", "optionalDependencies"))
    address, short_hash = _yarn_address(resolved)
    version, host = written if VERSION.fullmatch(written) else "", HOST.fullmatch(address)
    if not version and host and host[1].lower() == "registry.npmjs.org":  # ese siempre tiene una
        raise NotUnderstood()
    asked = {key: _yarn_key(key) for key in keys}
    names = {name for name, _ in asked.values()}
    made: Dict[Tuple[str, str], Node] = {}
    if len(asked) < len(keys) or any("," in key or key in seen.nodes for key in keys):
        raise NotUnderstood()
    if "prebuiltVariants" in entry:
        seen.strange.setdefault("prebuiltVariants", {})[keys[0]] = entry["prebuiltVariants"]
    # Con esto arma yarn 1 la carpeta de un paquete que ya descargó. Y con otro registro lee yarn.json y no package.json
    registry = str(entry.get("registry", "npm"))
    if registry != "npm" or any(map(_goes_up, (said, str(entry.get("uid", "")), resolved.partition("#")[2]))):
        seen.strange.setdefault("elsewhere", {}).update(dict.fromkeys(name for name in names if name))
    for key, (name, spec) in asked.items():
        if not name and not _is_place(key):  # un nombre solo: yarn 1 lo busca antes que «nombre@^1»
            raise NotUnderstood()
        name = name or said
        if not _is_name(name):
            raise NotUnderstood()
        wanted = understand(name, spec)
        real = _asked_name(name, spec)
        node = made.get((real, "" if address else spec))
        if node is None:
            node = _yarn_node(real, version, address, spec)
            if said and said not in names and isinstance(node, Package) and said != node.name and not node.listed:
                node = node._replace(listed=f"{said}@{version}" if version else said)  # yarn lo pone con ese nombre
            made[(real, "" if address else spec)] = node
            seen.note_hash(node, integrity or short_hash, address)
            if not address:
                seen.bare.add(id(node))
            yield node
        if address:
            seen.versions.setdefault(name, {}).setdefault(written, {})[node] = None
        elif wanted.kind == "registry":  # el gestor pregunta otra vez, y puede tomar otra versión
            seen.missing.append((name, spec))
        seen.nodes[key] = node
        given[("", name, node)] = None


def _read_yarn_1(text: str, seen: Seen, places: Dict[str, str], given: Given) -> Iterator[Node]:
    for start, keys, entry in _yarn_entries(text):
        try:
            yield from _yarn_entry(keys, entry, seen, given)
        except NotUnderstood as error:
            raise NotUnderstood(start) from error
        _note_asks(seen, keys, entry, places)


def _note_asks(seen: Seen, keys: Sequence[str], entry: Dict[str, object], places: Dict[str, str]) -> None:
    """Lo que pide una entrada, una sola vez aunque tenga varias claves."""
    node = seen.nodes[keys[0]]
    place = PREFIX.sub("", node.path, count=1) if isinstance(node, Folder) else keys[0]
    places.update((key, place) for key in keys if key != place)
    seen.ask(place, entry)


# --- yarn 2 o más nuevo ---

# yarn lee cualquier YAML, pero solo vale lo que escribe: con otra sangría, o sin las comillas que pone, cada lector ve algo
# distinto
LONG_KEY = re.compile(r'^\? ("[^"\\\n]{1023,}")\n:$', re.M)  # una clave de más de 1024 letras
PLAIN = r"""[^-?:,\][{}#&*!|>'"%@`\s](?: *[^,\][{}:#\s])*"""
BERRY_LINE = re.compile(rf'((?: {{2}}){{0,3}})({PLAIN}|"[^"\\]+"):(?: ({PLAIN}|"[^"\\]*"))?')
BERRY_TEXTS = ("version", "resolution", "checksum", "conditions", "languageName", "linkType")
BERRY_TABLES = ("dependencies", "peerDependencies", "bin")
BERRY_DETAILS = ("dependenciesMeta", "peerDependenciesMeta")
BERRY_FIRST = ("version", "resolution", "dependencies", "peerDependencies", *BERRY_DETAILS)  # después, los demás por su nombre
BUILTIN = re.compile(r"builtin<[^>]+>")


def _unquoted(word: str) -> str:
    """Una comilla que no está al principio es una letra más."""
    return word[1:-1] if word.startswith('"') else word


def _is_field(key: str, field: str, value: object) -> bool:
    """Si es un campo que yarn pone en esa entrada, con la forma que tiene."""
    if isinstance(value, str):
        return bool(value) and field in (BERRY_TEXTS if key != "__metadata" else ("version", "cacheKey"))
    tables = [value] if field in BERRY_TABLES else list(table(value).values()) if field in BERRY_DETAILS else []
    return bool(tables) and all(
        isinstance(one, dict) and one and all(isinstance(text, str) for text in one.values()) for one in tables)


def _berry_order(field: str) -> Tuple[int, str]:
    return (BERRY_FIRST.index(field) if field in BERRY_FIRST else len(BERRY_FIRST), field)


def _berry_entries(text: str) -> Dict[str, Dict[str, object]]:
    head = YARN_HEAD.match(text)[0]
    entries: Dict[str, Dict[str, object]] = {}
    inside: List[Dict[str, object]] = [entries]  # la tabla que está abierta en cada sangría
    for number, line in enumerate(LONG_KEY.sub(r"\n\1:", text[len(head):]).split("\n"), head.count("\n")):
        if not line:
            del inside[1:]
            continue
        found = BERRY_LINE.fullmatch(line) if len(line) <= MAX_LINE else None
        depth = len(found[1]) // 2 if found else len(inside)
        key = _unquoted(found[2]) if found else ""
        if depth >= len(inside) or key in inside[depth]:
            raise NotUnderstood(number)
        del inside[depth + 1:]
        if found[3]:
            inside[depth][key] = _unquoted(found[3])
        else:
            inside.append({})
            inside[depth][key] = inside[-1]
    for key, entry in entries.items():
        if not isinstance(entry, dict) or list(entry) != sorted(entry, key=_berry_order) or not all(
                _is_field(key, field, value) for field, value in entry.items()):
            raise NotUnderstood()
    return entries


def from_range(text: str) -> Tuple[str, str, Dict[str, str]]:
    """Lo que hay antes del «#», lo que hay después y las opciones que siguen a «::», como las separa yarn. Sin «#», lo
    segundo es igual a lo primero."""
    body, _, options = text.partition("::")
    pairs = parse_qsl(options, keep_blank_values=True)
    first, sign, second = body.partition("#")
    if len(dict(pairs)) < len(pairs):
        raise NotUnderstood()
    return unquote(first), unquote(second if sign else first), dict(pairs)


def _in_parent(path: str, options: Dict[str, str]) -> str:
    """La ruta desde la raíz. yarn la busca desde la carpeta de quien la pide."""
    parent = options.get("locator", "")[1:].partition("@")[2]  # lo que sigue al nombre, que puede ser de cualquier largo
    if not parent.startswith("workspace:") or os.path.isabs(path):
        return path
    return os.path.normpath(os.path.join(parent[len("workspace:"):], path))


def unpatched(text: str, patches: List[str]) -> Tuple[str, str]:
    """El nombre y la dirección del paquete que cambia un «patch:», y en `patches` los archivos del proyecto que lo cambian."""
    while True:  # termina: cada vez queda menos texto
        name, address = _yarn_key(text)
        if not name:
            raise NotUnderstood()
        if not address.startswith("patch:"):
            return name, address
        if "#" not in address.partition("::")[0]:
            raise NotUnderstood()
        text, paths, options = from_range(address[len("patch:"):])
        for path in (one.rpartition("!")[2] for one in paths.split("&") if one):
            is_old = "locator" not in options and path.startswith("~builtin")  # así marcaba yarn 2 los suyos
            if not BUILTIN.fullmatch(path[1:] if is_old else path):
                patches.append(path[2:] if path.startswith("~/") else _in_parent(path, options))


# Las formas que yarn descarga con git, además de las que terminan en .git
GIT_ADDRESS = re.compile(
    r"ssh:.*|git(?:\+[^:]+)?:.*|(?:github:|https://github\.com/)?(?!\.{1,2}/)[\w.-]+/(?!\.{1,2}\Z)[\w.-]+"
    r"|https://github\.com/[\w.-]+/[\w.-]+/tarball/.*", re.A)


# Las de yarn 1, además de las que ya dicen que son de git: de estos sitios, solo un repositorio
GIT_IN_YARN_1 = re.compile(
    r"(?:ssh|gist):|https?://(?:[^/@#]*@)?(?:github\.com|gitlab\.com|bitbucket\.(?:com|org))(?::\d*)?"
    r"/+[^/#?]+/+[^/#?]+/*(?:[?#]|\Z)", re.I)


def is_git_in_yarn_1(address: str) -> bool:
    return bool(GIT_IN_YARN_1.match(address.replace("\\", "/"))) or address.startswith(("http:", "https:")) and (
        address.endswith(".git") or ".git#" in address)


def is_git_in_newer(address: str) -> bool:
    plain = address.partition("#")[0]
    return bool(GIT_ADDRESS.fullmatch(plain)) or plain.endswith(".git") and plain.startswith(("http:", "https:", "git@"))


def _berry_node(name: str, version: str, address: str, seen: Seen) -> Node:
    """Lo que hay en la dirección de `resolution`."""
    kind, _, rest = address.partition(":")
    if is_git_in_newer(address):
        revision = address.partition("#")[2]
        only = revision[len("commit="):] if revision.startswith("commit=") and "&" not in revision else revision
        return Package(name, version, "git", "", repository_of("git+" * address.startswith("http") + address), only)
    if kind == "workspace":
        return Folder(rest)
    if kind in ("http", "https"):
        if "::" in address:
            raise NotUnderstood()
        return located(name, version, _public(address))
    if kind == "npm":
        there, _, options = from_range(rest)
        if not VERSION.fullmatch(there) or "#" in rest.partition("::")[0]:
            raise NotUnderstood()
        found = options.get("__archiveUrl")
        return Package(name, there, "") if found is None else located(name, there, _public(found))
    if kind in ("portal", "link", "file", "exec"):
        said, used, options = from_range(rest)
        if not used or said != used:
            raise NotUnderstood()
        path = _in_parent(used, options)
        if kind == "exec":
            seen.makers[path, name] = None
            return Package(name, version, MADE)
        is_archive = kind == "file" and re.search(r"\.(?:tar\.gz|tgz)\Z", rest.partition("::")[0])
        if is_archive:
            return Package(name, version, "archivo", origin=path)
        return Folder(path if kind == "file" else f"{kind}:{path}")  # de una que solo enlaza, yarn no corre nada
    if kind == "jsr" and VERSION.fullmatch(rest):
        return Package(*from_jsr(name, address), "")
    if kind == "virtual":  # yarn no los escribe
        raise NotUnderstood()
    return Package(name, version, OTHER, origin=origin_of(address, version))


def plain_spec(spec: str) -> str:
    """Como se escribe en package.json: «npm:^1» es «^1». La de un alias queda igual."""
    return spec[4:] if spec.startswith("npm:") and not {"@", "/"} & set(spec[4:]) else spec


def _berry_keys(text: str, number: int) -> Iterator[Tuple[str, str, str]]:
    """Cada clave de una entrada, con su nombre y lo que se pide. `number` es la versión de la lista."""
    for one in text.split(", "):
        name, spec = _yarn_key(one)
        if not name or "," in one or one != one.strip():
            raise NotUnderstood()
        # yarn 4 completa las que no dicen «npm:», pero solo en una lista de esa versión o de una anterior
        if number > 6 and not spec.startswith("npm:") and understand(name, spec).kind == "registry":
            raise NotUnderstood()
        yield f"{name}@{plain_spec(spec)}", name, plain_spec(spec)


def _asked_name(name: str, spec: str) -> str:
    """El paquete que se pide así: el de un alias, el que cambia un «patch:» o el de una dirección del registro."""
    if spec.startswith("patch:"):
        with contextlib.suppress(NotUnderstood):
            name, spec = unpatched(f"{name}@{spec}", [])
    wanted = understand(*from_jsr(name, spec)) if spec.startswith("jsr:") else understand(name, plain_spec(spec))
    return located(name, "", spec).name if wanted.kind == "web" else wanted.name if wanted.kind == "registry" else name


def _as_asked(node: Node, name: str, version: str) -> Node:
    """Con lo que dice la lista, si lo que se instala es otra cosa."""
    if isinstance(node, Folder):
        return node
    is_same = (node.name, node.version or version) == (name, version)
    return node._replace(listed="" if is_same else node.listed or f"{name}@{version}")


def _berry_asks(entry: Dict[str, object]) -> Dict[str, object]:
    """Lo que pide una entrada, como estaría en su package.json."""
    details = table_in(entry, "peerDependenciesMeta")
    found: Dict[str, object] = {
        group: {name: plain_spec(str(spec)) for name, spec in table_in(entry, group).items()}
        for group in ("dependencies", "peerDependencies")}
    _check_names((*found.values(), details))
    return {**found, "bin": entry.get("bin"), "peerDependenciesMeta": {
        name: {"optional": table(one).get("optional") == "true"} for name, one in details.items()}}


def _read_berry(text: str, seen: Seen, places: Dict[str, str], given: Given) -> Iterator[Node]:
    entries, number = _berry_entries(text), yarn_format(text)
    cache_key = entries.pop("__metadata").get("cacheKey", "")
    resolutions = {entry.get("resolution"): entry.get("version") for entry in entries.values()}
    if len(resolutions) < len(entries) or None in resolutions or None in resolutions.values():
        raise NotUnderstood()
    for text, entry in entries.items():
        version = str(entry["version"])
        patches: List[str] = []
        name, address = unpatched(str(entry["resolution"]), patches)
        node = _berry_node(name, version if VERSION.fullmatch(version) else "", address, seen)
        if patches:
            seen.strange.setdefault("patched", {})[f"{name}@{version}"] = "\n".join(patches)
        is_project = address.startswith("workspace:")
        made: Dict[str, Node] = {}
        keys = []
        for key, name, spec in _berry_keys(text, number):
            if key in seen.nodes:
                raise NotUnderstood()
            real = _asked_name(name, spec)
            if real not in made:
                made[real] = _as_asked(node, real, version)
                if not is_project:
                    yield made[real]
            seen.nodes[key] = made[real]
            asked, _, who = key.partition("::locator=")
            if who:
                seen.bound.setdefault(asked, {})[_yarn_key(unquote(who))[1]] = made[real]
            keys.append(key)
            if spec != "workspace:.":  # la raíz no es un paquete para nadie
                given[("", name, made[real])] = None
        asks = _berry_asks(entry)
        # yarn corre el archivo que dice aquí, sin mirar si es el del paquete
        outside = [f"{one} → {file}" for one, file in program_files(asks["bin"], name).items() if is_outside(file)]
        if outside:
            seen.strange.setdefault("outside", {}).update(dict.fromkeys(outside))
        if _goes_up(f"{cache_key}/{entry.get('checksum', '')}"):  # queda en el nombre del archivo que busca
            seen.strange.setdefault("elsewhere", {})[name] = None
        if is_project:
            folder = "" if os.path.normpath(node.path) == "." else node.path
            note_project(seen, folder, asks)
            seen.ask(folder, asks)
            places.update((key, folder) for key in keys)
        else:
            _note_asks(seen, keys, asks, places)


READERS = {
    "pnpm-lock.yaml": read_pnpm, "bun.lock": read_bun, YARN_LOCK: read_yarn, **dict.fromkeys(NPM_LOCKS, read_npm)}


def _check_size(text: str, name: str = "") -> None:
    """En un YAML cada línea es un dato, y ocupa más. En yarn.lock también cada clave, y puede haber muchas en una línea."""
    is_yaml, more = name in (*PNPM_LOCKS, YARN_LOCK), text.count(",") if name == YARN_LOCK else 0
    if (4 * (text.count("\n") + more) if is_yaml else sum(map(text.count, ',{["\n'))) > MAX_SIGNS:
        raise Limit("tiene demasiados datos para una lista normal, y no se leyó")


def nodes_in(name: str, content: bytes, seen: Seen) -> Iterator[Node]:
    """Lo que trae el contenido de una lista con ese nombre. Problem si no se entiende. En `seen` deja lo demás que dice."""
    if name in UNREADABLE:
        raise Problem(UNREADABLE[name])
    if name == "pnpm-lock.yaml" and re.match(rb"\xef\xbb\xbf(?s:.*)\n [^ ]", content):
        raise NotUnderstood()  # con la marca, la primera clave también queda un espacio adentro
    text = text_of(content)
    if all(mark in text for mark in MARKS):  # npm las busca también adentro de un texto, y lee otra lista
        raise NotUnderstood(why="tiene marcas de un conflicto de git")
    _check_size(text, name in PNPM_LOCKS)
    yield from READERS[name](text, seen)


def installed(folder: str) -> Dict[str, str]:
    """Dónde está cada paquete, por su nombre, según la lista que npm deja en node_modules. npm le cree a ella, y no a cada
    package.json, si no es más vieja que las carpetas."""
    content = read_file(os.path.join(folder, INSTALLED), MAX_LOCK).content
    text = text_of(content or b"{}")
    _check_size(text)
    # Si no dice el nombre, es el de la carpeta
    return {str(npm_entry(path, entry).get("name") or name_at(path)): path
            for path, entry in table_in(table(parse_json(text)), "packages").items()}


def _check_yarn(manager: str, content: bytes, text: str) -> None:
    """Lo que cada gestor entiende de un yarn.lock."""
    if content.startswith(b"\xef\xbb\xbf"):  # yarn no escribe esa marca, y con ella npm no usa la lista como es
        raise NotUnderstood()
    if manager == "bun" and b"\r\n" in content:
        raise NotUnderstood(why="tiene los finales de línea de Windows, y no se sabe cómo la lee bun")
    if manager != "yarn" and yarn_format(text) > 1:
        list(read_yarn(text, Seen(YARN_LOCK)))  # si también tiene entradas de yarn 1, npm las usa: no se entiende
        raise Newer(f"es de yarn 2 o más nuevo (con {manager} no se revisa)")


def read_group(manager: str, root: str, names: Sequence[str], lists: Optional[List[Seen]] = None) -> Optional[List[Package]]:
    """Los paquetes de las listas que haya con esos nombres, sin repetir. None si no hay ninguna, y Problem si no se
    entienden. En `lists` deja lo demás que dice cada una."""
    found: Dict[Package, None] = {}
    is_there = False
    for name in names:
        seen = Seen(name)
        try:
            content = read_file(os.path.join(root, name), MAX_LOCK).content
            if content is None:
                continue
            if name in UNREADABLE:
                raise Problem(UNREADABLE[name])
            if manager == "yarn" and not content.strip():  # para yarn es como si no estuviera, y él mismo la escribe así
                continue
            is_there = True
            text = text_of(content)
            if all(mark in text for mark in MARKS):  # npm las busca también adentro de un texto, y lee otra lista
                raise NotUnderstood(why="tiene marcas de un conflicto de git")
            _check_size(text, name)
            if name == YARN_LOCK:
                _check_yarn(manager, content, text)
            for node in READERS[name](text, seen):
                if isinstance(node, Folder):
                    seen.folders[node.path] = None
                else:
                    found[node] = None
            if len(found) > MAX_PACKAGES:
                raise Limit(f"tiene más de {MAX_PACKAGES} paquetes, y no se revisaron")
        except Problem as problem:
            raise Problem(f"{name}: {problem}") from problem
        if lists is not None:
            lists.append(seen)
    return list(found) if is_there else None


def read_lock(manager: str, root: str, lists: Optional[List[Seen]] = None) -> Optional[List[Package]]:
    """Los paquetes de la lista que usa el gestor."""
    for names in LOCKS[manager]:
        found: Dict[Package, None] = {}
        is_there = False
        for name in names:
            seen = Seen(name)
            try:
                content = read_file(os.path.join(root, name), MAX_LOCK).content
                if content is None:
                    continue
                is_there = True
                for node in nodes_in(name, content, seen):
                    if isinstance(node, Folder):
                        seen.folders[node.path] = None
                    else:
                        found[node] = None
            except Problem as problem:
                raise Problem(f"{name}: {problem}") from problem
            if len(found) > MAX_PACKAGES:
                raise Problem(f"{name}: tiene más de {MAX_PACKAGES} paquetes, y no se revisaron")
            if lists is not None:
                lists.append(seen)
        if is_there:
            return list(found)
    return None


def taken_from_yarn(own: Seen, yarn: Seen) -> List[Tuple[str, Node]]:
    """Lo que npm saca de yarn.lock para los paquetes que en su lista no tienen dirección: con qué nombre los busca, y qué
    encuentra. Solo toma el que dice la misma versión. El que sale igual del registro público no está."""
    wanted: Dict[Tuple[str, str], Set[Node]] = {}  # lo que cree la lista de npm que es cada uno
    for place, node in own.nodes.items():
        if isinstance(node, Package) and id(node) in own.unplaced:
            wanted.setdefault((name_at(place), node.version), set()).add(Package(node.name, node.version, ""))
    found: Dict[Tuple[str, Node], None] = {}
    for (name, version), said in wanted.items():
        there = yarn.versions.get(name, {})
        for one in there.get(version, ()) if version else (node for nodes in there.values() for node in nodes):
            if {one} != said:
                found[name, one] = None
    return list(found)
