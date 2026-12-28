"""Lo que se cuenta de un proyecto, y lo que hace falta para sellarlo: las huellas de sus archivos.

Cada cosa tiene un sello, que cambia si cambia lo que de verdad importa de ella: con los sellos de lo que la persona ya
aceptó se sabe si hay que volver a preguntar.
"""
import hashlib
import itertools
import json
import os
import sys
from typing import Dict, Iterable, Iterator, NamedTuple, Sequence, Set, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from config_readers import Limit, Problem, Unreadable, read_file  # noqa: E402
from in_force import ODD, InForce, Said, Source  # noqa: E402
from lockfiles import is_virtual  # noqa: E402
from script_words import (  # noqa: E402
    FOLDER, MAX_FOLDERS, MAX_NAMED, MAX_WORDS, all_words, file_in, is_there, is_too_long, places_in,
)
from specs import without_password  # noqa: E402
from workspaces import MANIFEST, TooMany  # noqa: E402

IGNORE_SCRIPTS, IGNORE_PNPMFILE = "--ignore-scripts", "--ignore-pnpmfile"
# La de yarn 3 o más nuevo, y la de yarn 2 desde la 2.4: la opción enableScripts no para los scripts del proyecto
SKIP_BUILD, SKIP_BUILDS = "--mode=skip-build", "--skip-builds"
ALREADY = "node_modules"  # el sello de lo que ya hay ahí: se dice hasta que la persona confía, y no importa si cambia
ALWAYS = "always"  # el de lo que no se sigue, y así nunca se sabe qué corre: no se guarda, y pregunta cada vez
MAX_SHOWN = 8  # líneas de cada tipo, y nombres en una línea
MAX_NAMED_FILE = 10_000_000
MAX_KEPT = 100_000  # los archivos y las carpetas que se miran adentro de una
SAME_FILE = ("", ".js", ".cjs", ".mjs", ".ts", ".json", ".node", ".sh")
SAME_NAME = (*SAME_FILE, "/index.js", "/index.cjs", "/index.mjs", "/index.ts")


class Fact(NamedTuple):
    kind: str  # "names", "code", "programs", "settings" o "packages"
    text: str
    seal: str
    is_red: bool = False  # se parece a lo que hace el malware, o no se sabe qué es y npm puede correrlo
    stopped_by: str = ""  # de los tres primeros: la opción con la que no corre. "" si ninguna lo frena
    is_quiet: bool = False  # se dice, y no hay nada que revisar
    is_asked: bool = False  # un nombre que pide otro paquete: sale siempre, y primero
    is_written: bool = False  # lo escribe el propio yarn cuando instala, y yarn_after.py lo sella otra vez


def seal_of(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]


def digest(facts: Sequence[Fact]) -> str:
    """Lo mismo para las mismas cosas, en cualquier orden."""
    return seal_of(*sorted({fact.seal for fact in facts}))


def some(texts: Sequence[str], size: int = 0, most: int = MAX_SHOWN) -> str:
    """Los primeros, `most` a lo sumo, y cuántos faltan. Con `size`, solo los que caben en esas letras, o el primero."""
    count = min(len(texts), most)
    while size and count > 1 and len(", ".join(texts[:count])) > size:
        count -= 1
    return ", ".join(texts[:count]) + (f" y {len(texts) - count} más" if len(texts) > count else "")


def cut(text: str, limit: int = 100) -> str:
    return text[:limit] + ("…" if len(text) > limit else "")


def stop(error: OSError, why: str = "no se puede leer") -> None:
    """Para `os.walk`, que si no toma por vacía una carpeta que no pudo leer. Lo que no está sí es como nada."""
    if not isinstance(error, (FileNotFoundError, NotADirectoryError)):
        raise Unreadable(why) from error


def files_under(folder: str) -> Dict[str, os.stat_result]:
    """Los archivos que hay en una carpeta y en las de adentro, también por un enlace, con su tamaño y su fecha."""
    found, seen, steps = {}, set(), 0

    def fail(error: OSError) -> None:
        if os.path.realpath(error.filename) not in seen:  # por un enlace que da la vuelta se llega a lo que ya se miró
            stop(error)

    for place, _, names in os.walk(folder, onerror=fail, followlinks=True):
        seen.add(os.path.realpath(place))
        steps += 1 + len(names)
        if steps > MAX_KEPT:
            raise TooMany()
        for path in (os.path.join(place, name) for name in names):
            try:
                found[path] = os.stat(path)
            except OSError as error:
                real = os.path.realpath(path)
                if os.path.isfile(real):  # lo que no cabe es lo que se escribe para llegar por un enlace
                    found[path] = os.stat(real)
                elif os.path.dirname(real) not in seen or is_there(real) is None:
                    fail(error)
    return found


class Seals:
    """Los archivos de un proyecto que entran en un sello, leídos una sola vez, y lo que no se pudo revisar o seguir."""

    def __init__(self, manager: str, root: str, in_force: InForce) -> None:
        self.manager, self.root, self.in_force = manager, root, in_force
        self.is_yarn_1 = manager == "yarn" and in_force.may_be_1  # las dos, si no se sabe cuál es
        self.is_newer_yarn = manager == "yarn" and in_force.may_be_newer
        self.roots = list(dict.fromkeys([root, *in_force.place.folders]))
        self.problems: Dict[str, Fact] = {}  # los archivos que no se entienden
        self.prints: Dict[str, str] = {}
        # Lo que no se sigue: quién lo dice, por qué, con qué opción no corre, y las rutas
        self.not_followed: Dict[Tuple[str, str, str], Set[str]] = {}
        self.told: Set[str] = set()  # las rutas de verdad que solo entiende yarn, y ya se dijeron

    @property
    def is_only_newer(self) -> bool:
        """Si se sabe que es yarn 2 o más nuevo."""
        return self.is_newer_yarn and not self.is_yarn_1

    @property
    def no_scripts(self) -> str:
        """La opción con la que el gestor no corre los del proyecto, "" si no hay una o no se sabe si ese yarn la respeta."""
        if self.manager != "yarn":
            return IGNORE_SCRIPTS
        yarn = self.in_force.yarn
        if not yarn.is_trusted or (2, 0) <= yarn[:2] < (2, 4):
            return ""
        return {1: IGNORE_SCRIPTS, 2: SKIP_BUILDS}.get(yarn.major, SKIP_BUILD)

    def shown(self, path: str) -> str:
        return os.path.relpath(path, self.root)

    def name_of(self, source: Source) -> str:
        return self.shown(source.path) if source.path and source not in self.in_force.person else source.shown

    def doubt(self, path: str, problem: Problem, seal: Sequence[str] = ()) -> None:
        """Lo que no se revisó. Si es por un límite, o no se puede leer, no se sabe cuándo cambia, y se pregunta cada vez."""
        shown, is_lost = self.shown(path), isinstance(problem, (Limit, Unreadable))
        if is_lost or shown not in self.problems:
            self.problems[shown] = Fact(
                "code", f"{shown} {problem}: no se sabe qué corre ni qué cambia", ALWAYS if is_lost else
                seal_of("problem", shown, *(seal or (str(problem), self.print_of(path)))), is_lost)

    # --- Lo que no se sigue ---

    def script_of(self, folder: str) -> Tuple[str, str]:
        """Quién dice un script de esa carpeta, y la opción con la que no corre."""
        return self.shown(os.path.join(folder, MANIFEST)), self.no_scripts

    def lose(self, who: str, stopped_by: str, why: str, paths: Iterable[str] = ()) -> None:
        self.not_followed.setdefault((who, stopped_by, why), set()).update(paths)

    def lose_virtual(self, who: str, stopped_by: str, written: Iterable[str], real: Iterable[str] = ()) -> None:
        """Las rutas que yarn 2 o más nuevo lleva a otra carpeta. De las que no lo dicen como están escritas, porque pasan por
        un enlace o es la carpeta misma, basta con la primera."""
        if not self.is_newer_yarn:
            return
        why = "usa una ruta que solo entiende yarn"
        found, inside = set(filter(is_virtual, written)), set(filter(is_virtual, real))
        self.told.update(inside)
        if inside and not found and (who, stopped_by, why) not in self.not_followed:
            first = min(inside)  # la del proyecto también puede pasar por una
            found = {first[-100:] if is_virtual(self.root) else self.shown(first)}
        if found:
            self.lose(who, stopped_by, why, found)

    # --- Los sellos ---

    def print_of(self, path: str) -> str:
        """La huella de un archivo. Si es demasiado grande, su tamaño y cuándo cambió: `st_mtime` la puede elegir quien lo hizo,
        y `st_ctime` no. "" si no existe. Si no se puede leer, se dice."""
        path = os.path.realpath(path)
        if path not in self.prints:
            try:
                content = read_file(path, MAX_NAMED_FILE).content
                self.prints[path] = "" if content is None else hashlib.sha256(content).hexdigest()
            except Problem as problem:
                info = os.stat(path) if os.path.exists(path) else None
                self.prints[path] = f"{info.st_size} {info.st_ctime_ns}" if info and not os.path.isdir(path) else ""
                if isinstance(problem, Unreadable) and is_there(path) is not False:
                    self.doubt(path, problem)
        return self.prints[path]

    def prints_under(self, folder: str) -> Dict[str, str]:
        """Las de todo lo que hay en una carpeta."""
        try:
            return {os.path.relpath(file, folder): self.print_of(file) for file in files_under(folder)}
        except Problem as problem:
            self.doubt(folder, problem)
            return {"": str(problem)}

    def prints_of(self, path: str) -> object:
        """La de un archivo, o las de lo que hay en esa carpeta: de una, node corre lo que tenga adentro."""
        path = os.path.realpath(path) if is_too_long(path) else path
        return self.prints_under(path) if os.path.isdir(path) else self.print_of(path)

    def prints_in(self, folder: str, text: str, who: str = "") -> Dict[str, str]:
        """Las huellas de los archivos que nombra un script de esa carpeta, menos los de los paquetes, que cambian al instalar.
        También los busca en las de sus «cd». Con `who` lo dice otra cosa del proyecto, y ahí cuentan todos sus «cd» y todas sus
        palabras: esos límites son solo de los scripts, y pasarlos se dice."""
        moves, words = (one[1] for one in FOLDER.finditer(text)), all_words(text)
        if not who:
            moves, words = itertools.islice(moves, MAX_FOLDERS), itertools.islice(words, MAX_WORDS)
        found, words, places = {}, dict.fromkeys(words), places_in(folder, moves)
        real, lost = set(places.values()), set()
        for word, (place, base) in itertools.product(words, places.items()):
            if max(len(places), len(found)) > MAX_NAMED:
                break
            start = near = os.path.join(base, word)
            is_far = is_too_long(start + "/index.mjs")
            if is_far:  # como con las carpetas: puede ser un archivo que sí cabe
                near = file_in(base, word)
                if not near:
                    continue
            for end in SAME_NAME if os.path.isdir(near) else SAME_FILE:
                is_here = is_there(near + end)
                if is_here is False or os.path.isdir(near + end):
                    continue
                path = os.path.realpath(near + end)
                real.add(path)
                if word[0] == "/" and not path.startswith(self.root + "/"):
                    continue
                if is_here is None and not os.path.isfile(near):
                    lost.add("demasiado larga" if is_too_long(near + end) else "que no se puede leer")
                fingerprint = self.print_of(path) if is_here and "node_modules" not in path.split("/") else ""
                if fingerprint:
                    found[path if is_far and is_too_long(start + end) else os.path.join(place, word + end)] = fingerprint
        by, start = ((who, ""), "") if who else (self.script_of(folder), "tiene un script que ")
        for why in sorted(lost):
            self.lose(*by, f"{start}usa una ruta {why}")
        if max(len(places), len(found)) > MAX_NAMED:
            self.lose(*by, start + "nombra demasiados archivos o carpetas")
        self.lose_virtual(*by, words if who else (), real)
        return found

    def seal_options(self, source: Source, said: Said) -> str:
        """El de una opción lleva su valor, sin la contraseña que pueda tener una dirección. El texto no, porque puede tener
        días que cambian solos."""
        values = {name: without_password(source.options.get(name, "")) for name in said.names}
        place = os.path.dirname(source.path) or self.root
        files = self.prints_in(place, " ".join(values.values()), self.name_of(source)) if said.is_code else {}
        if self.manager == "yarn" and said.is_code and ODD in values.values():  # no se sabe qué dice: vale el archivo entero
            files[""] = self.print_of(source.path)
        for folder in (self.in_force.folder_that_counts(source, name) for name in values) if self.manager == "yarn" else ():
            files.update(self.prints_under(folder) if folder else {})
        return seal_of("option", self.name_of(source), values, files)

    def files(self, names: Sequence[str], why: str, stopped_by: str, is_written: bool = False) -> Iterator[Fact]:
        """Con `is_written`, los de la raíz los escribe yarn."""
        for folder in self.roots:
            for name in names:
                path = os.path.join(folder, name)
                if is_there(path) is not False:
                    yield Fact("code", f"{self.shown(path)}, {why}", seal_of("file", self.shown(path), self.prints_of(path)),
                               False, stopped_by, is_written=is_written and folder == self.root)
