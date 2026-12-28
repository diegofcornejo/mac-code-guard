"""Qué yarn corre en una carpeta, dónde corre la orden y qué archivos lee.

yarn 1 y los más nuevos son dos programas: ni leen los mismos archivos ni entienden las mismas opciones. Cuál corre lo decide
casi siempre el proyecto, que puede ser de un atacante. Se sabe leyendo archivos: `yarn --version` ya correría código suyo.

«No se sabe» es una respuesta, con su motivo, y vale por un yarn que no espera y que corre todos los scripts. Lo mismo el que
trae el proyecto: su nombre dice una versión, y adentro puede haber cualquier cosa.
"""
import os
import re
import sys
from typing import Dict, Iterable, Iterator, List, NamedTuple, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from config_readers import (  # noqa: E402
    Document, Limit, NotUnderstood, Problem, dashed, parse, read_file, read_json, text_of,
)
from in_force import NPMRC, ODD, Source, read_source, without_secret  # noqa: E402
from workspaces import (  # noqa: E402
    MANIFEST, YARN_JSON, YARN_METADATA, expand, find_project, has_file, is_closed, members, read_manifest, upwards,
    workspace_patterns,
)
from yaml_text import yaml_values  # noqa: E402

MAX_VALUES = 10_000  # de un .yarnrc.yml. Uno normal no llega a 100
MINIMUM = (4, 10)  # la primera que puede esperar

SYSTEM = "/etc"
YARNRC, YARNRC_YML = ".yarnrc", ".yarnrc.yml"
INTEGRITY = ".yarn-integrity"  # donde yarn 1 anota, en node_modules, lo que construyeron los scripts
RC_NAMES = {"npm": NPMRC, "yarnrc": YARNRC}  # los de yarn 1, por cómo se leen

VERSION = re.compile(r"(\d{1,6})\.(\d{1,6})\.\d{1,6}(-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?", re.A)
RANGE = re.compile(r"[\w.+^~<>=| *-]+", re.A)  # una versión, un rango o una etiqueta
FILE_NAME = re.compile(r"yarn-(\d.*)\.[cm]?js")
COREPACK_ENV = ".corepack.env"
COREPACK = re.compile(r"/corepack/dist/[^/]+$")
HOMEBREW = re.compile(r"(/.*)?/Cellar/yarn/")  # su yarn corre con PREFIX, la carpeta de Homebrew
IN_MODULES = re.compile(r"/node_modules/(?:@[^/]*/)?[^@/][^/]*$")  # las carpetas que corepack no mira
OTHER_YARN = ("init", "dlx")  # si el proyecto no pide un yarn, para estas órdenes corepack usa otro
SECRET = re.compile("auth|token|password|secret|ident|username", re.I)

# Las opciones que un .yarnrc le agrega a la orden: «--nombre» o «--orden.nombre»
ADDED = re.compile(r"--(?:[^.]+\.)?(.*)")
GLOBAL_FOLDER = "global-folder"
LINKS = "link-folder"  # la de los paquetes que se enlazaron con «yarn link»
# Las de yarn 1 que se llevan la palabra que sigue
WITH_VALUE = frozenset("--" + name for name in (
    "use-yarnrc", "prod", "production", LINKS, GLOBAL_FOLDER, "modules-folder", "preferred-cache-folder",
    "cache-folder", "mutex", "emoji", "cwd", "proxy", "https-proxy", "registry", "network-concurrency", "network-timeout",
    "scripts-prepend-node-path", "otp",
))
GLOBAL = ("global", "create")  # las órdenes que en yarn 1 instalan en la carpeta de lo global
BRINGS_YARN = re.compile(r"--install\b|-\w*[i2]")  # con -i, --install o -2, `yarn init` baja otro yarn y le pasa la orden
ONLY_HERE = ("info", "list", "focus")  # lo que con `yarn workspaces` no corre en cada carpeta

FLAGS = {"true": True, "1": True, "false": False, "0": False}


class Yarn(NamedTuple):
    major: int  # 0 si no se sabe
    minor: int = 0
    is_own: bool = False  # si lo trae el proyecto. La versión es entonces la que dice su nombre
    why: str = ""  # por qué no se sabe
    plugins: str = ""  # quién le agrega código que corre antes que la orden, si no es la persona

    @property
    def is_trusted(self) -> bool:
        return bool(self.major) and not self.is_own and not self.plugins

    @property
    def can_wait(self) -> bool:
        return self.is_trusted and self[:2] >= MINIMUM


# --- Los archivos ---


def shown_path(path: str, home: str) -> str:
    return "~" + path[len(home):] if path.startswith(home + "/") else path


def is_same(one: str, other: str) -> bool:
    """En esta Mac, A/b y a/b son la misma carpeta."""
    try:
        return os.path.samefile(one, other)
    except OSError:
        return one == other


def is_inside(path: str, folder: str) -> bool:
    return any(is_same(place, folder) for place in upwards(path))


def linked_at(root: str) -> str:
    """Con qué se sabe si yarn 1 volvió a enlazar lo que hay en node_modules: entonces escribe de nuevo ese archivo. "" si no
    está."""
    try:
        info = os.lstat(os.path.join(root, "node_modules", INTEGRITY))
    except OSError:
        return ""
    return f"{info.st_ino}-{info.st_mtime_ns}"


def variable(name: str) -> Optional[str]:
    """Una de yarn 2 o más nuevo, que no mira las mayúsculas y donde gana la última. Vacía también cuenta."""
    return next((value for key, value in reversed(list(os.environ.items())) if key.lower() == name), None)


def rc_name() -> str:
    """Cómo se llama .yarnrc.yml para yarn 2 o más nuevo. Si esa variable está más de una vez, cuenta la primera."""
    return next((value for key, value in os.environ.items() if key.lower() == "yarn_rc_filename"), "") or YARNRC_YML


def _option_name(path: Sequence[str]) -> str:
    """Con qué nombre queda: el registro y los scopes, como en npm, y lo demás como plugins.-.path."""
    first, *rest = path
    if first == "npmScopes" and rest:
        scope, *rest = rest
        first, *rest = rest or [""]
        name = f"@{scope}:"
    else:
        name = ""
    return name + ".".join(("registry" if first == "npmRegistryServer" else dashed(first), *rest))


def _yml_options(text: str, is_person: bool) -> Dict[str, str]:
    """Lo que dice un .yarnrc.yml. Una lista queda como las de .npmrc: «[]» y sus elementos, uno por línea. `is_person` es si es
    el de la carpeta personal."""
    options: Dict[str, str] = {}
    lists: Dict[str, List[str]] = {}
    scopes: Dict[str, None] = {}
    empty, filled = [], set()  # de npmScopes. De una tabla sale también un valor vacío, además de lo que tiene adentro
    nothing = ("{}", "", "null", "~") if is_person else ("{}",)
    for number, (_, path, value) in enumerate(yaml_values(text)):
        if number == MAX_VALUES:
            raise Limit("tiene demasiadas opciones")
        if "onConflict" in path:  # cambia cómo se junta con los demás archivos
            raise NotUnderstood()
        if path[0] == "registry":  # es de yarn 1: los más nuevos no la conocen, y se confundiría con la suya
            continue
        # yarn reemplaza ${…}. Con comillas queda lo que yaml_values no sabe decir, y «…» es un texto de varias líneas
        value = ODD if "${" in value or value[:1] == '"' or value == "…" else value
        name = _option_name(path[:-1] if path[-1] == "-" else path)
        if path[0] == "npmScopes" and len(path) > 1:
            scopes["@" + path[1]] = None
        if path[0] == "npmScopes":
            filled.add(path[:-1])
            if len(path) < 3 and value not in nothing:
                empty.append(path)
        if "-" in path:
            lists.setdefault(name, ["[]"]).append(value)
        elif name in options:
            raise NotUnderstood()
        else:
            options[name] = value
    options.update((name, "\n".join(values)) for name, values in lists.items())
    if set(empty) - filled:  # puede quitar lo que dicen los archivos de más lejos
        raise NotUnderstood()
    if scopes:
        options["npm-scopes"] = "\n".join(scopes)
    return options


def without_secrets(options: Dict[str, str]) -> Dict[str, str]:
    return {name: without_secret(value) if SECRET.search(re.split("[:.]", name)[-1]) else value
            for name, value in options.items()}


def read_settings(part: str, path: str, home: str) -> Optional[Source]:
    """Lo que dice un archivo de npm («npm»), de yarn 1 («yarnrc») o de yarn 2 o más nuevo («yarn»). None si no existe."""
    shown = shown_path(path, home)
    if part == "npm":
        source = read_source(part, path, shown)
        return source and source._replace(options=without_secrets(source.options))
    try:
        content = read_file(path).content
        if content is None:
            return None
        found = parse(part, Document(content)).found  # el mismo lector que usan la instalación y la vigilancia
        text, is_person = text_of(content).replace("\r\n", "\n"), is_same(os.path.dirname(path), home)
        options = _yml_options(text, is_person) if part == "yarn" else {
            name: ODD if entry.value is None else entry.value for name, entry in found.items()}
    except Problem as problem:
        return Source(shown, part, {}, problem, path)
    return Source(shown, part, without_secrets(options), path=path)


def added_options(source: Source) -> Dict[str, str]:
    """Las opciones que ese archivo le agrega a la orden en yarn 1. Una que yarn no conoce le pasa también su valor, que
    puede ser otra opción."""
    found: Dict[str, str] = {}
    for name, value in source.options.items():
        option = ADDED.fullmatch(name)
        if option and value != "false":
            for one in (option[1], *([value.lstrip("-")] if value.startswith("-") else [])):
                another, equal, inside = one.partition("=")
                found[another] = inside if equal else value
    return found


# --- Qué yarn corre ---


class Where(NamedTuple):
    """Desde dónde se corre yarn, y qué se escribió."""

    folder: str
    home: str
    path: Sequence[str]  # las carpetas del PATH
    words: Sequence[str]  # lo que va después de yarn
    program: str  # corepack si la orden es `corepack yarn`, y corepack@4.12.0 si es `corepack yarn@4.12.0`
    seen: Dict[Tuple[str, str], Optional[Source]]  # los archivos que ya se leyeron

    def read(self, part: str, path: str) -> Optional[Source]:
        if (part, path) not in self.seen:
            self.seen[part, path] = read_settings(part, path, self.home)
        return self.seen[part, path]

    def find(self, name: str) -> str:
        """El programa con ese nombre, "" si no está."""
        files = (os.path.join(self.folder, place, name) for place in self.path)  # una vacía es la carpeta donde se corre
        return next((os.path.normpath(file) for file in files if os.path.isfile(file) and os.access(file, os.X_OK)), "")

    def find_yarn(self) -> str:
        return self.find(self.program.partition("@")[0]) or self.find("corepack")

    def is_home(self, folder: str) -> bool:
        return is_same(folder, self.home)

    def is_of_project(self, file: str) -> bool:
        root = find_project("yarn", self.folder).root or self.folder
        places = [os.path.join(place, "node_modules") for place in upwards(self.folder) if not self.is_home(place)]
        if not is_inside(self.home, root):
            places.append(root)
        return any(is_inside(one, place) for one in (file, os.path.realpath(file)) for place in places)

    def shown(self, path: str) -> str:
        return shown_path(path, self.home)


def _version(text: str, why: str) -> Yarn:
    """La que dice ese texto. Si no es una, `why` es el motivo."""
    found = VERSION.fullmatch(text)
    if not found:
        return Yarn(0, why=why)
    major, minor = int(found[1]), int(found[2])
    if not major or major > 1 and found[3]:
        return Yarn(0, why=f"yarn {major}.{minor} es " + ("una versión de prueba" if major else "demasiado viejo"))
    return Yarn(major, minor)


def _installed(real: str) -> str:
    """La versión que dice el package.json de ese yarn, "" si no se sabe. El de Homebrew está en libexec."""
    above = os.path.dirname(os.path.dirname(real))
    for place in (os.path.dirname(real), above, os.path.join(above, "libexec")):
        manifest = _manifest_or_empty(place)
        if manifest:
            version, is_yarn = manifest.get("version"), manifest.get("name") in ("yarn", "@yarnpkg/cli-dist")
            return version if is_yarn and isinstance(version, str) else ""
    return ""


def _manifest_or_empty(folder: str) -> Dict[str, object]:
    try:
        return read_manifest(folder)
    except Problem:
        return {}


def _started(where: Where) -> Yarn:
    """El que abre la orden, antes de que un archivo de yarn elija otro."""
    file = where.find_yarn()
    if not file:
        return Yarn(0, why="no se encontró yarn")
    for one in filter(None, (file, where.find("node"))):  # yarn empieza con «#!/usr/bin/env node»
        if where.is_of_project(one):
            return Yarn(0, is_own=True, why=f"{where.shown(one)} es del proyecto")
    real, asked = os.path.realpath(file), where.program.partition("@")[2]
    if asked:
        return _in_range(asked)
    if COREPACK.search(real):
        return _by_corepack(where, os.path.dirname(os.path.dirname(real)))
    return _version(_installed(real), f"no se sabe qué versión es {where.shown(file)}")


def _in_range(asked: str) -> Yarn:
    """El que se le pide a corepack en la orden, que les gana a los archivos. De un rango se sabe el más bajo, si todos son de
    la misma versión grande."""
    if VERSION.fullmatch(asked):
        return _version(asked, "")
    from specs import lowest  # noqa: PLC0415  (tarda en cargar, y casi nadie lo escribe)
    return Yarn(*(lowest(asked) or (0, 0)), why="corepack elige el más nuevo" if asked == "*" else f"yarn@{asked} no dice cuál")


def _wanted(folder: str) -> List[Tuple[str, str]]:
    """El gestor y la versión que dicen «packageManager» y «devEngines», en ese orden. Vacíos si no dicen uno."""
    manifest: Dict[str, object] = {}
    for place in upwards(folder):
        path = os.path.join(place, MANIFEST)
        if not IN_MODULES.search(place) and (os.path.isfile(path) or is_closed(path)):
            manifest = read_manifest(place)
            if manifest.get("packageManager"):  # si ninguno lo tiene, cuenta el de más arriba
                break
    engines, asked = manifest.get("devEngines"), manifest.get("packageManager") or ""
    engine = engines.get("packageManager") if isinstance(engines, dict) else None
    engine = engine if isinstance(engine, dict) and engine.get("version") else {"name": "", "version": ""}
    name, _, version = str(asked).partition("@")
    return [(name, version), (str(engine.get("name")), str(engine["version"]))]


def wanted_by_project(folder: str) -> Tuple[str, str]:
    """El gestor que instala `corepack up`, y de qué versión parte. Vacíos si no pide uno. Lanza Problem si no se entiende."""
    from specs import lowest  # noqa: PLC0415
    (name, version), engine = _wanted(folder)
    low = lowest(engine[1])
    # Cuál de los dos cuenta depende de la versión de corepack
    if engine[0] and name and (name != engine[0] or low and (lowest(version) or (0,))[0] != low[0]):
        name = "?"
    elif engine[0]:
        name, version = engine
    if name not in ("", "npm", "pnpm", "yarn"):
        raise Problem("pide un gestor que no se entiende")
    return name, version


def version_by_corepack(manager: str, folder: str, home: str) -> str:
    """La que corre corepack si la orden no dice cuál: la que pide el proyecto o, si no, la última que descargó. "?" si no se
    sabe."""
    try:
        asked, engine = _wanted(folder)
        wanted = next((one for one in (asked, engine) if one[0]), ("", ""))
        known = read_json(_last_downloaded(home)) if wanted[0] != manager else None
    except Problem:
        return "?"
    version = known.get(manager) if isinstance(known, dict) else wanted[1] if wanted[0] == manager else ""
    return version if isinstance(version, str) and RANGE.fullmatch(version) else "?"


def _by_corepack(where: Where, corepack: str) -> Yarn:
    """El que elige el corepack de esa carpeta: el que pide el proyecto o, si no pide uno, el de siempre."""
    env_name = os.environ.get("COREPACK_ENV_FILE", COREPACK_ENV)
    is_reading = os.environ.get("COREPACK_ENABLE_PROJECT_SPEC") != "0"
    manifest: Dict[str, object] = {}
    shown = ""
    for place in upwards(where.folder):
        if IN_MODULES.search(place):
            continue
        env, path = os.path.join(place, env_name), os.path.join(place, MANIFEST)
        if env_name != "0" and os.path.lexists(env):  # le cambia las variables a corepack
            return Yarn(0, is_own=not where.is_home(place), why=f"{where.shown(env)} puede hacer que corepack use otro")
        if not is_reading or not (os.path.isfile(path) or is_closed(path)):
            continue
        shown = where.shown(path)
        try:
            manifest = read_manifest(place)
        except Problem as problem:
            return Yarn(0, why=f"{shown} {problem}")
        if manifest.get("packageManager"):  # si ninguno lo tiene, cuenta el de más arriba
            break
    return _asked_by(manifest, shown, corepack) or _usual_of_corepack(where)


def _asked_by(manifest: Dict[str, object], shown: str, corepack: str) -> Optional[Yarn]:
    """El que pide ese package.json. None si corepack usa el de siempre."""
    inexact = Yarn(0, why=f"{shown} no pide una versión exacta")
    engines = manifest.get("devEngines")
    engine = engines.get("packageManager") if isinstance(engines, dict) else None
    if "packageManager" in manifest:
        asked = manifest["packageManager"]
        if not asked or not isinstance(asked, str):
            return inexact
        name, _, version = asked.partition("@")
    elif engine is None:
        return None
    else:
        reader = VERSION.fullmatch(str(_manifest_or_empty(corepack).get("version")))
        if reader and (int(reader[1]), int(reader[2])) < (0, 32):  # no lee devEngines
            return None
        if not reader or not isinstance(engine, dict):
            return inexact
        name, version = str(engine.get("name")), str(engine.get("version"))
    if name != "yarn":
        return None if os.environ.get("COREPACK_ENABLE_STRICT") == "0" else Yarn(0, why=f"{shown} pide otro gestor")
    if "://" in version and os.environ.get("COREPACK_ENABLE_UNSAFE_CUSTOM_URLS") == "1":
        return Yarn(0, is_own=True, why=f"{shown} pide el de una dirección")
    return _version(version, inexact.why)


def _last_downloaded(home: str) -> str:
    """Dónde anota corepack la última versión que descargó de cada gestor."""
    cache = os.environ.get("XDG_CACHE_HOME", os.path.join(home, ".cache"))
    return os.path.join(os.environ.get("COREPACK_HOME", os.path.join(cache, "node", "corepack")), "lastKnownGood.json")


def _usual_of_corepack(where: Where) -> Yarn:
    """El que usa si el proyecto no pide uno: el último que descargó."""
    if where.words and where.words[0] in OTHER_YARN:
        return Yarn(0, why=f"con «yarn {where.words[0]}», corepack usa el que trae adentro")
    path = _last_downloaded(where.home)
    try:
        known = read_json(path)
    except Problem as problem:
        return Yarn(0, why=f"{where.shown(path)} {problem}")
    if known is None or isinstance(known, dict) and "yarn" not in known:
        is_inside = os.environ.get("COREPACK_DEFAULT_TO_LATEST") == "0"  # si no, le pregunta al registro cuál es el último
        return Yarn(1, 22) if is_inside else Yarn(0, why="corepack todavía no descargó ninguno")
    version = known["yarn"] if isinstance(known, dict) else None
    return _version(version if isinstance(version, str) else "", f"no se entiende qué versión dice {where.shown(path)}")


class FilePlace(NamedTuple):
    part: str  # cómo se lee: npm, yarnrc o yarn
    path: str
    is_person: bool


def rc_files(where: Where) -> Iterator[FilePlace]:
    """Los que en yarn 1 pueden elegir otro yarn o agregarle opciones a la orden. Gana el primero: los de la persona van
    antes. Los lee desde donde se corre, y una carpeta con ese nombre es como nada."""
    asked = [after for word, after in zip(where.words, where.words[1:]) if word == "--use-yarnrc"]
    paths = [os.path.join(where.folder, file) for file in reversed(asked)]
    is_usual = "--no-default-rc" not in where.words
    if is_usual:
        moved, config = os.environ.get("YARN_CONFIG"), os.environ.get("XDG_CONFIG_HOME")
        paths += [os.path.join(where.folder, moved)] if moved else []
        names = (YARNRC_YML, YARNRC, ".yarn/config", ".config/yarn", ".config/yarn/config")
        paths += [os.path.join(where.home, name) for name in names]
        paths += [os.path.join(where.folder, config, "yarn")] if config else []
        paths += [os.path.join(SYSTEM, name) for name in ("yarnrc", "yarn/config")]
    found = [(path, True) for path in paths]
    if is_usual:
        found += [(os.path.join(place, name), False) for place in upwards(where.folder) if not where.is_home(place)
                  for name in (YARNRC_YML, YARNRC)]
    yield from (FilePlace("yarn" if path.endswith(".yml") else "yarnrc", path, is_person)
                for path, is_person in found if not os.path.isdir(path))


def global_prefix(where: Where) -> Optional[str]:
    """Donde npm y yarn 1 dejan lo global: dos carpetas más arriba del node que corre. "" si no hay node, y None si el que hay
    abre otro."""
    brew = HOMEBREW.match(os.path.realpath(where.find_yarn() or "/"))
    if brew:
        return brew[1] or "/"
    if os.environ.get("PREFIX"):
        return os.path.join(where.folder, os.environ["PREFIX"])
    node = where.find("node")
    if not node:
        return ""
    real = os.path.realpath(node)
    try:
        with open(real, "rb") as file:
            is_script = file.read(2) == b"#!"
    except OSError:
        return None
    prefix = os.path.dirname(os.path.dirname(real))
    if is_script or os.path.basename(real) != "node":
        return None
    return os.path.normpath(f"{os.environ['DESTDIR']}/{prefix}") if os.environ.get("DESTDIR") else prefix


def files_of_yarn_1(where: Where, folder: str) -> List[FilePlace]:
    """Donde yarn 1 busca una opción si trabaja en esa carpeta: en todos los de npm y, si ninguno la tiene, en todos los
    suyos."""
    prefix, found = global_prefix(where), []
    for part, kinds in (("npm", ("yarn_", "npm_config_")), ("yarnrc", ("yarn_",))):
        moved = [value for kind in kinds for key, value in os.environ.items() if key.lower() == kind + "userconfig"]
        own = [os.path.join(where.folder, moved[-1]) if moved and moved[-1] else os.path.join(where.home, RC_NAMES[part])]
        own += [os.path.join(prefix, "etc", RC_NAMES[part][1:])] if prefix else []
        near, *above = [FilePlace(part, os.path.join(place, RC_NAMES[part]), where.is_home(place)) for place in upwards(folder)]
        found += [near, *(FilePlace(part, path, True) for path in own), *above]
    return found


def files_of_newer(where: Where, major: int) -> List[FilePlace]:
    """Los de yarn 2 o más nuevo: gana el de la carpeta más cercana. El de la carpeta personal lo leen siempre, y desde la 4 con
    el nombre de siempre."""
    name = rc_name()
    found = [FilePlace("yarn", os.path.normpath(f"{place}/{name}"), where.is_home(place)) for place in upwards(where.folder)]
    names = (name, YARNRC_YML) if not major else (YARNRC_YML,) if major > 3 else (name,)
    own = [FilePlace("yarn", os.path.normpath(f"{where.home}/{one}"), True) for one in dict.fromkeys(names)]
    return found + [one for one in own if one not in found]


def _read_places(places: Iterable[FilePlace], where: Where) -> List[Tuple[Source, bool]]:
    read = ((where.read(part, path), is_person) for part, path, is_person in places)
    return [(source, is_person) for source, is_person in read if source]


def _chosen(places: List[Tuple[Source, bool]], names: Sequence[str], where: Where) -> Optional[Yarn]:
    """El que elige el primero de esos archivos que tiene una de esas opciones."""
    for name in names:
        for source, is_person in places:
            if source.problem:  # puede elegir uno
                return Yarn(0, is_own=not is_person, why=f"{source.shown} {source.problem}")
            if name in source.options:  # vacía es la carpeta misma, y correría el index.js que haya ahí
                folder = where.folder if name == "yarnPath" else os.path.dirname(source.path)
                return _pointed(source.options[name], folder, source.shown, is_person, where)
    return None


def _pointed(text: str, folder: str, shown: str, is_person: bool, where: Where) -> Yarn:
    """El programa que elige ese lugar. Es del proyecto si lo elige un archivo suyo, y también si está ahí."""
    path = os.path.normpath(os.path.join(folder, text))
    is_own = not is_person or where.is_of_project(path)
    why = _why_not_a_file(text, path, "" if is_person else folder, shown, is_own)
    if why:
        return Yarn(0, is_own=is_own, why=why)
    name = FILE_NAME.fullmatch(os.path.basename(path))
    return _version(name[1] if name else "", f"el que elige {shown} no dice su versión")._replace(is_own=is_own)


def _why_not_a_file(text: str, path: str, folder: str, shown: str, is_own: bool) -> str:
    """Por qué lo que eligió `shown` no es un archivo como los que deja yarn, "" si lo es. Tiene que estar en `folder`, si se
    dice."""
    if text == ODD or "\n" in text:
        return f"no se entiende cuál elige {shown}"
    why = ""
    if folder and not (path + "/").startswith(folder.rstrip("/") + "/"):
        why = "sale del proyecto"
    elif is_own and os.path.realpath(path) != path:
        why = "es un enlace"
    elif os.path.isdir(path):
        why = "es una carpeta"
    elif not os.path.isfile(path):
        why = "no existe"
    return why and f"el que elige {shown} {why}"


class ChosenFile(NamedTuple):
    path: str
    why: str  # por qué no es como los que deja yarn


def chosen_files(where: Where) -> List[ChosenFile]:
    """Los programas que eligen como yarn los archivos del proyecto, de cualquiera de los dos."""
    found: Dict[ChosenFile, None] = {}
    for place in upwards(where.folder):
        for part, name in (("yarn", rc_name()), ("yarn", YARNRC_YML), ("yarnrc", YARNRC)):
            source = None if where.is_home(place) else where.read(part, os.path.join(place, name))
            for option in ("yarn-path", "yarnPath") if source else ():
                if option in source.options:
                    folder, text = where.folder if option == "yarnPath" else place, source.options[option]
                    path = os.path.normpath(os.path.join(folder, text))
                    found[ChosenFile(path, _why_not_a_file(text, path, folder, source.shown, True))] = None
    return list(found)


def own_programs(where: Where) -> List[str]:
    """El yarn y el node que corren, si son del proyecto."""
    return [file for file in dict.fromkeys((where.find_yarn(), where.find("node"))) if file and where.is_of_project(file)]


def corepack_files(where: Where) -> List[str]:
    """Donde el proyecto le cambia las variables a corepack."""
    name = os.environ.get("COREPACK_ENV_FILE", COREPACK_ENV)
    return [os.path.join(place, name) for place in upwards(where.folder) if name != "0" and not where.is_home(place)]


def _by_yml(where: Where, major: int) -> Optional[Yarn]:
    """El que eligen los archivos de yarn 2 o más nuevo."""
    written, ignored = variable("yarn_yarn_path"), variable("yarn_ignore_path")
    places = _read_places(files_of_newer(where, major), where)
    if written is not None:
        chosen: Optional[Yarn] = _pointed(written, where.folder, "la variable YARN_YARN_PATH", True, where)
    else:
        chosen = _chosen(places, ("yarn-path",), where)
    if not chosen:
        return None
    if ignored is None:  # esa variable le gana a la opción de un archivo
        ignored = next((source.options["ignore-path"] for source, _ in places if "ignore-path" in source.options), "")
    ignores = FLAGS.get(ignored or "false")
    if ignores is None:
        return Yarn(0, is_own=chosen.is_own, why="no se entiende la opción ignorePath")
    return None if ignores and not any(source.problem for source, _ in places) else chosen


def _plugins(where: Where, major: int) -> str:
    """Quién le agrega código a yarn 2 o más nuevo desde esa carpeta, si no es la persona. "" si nadie."""
    who = [f"la variable {key}" for key, value in os.environ.items() if key.lower() == "yarn_plugins" and value]
    for source, is_person in _read_places(files_of_newer(where, major), where):
        listed = [value for name, value in source.options.items()
                  if name.partition(".")[0] == "plugins" and value not in ("", "[]")]
        paths = [os.path.join(os.path.dirname(source.path), line) for value in listed for line in value.split("\n")]
        if listed and not (is_person and not any(map(where.is_of_project, paths))):
            who.append(source.shown)
    return next(iter(who), "")


def _picked(where: Where, started: Yarn) -> Optional[Yarn]:
    """El que eligen los archivos de yarn que hay desde esa carpeta. None si ninguno elige otro."""
    if os.environ.get("YARN_IGNORE_PATH", "").lower() not in ("", "false", "0"):
        return None
    chosen: List[Optional[Yarn]] = []
    if started.major < 2:
        chosen.append(_chosen(_read_places(rc_files(where), where), ("yarn-path", "yarnPath"), where))
    if started.major != 1:
        chosen += [_by_yml(where, major) for major in ((started.major,) if started.major else (3, 4))]
    if started.major or len(set(chosen)) == 1:
        return chosen[0]
    # No se sabe cuál de los dos los lee, y no eligen lo mismo
    return started._replace(is_own=started.is_own or any(one and one.is_own for one in chosen))


# --- Dónde corre la orden ---


class Run(NamedTuple):
    """`yarn workspace app add x` corre en la carpeta de app, y en yarn 1 `yarn global add x`, en la de lo global."""

    yarn: Yarn
    where: Where  # donde se abre ese yarn, con lo que le llega
    folder: str  # la que dice qué configuración vale
    starts: Tuple[str, ...]  # las carpetas por las que pasa la orden, desde donde se escribió
    why: str = ""  # por qué no se sabe qué configuración vale

    @property
    def command(self) -> str:
        return _command(self.where.words)[0]

    @property
    def is_global(self) -> bool:
        """Si en yarn 1 instala en la carpeta de lo global."""
        return self.folder != self.where.folder

    @property
    def is_moved(self) -> bool:
        """Si en yarn 1 pierde las opciones que se escribieron."""
        return len(self.starts) > 1 or self.is_global


def _command(words: Sequence[str]) -> Tuple[str, Sequence[str]]:
    """La orden, y lo que sigue. "" si no hay una."""
    before = words[:words.index("--")] if "--" in words else words
    for number, word in enumerate(before):
        if not word.startswith("-") and not (number and before[number - 1] in WITH_VALUE):
            return word, words[number + 1:]
    return "", ()


def _workspace(folder: str, name: str) -> str:
    """La carpeta del proyecto con ese nombre en el área de trabajo, "" si no se sabe cuál es."""
    root = find_project("yarn", folder).root
    if not root or not name or name.startswith("-"):
        return ""
    try:
        folders = [root, *members("yarn", root)]
        # yarn 1 lee antes .yarn-metadata.json, y sin un package.json, yarn.json: cualquiera puede tener ese nombre
        others = set(expand(root, workspace_patterns("yarn", root) or [], (YARN_JSON,))) - set(folders)
        others.update(one for one in folders if has_file(one, (YARN_METADATA,)))
        found = [one for one in folders if read_manifest(one).get("name") == name]
    except Problem:
        return ""
    return os.path.realpath(found[0]) if len(found) == 1 and not others else ""


def _data_folder(where: Where) -> str:
    """Donde yarn 1 deja lo global y los enlaces de «yarn link», si nadie le dice otra."""
    return os.path.join(where.folder, os.environ.get("XDG_DATA_HOME") or os.path.join(where.home, ".config"), "yarn")


def typed_values(words: Sequence[str], name: str) -> List[str]:
    """Lo que se escribió en la orden para esa opción de yarn 1."""
    return [word.partition("=")[2] or after for word, after in zip(words, (*words[1:], ""))
            if word.partition("=")[0] == f"--{name}"]


def _created(where: Where, asked: str) -> Optional[Yarn]:
    """Lo que corre `yarn create` si no es solo lo que descarga: la carpeta de los enlaces queda en su PATH antes que las de
    siempre, y si el paquete está ahí, no instala nada y corre desde el proyecto. None si nada de eso cambia."""
    folders = [(folder, True) for folder in typed_values(where.words, LINKS)]
    folders += [(added_options(source)[LINKS], is_person) for source, is_person in _read_places(rc_files(where), where)
                if LINKS in added_options(source)]
    places = [os.path.join(where.folder, folder) for folder, _ in folders] or [os.path.join(_data_folder(where), "link")]
    if any(not is_person or folder == ODD for folder, is_person in folders) or any(map(where.is_of_project, places)):
        why = f"«yarn create» puede correr lo que haya en una carpeta del proyecto (--{LINKS})"
        return Yarn(0, is_own=True, why=why)
    name = "".join([part for part in asked.split("/") if part][asked.startswith("@"):][:1])
    if any(os.path.lexists(os.path.join(place, f"create-{name}" if name else "create")) for place in places):
        return Yarn(0, why="«yarn create» no instala nada: corre lo que se enlazó con «yarn link»")
    return None


def _global_folder(where: Where) -> Tuple[str, str]:
    """La de lo global en yarn 1, y por qué no se sabe si lo es."""
    who = ["la orden"] if any(word.partition("=")[0] == "--" + GLOBAL_FOLDER for word in where.words) else []
    who += [f"la variable {key}" for key in os.environ if re.fullmatch("(npm_config|yarn)_global[_-]folder", key, re.I)]
    unsure = "no se sabe dónde deja yarn lo global: "
    for source, _ in _read_places([*rc_files(where), *files_of_yarn_1(where, where.folder)], where):
        if source.problem:
            unsure += f"{source.shown} {source.problem}"
            return "", unsure
        if GLOBAL_FOLDER in source.options or GLOBAL_FOLDER in added_options(source):
            who.append(source.shown)
    return os.path.join(_data_folder(where), "global"), f"{unsure}{who[0]} cambia esa carpeta" if who else ""


def run_of(where: Where) -> Run:
    """Qué yarn corre esa orden, y dónde. Con `workspace`, yarn 1 abre otro en esa carpeta, que puede elegir uno distinto. Los
    más nuevos siguen con el mismo."""
    started, starts = _started(where), [where.folder]
    picked = _picked(where, started)
    yarn, why = picked or started, ""
    command, rest = _command(where.words)
    while command == "workspace" and not why:
        folder = _workspace(where.folder, next(iter(rest), ""))
        if not folder:
            why = "no se encontró la carpeta de «yarn workspace»"
            break
        words = list(rest[1:])
        if "--" in words:
            words.remove("--")
        where = where._replace(folder=folder, words=words)
        starts.append(folder)
        if yarn.major == 1 and not picked:  # el que ya eligió un archivo no busca otro
            picked = _picked(where, yarn)
            yarn = picked or yarn
        command, rest = _command(words)
    if command == "workspaces" and next(iter(rest), "") not in ONLY_HERE:
        why = "«yarn workspaces» corre en varias carpetas"
    if why:
        yarn = yarn._replace(major=0, minor=0, why=yarn.why or why)
    elif yarn.major == 1 and command == "init" and any(map(BRINGS_YARN.match, rest)):
        yarn = Yarn(0, why="«yarn init» le pasa la orden al yarn más nuevo, que se descarga en ese momento", is_own=yarn.is_own)
    folder = where.folder
    if yarn.major != 1:
        yarn = yarn._replace(plugins=next(filter(None, (
            _plugins(where._replace(folder=one), yarn.major) for one in reversed(starts))), ""))
    if yarn.major == 1 and command in GLOBAL:
        folder, why = _global_folder(where)
        if command == "create" and not yarn.is_own:  # con el del proyecto no se sabe qué hace esa orden
            yarn = _created(where, next((word for word in rest if not word.startswith("-")), "")) or yarn
    return Run(yarn, where, folder or where.folder, tuple(starts), why)


def which_yarn(folder: str, home: str, path: Sequence[str], words: Sequence[str] = (), program: str = "yarn") -> Yarn:
    """El que correría en esa carpeta. `path` son las carpetas del PATH, `words`, lo que se escribió después de yarn, y
    `program`, lo mismo que en Where."""
    return run_of(Where(os.path.realpath(folder), os.path.realpath(home), path, words, program, {})).yarn
