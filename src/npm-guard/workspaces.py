"""Qué carpeta toma cada gestor como el proyecto, y qué otros proyectos hay adentro.

Los patrones del área de trabajo los pudo escribir un atacante. Solo se da por entendido un nombre, * o **: los demás valen
por cualquier carpeta, porque es mejor mirar un proyecto de más que dejar uno sin mirar.
"""
import fnmatch
import itertools
import os
import re
import stat
import sys
from typing import Dict, Iterable, Iterator, List, NamedTuple, Optional, Sequence

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "lib"))

from config_readers import Document, Limit, NotUnderstood, Problem, bare, parse, read_file, read_json  # noqa: E402

MANIFEST = "package.json"
BUNDLES = ("bundleDependencies", "bundledDependencies")  # lo que un paquete trae adentro: npm corre su código sin permiso
PNPM_WORKSPACE = "pnpm-workspace.yaml"
PNPM_MARKS = (MANIFEST, "package.json5", "package.yaml", PNPM_WORKSPACE)
MANAGER_MARKS = {
    "pnpm": ("pnpm-lock.yaml", PNPM_WORKSPACE), "bun": ("bun.lock", "bun.lockb", "bunfig.toml"),
    "npm": ("package-lock.json", "npm-shrinkwrap.json"), "yarn": ("yarn.lock", ".yarnrc.yml", ".yarnrc"),
}
# Lo que hace que npm lea algo de una carpeta sin package.json. La extensión es de npm 12, y es código.
NPM_MARKS = (".npmrc", ".npm-extension.mjs", ".npm-extension.cjs", *MANAGER_MARKS["npm"])
YARN_LOCK = "yarn.lock"
# Lo que yarn lee de una carpeta sin package.json. Los dos primeros eligen programas que corren.
YARN_JSON = "yarn.json"  # para yarn 1, el package.json de una carpeta que no tiene uno
YARN_METADATA = ".yarn-metadata.json"  # y este le gana al package.json. Lo guarda en su caché con cada paquete
YARN_MARKS = (".yarnrc.yml", ".yarnrc", YARN_LOCK, YARN_JSON)
SKIP = ("node_modules", ".git")
MAX_PROJECTS = 10_000  # hay repositorios públicos con miles
MAX_STEPS = 100_000  # las carpetas que se miran para encontrarlos
MAX_PATTERNS = 1000

# Las opciones de npm que cambian cuál es la carpeta del proyecto
EXACT = "--exact"  # con --prefix, la que se escribió
ALONE = "--no-workspaces"  # la más cercana, aunque sea parte de un área de trabajo


class TooMany(Limit):
    def __init__(self) -> None:
        super().__init__("tiene demasiadas carpetas o proyectos")


class Place(NamedTuple):
    root: Optional[str]  # None si ahí no hay un proyecto
    folders: List[str]  # donde puede estar la configuración del proyecto


def read_manifest(folder: str) -> Dict[str, object]:
    """El package.json de esa carpeta, vacío si no hay."""
    document = read_json(os.path.join(folder, MANIFEST))
    if document is None:
        return {}
    if not isinstance(document, dict):
        raise NotUnderstood()
    return document


def upwards(folder: str) -> Iterator[str]:
    yield folder
    while folder != os.path.dirname(folder):
        folder = os.path.dirname(folder)
        yield folder


def has_file(folder: str, names: Iterable[str]) -> bool:
    return any(os.path.isfile(os.path.join(folder, name)) for name in names)


def is_closed(path: str) -> bool:
    """Si ahí hay algo que no se puede leer como un archivo. Un enlace a algo que no está es como nada, también para los
    gestores."""
    try:
        return not stat.S_ISREG(os.stat(path).st_mode) or not os.access(path, os.R_OK)
    except FileNotFoundError:
        return False
    except OSError:
        return True


def has_any(folder: str, names: Iterable[str]) -> bool:
    """Si hay uno, aunque no se pueda leer."""
    return any(os.path.isfile(path) or is_closed(path) for path in (os.path.join(folder, name) for name in names))


# --- Los proyectos de un área de trabajo ---


def _plain_braces(pattern: str) -> List[str]:
    """{a,b}/* son dos patrones: a/* y b/*. Las demás llaves quedan: para npm son letras, o números que siguen."""
    waiting, found = [pattern], []
    while waiting:
        if len(waiting) + len(found) > MAX_PATTERNS:
            raise TooMany()
        pattern = waiting.pop()
        braces = re.search(r"(?<!\$)\{([^{}]*,[^{}]*)\}", pattern)
        if braces:
            waiting += [pattern[:braces.start()] + option + pattern[braces.end():] for option in braces[1].split(",")]
        else:
            found.append(pattern)
    return found


def _is_plain(pattern: str) -> bool:
    """Si todos los gestores entienden lo mismo: nombres, * y **. Con .. solo nombres: ahí dice una carpeta, y ninguna otra."""
    parts = os.path.normpath(pattern).lstrip("/").split("/")
    return not (".." in parts and "*" in pattern) and all(
        part == "**" or "**" not in part and re.fullmatch(r"[\w.@*~ -][\w.@*~+ -]*", part, re.A) for part in parts)


class Tree:
    """Las carpetas de un proyecto. Cada una se lee una sola vez."""

    def __init__(self, root: str, skips: Sequence[str] = SKIP, steps: Optional[Iterator[int]] = None) -> None:
        self.root, self.skips = root, skips
        self.steps = steps or itertools.count(1)  # los que se dieron, que pueden ser de más de un árbol
        self.seen: Dict[str, List[os.DirEntry]] = {}

    def _below(self, folder: str) -> List[os.DirEntry]:
        if folder not in self.seen:
            try:
                with os.scandir(folder) as entries:
                    found = []
                    for entry in entries:
                        if entry.name not in self.skips and entry.is_dir():
                            self._count()  # los archivos no: con «packages/**» se pasa por todos los del repositorio
                            found.append(entry)
            except OSError:
                found = []
            self.seen[folder] = sorted(found, key=lambda entry: entry.name)
        return self.seen[folder]

    def _count(self) -> None:
        if next(self.steps) > MAX_STEPS:
            raise TooMany()

    def _all_below(self, folders: Iterable[str]) -> Iterator[str]:
        """Con ellas mismas. No entra en los enlaces, como los gestores."""
        waiting = list(folders)
        while waiting:
            folder = waiting.pop()
            yield folder
            for entry in self._below(folder):
                if entry.name.startswith("."):
                    continue
                if entry.is_symlink():
                    yield entry.path
                else:
                    waiting.append(entry.path)

    def _step(self, folders: Iterable[str], part: str) -> Iterator[str]:
        for folder in folders:
            if part == "..":
                yield os.path.dirname(folder)
            elif "*" not in part and "?" not in part:
                path = os.path.join(folder, part)
                if os.path.isdir(path):
                    yield path
            else:
                for entry in self._below(folder):
                    # En esta Mac, las mayúsculas no distinguen a una carpeta de otra.
                    if (part[0] == "." or entry.name[0] != ".") and fnmatch.fnmatchcase(entry.name.casefold(), part.casefold()):
                        yield entry.path

    def matching(self, pattern: str) -> Dict[str, None]:
        """Las carpetas que nombra un patrón sin llaves."""
        folders = {self.root: None}
        for part in pattern.split("/"):
            if part in ("", "."):
                continue
            is_odd = bool(set(part) & set("[]()\\{}!|"))
            found: Dict[str, None] = {}
            for folder in self._all_below(folders) if is_odd or "**" in part else self._step(folders, part):
                self._count()
                found[folder] = None
            folders = found
            if is_odd:  # puede ser cualquiera de las que siguen, a cualquier profundidad
                break
        return folders


def workspace_patterns(manager: str, folder: str) -> Optional[List[str]]:
    """Lo que dice esa carpeta de su área de trabajo. None si no es la raíz de una."""
    if manager != "pnpm":
        found = read_manifest(folder).get("workspaces")
        found = found.get("packages") if isinstance(found, dict) else found
        return [text for text in found if isinstance(text, str)] if isinstance(found, list) else None
    content = read_file(os.path.join(folder, PNPM_WORKSPACE)).content
    if content is None:
        return None
    entry = parse("pnpm", Document(content)).found.get("packages")
    text = (entry.value or "") if entry else ""
    if text.startswith("[") and text.endswith("]"):
        lines = text[1:-1].split(",")
    else:
        lines = [line.lstrip("- \t") if line.startswith("-") else "**" for line in text.split("\n") if line]
    return [bare(re.sub(r"\s#.*", "", line).strip()) for line in lines if line.strip()]


def expand(
    root: str, patterns: Sequence[str], marks: Sequence[str] = (MANIFEST,), steps: Optional[Iterator[int]] = None,
) -> List[str]:
    """Las carpetas de esos patrones que tienen uno de esos archivos, menos la raíz."""
    tree = Tree(root, (*SKIP, "bower_components") if marks == PNPM_MARKS else SKIP, steps)
    found: Dict[str, None] = {}
    if len(patterns) > MAX_PATTERNS:
        raise TooMany()
    for pattern in patterns:
        text = pattern.lstrip("!")
        if (len(pattern) - len(text)) % 2 == 0:
            # npm primero simplifica la ruta: en x/../app, no importa si x existe
            for one in dict.fromkeys(way for plain in _plain_braces(text) for way in (plain, os.path.normpath(plain))):
                found.update((folder, None) for folder in tree.matching(one)
                             if folder != root and has_file(folder, marks))
    # Los que quitan algo solo cuentan al final, porque en unos gestores importa el orden y en otros no.
    for pattern in reversed(patterns):
        text = pattern.lstrip("!")
        if (len(pattern) - len(text)) % 2 == 0:
            break
        if not set(text) & set("[](){}\\|!"):
            listed = {os.path.normpath(os.path.join(root, one)) for one in patterns}  # a esas las nombran una por una
            for folder in tree.matching(text):
                if folder not in listed:
                    found.pop(folder, None)
    if len(found) > MAX_PROJECTS:
        raise TooMany()
    return list(found)


# --- La carpeta del proyecto ---


def _is_member(manager: str, root: str, folder: str) -> Optional[bool]:
    """None si no se sabe: la deja afuera un patrón que quita carpetas, o hay uno que cada gestor entiende a su manera."""
    patterns = workspace_patterns(manager, root)
    if patterns is None:
        return False
    adds = [one for one in patterns if not (one[:1] == "!" and _is_plain(one[1:]))]

    def has_it(some: List[str]) -> bool:  # en esta Mac, A/b y a/b son la misma carpeta
        return any(os.path.samefile(one, folder) for one in expand(root, some))

    return has_it(patterns) or (None if has_it(adds) or not all(map(_is_plain, adds)) else False)


def find_project(manager: str, folder: str, options: Sequence[str] = ()) -> Place:
    """Como la busca cada gestor desde esa carpeta.

    Los patrones de un área de trabajo no alcanzan para saber qué carpeta usa: cuentan la raíz y el proyecto más cercano.
    """
    try:
        folder = os.path.realpath(os.path.join(os.getcwd(), folder))
    except OSError:  # la borraron
        return Place(None, [])
    if manager == "pnpm":
        root = next((place for place in upwards(folder) if has_file(place, (PNPM_WORKSPACE,))), None)
        nearest = next((place for place in upwards(folder) if has_file(place, PNPM_MARKS)
                        or os.path.isdir(os.path.join(place, "node_modules"))), None)
        folders = [place for place in (root, nearest or folder) if place]
        return Place(folders[0] if nearest else None, list(dict.fromkeys(folders)))
    if manager == "yarn":
        return _find_yarn(folder)
    is_npm = manager != "bun"
    if is_npm and EXACT in options:
        nearest: Optional[str] = folder
    else:
        nearest = next((place for place in upwards(folder) if has_file(place, (MANIFEST,))
                        or is_npm and os.path.isdir(os.path.join(place, "node_modules"))), None)
    if nearest is None:
        is_project = is_npm and folder != os.path.realpath(os.path.expanduser("~")) and has_file(folder, NPM_MARKS)
        return Place(folder if is_project else None, [folder])
    folders = [nearest] if is_npm else [nearest, folder]  # bunx lee los archivos de la carpeta donde se corre
    root = None
    if not is_npm or not set(options) & {EXACT, ALONE}:
        for place in upwards(os.path.dirname(nearest)):
            if place == nearest or not has_file(place, (MANIFEST,)):
                continue
            try:
                is_member = _is_member(manager, place, nearest)
            except Problem:
                is_member = None
            if is_member is not False:
                folders.append(place)
            root = root or (place if is_member else None)
    return Place(root or nearest, list(dict.fromkeys([root or nearest, *folders])))


def _find_yarn(folder: str) -> Place:
    """Como yarn 1 y como los más nuevos, que no la buscan igual: no se sabe cuál va a correr, así que cuentan las dos.

    En yarn 1 es la primera carpeta que tiene a la más cercana en su área de trabajo. Desde yarn 2, uno de adentro puede
    tener su propia área, y la raíz es la que tiene yarn.lock.
    """
    nearest = next((place for place in upwards(folder) if has_file(place, (MANIFEST,))), None)
    if nearest is None:
        home = os.path.realpath(os.path.expanduser("~"))
        root = next((place for place in upwards(folder) if place != home and has_any(place, YARN_MARKS)), None)
        return Place(root, list(dict.fromkeys([root or folder, folder])))
    roots, unsure = [], []
    for place in upwards(os.path.dirname(nearest)):
        if place == nearest or not has_file(place, (MANIFEST,)):
            continue
        for one in (nearest, *roots, *unsure):
            try:
                is_member = _is_member("yarn", place, one)
            except Problem:
                is_member = None
            if is_member is not False:
                (roots if is_member and one not in unsure else unsure).append(place)
                break
    root = next((one for one in roots if has_any(one, (YARN_LOCK,))), roots[0] if roots else nearest)
    return Place(root, list(dict.fromkeys([root, nearest, *roots, *unsure])))


def usual_manager(folder: str) -> str:
    """El que usa ese proyecto, por los archivos que tiene."""
    home = os.path.realpath(os.path.expanduser("~"))
    for place in upwards(os.path.realpath(folder)):
        for manager, names in MANAGER_MARKS.items():
            if has_any(place, names[:1] if manager == "yarn" and place == home else names):  # ahí, los demás son de la persona
                return manager
    return "npm"


def members(manager: str, folder: str) -> List[str]:
    """Las carpetas con los proyectos del área de trabajo que dice esa, sin ella."""
    steps = itertools.count(1)
    found = expand(folder, workspace_patterns(manager, folder) or [], PNPM_MARKS if manager == "pnpm" else (MANIFEST,), steps)
    if manager != "yarn":
        return found
    seen = {folder: None, **dict.fromkeys(map(os.path.normpath, found))}
    waiting = list(seen)[1:]
    while waiting:  # desde yarn 2, uno de adentro puede tener los suyos
        one = waiting.pop()
        try:
            patterns = workspace_patterns(manager, one) or []
        except Problem:  # lo dice quien lee ese proyecto
            continue
        inner = [place for place in map(os.path.normpath, expand(one, patterns, steps=steps)) if place not in seen]
        seen.update(dict.fromkeys(inner))
        waiting += inner
        if len(seen) - 1 > MAX_PROJECTS:  # con la raíz
            raise TooMany()
    return list(seen)[1:]
