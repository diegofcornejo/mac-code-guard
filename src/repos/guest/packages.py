"""Inventario en el invitado. El árbol original nunca es el directorio de un gestor."""
import json
import re
import time
from codecs import BOM_UTF16_BE, BOM_UTF16_LE
from collections import Counter
from itertools import chain
from typing import Container, Dict, Iterable, NamedTuple, Protocol, Set, Tuple

from domains import Place, addresses_in, kind_of
from protocol import INCOMPLETE, Run
from reader import COMPILED, LFS, MAX_PLACES, MEDIA, MEDIA_KINDS, NOT_CONTROL, SURELY_COMPILED, Limits, _text_of
from signs import suffix_of

JS = {"package-lock.json": "npm", "npm-shrinkwrap.json": "npm", "pnpm-lock.yaml": "pnpm",
      "yarn.lock": "yarn", "bun.lock": "bun", "bun.lockb": "bun"}
LISTS = {
    **dict.fromkeys(JS, "npm"),
    **dict.fromkeys(("requirements.txt", "poetry.lock", "Pipfile.lock", "uv.lock", "pdm.lock", "pylock.toml"), "PyPI"),
    "go.sum": "Go", "go.mod": "Go", "Cargo.lock": "crates.io", "composer.lock": "Packagist",
    "Gemfile.lock": "RubyGems", "pom.xml": "Maven", "gradle.lockfile": "Maven",
    "packages.lock.json": "NuGet", "packages.config": "NuGet", "project.assets.json": "NuGet",
}
CONFIG = {".npmrc", ".yarnrc", ".yarnrc.yml", "bunfig.toml", "pnpm-workspace.yaml",
          ".pnpmfile.cjs", ".pnpmfile.js", "pnpmfile.cjs", "pnpmfile.js"}
PROJECTS = {"Cargo.toml": "crates.io", "pyproject.toml": "PyPI", "Pipfile": "PyPI",
            "setup.py": "PyPI", "setup.cfg": "PyPI", "composer.json": "Packagist", "Gemfile": "RubyGems",
            "build.gradle": "Maven", "build.gradle.kts": "Maven"}
GROUPS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
LIMIT = 20_000
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"
NAME = r"(?:@[a-z0-9_-]+/)?[a-z0-9_-][a-z0-9_.-]*"


class Entry(NamedTuple):
    ecosystem: str
    name: str
    version: str
    direct: bool
    origin: str
    manifest: str
    scripts: Tuple[str, ...]  # etapas, nunca órdenes


class Scan(NamedTuple):
    manifest: str
    entries: Tuple[Entry, ...]
    expected: Tuple[Tuple[str, str, bool], ...]  # cierre independiente, con multiplicidad
    complete: bool


class Inventory(NamedTuple):
    entries: Tuple[Entry, ...]
    missing: Tuple[str, ...]


class Source(NamedTuple):
    path: str
    data: bytes
    stage: str  # etapa que ejecuta este archivo; vacío si no corre solo


class Archive(NamedTuple):
    entry: Entry
    verified: bool  # identidad, integridad y enumeración exhaustiva, antes de leer
    files: Iterable[Source]


class Code(NamedTuple):
    entry: Entry
    places: Tuple[Place, ...]
    complete: bool


def installation_scripts(entry):
    if entry.origin == "registry" and entry.ecosystem == "npm":
        return set(entry.scripts).intersection(("preinstall", "install", "postinstall"))
    return set(entry.scripts)


def _spend(run, key, maximum, wanted):
    """Cuánto de lo que se pide cabe en ese saldo de todo el análisis. Se descuenta solo eso."""
    left = run.budgets.setdefault(key, maximum)
    given = max(0, min(wanted, left, maximum))
    run.budgets[key] = left - given
    return given


class Names:
    """Los nombres diferentes de todo el análisis. Cada clase tiene su propio lugar, para que el ruido no deje afuera uno de
    malware: ese solo se queda sin lugar detrás de miles como él, y entonces ya hay una ALERTA."""

    def __init__(self, known: Container[str], run: Run) -> None:
        most = Limits().domains
        self.known = known
        # Lo que gastó el proyecto no les quita el suyo a los conocidos
        self.room = {True: most, False: max(0, min(run.budgets.setdefault("domains", most), most))}
        self.seen: Set[Tuple[str, bool]] = set()
        self.used: "Counter[Tuple[bool, bool]]" = Counter()
        self.places: "Counter[Tuple[str, bool, bool]]" = Counter()

    def is_known(self, name: str) -> bool:
        return kind_of(name, self.known) == "known"

    def fits(self, name: str, counts: bool) -> bool:
        if (name, counts) not in self.seen:
            is_known = self.is_known(name)
            if self.used[is_known, counts] >= self.room[is_known]:
                return False
            self.used[is_known, counts] += 1
            self.seen.add((name, counts))
        return True

    def is_needed(self, entry: Entry, place: Place) -> bool:
        return is_new_place(self.places, entry, place)


def is_new_place(places: "Counter[Tuple[str, bool, bool]]", entry: Entry, place: Place) -> bool:
    """Si todavía hace falta decir que ese paquete nombra ese dominio. Alcanza con unos pocos, contando aparte aquellos por los
    que se pregunta la fecha: si no, muchos paquetes indirectos taparían a uno directo."""
    key = place.name, place.counts, entry.direct or bool(installation_scripts(entry))
    places[key] += 1
    return places[key] <= MAX_PLACES


def _read_file(source: Source, size: int, entry: Entry, places: Dict[str, Place], names: Names, run: Run) -> bool:
    """Anota los dominios del comienzo de un archivo, y dice si se miró todo. Se decide como en reader.py, pero se busca también
    en lo que no es texto: Node corre un archivo aunque empiece como una imagen. De un paquete no se sabe qué usa cada archivo:
    lo que allá se dice solo si algo lo nombra, como un documento o una base de datos, aquí siempre queda sin mirar."""
    data = source.data[:size]
    text = _text_of(data)
    is_declared = source.stage in ("", *entry.scripts)
    # Si la lista no dice esa etapa, no se sabe si corre: cuenta como si corriera
    runs = (not is_declared or source.stage in installation_scripts(entry) - {""}) \
        and source.path.rpartition("/")[2] != "package.json"
    is_media = (not source.stage and suffix_of(source.path) in MEDIA_KINDS
                and bool(MEDIA.match(data)) and not COMPILED.match(data))
    # Con relleno, un programa compilado o unos datos parecen un texto. De los datos se nota que tienen a la vez letras que no
    # existen y bytes de control. Y una referencia de Git LFS sí es un texto, pero el archivo está en otro lugar
    is_text = text is not None and not SURELY_COMPILED.match(data) and not LFS.fullmatch(data) \
        and not ("\ufffd" in text and data.translate(None, NOT_CONTROL))
    is_whole = is_declared and size == len(source.data) and (is_text or is_media)
    readings = [] if text is None else [text]
    if text is None or data.startswith((BOM_UTF16_LE, BOM_UTF16_BE)):  # la Terminal no mira esa marca, y corre lo que sigue
        readings.append(data.decode("utf-8", "replace"))
    for place in chain.from_iterable(addresses_in(one, source.path) for one in readings):
        _check(run)
        # Las imágenes traen direcciones en sus datos, y ahí no cuentan. Una de malware sí: puede no ser una imagen
        counts = runs or place.counts and (text is not None or not is_media or names.is_known(place.name))
        if not names.fits(place.name, counts):
            is_whole = False
        elif place.name not in places or counts:
            places[place.name] = place._replace(counts=counts)
    return is_whole


def inspect_code(entry: Entry, archive: Archive, names: Names, run: Run) -> Code:
    """Solo en el invitado. No se devuelven archivos, rutas, órdenes ni fragmentos.

    Un archivo que no se pudo mirar entero deja el paquete incompleto, y se sigue con los demás: a quien ataca le bastaría con
    poner uno delante. Solo cortan el paquete el plazo, la cancelación, los saldos de todo el análisis y que `files` falle."""
    limits = Limits()
    places: Dict[str, Place] = {}
    has_files, is_whole = False, True
    try:
        if (type(archive) is not Archive or type(archive.entry) is not Entry or type(archive.entry.direct) is not bool
                or archive.entry != entry or archive.verified is not True):
            raise ValueError
        for source in archive.files:
            _check(run)
            if not _spend(run, "files", limits.files, 1):
                raise ValueError
            if not (type(source) is Source and type(source.data) is bytes
                    and type(source.path) is str and type(source.stage) is str):
                is_whole = False
                continue
            size = _spend(run, "source_bytes", limits.total_bytes, min(len(source.data), limits.file_bytes))
            if source.data and not size:
                raise ValueError
            has_files = True
            try:
                is_whole = _read_file(source, size, entry, places, names, run) and is_whole
            except TimeoutError:
                raise
            except Exception:  # TooMuchWork, o un texto que nadie pensó: queda lo que ya salió de ese archivo
                is_whole = False
        _check(run)
    except Exception:
        is_whole = False
    needed = tuple(place for place in places.values() if names.is_needed(entry, place))
    return Code(entry, needed, has_files and is_whole)  # todo paquete tiene archivos


class Tools(Protocol):
    """Adaptador de confianza de la imagen, no datos declarados por el proyecto.

    Cada operación respeta cancelación, plazo, memoria y saldos de run o falla.
    Solo árbol inmutable, sin seguir enlaces ni salir de root. Acotar antes de
    materializar: 60.000 archivos, 2 MB/manifiesto, 10 MB/lista, 20.000 filas.
    """

    def paths(self, root: str, run: Run) -> Tuple[str, ...]:
        """Enumeración relativa exhaustiva. Fallar ante omisiones o formatos
        de dependencias no representados, incluidas configuraciones desconocidas."""
        ...

    def manifest(self, root: str, path: str, run: Run) -> bytes:
        """Solo los bytes del package.json regular solicitado."""
        ...

    def pinned(self, program: str, version: str, run: Run) -> bool:
        """Identidad verificada en la imagen para todo el uso; '' pide la versión fijada."""
        ...

    def scan(self, root: str, path: str, run: Run) -> Scan:
        """Escáner fijado sin red ni ejecución, sobre datos de una lista.
        complete exige formato íntegro, concordancia con los manifiestos,
        directas e indirectas y metadatos acreditados. expected procede del
        grafo completo, nunca de contar o copiar las filas del escáner."""
        ...

    def resolve_copy(self, manager: str, data: dict, run: Run) -> Scan:
        """Solo datos en un directorio nuevo sin acceso al original ni entorno
        heredado. Gestor fijado, solo lista, sin instalación, scripts, plugins,
        hooks ni binarios del proyecto. Escanear como en scan, con identificador
        'package.json'. complete exige además equivalencia y aislamiento probados."""
        ...


def _check(run):
    if run.cancelled() or not time.monotonic() < run.deadline:
        raise TimeoutError


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


def _manifest(raw):
    if type(raw) is not bytes or len(raw) > 2_000_000:
        raise ValueError
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    if not isinstance(value, dict):
        raise ValueError
    manager, version = "", ""
    if "packageManager" in value:
        match = re.fullmatch(r"(npm|pnpm|yarn|bun)@(" + VERSION + ")", value["packageManager"])
        if not match:
            raise ValueError
        manager, version = match.groups()
    return manager, version, value


# Campos que cambian cómo se resuelven las dependencias. El resto de los metadatos (autor, palabras
# clave, motores, configuración de herramientas) no cambia la lista, y se deja afuera de la copia.
DANGEROUS = {"workspaces", "overrides", "resolutions", "pnpm", "peerDependenciesMeta",
             "bundleDependencies", "bundledDependencies"}


def _sanitize(value):
    if value.keys() & DANGEROUS:
        raise ValueError
    data, requested = {}, {}
    for group in GROUPS:
        if group not in value:
            continue
        data[group] = {}
        for name, spec in value[group].items():
            if (len(name) > 214 or not re.fullmatch(NAME, name) or name in requested
                    or name in ("__proto__", "constructor", "prototype")
                    or len(spec) > 128 or not re.fullmatch(r"[~^]?" + VERSION, spec)):
                raise ValueError
            data[group][name] = requested[name] = spec
    return data, requested


def _verified(scan, path, ecosystem, run):
    if (type(scan) is not Scan or scan.manifest != path or scan.complete is not True
            or type(scan.entries) is not tuple or type(scan.expected) is not tuple
            or not len(scan.entries) == len(scan.expected) <= LIMIT):
        raise ValueError
    expected = Counter()
    for name, version, direct in scan.expected:
        _check(run)
        if type(direct) is not bool:
            raise ValueError
        expected[name, version, direct] += 1
    for entry in scan.entries:
        _check(run)
        if (type(entry) is not Entry or entry.manifest != path or entry.ecosystem != ecosystem
                or type(entry.direct) is not bool or type(entry.scripts) is not tuple
                or entry.origin not in ("registry", "git", "url", "local")
                or not all(type(s) is str and 0 < len(s) <= 512 and s.isprintable()
                           for s in (entry.name, entry.version))
                or not all(stage in ("preinstall", "install", "postinstall", "prepare", "preprepare",
                                     "postprepare", "prepublish") for stage in entry.scripts)):
            raise ValueError
        key = entry.name, entry.version, entry.direct
        expected[key] -= 1
        if expected[key] < 0:
            raise ValueError
    return scan.entries


def _check_direct(rows, requested):
    direct = {row.name: row.version for row in rows if row.direct}
    if (direct.keys() != requested.keys() or len(direct) != sum(row.direct for row in rows)
            or any(spec[0].isdigit() and direct[name] != spec for name, spec in requested.items())):
        raise ValueError


def inventory(root: str, tools: Tools, run: Run) -> Inventory:
    entries = []
    incomplete = False
    try:
        _check(run)
        paths = tools.paths(root, run)
        if type(paths) is not tuple or len(paths) > 60_000 or len(set(paths)) != len(paths):
            raise ValueError
        lists, manifests, managers = [], [], {}
        required, covered = set(), set()
        locked = {}
        unsafe = False
        for path in paths:
            _check(run)
            if "\0" in path or {"", ".", ".."}.intersection(path.split("/")):
                raise ValueError
            folder, _, name = path.rpartition("/")
            if name in LISTS:
                lists.append(path)
                covered.add((folder, LISTS[name]))
                if name in JS:
                    managers.setdefault(folder, []).append(JS[name])
            elif name == "package.json":
                manifests.append(path)
            elif name in PROJECTS:
                required.add((folder, PROJECTS[name]))
            elif name.endswith((".csproj", ".fsproj", ".vbproj")):
                required.add((folder, "NuGet"))
            elif name.casefold() in CONFIG:
                unsafe = True
            elif name.endswith((".lock", ".lockb", ".lockfile", "-lock.json", "-lock.yaml")):
                incomplete = True
        if unsafe or required - covered or any(len(items) != 1 for items in managers.values()):
            incomplete = True
        # Sin lista propia, un subproyecto puede heredar opciones o pertenecer
        # a un espacio de trabajo. No resolverlo como si estuviera solo.
        folders = set(managers) | {path.rpartition("/")[0] for path in manifests}
        _check(run)
        if tools.pinned("osv-scanner", "", run) is not True:
            raise ValueError
        for path in lists:
            _check(run)
            try:
                scan = tools.scan(root, path, run)
                folder, _, name = path.rpartition("/")
                rows = _verified(scan, path, LISTS[name], run)
                entries.extend(rows)
                if name in JS:
                    locked[folder] = rows
            except Exception:
                incomplete = True
        for path in manifests:
            _check(run)
            try:
                manager, version, value = _manifest(tools.manifest(root, path, run))
                folder = path.rpartition("/")[0]
                if folder in managers:
                    if manager and manager not in managers[folder]:
                        incomplete = True
                    requested = {}
                    for group in GROUPS:
                        requested.update(value.get(group, {}).items())
                    _check_direct(locked[folder], requested)
                    continue
                if unsafe:
                    continue
                parent = folder
                while parent:
                    parent = parent.rpartition("/")[0]
                    if parent in folders:
                        raise ValueError
                data, requested = _sanitize(value)
                manager = manager or "npm"
                _check(run)
                if tools.pinned(manager, version, run) is not True:
                    raise ValueError
                _check(run)
                scan = tools.resolve_copy(manager, data, run)
                rows = _verified(scan, "package.json", "npm", run)
                _check_direct(rows, requested)
                entries.extend(row._replace(manifest=path) for row in rows)
            except Exception:
                incomplete = True
        _check(run)
    except Exception:
        # Ni errores de las herramientas ni rutas ajenas pasan al informe.
        incomplete = True
    return Inventory(tuple(entries), (INCOMPLETE["packages"],) if incomplete else ())
