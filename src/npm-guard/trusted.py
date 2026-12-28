"""Los proyectos en los que la persona confía, con los sellos de lo que aceptó en cada uno, y cómo se sabe que uno es el mismo.

Están en projects.json, donde puede escribir cualquier programa de la persona: una lista con otra forma no vale.
"""
import json
import os
import stat
import sys
import time
import unicodedata
from typing import Dict, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from script_words import MAX_LINKS, MAX_PATH  # noqa: E402
from seals import ALREADY, ALWAYS, Fact, digest  # noqa: E402
from store import LIMITS, Store, StoreError  # noqa: E402

FILE = "projects.json"
BORN = "born"  # el sello de los proyectos que nacen aquí
MAX_TRUSTED = 500
MAX_SEALS = 2000  # de un proyecto, con los de antes
MAX_DATE = 10 ** 11  # el año 5138: una fecha mayor no se puede mostrar
# Aquí macOS pide un permiso si un programa mira. Las primeras son de la carpeta personal. Las que van después de los discos son
# otras formas de escribir la ruta de cualquier carpeta, también la de esas.
CLOSED_AT_HOME = ("Desktop", "Documents", "Downloads", "Library")
CLOSED = ("/Volumes", "/System/Volumes", "/.vol", "/.nofollow", "/.resolve")


class Trusted:
    """La lista de projects.json, también con los proyectos nuevos en los que node_modules estaba vacío, que llevan `is_new`. Si
    no se puede leer está vacía, y `problem` dice por qué."""

    def __init__(self, store: Optional[Store]) -> None:
        self.store = store
        self.problem = ""
        self.projects: Dict[str, Dict[str, object]] = {}
        self._read()

    def _read(self) -> None:
        self.projects, self.problem = {}, ""
        try:
            text = self.store.read(FILE) if self.store else None
            document = {"version": 1, "projects": {}} if text is None else json.loads(text)
            projects = document["projects"]
            if document["version"] != 1 or len(projects) > MAX_TRUSTED:  # nunca se guardan más, y la ventana los dibuja todos
                raise ValueError
            if not all(map(_is_entry, projects.values())) or not all(map(_is_path, projects)):
                raise ValueError
            self.projects = projects
        except (StoreError, OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            self.problem = "la lista de los proyectos en que confías está dañada"

    def _write(self) -> None:
        self.store.write(FILE, json.dumps({"version": 1, "projects": self.projects}))

    def _seals(self, root: str) -> Optional[List[str]]:
        entry = self.projects.get(root)
        return entry["seals"] if entry and identity(root) == (entry["ino"], entry["born"]) else None

    def is_known(self, root: str) -> bool:
        return self._seals(root) is not None and not self.projects[root].get("is_new")

    def was_told(self, root: str) -> bool:
        """Si ya se dijo lo que hay en node_modules, o no había nada."""
        return ALREADY in (self._seals(root) or [])

    def was_born(self, root: str) -> bool:
        """Si nació aquí, con una orden que npm-guard dejó seguir."""
        return BORN in (self._seals(root) or [])

    def changed(self, root: str, facts: Sequence[Fact]) -> List[Fact]:
        """Lo que no estaba cuando la persona confió. Que algo ya no esté no es un riesgo."""
        known = {*(self._seals(root) or []), *([""] if self.is_known(root) else [])}  # sin sello, solo se dice en uno nuevo
        return [fact for fact in facts if fact.seal not in known - {ALWAYS}]

    def add_empty(self, root: str, is_born: bool) -> None:
        """Anota que en node_modules no había nada, sin confiar en el proyecto. Lo que aparezca ahí después lo puso una
        instalación que npm-guard dejó seguir."""
        self.add(root, [Fact("", "", BORN)] if is_born else [], is_new=True)

    def add(self, root: str, facts: Sequence[Fact], is_told: bool = True, is_new: bool = False) -> None:
        """Lanza StoreError u OSError si no se pudo guardar. Sin `is_told`, falta decir lo que ya hay en node_modules."""
        if not self.store:
            raise StoreError("no hay dónde guardar la lista")
        with self.store.lock():
            self._read()  # otra Terminal pudo agregar uno
            if is_new and self.problem:  # que la persona lo sepa cuando le pregunte
                raise StoreError(self.problem)
            # Con los de antes: volver a una versión que ya se aceptó no pregunta otra vez.
            seals = [ALREADY] if is_told or self.was_told(root) else []
            seals += dict.fromkeys(seal for seal in (*(fact.seal for fact in facts), *(self._seals(root) or []))
                                   if seal not in (ALREADY, ALWAYS))
            seals = seals[:max(MAX_SEALS, len(facts) + 1)]
            place = identity(root)
            if not place:
                raise StoreError("la carpeta ya no está")
            entry = {"ino": place[0], "born": place[1], "digest": digest(facts), "seals": seals, "at": int(time.time())}
            if is_new and not self.is_known(root):
                entry["is_new"] = True
            # Si no caben todos, salen primero los nuevos
            projects = sorted({**self.projects, root: entry}.items(),
                              key=lambda item: (not item[1].get("is_new"), item[0] == root, item[1]["at"]))
            projects = projects[-MAX_TRUSTED:]
            sizes = [len(json.dumps(item)) + 4 for item in projects]
            while len(projects) > 1 and sum(sizes) + 100 > LIMITS[FILE]:
                del projects[0], sizes[0]
            self.projects = dict(projects)
            self._write()

    def renew(self, root: str, place: Tuple[int, int], seals: Sequence[str], seconds: float) -> None:
        """Agrega esos sellos a los de un proyecto en que la persona ya confía, si `place` todavía es su identidad. Cuándo lo
        dijo no cambia. Lanza StoreError u OSError si no se pudo guardar, o si pasan esos segundos sin que sea su turno."""
        with self.store.lock(seconds):
            self._read()  # pudo dejar de confiar mientras tanto
            if not self.is_known(root) or identity(root) != place:
                return
            entry = self.projects[root]
            old = entry["seals"]
            entry["seals"] = list(dict.fromkeys([*seals, *old]))[:max(MAX_SEALS, len(old))]
            if entry["seals"] != old:
                self._write()

    def listed(self) -> List[Tuple[str, int]]:
        """La carpeta de cada proyecto en que la persona confía, y cuándo lo dijo por última vez. Primero, lo más nuevo."""
        found = [(root, entry["at"]) for root, entry in self.projects.items() if not entry.get("is_new")]
        return sorted(found, key=lambda one: (-one[1], one[0]))

    def forget(self, root: str) -> bool:
        """Quita todo lo que se sabe de ese proyecto, y dice si estaba en la lista. Lanza StoreError u OSError si no se pudo:
        una lista dañada queda como está."""
        if not self.store:
            raise StoreError("no hay dónde guardar la lista")
        with self.store.lock():
            self._read()  # otra Terminal pudo cambiarla
            if self.problem:
                raise StoreError(self.problem)
            if root not in dict(self.listed()):
                return False
            del self.projects[root]
            self._write()
            return True


def open_trusted() -> Trusted:
    try:
        store = Store(os.path.expanduser("~/Library/Application Support/MacCodeGuard"))
    except (StoreError, OSError):
        store = None
    return Trusted(store)


def identity(root: str) -> Optional[Tuple[int, int]]:
    """El número y la fecha de creación de la carpeta: otro clon en el mismo lugar es otro proyecto."""
    try:
        info = os.stat(root)
    except OSError:
        return None
    return info.st_ino, int(info.st_birthtime * 1_000_000)


def same_path(path: str) -> str:
    """Igual para dos formas de escribir una ruta: en esta Mac no importan las mayúsculas ni cómo se escriben las tildes."""
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", path).casefold())


def follow(path: str) -> Tuple[str, Optional[bool]]:
    """Adónde lleva una ruta completa, sin enlaces, y si ahí ya no hay una carpeta: None si no se sabe.

    Lo que está en las carpetas que macOS protege no se mira, tampoco si se llega por un enlace: saldría un permiso que la
    persona no pidió. Por eso se avanza de a una carpeta, y no con `realpath`."""
    home = os.path.expanduser("~")
    closed = {*map(same_path, CLOSED)}
    closed.update(same_path(os.path.join(place, name)) for place in (home, os.path.realpath(home)) for name in CLOSED_AT_HOME)
    place, waiting, links, is_gone = "/", path.split("/")[::-1], 0, False
    while waiting:
        here = os.path.normpath(os.path.join(place, waiting.pop()))  # con "", "." y ".." también
        is_gone = None
        if same_path(here) in closed or links > MAX_LINKS:
            break
        try:
            mode = os.lstat(here).st_mode
            target = os.readlink(here) if stat.S_ISLNK(mode) else ""
        except (FileNotFoundError, NotADirectoryError):
            is_gone = True
            break
        except (OSError, ValueError):  # no se puede ver, o no es un nombre
            break
        if target:
            waiting += target.split("/")[::-1]
            links += 1
            place = "/" if target.startswith("/") else place
        else:
            place, is_gone = here, not stat.S_ISDIR(mode)
    return os.path.normpath(os.path.join(here, *waiting[::-1])), is_gone


def _is_path(text: str) -> bool:
    """Si puede ser la carpeta de un proyecto. Lanza ValueError con letras que ningún nombre tiene."""
    whole = os.fsencode(text)
    return text.startswith("/") and b"\0" not in whole and len(whole) <= MAX_PATH


def _is_entry(entry: object) -> bool:
    return (isinstance(entry, dict) and all(type(entry.get(name)) is int for name in ("ino", "born", "at"))
            and 0 <= entry["at"] < MAX_DATE
            and isinstance(entry.get("seals"), list) and all(isinstance(seal, str) for seal in entry["seals"]))
